#![cfg_attr(not(test), windows_subsystem = "windows")]
mod details;
mod engine;
mod export;
mod history;
mod job;
mod report;
mod scan_temp;

const MAX_ENTRIES: u32 = 1_050_000;

#[tauri::command]
async fn choose_folder() -> Option<String> {
    rfd::AsyncFileDialog::new()
        .set_title("Choose repository folder")
        .pick_folder()
        .await?
        .path()
        .to_str()
        .map(str::to_owned)
}

fn main() {
    if std::env::args_os().nth(1).as_deref() == Some(std::ffi::OsStr::new("--scan-host")) {
        std::process::exit(engine::scan_host());
    }
    tauri::Builder::default()
        .setup(|_| {
            tauri::async_runtime::spawn_blocking(scan_temp::recover);
            Ok(())
        })
        .manage(export::Reports::default())
        .invoke_handler(tauri::generate_handler![
            choose_folder,
            engine::rules,
            engine::inspect,
            engine::cancel_scan,
            export::export_report,
            export::report_page,
            history::history,
            history::clear_history
        ])
        .run(tauri::generate_context!())
        .expect("Sentry could not start");
}
