//! Opt-in offline measurements against a trusted local release. No GUI or network.
use super::*;
use crate::{report, scan_temp::ScanDir};
use serde_json::json;
use std::{fs, io::BufWriter, path::Path};

const RUNS: usize = 5;

struct Workload {
    name: &'static str,
    copies: usize,
    files: Vec<(&'static str, String)>,
    findings: usize,
}

impl Workload {
    fn generate(&self, root: &Path) -> usize {
        let mut bytes = 0;
        for i in 0..self.copies {
            let folder = root.join(format!("batch-{}", i / 100));
            fs::create_dir_all(&folder).unwrap();
            for (name, text) in &self.files {
                fs::write(folder.join(format!("{i}-{name}")), text).unwrap();
                bytes += text.len();
            }
        }
        bytes
    }
}

#[derive(Serialize)]
struct Sample {
    elapsed_ms: f64,
    analysis_ms: f64,
    peak_job_bytes: usize,
    export_ms: f64,
    export_bytes: u64,
}

fn milliseconds(start: Instant) -> f64 {
    start.elapsed().as_micros() as f64 / 1000.0
}

fn sample(release: &Path, root: &Path, workload: &Workload, bytes: usize) -> Sample {
    let request: Request = serde_json::from_value(json!({
        "mode":"scan", "value":root, "maxFiles":20000, "seconds":60,
        "fileMB":1, "downloadMB":32, "coordinates":[]
    }))
    .unwrap();
    let start = Instant::now();
    let mut details = Details::new().unwrap();
    let temp = ScanDir::new().unwrap();
    let job = Arc::new(Job::new().unwrap());
    let mut child = Command::new(release.join("Sentry.exe"))
        .current_dir(release)
        .arg("--scan-host")
        .env("TMP", temp.path())
        .env("TEMP", temp.path())
        .env("TMPDIR", temp.path())
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .creation_flags(0x08000000)
        .spawn()
        .unwrap();
    // The packaged host waits for a request. Attach before the engine can start.
    job.attach(&child).unwrap();
    let (done, wait) = mpsc::channel();
    let guard = job.clone();
    let timeout = thread::spawn(move || {
        if wait.recv_timeout(Duration::from_secs(90)).is_err() {
            guard.terminate().unwrap();
        }
    });
    serde_json::to_writer(child.stdin.take().unwrap(), &request).unwrap();
    let summary = collect(child, "scan", None, None, Some(&mut details)).unwrap();
    done.send(()).unwrap();
    timeout.join().unwrap();
    // Windows can briefly count an exiting job member after the host returns.
    // Include the desktop's bounded drain period in wall time and require zero.
    for _ in 0..100 {
        if job.active().unwrap() == 0 {
            break;
        }
        thread::sleep(Duration::from_millis(10));
    }
    assert_eq!(job.active().unwrap(), 0);
    let peak_job_bytes = job.peak_commit_bytes().unwrap();
    drop(job);
    temp.close().unwrap();
    details.finish(&summary).unwrap();
    let elapsed_ms = milliseconds(start);
    let coverage = &summary["coverage"];
    let files = workload.copies * workload.files.len();
    assert_eq!(summary["status"], "complete");
    assert_eq!(coverage["files_found"], files);
    assert_eq!(coverage["text_files_analyzed"], files);
    assert_eq!(coverage["skipped_entries"], 0);
    assert_eq!(coverage["bytes_read"], bytes);
    assert_eq!(
        summary["findings"].as_array().unwrap().len(),
        workload.findings
    );
    assert!(peak_job_bytes > 0);

    let mut out = BufWriter::new(tempfile::tempfile().unwrap());
    let start = Instant::now();
    report::write_report(&mut out, &summary, report::Format::Json, Some(&details)).unwrap();
    out.flush().unwrap();
    Sample {
        elapsed_ms,
        analysis_ms: coverage["duration_ms"].as_f64().unwrap(),
        peak_job_bytes,
        export_ms: milliseconds(start),
        export_bytes: out.get_ref().metadata().unwrap().len(),
    }
}

fn median(samples: &[Sample], field: impl Fn(&Sample) -> f64) -> f64 {
    let mut values: Vec<_> = samples.iter().map(field).collect();
    values.sort_by(f64::total_cmp);
    values[values.len() / 2]
}

#[test]
#[ignore = "requires a trusted Windows release built from this checkout"]
fn packaged_scans() {
    let root = Path::new(env!("CARGO_MANIFEST_DIR"))
        .ancestors()
        .nth(2)
        .unwrap();
    let release = root.join("dist/Sentry-release");
    for binary in ["Sentry.exe", "sentry-engine.exe"] {
        assert!(release.join(binary).is_file(), "Build the release first");
    }
    let workloads = [
        Workload {
            name: "startup",
            copies: 1,
            files: vec![("note.txt", "example\n".into())],
            findings: 0,
        },
        Workload {
            name: "mixed",
            copies: 100,
            files: vec![
                (
                    "demo.py",
                    "def example(data):\n    return eval(data)\n".into(),
                ),
                ("demo.js", "const demo = url => fetch(url);\n".into()),
                ("demo.ts", "type Demo = { name: string };\n".into()),
                ("demo.ps1", "function Demo { Get-ChildItem }\n".into()),
                ("demo.sh", "demo() { echo example; }\n".into()),
            ],
            findings: 100,
        },
        Workload {
            name: "long-lines",
            copies: 128,
            files: vec![("note.txt", "a".repeat(131_069) + "\u{2066}")],
            findings: 128,
        },
        Workload {
            name: "inventory",
            copies: 10_000,
            files: vec![("note.txt", "example\n".into())],
            findings: 0,
        },
    ];
    for workload in workloads {
        let temp = tempfile::tempdir_in(root.join("build")).unwrap();
        let bytes = workload.generate(temp.path());
        let files = workload.copies * workload.files.len();
        let samples: Vec<_> = (0..RUNS)
            .map(|_| sample(&release, temp.path(), &workload, bytes))
            .collect();
        let elapsed = median(&samples, |s| s.elapsed_ms);
        let result = json!({
            "workload":workload.name, "files":files, "bytes":bytes,
            "findings":workload.findings, "median_elapsed_ms":elapsed,
            "median_analysis_ms":median(&samples, |s| s.analysis_ms),
            "median_export_ms":median(&samples, |s| s.export_ms),
            "files_per_second":files as f64 * 1000.0 / elapsed,
            "max_job_bytes":samples.iter().map(|s| s.peak_job_bytes).max().unwrap(),
            "samples":samples,
        });
        temp.close().unwrap();
        println!("SENTRY_BENCH {result}");
    }
}
