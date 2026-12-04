use std::io::{BufRead, BufReader, Write};
use std::net::TcpStream;
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};

#[cfg(windows)]
use windows_sys::Win32::Foundation::{CloseHandle, HANDLE, INVALID_HANDLE_VALUE};
#[cfg(windows)]
use windows_sys::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, SetInformationJobObject,
    JobObjectExtendedLimitInformation, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
    JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
};

const MAX_BOOTSTRAP_LINE_LENGTH: usize = 4096;
const BOOTSTRAP_TIMEOUT: Duration = Duration::from_secs(10);

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BootstrapInitPayload {
    pub protocol_version: String,
    pub session_id: String,
    pub auth_token: String,
    pub parent_pid: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BootstrapReadyPayload {
    pub protocol_version: String,
    pub status: String,
    pub port: u16,
    pub sidecar_pid: u32,
}

#[cfg(windows)]
pub struct WindowsJobHandle {
    handle: HANDLE,
}

#[cfg(windows)]
unsafe impl Send for WindowsJobHandle {}
#[cfg(windows)]
unsafe impl Sync for WindowsJobHandle {}

#[cfg(windows)]
impl WindowsJobHandle {
    pub fn new() -> Result<Self, String> {
        unsafe {
            let handle = CreateJobObjectW(std::ptr::null(), std::ptr::null());
            if handle.is_null() || handle == INVALID_HANDLE_VALUE {
                return Err("Failed to create Windows Job Object".to_string());
            }

            let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
            info.BasicLimitInformation.LimitFlags =
                JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION;

            let res = SetInformationJobObject(
                handle,
                JobObjectExtendedLimitInformation,
                &info as *const _ as *const std::ffi::c_void,
                std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
            );

            if res == 0 {
                CloseHandle(handle);
                return Err("Failed to set Job Object limits".to_string());
            }

            Ok(Self { handle })
        }
    }

    pub fn assign_process(&self, process_handle: HANDLE) -> Result<(), String> {
        unsafe {
            let res = AssignProcessToJobObject(self.handle, process_handle);
            if res == 0 {
                return Err("Failed to assign child process to Windows Job Object".to_string());
            }
            Ok(())
        }
    }
}

#[cfg(windows)]
impl Drop for WindowsJobHandle {
    fn drop(&mut self) {
        unsafe {
            if !self.handle.is_null() && self.handle != INVALID_HANDLE_VALUE {
                CloseHandle(self.handle);
            }
        }
    }
}

#[allow(dead_code)]
pub struct SidecarContext {
    pub port: u16,
    pub auth_token: String,
    pub sidecar_pid: u32,
    pub child: Child,
    #[cfg(windows)]
    pub job: Option<WindowsJobHandle>,
}

#[derive(Clone, Default)]
pub struct SidecarSupervisor {
    context: Arc<Mutex<Option<SidecarContext>>>,
}

impl SidecarSupervisor {
    pub fn new() -> Self {
        Self {
            context: Arc::new(Mutex::new(None)),
        }
    }

    pub fn get_endpoint_and_token(&self) -> Result<(u16, String), String> {
        let lock = self.context.lock().map_err(|e| e.to_string())?;
        match &*lock {
            Some(ctx) => Ok((ctx.port, ctx.auth_token.clone())),
            None => Err("Sidecar is not running".to_string()),
        }
    }

    pub fn is_running(&self) -> bool {
        let lock = self.context.lock().unwrap_or_else(|e| e.into_inner());
        match &*lock {
            Some(ctx) => {
                let stream = TcpStream::connect_timeout(
                    &format!("127.0.0.1:{}", ctx.port).parse().unwrap(),
                    Duration::from_millis(200),
                );
                stream.is_ok()
            }
            None => false,
        }
    }

    pub fn start(&self, python_exe: &str, sidecar_script: &str) -> Result<u16, String> {
        let mut lock = self.context.lock().map_err(|e| e.to_string())?;
        if lock.is_some() {
            return Ok(lock.as_ref().unwrap().port);
        }

        let parent_pid = std::process::id();
        let session_id = format!("{:x}", rand_u128());
        let auth_token = format!("{:032x}{:032x}", rand_u128(), rand_u128());

        #[cfg(windows)]
        let job = WindowsJobHandle::new().ok();

        let workspace = std::path::Path::new(sidecar_script)
            .parent()
            .and_then(|p| p.parent())
            .and_then(|p| p.parent())
            .unwrap_or_else(|| std::path::Path::new("c:\\Users\\Dell\\OneDrive\\Desktop\\AiraAI"));

        let mut cmd = Command::new(python_exe);
        cmd.arg(sidecar_script)
            .env("AIRA_SIDECAR_MODE", "1")
            .env("PYTHONUNBUFFERED", "1")
            .env("PYTHONPATH", workspace)
            .current_dir(workspace)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit());

        let mut child = cmd.spawn().map_err(|e| format!("Failed to spawn sidecar: {}", e))?;

        #[cfg(windows)]
        if let Some(ref j) = job {
            use std::os::windows::io::AsRawHandle;
            let raw_handle = child.as_raw_handle() as HANDLE;
            let _ = j.assign_process(raw_handle);
        }

        // Send Stdio bootstrap payload
        let mut stdin = child.stdin.take().ok_or("Failed to open child stdin")?;
        let init_msg = BootstrapInitPayload {
            protocol_version: "1.0".to_string(),
            session_id,
            auth_token: auth_token.clone(),
            parent_pid,
        };

        let init_json = serde_json::to_string(&init_msg).map_err(|e| e.to_string())?;
        if init_json.len() > MAX_BOOTSTRAP_LINE_LENGTH {
            let _ = child.kill();
            return Err("Init message exceeded 4096 bytes".to_string());
        }

        writeln!(stdin, "{}", init_json).map_err(|e| {
            let _ = child.kill();
            format!("Failed to write to child stdin: {}", e)
        })?;
        drop(stdin); // Send EOF on stdin

        // Read READY JSON payload from child stdout
        let stdout = child.stdout.take().ok_or("Failed to open child stdout")?;
        let mut reader = BufReader::new(stdout);
        let mut line = String::new();

        let start_time = Instant::now();
        loop {
            if start_time.elapsed() > BOOTSTRAP_TIMEOUT {
                let _ = child.kill();
                return Err("Bootstrap timeout exceeded waiting for sidecar READY".to_string());
            }

            line.clear();
            let bytes_read = reader
                .read_line(&mut line)
                .map_err(|e| format!("Failed to read child stdout: {}", e))?;

            if bytes_read == 0 {
                let _ = child.kill();
                return Err("Child stdout closed before READY payload was received".to_string());
            }

            if bytes_read > MAX_BOOTSTRAP_LINE_LENGTH {
                let _ = child.kill();
                return Err("Sidecar stdout line exceeded 4096 bytes".to_string());
            }

            let trimmed = line.trim();
            if trimmed.starts_with('{') && trimmed.ends_with('}') {
                match serde_json::from_str::<BootstrapReadyPayload>(trimmed) {
                    Ok(ready) => {
                        if ready.protocol_version != "1.0" || ready.status != "READY" {
                            let _ = child.kill();
                            return Err(format!("Invalid ready response: {:?}", ready));
                        }

                        let port = ready.port;
                        let sidecar_pid = ready.sidecar_pid;

                        *lock = Some(SidecarContext {
                            port,
                            auth_token,
                            sidecar_pid,
                            child,
                            #[cfg(windows)]
                            job,
                        });

                        return Ok(port);
                    }
                    Err(_) => continue,
                }
            }
        }
    }

    #[allow(dead_code)]
    pub fn stop(&self) {
        let mut lock = self.context.lock().unwrap_or_else(|e| e.into_inner());
        if let Some(mut ctx) = lock.take() {
            let _ = ctx.child.kill();
            let _ = ctx.child.wait();
        }
    }
}

fn rand_u128() -> u128 {
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default()
        .as_nanos();
    let pid = std::process::id() as u128;
    now ^ (pid << 64) ^ 0x9e3779b97f4a7c15u128
}
