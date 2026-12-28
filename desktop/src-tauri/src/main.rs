#![cfg_attr(not(test), windows_subsystem = "windows")]
mod engine;
mod history;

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
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![
            choose_folder,
            engine::rules,
            engine::inspect,
            history::history,
            history::clear_history
        ])
        .run(tauri::generate_context!())
        .expect("Sentry could not start");
}
