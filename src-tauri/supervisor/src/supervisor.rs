//! Lifecycle and restart policy.
//!
//! ADR-001 leaves two questions to this work: who restarts a crashed core, and
//! how many times. The answer recorded here is: the shell, at most
//! `max_restarts` times, with a widening delay, and then it stops trying and
//! reports `Failed` so the UI can say so. A core that cannot start three times in
//! a row is not going to start on the fourth, and a restart loop would hide the
//! failure behind a spinner.

use std::{thread, time::Duration};

use crate::{
    SupervisorError,
    core::{CoreConfig, CoreProcess, Health},
};

/// How the supervisor behaves when the core dies.
#[derive(Debug, Clone)]
pub struct SupervisorConfig {
    pub core: CoreConfig,
    /// Automatic restarts allowed after the first successful start.
    pub max_restarts: u32,
    /// Delay before the first restart. Each further one is four times longer.
    pub restart_backoff: Duration,
}

impl SupervisorConfig {
    pub fn new(core: CoreConfig) -> Self {
        Self {
            core,
            max_restarts: 3,
            restart_backoff: Duration::from_millis(250),
        }
    }

    /// 250 ms, 1 s, 4 s, 16 s … capped so a wedged core cannot hide for long.
    fn delay_before(&self, restart: u32) -> Duration {
        let factor = 4u32.saturating_pow(restart.min(3));
        self.restart_backoff.saturating_mul(factor)
    }
}

/// What the shell shows the user.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SupervisorState {
    /// Not started, or shut down cleanly.
    Stopped,
    /// Serving; `restarts` counts automatic restarts since the first start.
    Running { port: u16, restarts: u32 },
    /// The core is gone and the supervisor has stopped trying.
    Failed { reason: String },
}

/// Owns the core process for the lifetime of the shell.
pub struct Supervisor {
    config: SupervisorConfig,
    core: Option<CoreProcess>,
    restarts: u32,
    state: SupervisorState,
}

impl Supervisor {
    pub fn new(config: SupervisorConfig) -> Self {
        Self {
            config,
            core: None,
            restarts: 0,
            state: SupervisorState::Stopped,
        }
    }

    pub fn state(&self) -> &SupervisorState {
        &self.state
    }

    /// The port the core is listening on, if it is running.
    pub fn port(&self) -> Option<u16> {
        match self.state {
            SupervisorState::Running { port, .. } => Some(port),
            _ => None,
        }
    }

    /// Start the core and confirm it is healthy.
    ///
    /// A failure leaves the supervisor in [`SupervisorState::Failed`] with the
    /// reason, so a caller that only renders state does not have to translate an
    /// error into one.
    pub fn start(&mut self) -> Result<(), SupervisorError> {
        match CoreProcess::spawn(&self.config.core).and_then(|core| {
            core.health()?;
            Ok(core)
        }) {
            Ok(core) => {
                self.restarts = 0;
                self.state = SupervisorState::Running {
                    port: core.port(),
                    restarts: 0,
                };
                self.core = Some(core);
                Ok(())
            }
            Err(error) => {
                self.fail(error.to_string());
                Err(error)
            }
        }
    }

    /// Restart the core if it has exited, within the budget.
    ///
    /// Infallible by design: a caller polling this from a UI thread wants a state
    /// to display, not an error to handle. Every failure is folded into
    /// [`SupervisorState::Failed`] with its reason.
    pub fn ensure_running(&mut self) -> SupervisorState {
        if let Some(core) = self.core.as_mut() {
            match core.has_exited() {
                Ok(false) => return self.state.clone(),
                Ok(true) => {}
                Err(error) => {
                    self.fail(format!("could not inspect the core process: {error}"));
                    return self.state.clone();
                }
            }
        }

        if let Some(mut core) = self.core.take() {
            let _ = core.stop(Duration::from_millis(200));
        }

        if let SupervisorState::Stopped = self.state {
            // Nothing was running; starting is an explicit act, not a repair.
            return self.state.clone();
        }

        if self.restarts >= self.config.max_restarts {
            self.fail(format!(
                "the core exited and the {}-restart budget is spent",
                self.config.max_restarts
            ));
            return self.state.clone();
        }

        let delay = self.config.delay_before(self.restarts);
        self.restarts += 1;
        if !delay.is_zero() {
            thread::sleep(delay);
        }

        match CoreProcess::spawn(&self.config.core).and_then(|core| {
            core.health()?;
            Ok(core)
        }) {
            Ok(core) => {
                self.state = SupervisorState::Running {
                    port: core.port(),
                    restarts: self.restarts,
                };
                self.core = Some(core);
            }
            Err(error) => self.fail(error.to_string()),
        }
        self.state.clone()
    }

    /// Ask the running core how it is.
    pub fn health(&self) -> Result<Health, SupervisorError> {
        self.core
            .as_ref()
            .ok_or_else(|| SupervisorError::Health("the core is not running".into()))?
            .health()
    }

    /// Read one JSON document from the running core.
    ///
    /// The shell uses this to answer the renderer; the token never leaves the
    /// supervisor (ADR-015 decision 6).
    pub fn get_json(&self, path: &str) -> Result<serde_json::Value, SupervisorError> {
        self.core
            .as_ref()
            .ok_or_else(|| SupervisorError::Health("the core is not running".into()))?
            .get_json(path)
    }

    /// Stop the core and stay stopped.
    pub fn shutdown(&mut self) -> Result<(), SupervisorError> {
        if let Some(mut core) = self.core.take() {
            core.stop(self.config.core.shutdown_grace)?;
        }
        self.restarts = 0;
        self.state = SupervisorState::Stopped;
        Ok(())
    }

    fn fail(&mut self, reason: String) {
        self.core = None;
        self.state = SupervisorState::Failed { reason };
    }
}
