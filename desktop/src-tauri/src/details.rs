//! Per-scan inventory backed by an unnamed SQLite temporary database.
//! Only the native process can page or export it. Closing the connection
//! releases it on cancellation, error, replacement or shutdown.
use rusqlite::{params, Connection};
use serde_json::Value;
use std::io::{self, BufRead, BufReader, Read};

type Failure = &'static str;
const STORAGE: Failure =
    "Could not store the inventory. Check temporary disk space or use a smaller profile.";
const BAD: Failure = "The scanner returned an invalid or incomplete inventory.";
const SUMMARY_LIMIT: u64 = 32 * 1024 * 1024;
const ROW_LIMIT: u64 = 32 * 1024;
const PAGE: usize = 100;

pub struct Details {
    db: Connection,
    files: usize,
    skips: usize,
}

impl Details {
    pub fn new() -> Result<Self, Failure> {
        // Empty filename asks SQLite for a private temporary database. Bound
        // its page cache and disk footprint independently of the target.
        let db = Connection::open("").map_err(|_| STORAGE)?;
        db.execute_batch(
            "PRAGMA trusted_schema=OFF;
             PRAGMA page_size=4096;
             PRAGMA max_page_count=524288;
             PRAGMA cache_size=-8192;
             PRAGMA journal_mode=OFF;
             CREATE TABLE detail (kind TEXT, n INTEGER, body TEXT NOT NULL,
                                   PRIMARY KEY(kind,n)) WITHOUT ROWID;
             BEGIN;",
        )
        .map_err(|_| STORAGE)?;
        Ok(Self {
            db,
            files: 0,
            skips: 0,
        })
    }

    fn insert(&mut self, kind: &str, data: &[u8]) -> Result<(), Failure> {
        let row: Value = serde_json::from_slice(data).map_err(|_| BAD)?;
        if !row["path"].is_string() {
            return Err(BAD);
        }
        let n = match kind {
            "F" if self.files < 500_000
                && row["size_bytes"].is_u64()
                && row["roles"].is_array() =>
            {
                &mut self.files
            }
            "S" if self.skips <= crate::MAX_ENTRIES as usize && row["reason"].is_string() => {
                &mut self.skips
            }
            _ => return Err(BAD),
        };
        let body = serde_json::to_string(&row).map_err(|_| BAD)?;
        self.db
            .prepare_cached("INSERT INTO detail VALUES(?,?,?)")
            .and_then(|mut stmt| stmt.execute(params![kind, *n, body]))
            .map_err(|_| STORAGE)?;
        *n += 1;
        Ok(())
    }

    pub fn finish(&self, report: &Value) -> Result<(), Failure> {
        let coverage = &report["coverage"];
        if coverage["files_found"].as_u64() != Some(self.files as u64)
            || coverage["skipped_entries"].as_u64() != Some(self.skips as u64)
            || !report["inventory"]["files"]
                .as_array()
                .is_some_and(Vec::is_empty)
            || !report["skipped"].as_array().is_some_and(Vec::is_empty)
        {
            return Err(BAD);
        }
        self.db
            .execute_batch("COMMIT; PRAGMA query_only=ON;")
            .map_err(|_| STORAGE)
    }

    pub fn page(&self, kind: &str, start: usize, query: &str) -> Result<Vec<Value>, Failure> {
        if !matches!(kind, "F" | "S") || start > crate::MAX_ENTRIES as usize || query.len() > 1024 {
            return Err(BAD);
        }
        let mut stmt = self
            .db
            .prepare(
                "SELECT body FROM detail WHERE kind=?1 AND n>=?2
             AND (?3='' OR instr(lower(body),lower(?3))>0) ORDER BY n LIMIT ?4 OFFSET ?5",
            )
            .map_err(|_| STORAGE)?;
        let (first, offset) = if query.is_empty() {
            (start, 0)
        } else {
            (0, start)
        };
        let mut result = stmt
            .query(params![kind, first, query, PAGE + 1, offset])
            .map_err(|_| STORAGE)?;
        let mut rows = Vec::new();
        while let Some(row) = result.next().map_err(|_| STORAGE)? {
            let text: String = row.get(0).map_err(|_| STORAGE)?;
            rows.push(serde_json::from_str(&text).map_err(|_| BAD)?);
        }
        Ok(rows)
    }

    pub fn visit(
        &self,
        kind: &str,
        mut write: impl FnMut(&str) -> io::Result<()>,
    ) -> io::Result<()> {
        let mut stmt = self
            .db
            .prepare("SELECT body FROM detail WHERE kind=? ORDER BY n")
            .map_err(io::Error::other)?;
        let rows = stmt
            .query_map([kind], |row| row.get::<_, String>(0))
            .map_err(io::Error::other)?;
        for row in rows {
            write(&row.map_err(io::Error::other)?)?;
        }
        Ok(())
    }
}

// One tagged line per detail, then one bounded summary. A failed read drops
// the pipe before the host waits for the child.
pub fn receive(reader: impl Read, mut store: Option<&mut Details>) -> Result<Value, Failure> {
    let mut reader = BufReader::new(reader);
    let mut line = Vec::new();
    loop {
        line.clear();
        let first = reader
            .fill_buf()
            .map_err(|_| BAD)?
            .first()
            .copied()
            .ok_or(BAD)?;
        let detail = matches!(first, b'F' | b'S');
        let limit = if detail { ROW_LIMIT } else { SUMMARY_LIMIT };
        let size = reader
            .by_ref()
            .take(limit + 1)
            .read_until(b'\n', &mut line)
            .map_err(|_| BAD)?;
        if size as u64 > limit || !line.ends_with(b"\n") {
            return Err(BAD);
        }
        if detail {
            if line.get(1) != Some(&b'\t') {
                return Err(BAD);
            }
            store
                .as_deref_mut()
                .ok_or(BAD)?
                .insert(if first == b'F' { "F" } else { "S" }, &line[2..])?;
        } else {
            if !reader.fill_buf().map_err(|_| BAD)?.is_empty() {
                return Err(BAD);
            }
            return serde_json::from_slice(&line).map_err(|_| BAD);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn rows_are_bounded_searchable_and_counted() {
        let mut store = Details::new().unwrap();
        let mut input = String::new();
        for n in 0..201 {
            input.push_str(&format!(
                "F\t{{\"path\":\"demo{n}.txt\",\"size_bytes\":2,\"roles\":[]}}\r\n"
            ));
        }
        input.push_str("S\t{\"path\":\"x\",\"reason\":\"binary\"}\n{\"status\":\"partial\"}\n");
        let summary = receive(input.as_bytes(), Some(&mut store)).unwrap();
        assert_eq!(summary["status"], "partial");
        assert!(store.finish(&json!({})).is_err());
        store
            .finish(&json!({"coverage":{"files_found":201,"skipped_entries":1},
                             "inventory":{"files":[]},"skipped":[]}))
            .unwrap();
        assert_eq!(store.page("F", 0, "").unwrap().len(), 101);
        assert_eq!(store.page("F", 200, "").unwrap()[0]["path"], "demo200.txt");
        assert_eq!(store.page("F", 0, "DEMO198").unwrap().len(), 1);
        assert_eq!(store.page("S", 0, "").unwrap().len(), 1);
        assert!(store.page("unknown", 0, "").is_err());
        let summary = json!({"status":"partial","warning":"Check coverage","findings":[],
            "coverage":{"files_found":201,"skipped_entries":1},"inventory":{"files":[],"languages":{}},"skipped":[]});
        let mut bytes = Vec::new();
        crate::report::write_report(
            &mut bytes,
            &summary,
            crate::report::Format::Json,
            Some(&store),
        )
        .unwrap();
        let complete: Value = serde_json::from_slice(&bytes).unwrap();
        assert_eq!(
            complete["inventory"]["files"].as_array().unwrap().len(),
            201
        );
        assert_eq!(complete["skipped"][0]["reason"], "binary");
        bytes.clear();
        crate::report::write_report(
            &mut bytes,
            &summary,
            crate::report::Format::Text,
            Some(&store),
        )
        .unwrap();
        assert!(String::from_utf8(bytes).unwrap().contains("x  |  binary"));
    }

    #[test]
    fn unusual_paths_stay_inside_one_record_through_storage_and_export() {
        use crate::report::{invisible, write_report, Format};
        let path = "dir/'%_\u{2028}part\u{2029}a\u{2060}b\u{206f}\nS\t{}.txt";
        let file = json!({"path":path,"size_bytes":1,"roles":[]});
        let skip = json!({"path":path,"reason":"binary"});
        let summary = json!({"status":"partial","warning":"Review coverage","findings":[],
            "coverage":{"files_found":1,"skipped_entries":1},"inventory":{"files":[]},"skipped":[]});
        let input = format!("F\t{file}\nS\t{skip}\n{summary}\n");
        let mut store = Details::new().unwrap();
        let received = receive(input.as_bytes(), Some(&mut store)).unwrap();
        store.finish(&received).unwrap();
        assert_eq!(store.page("F", 0, "'%_").unwrap(), [file.clone()]);
        assert!(store.page("S", 0, "%%").unwrap().is_empty());
        for format in [Format::Json, Format::Text] {
            let mut out = Vec::new();
            write_report(&mut out, &received, format, Some(&store)).unwrap();
            let text = String::from_utf8(out).unwrap();
            assert!(!text.chars().any(|c| c != '\n' && invisible(c)));
            assert!(text.contains(r"\u2028part\u2029a\u2060b\u206f"));
            assert!(!text.contains("\nS\t"));
            if matches!(format, Format::Json) {
                let report: Value = serde_json::from_str(&text).unwrap();
                assert_eq!(report["inventory"]["files"], json!([file]));
                assert_eq!(report["skipped"], json!([skip]));
            }
        }
    }

    #[test]
    fn skip_pages_include_one_final_stop_record() {
        let mut store = Details::new().unwrap();
        store.skips = 1_050_000;
        let row = br#"{"path":"x","reason":"entry_limit"}"#;
        store.insert("S", row).unwrap();
        assert!(store.insert("S", row).is_err());
        assert_eq!(store.page("S", 1_050_000, "").unwrap().len(), 1);
        assert!(store.page("S", 1_050_001, "").is_err());
    }

    #[test]
    #[ignore = "large offline desktop storage and export check"]
    fn export_over_32_mib() {
        use std::io::{BufWriter, Write};
        let mut store = Details::new().unwrap();
        let pad = "a".repeat(160) + "/" + &"b".repeat(160);
        for n in 0..100_000 {
            let body = json!({"path":format!("{pad}/{n}.txt"), "size_bytes":4, "roles":[]});
            store.insert("F", body.to_string().as_bytes()).unwrap();
        }
        let summary = json!({"status":"complete","warning":"Check coverage","findings":[],
            "coverage":{"files_found":100000,"skipped_entries":0},"inventory":{"files":[]},"skipped":[]});
        store.finish(&summary).unwrap();
        assert_eq!(store.page("F", 99900, "").unwrap().len(), 100);
        assert_eq!(store.page("F", 0, "/99999.txt").unwrap().len(), 1);
        let mut out = BufWriter::new(tempfile::tempfile().unwrap());
        crate::report::write_report(
            &mut out,
            &summary,
            crate::report::Format::Json,
            Some(&store),
        )
        .unwrap();
        out.flush().unwrap();
        assert!(out.get_ref().metadata().unwrap().len() > SUMMARY_LIMIT);
    }

    #[test]
    fn reject_unframed_truncated_or_extra_data() {
        for line in ["F\t{}\n{}\n", "S\t{}\n", "{}", "{}\n{}\n", "unknown\n"] {
            assert!(receive(line.as_bytes(), Some(&mut Details::new().unwrap())).is_err());
        }
        let too_long = format!("F\t{}\n", "x".repeat(ROW_LIMIT as usize));
        assert!(receive(too_long.as_bytes(), Some(&mut Details::new().unwrap())).is_err());
    }
}
