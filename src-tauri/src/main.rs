#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
//! Thin Windows process/window shell. The remote loopback webview receives no Tauri IPC permissions.
use serde::Deserialize;
use std::{
    fs, io,
    path::PathBuf,
    process::{Child, Command, Stdio},
    sync::Mutex,
    time::{Duration, SystemTime, UNIX_EPOCH},
};
use tauri::{Manager, WebviewUrl, WebviewWindowBuilder};

#[derive(Deserialize)]
struct Ready {
    url: String,
    pid: u32,
}

#[cfg(windows)]
struct ProcessJob(usize);
#[cfg(windows)]
impl ProcessJob {
    fn attach(child: &Child) -> io::Result<Self> {
        use std::os::windows::io::AsRawHandle;
        use windows_sys::Win32::{Foundation::CloseHandle, System::JobObjects::*};
        unsafe {
            let handle = CreateJobObjectW(std::ptr::null(), std::ptr::null());
            if handle.is_null() {
                return Err(io::Error::last_os_error());
            }
            let mut limits: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
            limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            if SetInformationJobObject(
                handle,
                JobObjectExtendedLimitInformation,
                &limits as *const _ as *const _,
                std::mem::size_of_val(&limits) as u32,
            ) == 0
                || AssignProcessToJobObject(handle, child.as_raw_handle() as _) == 0
            {
                let error = io::Error::last_os_error();
                CloseHandle(handle);
                return Err(error);
            }
            Ok(Self(handle as usize))
        }
    }
}
#[cfg(windows)]
impl Drop for ProcessJob {
    fn drop(&mut self) {
        unsafe {
            windows_sys::Win32::Foundation::CloseHandle(self.0 as _);
        }
    }
}

struct HostState {
    child: Mutex<Option<Child>>,
    #[cfg(windows)]
    job: Mutex<Option<ProcessJob>>,
}
impl HostState {
    fn stop(&self) {
        #[cfg(windows)]
        if let Ok(mut job) = self.job.lock() {
            job.take();
        }
        if let Ok(mut child) = self.child.lock() {
            if let Some(mut child) = child.take() {
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    }
}
impl Drop for HostState {
    fn drop(&mut self) {
        self.stop();
    }
}

fn start_host(app: &tauri::AppHandle) -> Result<(HostState, Ready), Box<dyn std::error::Error>> {
    let root = std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .ok_or("The Windows local application-data directory is unavailable.")?
        .join("PredictiveSketchbook");
    fs::create_dir_all(&root)?;
    let serial = SystemTime::now().duration_since(UNIX_EPOCH)?.as_nanos();
    let ready_path = root.join(format!("host-ready-{}-{serial}.json", std::process::id()));
    let log = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(root.join("native-host.log"))?;
    let resource_host = app
        .path()
        .resource_dir()?
        .join("host")
        .join("predictive-sketchbook-host.exe");
    let mut command;
    if resource_host.is_file() {
        command = Command::new(resource_host);
    } else if cfg!(debug_assertions) {
        let repository = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .parent()
            .ok_or("Invalid source directory")?
            .to_owned();
        let python = repository.join(".venv").join("Scripts").join("python.exe");
        if !python.is_file() {
            return Err("Run scripts/Setup.ps1 before starting the source desktop shell.".into());
        }
        command = Command::new(python);
        command.current_dir(repository).args(["-m", "sketchbook"]);
    } else {
        return Err(
            "The packaged media host is missing. Rebuild using scripts/Build-Windows.ps1.".into(),
        );
    }
    command
        .arg("--port")
        .arg("0")
        .arg("--data-dir")
        .arg(&root)
        .arg("--ready-file")
        .arg(&ready_path)
        .stdin(Stdio::null())
        .stdout(Stdio::from(log.try_clone()?))
        .stderr(Stdio::from(log));
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x08000000); // CREATE_NO_WINDOW; never request elevation.
    }
    let mut child = command.spawn()?;
    #[cfg(windows)]
    let job = match ProcessJob::attach(&child) {
        Ok(job) => job,
        Err(error) => {
            let _ = child.kill();
            let _ = child.wait();
            return Err(error.into());
        }
    };
    let mut result = None;
    for _ in 0..400 {
        if let Some(status) = child.try_wait()? {
            result = Some(Err(format!("Media host exited ({status}). Another window may already own this workspace. See native-host.log.")));
            break;
        }
        if let Ok(bytes) = fs::read(&ready_path) {
            if let Ok(ready) = serde_json::from_slice::<Ready>(&bytes) {
                result = Some(Ok(ready));
                break;
            }
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    let _ = fs::remove_file(&ready_path);
    let ready = match result {
        Some(Ok(ready)) => ready,
        other => {
            let _ = child.kill();
            let _ = child.wait();
            return Err(other
                .and_then(Result::err)
                .unwrap_or_else(|| {
                    "Media host startup timed out; no workspace data was removed.".into()
                })
                .into());
        }
    };
    let url: tauri::Url = ready.url.parse()?;
    if ready.pid != child.id()
        || url.scheme() != "http"
        || url.host_str() != Some("127.0.0.1")
        || url.port().is_none()
        || !url.username().is_empty()
        || url.query().is_some()
        || url.fragment().is_some()
    {
        let _ = child.kill();
        let _ = child.wait();
        return Err("Unexpected local host readiness record.".into());
    }
    Ok((
        HostState {
            child: Mutex::new(Some(child)),
            #[cfg(windows)]
            job: Mutex::new(Some(job)),
        },
        ready,
    ))
}

fn main() {
    tauri::Builder::default()
        .setup(|app| {
            let handle = app.handle().clone();
            // WebView2 creation must not happen while blocking its initialization callback.
            std::thread::spawn(move || {
                let result = (|| -> Result<(), Box<dyn std::error::Error>> {
                    let (state, ready) = start_host(&handle)?;
                    let url: tauri::Url = ready.url.parse()?;
                    let expected_origin = url.origin();
                    handle.manage(state);
                    WebviewWindowBuilder::new(&handle, "main", WebviewUrl::External(url))
                        .title("Predictive Sketchbook")
                        .inner_size(1480.0, 980.0)
                        .min_inner_size(900.0, 680.0)
                        .on_navigation(move |target| target.origin() == expected_origin)
                        .on_new_window(|_, _| tauri::webview::NewWindowResponse::Deny)
                        .build()?;
                    Ok(())
                })();
                if let Err(error) = result {
                    // No secrets are included in startup errors. Preserve logs/data for recovery.
                    eprintln!("Predictive Sketchbook could not start: {error}");
                    handle.exit(1);
                }
            });
            Ok(())
        })
        .on_window_event(|window, event| {
            if matches!(event, tauri::WindowEvent::Destroyed) {
                if let Some(state) = window.try_state::<HostState>() {
                    state.stop();
                }
            }
        })
        .build(tauri::generate_context!())
        .expect("Unable to initialize the native application")
        .run(|app, event| {
            if matches!(event, tauri::RunEvent::Exit) {
                if let Some(state) = app.try_state::<HostState>() {
                    state.stop();
                }
            }
        });
}
