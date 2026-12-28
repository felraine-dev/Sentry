use crate::engine::Request;
use rusqlite::{params, Connection};
use serde_json::{json, Value};
use std::time::{SystemTime, UNIX_EPOCH};
use tauri::{AppHandle, Manager};

const ERROR: &str = "Local history is unavailable.";
const CREATE: &str = "CREATE TABLE IF NOT EXISTS summaries(
 id INTEGER PRIMARY KEY, mode TEXT NOT NULL, target TEXT NOT NULL,
 created INTEGER NOT NULL, status TEXT NOT NULL, files INTEGER NOT NULL, findings INTEGER NOT NULL
);";

fn database(app: &AppHandle, create: bool) -> Result<Option<Connection>, &'static str> {
    let dir = app.path().app_local_data_dir().map_err(|_| ERROR)?;
    let file = dir.join("history.sqlite3");
    if !create && !file.try_exists().map_err(|_| ERROR)? {
        return Ok(None);
    }
    std::fs::create_dir_all(dir).map_err(|_| ERROR)?;
    let db = Connection::open(file).map_err(|_| ERROR)?;
    db.execute_batch("PRAGMA trusted_schema=OFF; PRAGMA secure_delete=ON;")
        .map_err(|_| ERROR)?;
    db.execute_batch(CREATE).map_err(|_| ERROR)?;
    Ok(Some(db))
}

fn store(db: &mut Connection, req: &Request, report: &Value) -> rusqlite::Result<()> {
    let time = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis() as i64;
    let tx = db.transaction()?;
    tx.execute(
        "INSERT INTO summaries(mode,target,created,status,files,findings) VALUES(?,?,?,?,?,?)",
        params![
            req.mode,
            req.value,
            time,
            report["status"].as_str(),
            report["coverage"]["files_found"].as_i64(),
            report["findings"].as_array().map(Vec::len)
        ],
    )?;
    tx.execute("DELETE FROM summaries WHERE id NOT IN (SELECT id FROM summaries ORDER BY id DESC LIMIT 20)",[])?;
    tx.commit()
}

pub fn save(app: &AppHandle, req: &Request, report: &Value) -> bool {
    match database(app, true) {
        Ok(Some(mut db)) => store(&mut db, req, report).is_ok(),
        _ => false,
    }
}

fn list(db: &Connection) -> rusqlite::Result<Vec<Value>> {
    let mut stmt=db.prepare("SELECT id,mode,target,created,status,files,findings FROM summaries ORDER BY id DESC LIMIT 20")?;
    let rows = stmt.query_map([], |r| {
        Ok(json!({
        "id":r.get::<_,i64>(0)?.to_string(),"mode":r.get::<_,String>(1)?,
        "value":r.get::<_,String>(2)?,"date":r.get::<_,i64>(3)?,"status":r.get::<_,String>(4)?,
        "files":r.get::<_,i64>(5)?,"findings":r.get::<_,i64>(6)?
        }))
    })?;
    rows.collect()
}

#[tauri::command]
pub fn history(app: AppHandle) -> Result<Vec<Value>, &'static str> {
    match database(&app, false)? {
        Some(db) => list(&db).map_err(|_| ERROR),
        None => Ok(vec![]),
    }
}

#[tauri::command]
pub fn clear_history(app: AppHandle) -> Result<(), &'static str> {
    if let Some(db) = database(&app, false)? {
        db.execute("DELETE FROM summaries", []).map_err(|_| ERROR)?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn limited_to_twenty_without_evidence() {
        let mut db = Connection::open_in_memory().unwrap();
        db.execute_batch(CREATE).unwrap();
        let report = json!({"status":"partial","coverage":{"files_found":2},"findings":[{"evidence":"private example"}]});
        for n in 1..=21 {
            let request=serde_json::from_value(json!({"mode":"scan","value":format!("C:/user's folder/{n}"),"maxFiles":100,"seconds":15,"fileMB":1,"downloadMB":4,"history":true,"coordinates":[]})).unwrap();
            store(&mut db, &request, &report).unwrap();
        }
        let rows = list(&db).unwrap();
        assert_eq!(rows.len(), 20);
        assert_eq!(rows[0]["value"], "C:/user's folder/21");
        assert_eq!(rows[19]["value"], "C:/user's folder/2");
        assert_eq!(rows[0]["findings"], 1);
        assert!(!json!(rows).to_string().contains("private example"));
    }
}
