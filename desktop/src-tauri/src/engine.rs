use crate::details::{receive, Details};
use crate::job::Job;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::{
    io::{BufRead, BufReader, Read, Write},
    os::windows::process::CommandExt,
    process::{Child, Command, Stdio},
    sync::{mpsc, Arc, Mutex},
    thread,
    time::{Duration, Instant},
};
use tauri::ipc::Channel;

type Failure = &'static str;
const ENGINE: Failure = "Scanner unavailable. Check that sentry-engine.exe is beside Sentry.";
const INVALID: Failure =
    "Choose a local folder or a public GitHub repository and check the scan limits.";
const BAD_REPORT: Failure = "The scanner returned an unreadable or oversized report.";
const CANCELLED: Failure = "scan_cancelled";
const ISOLATION: Failure = "Could not isolate the scanner. No scan was started.";
const STALLED: Failure = "GitHub stopped responding. Check your connection and retry the download.";
const TIMED_OUT: Failure = "The GitHub download timed out. Check your connection or increase Download time under Scan limits.";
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
    #[serde(default = "standard")]
    profile: String,
    #[serde(default)]
    exclude_generated: bool,
    max_files: u32,
    seconds: u32,
    #[serde(default = "download_default")]
    download_seconds: u32,
    #[serde(rename = "fileMB")]
    file_mb: u32,
    #[serde(rename = "downloadMB")]
    download_mb: u32,
    coordinates: Vec<String>,
    #[serde(default)]
    history: bool,
}
fn standard() -> String {
    "standard".into()
}
fn download_default() -> u32 {
    60
}

#[derive(Clone, Deserialize, Serialize)]
pub struct Progress {
    stage: String,
    files: u32,
    received: Option<u64>,
    total: Option<u64>,
    elapsed_ms: Option<u64>,
}

impl Request {
    fn args(&self) -> Result<Vec<String>, Failure> {
        let entry_floor = match self.profile.as_str() {
            "standard" => 30_000,
            "deep" => 150_000,
            "large" => crate::MAX_ENTRIES,
            _ => return Err(INVALID),
        };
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
            || !(1..=500_000).contains(&self.max_files)
            || !(1..=1800).contains(&self.seconds)
            || !(1..=900).contains(&self.download_seconds)
            || !(1..=8).contains(&self.file_mb)
            || !(1..=1024).contains(&self.download_mb)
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
            "--desktop-rows".into(),
            "--profile".into(),
            self.profile.clone(),
            "--max-files".into(),
            self.max_files.to_string(),
            // Explicit file count overrides still reserve room for folders.
            "--max-entries".into(),
            (self.max_files * 3 / 2).max(entry_floor).to_string(),
            "--max-seconds".into(),
            self.seconds.to_string(),
            "--max-file-bytes".into(),
            (self.file_mb << 20).to_string(),
            "--max-download-bytes".into(),
            (self.download_mb << 20).to_string(),
        ];
        if self.exclude_generated {
            args.push("--exclude-generated".into());
        }
        if self.mode == "github" {
            args.extend([
                "--max-download-seconds".into(),
                self.download_seconds.to_string(),
            ]);
        }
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

fn scan(
    id: u32,
    request: &Request,
    progress: Channel<Progress>,
) -> Result<(Value, Details), Failure> {
    request.args()?;
    let mut details = Details::new()?;
    let temp = crate::scan_temp::ScanDir::new().map_err(|_| ISOLATION)?;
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
        received: None,
        total: None,
        elapsed_ms: None,
    });
    let mut input = child.stdin.take().unwrap();
    let sent = serde_json::to_writer(&mut input, request).is_ok() && input.flush().is_ok();
    drop(input);
    let watchdog = (request.mode == "github").then(|| {
        (
            job.clone(),
            Duration::from_secs(request.download_seconds.into()),
        )
    });
    let result = collect(
        child,
        &request.mode,
        Some(progress),
        watchdog,
        Some(&mut details),
    );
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
    let report = result?;
    details.finish(&report)?;
    Ok((report, details))
}

// A blocked Windows DNS or TLS call can outlive Python's cooperative
// deadline. Monitor only this job, and disarm before local ZIP analysis.
fn watch_download(
    events: mpsc::Receiver<Progress>,
    budget: Duration,
    idle: Duration,
) -> Option<Failure> {
    let mut deadline = None;
    let mut last_progress = Instant::now();
    let mut received = 0;
    loop {
        let remaining = deadline.map(|end: Instant| end.saturating_duration_since(Instant::now()));
        let silence = idle.saturating_sub(last_progress.elapsed());
        let wait = remaining.map_or(silence, |time| time.min(silence));
        if wait.is_zero() {
            return Some(if remaining == Some(Duration::ZERO) {
                TIMED_OUT
            } else if deadline.is_none() {
                "The scan engine took too long to start. Reopen Sentry and try again."
            } else {
                STALLED
            });
        }
        let event = match events.recv_timeout(wait) {
            Ok(event) => event,
            Err(mpsc::RecvTimeoutError::Timeout) => continue,
            Err(mpsc::RecvTimeoutError::Disconnected) => return None,
        };
        match event.stage.as_str() {
            "validating" | "inspecting" | "advisories" => return None,
            "contacting" | "waiting" | "downloading" => {
                let bytes = event.received.unwrap_or(0);
                if deadline.is_none() || event.stage == "waiting" || bytes > received {
                    last_progress = Instant::now();
                    deadline.get_or_insert(last_progress + budget);
                    received = bytes;
                }
            }
            _ => {}
        }
    }
}

fn github_error(reason: Option<&str>) -> Failure {
    match reason {
        Some("invalid_github_url") => "Use a public repository URL in the form https://github.com/owner/repository.",
        Some("github_not_found_or_private") => "GitHub could not find this public repository. Check the name and visibility.",
        Some("github_access_or_rate_limit") => "GitHub denied access or reached its anonymous request limit. Try again later.",
        Some("download_stalled") => STALLED,
        Some("download_timeout") => TIMED_OUT,
        Some("github_dns_failed") => "Could not resolve GitHub’s address. Check your network connection.",
        Some("github_connection_failed") => "Could not connect directly to GitHub. Check your network connection.",
        Some("github_tls_failed") => "Could not establish a secure connection to GitHub. Check the system clock and network.",
        Some("github_network_or_storage_error") => "The snapshot transfer failed. Check your connection and free temporary disk space.",
        Some("incomplete_download" | "github_download_failed") => "GitHub did not return a complete snapshot. Try again later.",
        Some("download_size_limit") => "The snapshot exceeds the download limit. Increase Download (MiB) up to 1,024 or scan a local folder.",
        Some("file_size_limit") => "A file exceeds the archive file size limit. Increase File size (MiB) up to 8 or scan a local folder.",
        Some("file_limit") => "The archive exceeds the file limit. Increase File count under Scan limits or scan smaller local folders.",
        Some("entry_limit") => "The snapshot exceeds this profile’s combined file and folder limit. Large repository allows up to 1,050,000 entries. For larger snapshots, inspect smaller local folders.",
        Some("archive_index_limit") => "The ZIP index exceeds this profile’s limit. Large repository allows up to 160 MiB of ZIP metadata. For larger indexes, inspect smaller local folders.",
        Some("extracted_size_limit") => "The expanded snapshot exceeds this profile’s size limit. Large repository allows up to 1,536 MiB after expansion. For larger snapshots, inspect smaller local folders.",
        Some("depth_limit") => "The snapshot exceeds 32 nested folders. Scan a smaller local folder.",
        Some("compression_ratio_limit") => "The snapshot exceeds the compression ratio limit. Sentry rejected it before analysis.",
        Some("untrusted_github_redirect" | "non_public_destination" | "untrusted_github_host") =>
            "Sentry blocked an unexpected GitHub destination. Check the canonical repository URL and network.",
        Some("archive_special_file") => "The snapshot contains a link or special file. Sentry rejected the archive before analysis.",
        _ => "Sentry could not validate this GitHub snapshot. It may be damaged, unsupported or outside the archive safety limits.",
    }
}

fn collect(
    mut child: Child,
    mode: &str,
    progress: Option<Channel<Progress>>,
    watchdog: Option<(Arc<Job>, Duration)>,
    details: Option<&mut Details>,
) -> Result<Value, Failure> {
    let (pulse, receiver) = mpsc::channel();
    let monitor = watchdog.map(|(job, budget)| {
        thread::spawn(move || {
            let reason = watch_download(receiver, budget, Duration::from_secs(20))?;
            let _ = job.terminate();
            Some(reason)
        })
    });
    let err = child.stderr.take().unwrap();
    let events = thread::spawn(move || {
        for line in BufReader::new(err).lines().map_while(Result::ok) {
            if let Ok(event) = serde_json::from_str::<Progress>(&line) {
                let _ = pulse.send(event.clone());
                if let Some(tx) = &progress {
                    let _ = tx.send(event);
                }
            }
        }
    });
    let output = receive(child.stdout.take().unwrap(), details);
    let status = child.wait().map_err(|_| ENGINE)?;
    let _ = events.join();
    if let Some(handle) = monitor {
        if let Some(reason) = handle.join().map_err(|_| ENGINE)? {
            return Err(reason);
        }
    }
    let output = output?;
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
            reason if mode == "github" => github_error(reason),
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
        collect(child, "rules", None, None, None)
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
        let (summary, details) = scan(id, &request, progress)?;
        let report = Arc::new(summary);
        let root = (request.mode == "scan").then(|| request.value.clone().into());
        app.state::<crate::export::Reports>()
            .remember(id, root, report.clone(), Some(details))?;
        let saved = request.history && crate::history::save(&app, &request, &report);
        Ok(ScanReply { report, saved })
    })
    .await
    .map_err(|_| ENGINE)?
}

#[cfg(all(test, feature = "packaged-benchmark"))]
mod benchmark;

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
            profile: standard(),
            exclude_generated: false,
            max_files: 20000,
            seconds: 30,
            download_seconds: 60,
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

    #[test]
    fn file_budget_reserves_room_for_directories() {
        for (files, entries) in [
            (1, "30000"),
            (20000, "30000"),
            (30000, "45000"),
            (50000, "75000"),
            (100000, "150000"),
            (500000, "750000"),
        ] {
            let args = Request {
                max_files: files,
                ..example()
            }
            .args()
            .unwrap();
            assert!(args.windows(2).any(|w| w == ["--max-entries", entries]));
        }
        assert!(Request {
            max_files: 500001,
            ..example()
        }
        .args()
        .is_err());
    }

    #[test]
    fn github_has_an_independent_bounded_deadline() {
        let mut request = Request {
            mode: "github".into(),
            value: "https://github.com/example/sample".into(),
            ..example()
        };
        assert!(request
            .args()
            .unwrap()
            .windows(2)
            .any(|w| w == ["--max-download-seconds", "60"]));
        assert!(!example()
            .args()
            .unwrap()
            .contains(&"--max-download-seconds".into()));
        request.download_seconds = 901;
        assert!(request.args().is_err());
        request.download_seconds = 0;
        assert!(request.args().is_err());
    }

    #[test]
    fn profiles_are_allowlisted_and_exclusions_opt_in() {
        assert!(!example()
            .args()
            .unwrap()
            .contains(&"--exclude-generated".into()));
        let mut request = Request {
            profile: "large".into(),
            exclude_generated: true,
            max_files: 500_000,
            seconds: 1800,
            download_mb: 1024,
            ..example()
        };
        let args = request.args().unwrap();
        assert!(args.windows(2).any(|w| w == ["--profile", "large"]));
        assert!(args.windows(2).any(|w| w == ["--max-entries", "1050000"]));
        request.max_files = 1;
        assert!(request
            .args()
            .unwrap()
            .windows(2)
            .any(|w| w == ["--max-entries", "1050000"]));
        assert!(args
            .windows(2)
            .any(|w| w == ["--max-download-bytes", "1073741824"]));
        assert!(args.contains(&"--exclude-generated".into()));
        request.download_mb = 1025;
        assert!(request.args().is_err());
        request.download_mb = 1024;
        request.profile = "--help".into();
        assert!(request.args().is_err());
    }

    #[test]
    fn watchdog_observes_stalls_deadlines_and_handoff() {
        let short = Duration::from_millis(10);
        let long = Duration::from_secs(2);
        let event: Progress = serde_json::from_str(
            r#"{"stage":"downloading","files":0,"received":512,"total":null,"elapsed_ms":22}"#,
        )
        .unwrap();
        for (budget, idle, expected) in [(short, long, TIMED_OUT), (long, short, STALLED)] {
            let (tx, rx) = mpsc::channel();
            tx.send(event.clone()).unwrap();
            assert_eq!(watch_download(rx, budget, idle), Some(expected));
        }
        let (tx, rx) = mpsc::channel();
        tx.send(event).unwrap();
        tx.send(serde_json::from_str(r#"{"stage":"validating","files":0}"#).unwrap())
            .unwrap();
        assert_eq!(watch_download(rx, long, long), None);
        let (tx, rx) = mpsc::channel();
        drop(tx);
        assert_eq!(watch_download(rx, long, long), None);
    }

    #[test]
    fn blocked_download_is_terminated_before_report_parsing() {
        // Use another copy of this test executable as an inert blocked scanner.
        // Wait for job attachment before emitting a single progress event.
        if std::env::var_os("SENTRY_TEST_BLOCKED_TRANSFER").is_some() {
            std::io::stdin().read_exact(&mut [0]).unwrap();
            eprintln!(r#"{{"stage":"contacting","files":0}}"#);
            thread::sleep(Duration::from_secs(3));
            return;
        }
        let job = Arc::new(Job::new().unwrap());
        let mut child = Command::new(std::env::current_exe().unwrap())
            .args([
                "--exact",
                "engine::tests::blocked_download_is_terminated_before_report_parsing",
                "--nocapture",
            ])
            .env("SENTRY_TEST_BLOCKED_TRANSFER", "1")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        job.attach(&child).unwrap();
        child.stdin.take().unwrap().write_all(&[1]).unwrap();
        let guard = Some((job.clone(), Duration::from_millis(100)));
        assert_eq!(collect(child, "github", None, guard, None), Err(TIMED_OUT));
        assert_eq!(job.active().unwrap(), 0);
    }

    #[test]
    fn github_errors_are_actionable_and_never_echo_input() {
        assert!(github_error(Some("entry_limit")).contains("1,050,000"));
        assert!(github_error(Some("archive_index_limit")).contains("160 MiB"));
        assert!(github_error(Some("file_limit")).contains("File count"));
        assert!(github_error(Some("file_size_limit")).contains("File size"));
        assert!(github_error(Some("github_access_or_rate_limit")).contains("GitHub"));
        assert!(!github_error(Some("private-path")).contains("private-path"));
    }
}
