//! The real Python core, driven by the real supervisor.
//!
//! Ignored by default: it needs a Python environment with the project installed,
//! which the Rust CI job does not have. Run it explicitly:
//!
//! ```text
//! INDEXA_CORE_PYTHON=../.venv/Scripts/python.exe \
//!     cargo test --test real_core -- --ignored
//! ```
//!
//! The Python half of the same contract is covered by `tests/test_api_process.py`,
//! which starts `python -m indexa.api` and speaks to it over a socket.

use std::path::PathBuf;
use std::time::Duration;

use indexa_supervisor::{CoreConfig, Supervisor, SupervisorConfig, SupervisorState};

fn scratch_dir() -> PathBuf {
    let path = std::env::temp_dir().join(format!("indexa-real-core-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&path);
    std::fs::create_dir_all(&path).expect("could not create the scratch directory");
    path
}

#[test]
#[ignore = "needs INDEXA_CORE_PYTHON pointing at a Python with indexa installed"]
fn the_real_core_obeys_the_launch_contract() {
    let Ok(python) = std::env::var("INDEXA_CORE_PYTHON") else {
        eprintln!("INDEXA_CORE_PYTHON is not set; nothing to do");
        return;
    };

    let directory = scratch_dir();
    let mut config = CoreConfig::new(python, directory.join("indexa.db"));
    config.ready_timeout = Duration::from_secs(60);
    config.arguments = vec!["-m".to_string(), "indexa.api".to_string()];

    let mut supervisor = Supervisor::new(SupervisorConfig::new(config));

    supervisor.start().expect("the real core did not start");

    let health = supervisor.health().expect("the health check failed");
    assert_eq!(health.status, "ok");
    assert_eq!(health.schema_version, 1);

    let knowledge_bases = supervisor
        .get_json("/v1/knowledge-bases")
        .expect("listing failed");
    assert_eq!(knowledge_bases["total"], 0);
    assert_eq!(knowledge_bases["items"], serde_json::json!([]));

    supervisor.shutdown().expect("shutdown failed");
    assert_eq!(*supervisor.state(), SupervisorState::Stopped);
}
