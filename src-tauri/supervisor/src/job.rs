//! Guaranteed child cleanup (ADR-001, S10 recommendation 4).
//!
//! On Windows the supervisor puts the core in a job object with
//! `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`. When the shell's handle closes — on a
//! clean exit, a panic, a crash, or a forced logout — the operating system kills
//! every process in the job. The core cannot outlive the shell, and neither can a
//! parser or inference process the core may spawn later.
//!
//! The assignment happens immediately after `spawn`. A core that spawned its own
//! children in the moment before assignment would not be covered; the core does
//! not spawn any in MVP-0, and the window is microseconds wide.
//!
//! On other platforms this is a no-op. Unix cleanup relies on the stdin-EOF
//! handshake instead, and the Server Edition runs the core under a container
//! supervisor.

/// A job object that kills its members when the last handle closes.
#[cfg(windows)]
pub struct JobHandle {
    handle: windows_sys::Win32::Foundation::HANDLE,
}

#[cfg(windows)]
impl JobHandle {
    /// Create a job that kills its members on close.
    pub fn create() -> std::io::Result<Self> {
        use std::mem::{size_of, zeroed};
        use std::ptr::null;
        use windows_sys::Win32::Foundation::CloseHandle;
        use windows_sys::Win32::System::JobObjects::{
            CreateJobObjectW, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
            JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JobObjectExtendedLimitInformation,
            SetInformationJobObject,
        };

        unsafe {
            let handle = CreateJobObjectW(null(), null());
            if handle.is_null() {
                return Err(std::io::Error::last_os_error());
            }

            let mut limits: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = zeroed();
            limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;

            let configured = SetInformationJobObject(
                handle,
                JobObjectExtendedLimitInformation,
                &limits as *const _ as *const core::ffi::c_void,
                size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
            );
            if configured == 0 {
                let error = std::io::Error::last_os_error();
                CloseHandle(handle);
                return Err(error);
            }
            Ok(Self { handle })
        }
    }

    /// Put one process into the job.
    pub fn attach(&self, pid: u32) -> std::io::Result<()> {
        use windows_sys::Win32::Foundation::CloseHandle;
        use windows_sys::Win32::System::JobObjects::AssignProcessToJobObject;
        use windows_sys::Win32::System::Threading::{
            OpenProcess, PROCESS_SET_QUOTA, PROCESS_TERMINATE,
        };

        unsafe {
            let process = OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, 0, pid);
            if process.is_null() {
                return Err(std::io::Error::last_os_error());
            }
            let assigned = AssignProcessToJobObject(self.handle, process);
            let result = if assigned == 0 {
                Err(std::io::Error::last_os_error())
            } else {
                Ok(())
            };
            CloseHandle(process);
            result
        }
    }
}

#[cfg(windows)]
impl Drop for JobHandle {
    fn drop(&mut self) {
        // Closing the last handle is what kills the members.
        unsafe {
            windows_sys::Win32::Foundation::CloseHandle(self.handle);
        }
    }
}

// A job handle is a kernel object reference, not thread-affine state.
#[cfg(windows)]
unsafe impl Send for JobHandle {}

/// A no-op stand-in outside Windows.
#[cfg(not(windows))]
pub struct JobHandle;

#[cfg(not(windows))]
impl JobHandle {
    /// Nothing to create; cleanup relies on the stdin-EOF handshake.
    pub fn create() -> std::io::Result<Self> {
        Ok(Self)
    }

    /// Nothing to attach.
    pub fn attach(&self, _pid: u32) -> std::io::Result<()> {
        Ok(())
    }
}

#[cfg(all(test, windows))]
mod tests {
    use std::process::Command;
    use std::thread;
    use std::time::Duration;

    use super::JobHandle;

    /// A child that would run for ~30 seconds if nothing killed it.
    fn spawn_long_lived() -> std::process::Child {
        Command::new("cmd")
            .args(["/C", "ping -n 30 127.0.0.1 > NUL"])
            .spawn()
            .expect("could not start the test child")
    }

    #[test]
    fn closing_the_job_kills_the_child() {
        let mut child = spawn_long_lived();
        let job = JobHandle::create().expect("job creation failed");
        job.attach(child.id()).expect("assignment failed");

        assert!(
            child.try_wait().expect("try_wait failed").is_none(),
            "the child exited before the job was dropped"
        );

        drop(job);

        for _ in 0..100 {
            if child.try_wait().expect("try_wait failed").is_some() {
                return;
            }
            thread::sleep(Duration::from_millis(50));
        }
        let _ = child.kill();
        panic!("the child survived the job handle being closed");
    }
}
