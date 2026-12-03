//! One running core process: launch, readiness, health, shutdown.

use std::{
    io::{BufRead, BufReader},
    path::PathBuf,
    process::{Child, ChildStdin, ChildStdout, Command, Stdio},
    sync::mpsc::{self, RecvTimeoutError},
    thread,
    time::{Duration, Instant},
};

use serde::Deserialize;

use crate::{SupervisorError, job::JobHandle, ready::parse_ready_line, token};

/// The address the core binds. ADR-015 refuses anything else.
pub const HOST: &str = "127.0.0.1";

const POLL: Duration = Duration::from_millis(25);

/// Environment variable the core reads to shut down when its stdin closes.
pub const SHUTDOWN_ON_STDIN: &str = "INDEXA_SHUTDOWN_ON_STDIN";

/// Everything the supervisor needs to launch one core.
#[derive(Debug, Clone)]
pub struct CoreConfig {
    /// The frozen sidecar executable (ADR-001 decision 6).
    pub executable: PathBuf,
    /// Where the core keeps its SQLite file.
    pub database: PathBuf,
    /// How long the core may take to print its ready line.
    pub ready_timeout: Duration,
    /// How long one health request may take.
    pub health_timeout: Duration,
    /// How long a graceful shutdown may take before the process is killed.
    pub shutdown_grace: Duration,
    /// Additional environment entries, such as a log level.
    ///
    /// The launch variables this module owns — token, database, host, port,
    /// shutdown flag — are applied afterwards and cannot be overridden here.
    pub environment: Vec<(String, String)>,
    /// Arguments passed to the executable. Empty for the frozen sidecar, which
    /// knows what to start; used by a development launcher.
    pub arguments: Vec<String>,
}

impl CoreConfig {
    pub fn new(executable: impl Into<PathBuf>, database: impl Into<PathBuf>) -> Self {
        Self {
            executable: executable.into(),
            database: database.into(),
            ready_timeout: Duration::from_secs(30),
            health_timeout: Duration::from_secs(10),
            shutdown_grace: Duration::from_secs(5),
            environment: Vec::new(),
            arguments: Vec::new(),
        }
    }

    /// Pass one more variable to the core.
    pub fn with_env(mut self, name: impl Into<String>, value: impl Into<String>) -> Self {
        self.environment.push((name.into(), value.into()));
        self
    }

    /// Pass one more argument to the executable.
    pub fn with_argument(mut self, argument: impl Into<String>) -> Self {
        self.arguments.push(argument.into());
        self
    }
}

/// The subset of `GET /v1/health` the supervisor relies on.
#[derive(Debug, Clone, Deserialize, PartialEq, Eq)]
pub struct Health {
    pub status: String,
    pub version: String,
    pub schema_version: u32,
}

/// A launched core, with the job that guarantees it dies with the shell.
pub struct CoreProcess {
    child: Child,
    stdin: Option<ChildStdin>,
    port: u16,
    token: String,
    agent: ureq::Agent,
    _job: JobHandle,
}

impl CoreProcess {
    /// Launch the core and wait for its ready line.
    ///
    /// The token is generated here and passed in the environment, never on the
    /// command line (ADR-015 decision 4).
    pub fn spawn(config: &CoreConfig) -> Result<Self, SupervisorError> {
        let token = token::generate();
        let job = JobHandle::create()?;

        let mut command = Command::new(&config.executable);
        command.args(&config.arguments);
        for (name, value) in &config.environment {
            command.env(name, value);
        }
        command
            .env("INDEXA_API_TOKEN", &token)
            .env("INDEXA_DB_PATH", &config.database)
            .env("INDEXA_API_HOST", HOST)
            .env("INDEXA_API_PORT", "0")
            .env(SHUTDOWN_ON_STDIN, "1")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            // Inherited, not piped: an undrained pipe would eventually block the
            // core, and there is no console to send it to anyway.
            .stderr(Stdio::inherit());

        let mut child = command.spawn().map_err(|error| SupervisorError::Spawn {
            executable: config.executable.display().to_string(),
            message: error.to_string(),
        })?;

        job.attach(child.id())?;

        let stdin = child.stdin.take();
        let stdout = child.stdout.take().expect("stdout was piped");

        let port = match await_ready_line(stdout, config.ready_timeout) {
            Ok(port) => port,
            Err(error) => {
                let _ = child.kill();
                let _ = child.wait();
                return Err(error);
            }
        };

        let agent = ureq::Agent::config_builder()
            .timeout_global(Some(config.health_timeout))
            .build()
            .new_agent();

        Ok(Self {
            child,
            stdin,
            port,
            token,
            agent,
            _job: job,
        })
    }

    /// The port the core announced.
    pub fn port(&self) -> u16 {
        self.port
    }

    /// Whether the process has already exited.
    pub fn has_exited(&mut self) -> Result<bool, SupervisorError> {
        Ok(self.child.try_wait()?.is_some())
    }

    /// `GET /v1/health`, authenticated with this launch's token.
    pub fn health(&self) -> Result<Health, SupervisorError> {
        let value = self.get_json("/v1/health")?;
        let health: Health = serde_json::from_value(value)
            .map_err(|error| SupervisorError::Health(error.to_string()))?;
        if health.status != "ok" {
            return Err(SupervisorError::Health(format!(
                "the core reports status {:?}",
                health.status
            )));
        }
        Ok(health)
    }

    /// Read one JSON document from the core.
    ///
    /// The token stays inside this type: the renderer reaches the core through
    /// the shell, never with a credential of its own (ADR-015 decision 6).
    pub fn get_json(&self, path: &str) -> Result<serde_json::Value, SupervisorError> {
        let url = format!("http://{HOST}:{}{}", self.port, path);
        let mut response = self
            .agent
            .get(&url)
            .header("Authorization", format!("Bearer {}", self.token))
            .call()
            .map_err(|error| SupervisorError::Health(error.to_string()))?;
        response
            .body_mut()
            .read_json()
            .map_err(|error| SupervisorError::Health(error.to_string()))
    }

    /// Ask the core to exit, then insist.
    ///
    /// Closing stdin is the graceful request: the core watches it when
    /// `INDEXA_SHUTDOWN_ON_STDIN` is set. If it has not exited within `grace`, it
    /// is killed — and the job object covers the case where this function never
    /// runs at all.
    pub fn stop(&mut self, grace: Duration) -> Result<(), SupervisorError> {
        self.stdin.take();

        let deadline = Instant::now() + grace;
        while Instant::now() < deadline {
            if self.child.try_wait()?.is_some() {
                return Ok(());
            }
            thread::sleep(POLL);
        }

        let _ = self.child.kill();
        let _ = self.child.wait();
        Ok(())
    }
}

impl Drop for CoreProcess {
    fn drop(&mut self) {
        let _ = self.stop(Duration::from_millis(500));
    }
}

/// Wait for the ready line, giving up if the core exits or `timeout` elapses.
fn await_ready_line(stdout: ChildStdout, timeout: Duration) -> Result<u16, SupervisorError> {
    let (sender, receiver) = mpsc::channel::<Option<String>>();

    thread::spawn(move || {
        // The pipe keeps draining after the receiver is gone: `send` failing is
        // not a reason to let the child block on a full buffer.
        for line in BufReader::new(stdout).lines() {
            let Ok(line) = line else { break };
            let _ = sender.send(Some(line));
        }
        let _ = sender.send(None);
    });

    let deadline = Instant::now() + timeout;
    loop {
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            return Err(SupervisorError::Handshake(format!(
                "no ready line within {timeout:?}"
            )));
        }
        match receiver.recv_timeout(remaining) {
            Ok(Some(line)) => {
                if let Some(port) = parse_ready_line(&line) {
                    return Ok(port);
                }
            }
            Ok(None) | Err(RecvTimeoutError::Disconnected) => {
                return Err(SupervisorError::ExitedBeforeReady);
            }
            Err(RecvTimeoutError::Timeout) => {
                return Err(SupervisorError::Handshake(format!(
                    "no ready line within {timeout:?}"
                )));
            }
        }
    }
}
