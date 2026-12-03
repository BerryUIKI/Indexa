//! Supervision against a stand-in core.
//!
//! The stand-in implements the same launch contract as the real core — ready line,
//! token-checked health, exit on stdin EOF — so these tests exercise the Rust half
//! end to end. The Python half is covered by `tests/test_api_process.py`.

use std::{
    net::TcpStream,
    path::{Path, PathBuf},
    thread,
    time::{Duration, Instant},
};

use indexa_supervisor::{CoreConfig, Supervisor, SupervisorConfig, SupervisorState};

/// The stand-in binary, built by cargo before integration tests run.
fn fake_core() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_indexa-fake-core"))
}

fn scratch_dir(label: &str) -> PathBuf {
    let path =
        std::env::temp_dir().join(format!("indexa-supervisor-{}-{label}", std::process::id()));
    let _ = std::fs::remove_dir_all(&path);
    std::fs::create_dir_all(&path).expect("could not create the scratch directory");
    path
}

fn supervisor(database: &Path, max_restarts: u32) -> Supervisor {
    let mut settings = SupervisorConfig::new(CoreConfig::new(fake_core(), database));
    settings.max_restarts = max_restarts;
    settings.restart_backoff = Duration::ZERO;
    Supervisor::new(settings)
}

fn wait_for(
    supervisor: &mut Supervisor,
    predicate: impl Fn(&SupervisorState) -> bool,
    timeout: Duration,
) -> SupervisorState {
    let deadline = Instant::now() + timeout;
    loop {
        let state = supervisor.ensure_running();
        if predicate(&state) || Instant::now() >= deadline {
            return state;
        }
        thread::sleep(Duration::from_millis(20));
    }
}

fn port_accepts(port: u16, within: Duration) -> bool {
    let deadline = Instant::now() + within;
    loop {
        if TcpStream::connect(("127.0.0.1", port)).is_ok() {
            return true;
        }
        if Instant::now() >= deadline {
            return false;
        }
        thread::sleep(Duration::from_millis(20));
    }
}

#[test]
fn a_started_core_reports_health_and_stops_cleanly() {
    let directory = scratch_dir("happy");
    let mut supervisor = supervisor(&directory.join("indexa.db"), 0);

    supervisor.start().expect("the core did not start");

    let port = match supervisor.state() {
        SupervisorState::Running { port, restarts } => {
            assert_eq!(*restarts, 0);
            *port
        }
        other => panic!("unexpected state after start: {other:?}"),
    };
    assert!(port > 0, "the announced port is not usable");
    assert!(port_accepts(port, Duration::from_secs(5)));

    let health = supervisor.health().expect("the health check failed");
    assert_eq!(health.status, "ok");
    assert_eq!(health.schema_version, 1);

    supervisor.shutdown().expect("shutdown failed");
    assert_eq!(*supervisor.state(), SupervisorState::Stopped);
    assert!(
        !port_accepts(port, Duration::from_secs(5)),
        "the core is still listening after shutdown"
    );
}

#[test]
fn an_exited_core_is_restarted() {
    let directory = scratch_dir("restart");
    let mut supervisor = supervisor(&directory.join("indexa.db"), 3);
    supervisor.start().expect("the core did not start");

    supervisor
        .get_json("/test/exit")
        .expect("the exit request failed");

    let state = wait_for(
        &mut supervisor,
        |state| matches!(state, SupervisorState::Running { restarts, .. } if *restarts == 1),
        Duration::from_secs(10),
    );

    match state {
        SupervisorState::Running { port, restarts } => {
            assert_eq!(restarts, 1);
            assert!(
                supervisor.health().is_ok(),
                "the restarted core is not healthy"
            );
            assert!(port > 0);
        }
        other => panic!("the core was not restarted: {other:?}"),
    }
    supervisor.shutdown().unwrap();
}

#[test]
fn the_restart_budget_is_finite() {
    let directory = scratch_dir("budget");
    let mut supervisor = supervisor(&directory.join("indexa.db"), 2);
    supervisor.start().expect("the core did not start");

    for expected in 1..=2 {
        supervisor
            .get_json("/test/exit")
            .expect("the exit request failed");
        let state = wait_for(
            &mut supervisor,
            |state| matches!(state, SupervisorState::Running { restarts, .. } if *restarts == expected),
            Duration::from_secs(10),
        );
        assert!(
            matches!(state, SupervisorState::Running { .. }),
            "restart {expected} did not happen: {state:?}"
        );
    }

    supervisor
        .get_json("/test/exit")
        .expect("the exit request failed");
    let state = wait_for(
        &mut supervisor,
        |state| matches!(state, SupervisorState::Failed { .. }),
        Duration::from_secs(10),
    );

    match state {
        SupervisorState::Failed { reason } => assert!(reason.contains("budget"), "{reason}"),
        other => panic!("the budget was not enforced: {other:?}"),
    }
}

#[test]
fn a_missing_executable_is_reported_not_panicked() {
    let directory = scratch_dir("missing");
    let config = CoreConfig::new(directory.join("no-such-core"), directory.join("indexa.db"));
    let mut supervisor = Supervisor::new(SupervisorConfig::new(config));

    let error = supervisor
        .start()
        .expect_err("starting a missing executable succeeded");

    assert!(error.to_string().contains("could not start"), "{error}");
    match supervisor.state() {
        SupervisorState::Failed { reason } => {
            assert!(reason.contains("could not start"), "{reason}")
        }
        other => panic!("a failed start left the supervisor in {other:?}"),
    }
}
