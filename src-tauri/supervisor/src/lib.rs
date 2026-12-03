//! Launches and supervises the Indexa Python core.
//!
//! ADR-001 puts every product invariant in one Python core and limits Rust to the
//! shell, the process, and the operating system. ADR-015 fixes how the two talk:
//! a loopback socket, a bearer token generated per launch, and one line on stdout
//! that announces the port.
//!
//! This crate is that half of the contract. It has no Tauri dependency, so its
//! tests run without a webview.

pub mod core;
pub mod job;
pub mod ready;
pub mod supervisor;
pub mod token;

pub use core::{CoreConfig, CoreProcess, Health};
pub use supervisor::{Supervisor, SupervisorConfig, SupervisorState};

use std::fmt;

/// Everything that can stop the core from being started, reached, or stopped.
#[derive(Debug)]
pub enum SupervisorError {
    /// The operating system refused an operation.
    Io(std::io::Error),
    /// The executable could not be started at all.
    Spawn { executable: String, message: String },
    /// The core never printed its ready line.
    Handshake(String),
    /// The core exited before it was ready.
    ExitedBeforeReady,
    /// The core answered, but not with a usable health document.
    Health(String),
    /// No remaining restart budget.
    RestartsExhausted(u32),
}

impl fmt::Display for SupervisorError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Io(error) => write!(formatter, "{error}"),
            Self::Spawn {
                executable,
                message,
            } => {
                write!(formatter, "could not start {executable}: {message}")
            }
            Self::Handshake(detail) => write!(formatter, "the core did not become ready: {detail}"),
            Self::ExitedBeforeReady => {
                write!(formatter, "the core exited before it became ready")
            }
            Self::Health(detail) => write!(formatter, "the core is not healthy: {detail}"),
            Self::RestartsExhausted(count) => {
                write!(
                    formatter,
                    "the core was restarted {count} times and keeps failing"
                )
            }
        }
    }
}

impl std::error::Error for SupervisorError {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            Self::Io(error) => Some(error),
            _ => None,
        }
    }
}

impl From<std::io::Error> for SupervisorError {
    fn from(error: std::io::Error) -> Self {
        Self::Io(error)
    }
}
