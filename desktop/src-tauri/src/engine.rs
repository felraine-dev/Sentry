use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::{
    io::{BufRead, BufReader, Read},
    os::windows::process::CommandExt,
    process::{Command, Stdio},
    sync::Mutex,
    thread,
};
use tauri::ipc::Channel;

type Failure = &'static str;
const ENGINE: Failure = "Scanner unavailable. Check that sentry-engine.exe is beside Sentry.";
const INVALID: Failure =
    "Choose a local folder or a public GitHub repository and check the scan limits.";
const BAD_REPORT: Failure = "The scanner returned an unreadable or oversized report.";
static SCAN: Mutex<()> = Mutex::new(());

#[derive(Deserialize, Clone)]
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

fn run(args: &[String], progress: Option<Channel<Progress>>) -> Result<Value, Failure> {
    let exe = std::env::current_exe()
        .map_err(|_| ENGINE)?
        .with_file_name("sentry-engine.exe");
    let mut child = Command::new(&exe)
        .current_dir(exe.parent().ok_or(ENGINE)?)
        .args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .creation_flags(0x08000000)
        .spawn()
        .map_err(|_| ENGINE)?;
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
        (Some(0), None) if output.is_array() && args[0] == "rules" => Ok(output),
        (Some(0), Some("complete")) | (Some(1), Some("partial"))
            if output["schema_version"] == "1.1" && output["findings"].is_array() =>
        {
            Ok(output)
        }
        (Some(2), _) => Err(match output["error"].as_str() {
            Some("osv_selection_not_in_preview") => {
                "Dependencies changed. Scan again before selecting packages."
            }
            _ if args[0] == "github" => {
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
        run(
            &[
                "rules".into(),
                "list".into(),
                "--format".into(),
                "json".into(),
            ],
            None,
        )
    })
    .await
    .map_err(|_| ENGINE)?
}

#[tauri::command]
pub async fn inspect(
    app: tauri::AppHandle,
    request: Request,
    progress: Channel<Progress>,
) -> Result<Value, Failure> {
    tauri::async_runtime::spawn_blocking(move || {
        let _guard = SCAN.try_lock().map_err(|_| "A scan is already running.")?;
        let report = run(&request.args()?, Some(progress))?;
        let saved = request.history && crate::history::save(&app, &request, &report);
        let mut response = serde_json::json!({"saved": saved});
        response["report"] = report;
        Ok(response)
    })
    .await
    .map_err(|_| ENGINE)?
}

#[cfg(test)]
mod tests {
    use super::*;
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
