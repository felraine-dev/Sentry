//! Export only the engine's completed report. No source reads, network or target path.
use crate::details::Details;
use serde::Deserialize;
use serde_json::Value;
use std::io::{self, Write};

#[derive(Clone, Copy, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Format {
    Json,
    Text,
}

impl Format {
    pub fn extension(self) -> &'static str {
        match self {
            Self::Json => "json",
            Self::Text => "txt",
        }
    }
}

// Escape terminal controls, line separators and invisible direction changes in
// untrusted data. These are BMP code points, so the escapes also work in JSON.
pub(crate) fn invisible(c: char) -> bool {
    c.is_control()
        || matches!(c,
        '\u{061c}' | '\u{200b}'..='\u{200f}' | '\u{2028}'..='\u{202e}'
        | '\u{2060}'..='\u{206f}' | '\u{feff}')
}

fn escape(input: &str, out: &mut impl Write) -> io::Result<()> {
    let mut start = 0;
    for (index, c) in input.char_indices().filter(|(_, c)| invisible(*c)) {
        out.write_all(&input.as_bytes()[start..index])?;
        write!(out, "\\u{:04x}", c as u32)?;
        start = index + c.len_utf8();
    }
    out.write_all(&input.as_bytes()[start..])
}

fn field(value: &Value) -> String {
    match value {
        Value::String(s) => {
            let mut bytes = Vec::new();
            // A Vec cannot return an I/O error. Preserve visible backslashes
            // distinctly from escaped control characters.
            escape(&s.replace('\\', "\\\\"), &mut bytes).unwrap();
            String::from_utf8(bytes).unwrap()
        }
        Value::Number(n) => n.to_string(),
        _ => "—".into(),
    }
}

fn rows(value: &Value) -> &[Value] {
    value.as_array().map(Vec::as_slice).unwrap_or_default()
}

fn json_rows(out: &mut impl Write, details: &Details, kind: &str) -> io::Result<()> {
    let mut comma = false;
    out.write_all(b"[")?;
    details.visit(kind, |body| {
        if comma {
            out.write_all(b",")?;
        }
        comma = true;
        escape(body, out)
    })?;
    out.write_all(b"]")
}

fn json_object(
    out: &mut impl Write,
    object: &Value,
    details: &Details,
    inventory: bool,
) -> io::Result<()> {
    let fields = object.as_object().ok_or(io::ErrorKind::InvalidData)?;
    out.write_all(b"{")?;
    for (n, (key, value)) in fields.iter().enumerate() {
        if n > 0 {
            out.write_all(b",")?;
        }
        escape(&serde_json::to_string(key)?, out)?;
        out.write_all(b":")?;
        match (inventory, key.as_str()) {
            (false, "inventory") => json_object(out, value, details, true)?,
            (false, "skipped") => json_rows(out, details, "S")?,
            (true, "files") => json_rows(out, details, "F")?,
            _ => escape(&serde_json::to_string(value)?, out)?,
        }
    }
    out.write_all(b"}")
}

pub fn write_report(
    out: &mut impl Write,
    report: &Value,
    format: Format,
    details: Option<&Details>,
) -> io::Result<()> {
    if !matches!(report["status"].as_str(), Some("complete" | "partial"))
        || report["warning"].as_str().is_none_or(str::is_empty)
        || !report["findings"].is_array()
        || !report["coverage"].is_object()
    {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "Incomplete report",
        ));
    }
    match format {
        Format::Json => {
            // Compact JSON has no literal structural whitespace controls.
            // Preserve the schema, including future fields and OSV metadata.
            if let Some(details) = details {
                json_object(out, report, details, false)?;
            } else {
                escape(&serde_json::to_string(report)?, out)?;
            }
            writeln!(out)
        }
        Format::Text => write_text(out, report, details),
    }
}

fn write_text(out: &mut impl Write, report: &Value, details: Option<&Details>) -> io::Result<()> {
    let coverage = &report["coverage"];
    let findings = rows(&report["findings"]);
    let dependencies = rows(&report["dependencies"]);
    let skipped = rows(&report["skipped"]);
    writeln!(out, "SENTRY  /  REPOSITORY INSPECTION")?;
    writeln!(
        out,
        "Scan status   {}",
        field(&report["status"]).to_uppercase()
    )?;
    writeln!(out, "Schema        {}", field(&report["schema_version"]))?;
    if let Some(profile) = report.get("profile") {
        writeln!(out, "Profile       {}", field(profile))?;
        writeln!(
            out,
            "File budget   {}",
            field(&report["limits"]["max_files"])
        )?;
    }
    if coverage["exclude_generated"] == true {
        writeln!(out, "Generated and dependency folder exclusions enabled.")?;
    }
    if let Some(source) = report.get("source") {
        writeln!(out, "GitHub        {}", field(&source["repository"]))?;
        writeln!(out, "SHA-256       {}", field(&source["archive_sha256"]))?;
        if let Some(ms) = source.get("download_ms") {
            writeln!(
                out,
                "Download      {} bytes in {} ms",
                field(&source["download_bytes"]),
                field(ms)
            )?;
        }
    }
    writeln!(out, "\n{}", field(&report["warning"]))?;
    writeln!(out, "\nCOVERAGE")?;
    for (label, key) in [
        ("Files found", "files_found"),
        ("Folders found", "directories_found"),
        ("Analyzed as text", "text_files_analyzed"),
        ("Bytes read", "bytes_read"),
        ("Skipped entries", "skipped_entries"),
        ("Scan time (ms)", "duration_ms"),
    ] {
        writeln!(out, "{label:<21}{}", field(&coverage[key]))?;
    }
    if let Some(total) = coverage.get("snapshot_files") {
        writeln!(out, "Snapshot files       {}", field(total))?;
    }
    if !coverage["stopped_reason"].is_null() {
        writeln!(
            out,
            "Stopped early        {}. Remaining files were not inspected.",
            field(&coverage["stopped_reason"])
        )?;
        if coverage["stopped_reason"] == "file_limit" {
            if let Some(max) = report["limits"].get("max_files") {
                writeln!(out, "File count limit     {}", field(max))?;
            }
        }
    }
    writeln!(out, "\nFINDINGS  ({})", findings.len())?;
    if findings.is_empty() {
        writeln!(
            out,
            "No findings recorded. Review coverage and skipped entries."
        )?;
    }
    for f in findings {
        writeln!(
            out,
            "\n{}  [{}]  {}",
            field(&f["id"]),
            field(&f["rule_id"]),
            field(&f["title"])
        )?;
        writeln!(
            out,
            "  Severity {}  |  Confidence {}  |  {}  |  {}",
            field(&f["severity"]),
            field(&f["confidence"]),
            field(&f["category"]),
            field(&f["source"])
        )?;
        write!(out, "  File      {}", field(&f["path"]))?;
        if let Some(line) = f["line_start"].as_u64() {
            write!(out, ":{line}")?;
            if let Some(end) = f["line_end"].as_u64().filter(|n| *n > line) {
                write!(out, "-{end}")?;
            }
        }
        writeln!(out)?;
        for (label, key) in [
            ("Evidence", "evidence"),
            ("Reason", "explanation"),
            ("Impact", "potential_impact"),
            ("Action", "recommended_action"),
        ] {
            writeln!(out, "  {label:<10}{}", field(&f[key]))?;
        }
        for reference in rows(&f["references"]) {
            writeln!(out, "  Reference {}", field(reference))?;
        }
    }

    writeln!(out, "\nDEPENDENCIES  ({})", dependencies.len())?;
    for d in dependencies {
        writeln!(
            out,
            "{}  {}  {}  |  {}  |  {}  |  {}{}",
            field(&d["ecosystem"]),
            field(&d["name"]),
            field(&d["version"]),
            field(&d["kind"]),
            field(&d["status"]),
            field(&d["path"]),
            if d["conditional"] == true {
                " (conditional)"
            } else {
                ""
            }
        )?;
    }
    writeln!(out, "\nOSV ADVISORIES")?;
    if let Some(results) = report["osv"]["results"].as_object() {
        for (coordinate, result) in results {
            write!(
                out,
                "{}  {}",
                field(&Value::String(coordinate.clone())),
                field(&result["status"])
            )?;
            for id in rows(&result["ids"]) {
                write!(out, "  {}", field(id))?;
            }
            writeln!(out)?;
        }
        if let Some(count) = report["osv"]["omitted_findings"]
            .as_u64()
            .filter(|n| *n > 0)
        {
            writeln!(
                out,
                "Advisory findings omitted due to the finding limit: {count}"
            )?;
        }
    } else {
        writeln!(out, "No advisory lookups performed.")?;
    }
    writeln!(
        out,
        "\nSKIPPED ENTRIES  ({})",
        field(&coverage["skipped_entries"])
    )?;
    if let Some(details) = details {
        return details.visit("S", |body| {
            let entry: Value = serde_json::from_str(body)?;
            writeln!(
                out,
                "{}  |  {}",
                field(&entry["path"]),
                field(&entry["reason"])
            )
        });
    }
    for entry in skipped {
        writeln!(
            out,
            "{}  |  {}",
            field(&entry["path"]),
            field(&entry["reason"])
        )?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn sample() -> Value {
        json!({
            "schema_version":"1.1", "status":"partial",
            "warning":"Zero findings cannot establish repository safety.",
            "coverage":{"files_found":2,"skipped_entries":1,"stopped_reason":"file_limit"},
            "findings":[{"id":"F1","rule_id":"TEST","title":"Test signal","path":"ok\nFAKE\u{202e}.txt",
                "confidence":"high","severity":"low","line_start":4,"line_end":7,
                "evidence":"[redacted]\u{001b}[31m","recommended_action":"Review"},
            ],
            "skipped":[{"path":"日本語.txt","reason":"file_size_limit"}],
            "dependencies":[{"name":"example","status":"lookup_failed"}],
            "osv":{"results":{"npm:example@1.0.0":{"status":"matched","ids":["GHSA-example"]}},"omitted_findings":1},
            "source":{"repository":"sample/project","archive_sha256":"samplehash"},
            "inventory":{"files":[{"path":"a\u{2067}b"}]}
        })
    }
    fn render(report: &Value, format: Format) -> String {
        let mut bytes = Vec::new();
        write_report(&mut bytes, report, format, None).unwrap();
        String::from_utf8(bytes).unwrap()
    }

    #[test]
    fn json_preserves_schema_and_escapes_invisible_characters() {
        let report = sample();
        let output = render(&report, Format::Json);
        assert_eq!(serde_json::from_str::<Value>(&output).unwrap(), report);
        assert!(!output.contains(['\u{202e}', '\u{2067}']));
        assert_eq!(output.lines().count(), 1);
    }

    #[test]
    fn text_preserves_limitations_and_neutralizes_line_and_terminal_injection() {
        let output = render(&sample(), Format::Text);
        for item in [
            "PARTIAL",
            "Zero findings",
            "file_limit",
            "TEST",
            "Severity low",
            "Confidence high",
            r"ok\u000aFAKE\u202e.txt:4-7",
            r"[redacted]\u001b",
            "日本語.txt",
            "file_size_limit",
            "lookup_failed",
            "GHSA-example",
            "omitted",
            "samplehash",
        ] {
            assert!(output.contains(item), "missing {item}");
        }
        assert!(!output.contains("\nFAKE"));
    }

    #[test]
    fn empty_scan_and_no_lookups_are_explicit() {
        let mut report = sample();
        report["findings"] = json!([]);
        report["osv"] = Value::Null;
        let output = render(&report, Format::Text);
        assert!(output.contains("No findings recorded"));
        assert!(output.contains("No advisory lookups performed"));
        assert!(output.contains("cannot establish repository safety"));
    }

    #[test]
    fn text_has_snapshot_totals_and_active_limit() {
        let mut report = sample();
        report["coverage"]["snapshot_files"] = json!(12);
        report["limits"] = json!({"max_files":2});
        report["source"]["download_bytes"] = json!(512);
        report["source"]["download_ms"] = json!(1800);
        let output = render(&report, Format::Text);
        assert!(output.contains("Snapshot files       12"));
        assert!(output.contains("File count limit     2"));
        assert!(output.contains("512 bytes in 1800 ms"));
    }

    #[test]
    fn refuse_failure_or_missing_warning() {
        let mut report = sample();
        report["status"] = json!("error");
        assert!(write_report(&mut Vec::new(), &report, Format::Json, None).is_err());
        report["status"] = json!("complete");
        report["warning"] = Value::Null;
        assert!(write_report(&mut Vec::new(), &report, Format::Text, None).is_err());
    }
}
