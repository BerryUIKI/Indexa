//! The Tauri shell (ADR-001, ADR-015).
//!
//! The shell starts the Python core, keeps it alive, and is the only process that
//! holds the launch token. The renderer reaches the core through the commands
//! below — never through a socket of its own, and never with a credential
//! (ADR-015 decision 6).

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::{
    path::{Path, PathBuf},
    sync::Mutex,
    time::Duration,
};

use indexa_supervisor::{CoreConfig, Supervisor, SupervisorConfig, SupervisorState};
use serde::Serialize;
use tauri::{Manager, State};

/// Overrides where the shell looks for the frozen core. Set for development.
const CORE_EXE_ENV: &str = "INDEXA_CORE_EXE";
/// Arguments for that executable, space separated. Set for development, so that
/// `INDEXA_CORE_EXE=<venv>/python.exe` with `-m indexa.api` runs the real module.
const CORE_ARGS_ENV: &str = "INDEXA_CORE_ARGS";
const CORE_NAME: &str = "indexa-core";

struct Shell {
    supervisor: Mutex<Supervisor>,
}

/// What the renderer is allowed to know about the core.
#[derive(Debug, Serialize)]
#[serde(tag = "state", rename_all = "snake_case")]
enum CoreState {
    Stopped,
    Running { port: u16, restarts: u32 },
    Failed { reason: String },
}

impl From<SupervisorState> for CoreState {
    fn from(state: SupervisorState) -> Self {
        match state {
            SupervisorState::Stopped => Self::Stopped,
            SupervisorState::Running { port, restarts } => Self::Running { port, restarts },
            SupervisorState::Failed { reason } => Self::Failed { reason },
        }
    }
}

#[tauri::command]
fn core_state(shell: State<'_, Shell>) -> CoreState {
    let supervisor = shell
        .supervisor
        .lock()
        .expect("the supervisor lock is poisoned");
    CoreState::from(supervisor.state().clone())
}

#[tauri::command]
fn core_health(shell: State<'_, Shell>) -> Result<serde_json::Value, String> {
    let supervisor = shell
        .supervisor
        .lock()
        .expect("the supervisor lock is poisoned");
    supervisor.health().map_err(|error| error.to_string())?;
    supervisor
        .get_json("/v1/health")
        .map_err(|error| error.to_string())
}

/// Read one document from the core on the renderer's behalf.
///
/// The path is confined to `/v1/`: the renderer cannot use this command to reach
/// anything else the core might one day serve.
#[tauri::command]
fn core_get(path: String, shell: State<'_, Shell>) -> Result<serde_json::Value, String> {
    let path = v1_path(&path)?;
    let supervisor = shell
        .supervisor
        .lock()
        .expect("the supervisor lock is poisoned");
    supervisor.get_json(path).map_err(|error| error.to_string())
}

fn v1_path(path: &str) -> Result<&str, String> {
    let confined = path.starts_with("/v1/")
        && !path.contains("://")
        && !path.chars().any(char::is_whitespace)
        && !path.split('/').any(|segment| segment == "..");
    if confined {
        Ok(path)
    } else {
        Err(format!("only /v1 paths may be requested, not {path:?}"))
    }
}

fn core_executable() -> PathBuf {
    if let Some(explicit) = std::env::var_os(CORE_EXE_ENV) {
        return PathBuf::from(explicit);
    }
    let name = if cfg!(windows) {
        format!("{CORE_NAME}.exe")
    } else {
        CORE_NAME.to_string()
    };
    std::env::current_exe()
        .ok()
        .and_then(|executable| executable.parent().map(Path::to_path_buf))
        .unwrap_or_else(|| PathBuf::from("."))
        .join(name)
}

fn database_path(app: &tauri::AppHandle) -> Result<PathBuf, String> {
    let directory = app
        .path()
        .app_data_dir()
        .map_err(|error| format!("no application data directory: {error}"))?;
    std::fs::create_dir_all(&directory)
        .map_err(|error| format!("could not create {}: {error}", directory.display()))?;
    Ok(directory.join("indexa.db"))
}

fn main() {
    let app = tauri::Builder::default()
        .setup(|app| {
            let database = database_path(app.handle())?;

            let mut core = CoreConfig::new(core_executable(), database);
            core.ready_timeout = Duration::from_secs(30);
            core.shutdown_grace = Duration::from_secs(5);
            if let Some(arguments) = std::env::var_os(CORE_ARGS_ENV) {
                for argument in arguments.to_string_lossy().split_whitespace() {
                    core = core.with_argument(argument);
                }
            }

            let mut supervisor = Supervisor::new(SupervisorConfig::new(core));
            // A core that will not start is a state the window reports, not a
            // reason to refuse to open the window at all.
            let _ = supervisor.start();

            app.manage(Shell {
                supervisor: Mutex::new(supervisor),
            });
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![core_state, core_health, core_get])
        .build(tauri::generate_context!())
        .expect("the Tauri runtime could not start");

    app.run(|handle, event| {
        if let tauri::RunEvent::Exit = event {
            if let Some(shell) = handle.try_state::<Shell>() {
                if let Ok(mut supervisor) = shell.supervisor.lock() {
                    // Graceful stop; the job object covers the case where this
                    // never runs.
                    let _ = supervisor.shutdown();
                }
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::v1_path;

    #[test]
    fn only_v1_paths_pass_the_guard() {
        assert!(v1_path("/v1/health").is_ok());
        assert!(v1_path("/v1/knowledge-bases").is_ok());
    }

    #[test]
    fn everything_else_is_refused() {
        for path in [
            "",
            "/",
            "/v2/health",
            "http://127.0.0.1:1/v1/health",
            "/v1/../admin",
            "/v1/health extra",
            "v1/health",
        ] {
            assert!(v1_path(path).is_err(), "{path:?} was accepted");
        }
    }
}
