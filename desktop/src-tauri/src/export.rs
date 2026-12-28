//! The UI chooses a scan ID and format only. Both the snapshot and the
//! destination originate on the native side of the desktop boundary.
use crate::details::Details;
use crate::report::{invisible, write_report, Format};
use serde_json::Value;
use std::{
    fs,
    io::{self, BufWriter, Write},
    os::windows::fs::MetadataExt,
    path::{Component, Path, PathBuf, Prefix},
    sync::{Arc, Mutex},
};
use windows_sys::Win32::{
    Storage::FileSystem::{GetDriveTypeW, FILE_ATTRIBUTE_REPARSE_POINT},
    System::WindowsProgramming::{DRIVE_FIXED, DRIVE_RAMDISK, DRIVE_REMOVABLE},
};

type Failure = &'static str;
const UNAVAILABLE: Failure = "This report is no longer available. Open the latest scan results.";
const LOCATION: Failure =
    "Choose a local folder outside the scanned repository, without links or junctions.";
const FILENAME: Failure = "Choose a new filename with the selected extension.";
const WRITE_FAILED: Failure = "Could not save the report. Check folder permissions and free space.";

#[derive(Clone)]
struct Snapshot {
    id: u32,
    root: Option<PathBuf>,
    report: Arc<Value>,
    details: Option<Arc<Mutex<Details>>>,
}

#[derive(Default)]
pub struct Reports(Mutex<Option<Snapshot>>);

impl Reports {
    pub fn remember(
        &self,
        id: u32,
        root: Option<PathBuf>,
        report: Arc<Value>,
        details: Option<Details>,
    ) -> Result<(), Failure> {
        *self.0.lock().map_err(|_| UNAVAILABLE)? = Some(Snapshot {
            id,
            root,
            report,
            details: details.map(|d| Arc::new(Mutex::new(d))),
        });
        Ok(())
    }

    fn get(&self, id: u32) -> Result<Snapshot, Failure> {
        self.0
            .lock()
            .map_err(|_| UNAVAILABLE)?
            .as_ref()
            .filter(|current| current.id == id)
            .cloned()
            .ok_or(UNAVAILABLE)
    }
}

fn directory(path: &Path) -> Result<PathBuf, Failure> {
    let Some(Component::Prefix(prefix)) = path.components().next() else {
        return Err(LOCATION);
    };
    let Prefix::Disk(letter) = prefix.kind() else {
        return Err(LOCATION);
    };
    if !path.is_absolute() {
        return Err(LOCATION);
    }
    let drive = [letter as u16, b':' as u16, b'\\' as u16, 0];
    // SAFETY: drive is a live, NUL-terminated UTF-16 drive root.
    let kind = unsafe { GetDriveTypeW(drive.as_ptr()) };
    if !matches!(kind, DRIVE_FIXED | DRIVE_REMOVABLE | DRIVE_RAMDISK) {
        return Err(LOCATION);
    }
    let mut current = PathBuf::new();
    for part in path.components() {
        match part {
            Component::Prefix(_) | Component::RootDir => current.push(part),
            Component::Normal(name) => {
                current.push(name);
                let meta = fs::symlink_metadata(&current).map_err(|_| LOCATION)?;
                if !meta.is_dir() || meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
                    return Err(LOCATION);
                }
            }
            _ => return Err(LOCATION),
        }
    }
    fs::canonicalize(current).map_err(|_| LOCATION)
}

fn destination(path: &Path, root: Option<&Path>, format: Format) -> Result<PathBuf, Failure> {
    let name = path.file_name().and_then(|s| s.to_str()).ok_or(FILENAME)?;
    let stem = name
        .split('.')
        .next()
        .unwrap_or_default()
        .trim()
        .to_uppercase();
    if stem.is_empty()
        || matches!(
            stem.as_str(),
            "CON" | "AUX" | "PRN" | "NUL" | "CONIN$" | "CONOUT$"
        )
        || (stem.starts_with("COM") || stem.starts_with("LPT"))
            && stem.chars().nth(3).is_some_and(char::is_numeric)
        || name.contains([':', '<', '>', '"', '|', '?', '*'])
        || name.chars().any(invisible)
        || !path
            .extension()
            .is_some_and(|s| s.eq_ignore_ascii_case(format.extension()))
    {
        return Err(FILENAME);
    }
    let parent = directory(path.parent().ok_or(LOCATION)?)?;
    if let Some(root) = root {
        let root = directory(root)?;
        // Check complete components so a neighbouring repo named repo-2 is valid.
        if parent
            .ancestors()
            .any(|p| p == root || p.as_os_str().eq_ignore_ascii_case(root.as_os_str()))
        {
            return Err(LOCATION);
        }
    }
    Ok(parent.join(name))
}

fn save(snapshot: &Snapshot, path: &Path, format: Format) -> Result<(), Failure> {
    let destination = destination(path, snapshot.root.as_deref(), format)?;
    let parent = destination.parent().ok_or(LOCATION)?;
    let mut temp = tempfile::NamedTempFile::new_in(parent).map_err(|_| WRITE_FAILED)?;
    {
        let mut out = BufWriter::new(temp.as_file_mut());
        let details = snapshot
            .details
            .as_ref()
            .map(|d| d.lock())
            .transpose()
            .map_err(|_| UNAVAILABLE)?;
        write_report(&mut out, &snapshot.report, format, details.as_deref())
            .and_then(|_| out.flush())
            .map_err(|_| WRITE_FAILED)?;
    }
    temp.as_file().sync_all().map_err(|_| WRITE_FAILED)?;
    // Publish only a complete report. Never follow or replace an existing file.
    temp.persist_noclobber(destination)
        .map_err(|e| match e.error.kind() {
            io::ErrorKind::AlreadyExists => {
                "A file with this name already exists. Choose another filename."
            }
            _ => WRITE_FAILED,
        })?;
    Ok(())
}

#[tauri::command]
pub async fn report_page(
    reports: tauri::State<'_, Reports>,
    id: u32,
    kind: String,
    start: usize,
    query: String,
) -> Result<Vec<Value>, Failure> {
    let details = reports.get(id)?.details.ok_or(UNAVAILABLE)?;
    tauri::async_runtime::spawn_blocking(move || {
        details
            .lock()
            .map_err(|_| UNAVAILABLE)?
            .page(&kind, start, &query)
    })
    .await
    .map_err(|_| UNAVAILABLE)?
}

#[tauri::command]
pub async fn export_report(
    window: tauri::WebviewWindow,
    reports: tauri::State<'_, Reports>,
    id: u32,
    format: Format,
) -> Result<bool, Failure> {
    let snapshot = reports.get(id)?;
    let ext = format.extension();
    let selection = rfd::AsyncFileDialog::new()
        .set_parent(&window)
        .set_title("Export Sentry report")
        .add_filter(
            match format {
                Format::Json => "JSON report",
                Format::Text => "Plain text report",
            },
            &[ext],
        )
        .set_file_name(format!("Sentry-report.{ext}"))
        .save_file()
        .await;
    let Some(selection) = selection else {
        return Ok(false);
    };
    let path = selection.path().to_owned();
    tauri::async_runtime::spawn_blocking(move || save(&snapshot, &path, format))
        .await
        .map_err(|_| WRITE_FAILED)??;
    Ok(true)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn example() -> Arc<Value> {
        Arc::new(
            json!({"schema_version":"1.1","status":"partial","warning":"Review coverage.",
            "findings":[],"coverage":{"files_found":0},"skipped":[],"dependencies":[]}),
        )
    }

    #[test]
    fn only_latest_completed_snapshot_is_available() {
        let reports = Reports::default();
        assert!(reports.get(1).is_err());
        let first = example();
        reports.remember(1, None, first.clone(), None).unwrap();
        assert!(Arc::ptr_eq(&first, &reports.get(1).unwrap().report));
        reports.remember(2, None, example(), None).unwrap();
        assert!(reports.get(1).is_err());
        assert!(reports.get(2).is_ok());
    }

    #[test]
    fn saves_complete_data_outside_target_without_overwriting() {
        let dir = tempfile::tempdir().unwrap();
        let repo = dir.path().join("private-project");
        fs::create_dir_all(repo.join("child")).unwrap();
        let s = Snapshot {
            id: 1,
            root: Some(repo.clone()),
            details: None,
            report: example(),
        };
        for target in [repo.join("a.json"), repo.join("child/b.json")] {
            assert_eq!(save(&s, &target, Format::Json), Err(LOCATION));
            assert!(!target.exists());
        }
        let output = dir.path().join("report.json");
        save(&s, &output, Format::Json).unwrap();
        let data = fs::read_to_string(&output).unwrap();
        assert!(!data.contains("private-project"));
        assert_eq!(serde_json::from_str::<Value>(&data).unwrap(), *s.report);
        fs::write(&output, "untouched").unwrap();
        assert!(save(&s, &output, Format::Json).is_err());
        assert_eq!(fs::read_to_string(&output).unwrap(), "untouched");
        let text = dir.path().join("review.TXT");
        save(&s, &text, Format::Text).unwrap();
        assert!(fs::read_to_string(&text).unwrap().contains("PARTIAL"));
        assert_eq!(fs::read_dir(dir.path()).unwrap().count(), 3);
    }

    #[test]
    fn failed_render_removes_temporary_file() {
        let dir = tempfile::tempdir().unwrap();
        let s = Snapshot {
            id: 2,
            details: None,
            root: None,
            report: Arc::new(json!({"status":"error"})),
        };
        assert!(save(&s, &dir.path().join("result.txt"), Format::Text).is_err());
        assert_eq!(fs::read_dir(dir.path()).unwrap().count(), 0);
    }

    #[test]
    fn rejects_unsafe_names_devices_streams_and_remote_destinations() {
        for path in [
            r"\\host\share\r.txt",
            r"\\?\C:\r.txt",
            r"C:\..\r.txt",
            r"C:\r.txt:stream.txt",
            r"C:\nul.txt",
            r"C:\r.txt.exe",
            "C:\\photo\u{202e}.txt",
            r"C:\COM1.txt",
            "r.txt",
        ] {
            assert!(
                destination(Path::new(path), None, Format::Text).is_err(),
                "{path}"
            );
        }
    }
}
