use crate::job::Job;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::{
    io::{BufRead, BufReader, Read, Write},
    os::windows::process::CommandExt,
    process::{Child, Command, Stdio},
    sync::{Arc, Mutex},
    thread,
};
use tauri::ipc::Channel;

type Failure = &'static str;
const ENGINE: Failure = "Scanner unavailable. Check that sentry-engine.exe is beside Sentry.";
const INVALID: Failure =
    "Choose a local folder or a public GitHub repository and check the scan limits.";
const BAD_REPORT: Failure = "The scanner returned an unreadable or oversized report.";
const CANCELLED: Failure = "scan_cancelled";
const ISOLATION: Failure = "Could not isolate the scanner. No scan was started.";
static SCAN: Mutex<Option<Active>> = Mutex::new(None);

struct Active {
    id: u32,
    job: Arc<Job>,
    cancelled: bool,
}

#[tauri::command]
pub fn cancel_scan(id: u32) -> Result<bool, Failure> {
    let mut slot = SCAN.lock().map_err(|_| ENGINE)?;
    let Some(active) = slot.as_mut().filter(|active| active.id == id) else {
        return Ok(false);
    };
    if !active.cancelled {
        active
            .job
            .terminate()
            .map_err(|_| "Could not stop the scan. Please retry.")?;
        active.cancelled = true;
    }
    Ok(true)
}

#[derive(Deserialize, Serialize, Clone)]
#[serde(rename_all = "camelCase")]
pub struct Request {
    pub mode: String,
    pub value: String,
    max_files: u32,
    seconds: u32,
    #[serde(rename = "fileMB")]
    file_mb: u32,
    #[serde(rename = "downloadMB")]
    download_mb: u32,
    coordinates: Vec<String>,
    #[serde(default)]
    history: bool,
}
#[derive(Deserialize, Serialize)]
pub struct Progress {
    stage: String,
    files: u32,
}

impl Request {
    fn args(&self) -> Result<Vec<String>, Failure> {
        let input = &self.value;
        let bytes = input.as_bytes();
        let local = bytes.len() >= 3
            && bytes[0].is_ascii_alphabetic()
            && bytes[1] == b':'
            && matches!(bytes[2], b'\\' | b'/')
            && !input[2..].contains(':')
            && !input.split(['\\', '/']).any(|s| s == "..");
        let github = input
            .to_ascii_lowercase()
            .starts_with("https://github.com/")
            && input.len() <= 170;
        if !(matches!(self.mode.as_str(), "scan") && local || self.mode == "github" && github)
            || input.len() > 8192
            || input.chars().any(|c| c.is_control() || c == '"')
            || !(1..=30000).contains(&self.max_files)
            || !(1..=300).contains(&self.seconds)
            || !(1..=8).contains(&self.file_mb)
            || !(1..=64).contains(&self.download_mb)
            || self.coordinates.len() > 50
        {
            return Err(INVALID);
        }
        let mut args = vec![
            self.mode.clone(),
            input.clone(),
            "--format".into(),
            "json".into(),
            "--progress".into(),
            "--max-files".into(),
            self.max_files.to_string(),
            "--max-seconds".into(),
            self.seconds.to_string(),
            "--max-file-bytes".into(),
            (self.file_mb << 20).to_string(),
            "--max-download-bytes".into(),
            (self.download_mb << 20).to_string(),
        ];
        if self.coordinates.is_empty() {
            args.push("--osv-preview".into())
        }
        for label in &self.coordinates {
            if !(label.starts_with("npm:") || label.starts_with("PyPI:"))
                || label.len() > 290
                || !label
                    .bytes()
                    .all(|c| c.is_ascii_alphanumeric() || b":.@/-_!".contains(&c))
            {
                return Err(INVALID);
            }
            // The sidecar revalidates each selection against the fresh offline preview before sending.
            args.extend(["--osv".into(), label.clone()]);
        }
        Ok(args)
    }
}

// This private, console-free copy of the host waits for stdin. The parent
// assigns it to the job BEFORE providing a request. The PyInstaller bootloader
// and its children are therefore covered from their very first instruction.
pub fn scan_host() -> i32 {
    let Ok(request) = serde_json::from_reader::<_, Request>(std::io::stdin().take(65536)) else {
        return 2;
    };
    let Ok(args) = request.args() else { return 2 };
    let Ok(mut engine) = executable("sentry-engine.exe") else {
        return 2;
    };
    engine
        .args(args)
        .stdin(Stdio::null())
        .status()
        .ok()
        .and_then(|status| status.code())
        .unwrap_or(2)
}

fn executable(name: &str) -> Result<Command, Failure> {
    let exe = std::env::current_exe()
        .map_err(|_| ENGINE)?
        .with_file_name(name);
    let mut command = Command::new(&exe);
    command
        .current_dir(exe.parent().ok_or(ENGINE)?)
        .creation_flags(0x08000000);
    Ok(command)
}

fn scan(id: u32, request: &Request, progress: Channel<Progress>) -> Result<Value, Failure> {
    request.args()?;
    let temp = tempfile::Builder::new()
        .prefix("sentry-scan-")
        .tempdir()
        .map_err(|_| ISOLATION)?;
    let job = Arc::new(Job::new().map_err(|_| ISOLATION)?);
    let mut slot = SCAN.lock().map_err(|_| ENGINE)?;
    if slot.is_some() {
        return Err("A scan is already running.");
    }
    let mut child = Command::new(std::env::current_exe().map_err(|_| ENGINE)?)
        .arg("--scan-host")
        .env("TMP", temp.path())
        .env("TEMP", temp.path())
        .env("TMPDIR", temp.path())
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .creation_flags(0x08000000)
        .spawn()
        .map_err(|_| ENGINE)?;
    if job.attach(&child).is_err() {
        drop(child.stdin.take());
        let _ = child.wait();
        return Err(ISOLATION);
    }
    *slot = Some(Active {
        id,
        job: job.clone(),
        cancelled: false,
    });
    drop(slot);
    let _ = progress.send(Progress {
        stage: "starting".into(),
        files: 0,
    });
    let mut input = child.stdin.take().unwrap();
    let sent = serde_json::to_writer(&mut input, request).is_ok() && input.flush().is_ok();
    drop(input);
    let result = collect(child, &request.mode, Some(progress));
    // Finalize under the same lock as Cancel. A late request cannot cancel
    // a completed scan, suppress a later scan or race the history insert.
    let finished = SCAN.lock().map_err(|_| ENGINE)?.take().ok_or(ENGINE)?;
    drop(finished.job);
    for _ in 0..100 {
        if job.active().unwrap_or(0) == 0 {
            break;
        }
        thread::sleep(std::time::Duration::from_millis(10));
    }
    drop(job);
    if temp.close().is_err() {
        return Err("The scan ended but temporary files could not be removed.");
    }
    if finished.cancelled {
        return Err(CANCELLED);
    }
    if !sent {
        return Err(ENGINE);
    }
    result
}

fn collect(
    mut child: Child,
    mode: &str,
    progress: Option<Channel<Progress>>,
) -> Result<Value, Failure> {
    let err = child.stderr.take().unwrap();
    let events = thread::spawn(move || {
        for line in BufReader::new(err).lines().map_while(Result::ok) {
            if let (Some(tx), Ok(event)) = (&progress, serde_json::from_str::<Progress>(&line)) {
                let _ = tx.send(event);
            }
        }
    });
    const LIMIT: u64 = 32 * 1024 * 1024;
    let mut data = Vec::new();
    let read = child
        .stdout
        .take()
        .unwrap()
        .take(LIMIT + 1)
        .read_to_end(&mut data);
    let status = child.wait().map_err(|_| ENGINE)?;
    let _ = events.join();
    if read.is_err() || data.len() as u64 > LIMIT {
        return Err(BAD_REPORT);
    }
    let output: Value = serde_json::from_slice(&data).map_err(|_| BAD_REPORT)?;
    match (status.code(), output["status"].as_str()) {
        (Some(0), None) if output.is_array() && mode == "rules" => Ok(output),
        (Some(0), Some("complete")) | (Some(1), Some("partial"))
            if output["schema_version"] == "1.1" && output["findings"].is_array() =>
        {
            Ok(output)
        }
        (Some(2), _) => Err(match output["error"].as_str() {
            Some("osv_selection_not_in_preview") => {
                "Dependencies changed. Scan again before selecting packages."
            }
            _ if mode == "github" => {
                "Could not inspect this public repository. Check its URL, availability and archive limits."
            }
            _ => "Cannot inspect this folder. Check its path, permissions and filesystem restrictions.",
        }),
        _ => Err(BAD_REPORT),
    }
}

#[tauri::command]
pub async fn rules() -> Result<Value, Failure> {
    tauri::async_runtime::spawn_blocking(|| {
        let child = executable("sentry-engine.exe")?
            .args(["rules", "list", "--format", "json"])
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .map_err(|_| ENGINE)?;
        collect(child, "rules", None)
    })
    .await
    .map_err(|_| ENGINE)?
}

#[derive(Serialize)]
pub struct ScanReply {
    report: Arc<Value>,
    saved: bool,
}

#[tauri::command]
pub async fn inspect(
    app: tauri::AppHandle,
    id: u32,
    request: Request,
    progress: Channel<Progress>,
) -> Result<ScanReply, Failure> {
    use tauri::Manager;
    tauri::async_runtime::spawn_blocking(move || {
        let report = Arc::new(scan(id, &request, progress)?);
        let root = (request.mode == "scan").then(|| request.value.clone().into());
        app.state::<crate::export::Reports>()
            .remember(id, root, report.clone())?;
        let saved = request.history && crate::history::save(&app, &request, &report);
        Ok(ScanReply { report, saved })
    })
    .await
    .map_err(|_| ENGINE)?
}

#[cfg(test)]
mod tests {
    use super::*;

    // Spawn only this trusted test binary. Block until the controlling test
    // closes stdin, so the job can be exercised without a timing dependency.
    #[test]
    fn waiting_child() {
        if std::env::var_os("SENTRY_TEST_WAIT").is_some() {
            let _ = std::io::stdin().read_exact(&mut [0]);
        }
    }

    #[test]
    fn cancel_is_scoped_idempotent_and_reaps_the_job() {
        let job = Arc::new(Job::new().unwrap());
        let mut child = Command::new(std::env::current_exe().unwrap())
            .args(["--exact", "engine::tests::waiting_child"])
            .env("SENTRY_TEST_WAIT", "1")
            .stdin(Stdio::piped())
            .stdout(Stdio::null())
            .spawn()
            .unwrap();
        job.attach(&child).unwrap();
        *SCAN.lock().unwrap() = Some(Active {
            id: 7,
            job: job.clone(),
            cancelled: false,
        });
        assert!(!cancel_scan(6).unwrap());
        assert!(child.try_wait().unwrap().is_none());
        assert_eq!(job.active().unwrap(), 1);
        assert!(cancel_scan(7).unwrap());
        assert!(cancel_scan(7).unwrap());
        assert_eq!(child.wait().unwrap().code(), Some(130));
        assert!(SCAN.lock().unwrap().take().unwrap().cancelled);
        assert!(!cancel_scan(7).unwrap());
        assert_eq!(job.active().unwrap(), 0);
    }

    fn example() -> Request {
        Request {
            mode: "scan".into(),
            value: r"C:\sample & test".into(),
            max_files: 20000,
            seconds: 30,
            file_mb: 1,
            download_mb: 32,
            coordinates: vec![],
            history: false,
        }
    }
    #[test]
    fn offline_by_default() {
        let args = example().args().unwrap();
        assert_eq!(args[1], r"C:\sample & test");
        assert_eq!(args.last().unwrap(), "--osv-preview");
        assert!(!args.contains(&"--osv".into()));
    }
    #[test]
    fn reject_confused_targets() {
        for bad in [
            "--help",
            r"\\server\share",
            r"C:\..\outside",
            "https://github.com/a/b",
            "C:/bad\n",
        ] {
            assert!(Request {
                value: bad.into(),
                ..example()
            }
            .args()
            .is_err());
        }
        assert!(Request {
            mode: "shell".into(),
            ..example()
        }
        .args()
        .is_err());
    }
    #[test]
    fn bounded_settings_and_lookups() {
        assert!(Request {
            seconds: 0,
            ..example()
        }
        .args()
        .is_err());
        assert!(Request {
            coordinates: vec!["--help".into()],
            ..example()
        }
        .args()
        .is_err());
        assert!(Request {
            coordinates: vec!["npm:example@1.0.0".into(); 51],
            ..example()
        }
        .args()
        .is_err());
    }
}
