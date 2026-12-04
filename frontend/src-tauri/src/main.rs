// Prevents additional console window on Windows in release, DO NOT REMOVE!!
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod ipc;
mod supervisor;

use std::sync::atomic::AtomicBool;
use std::sync::Arc;
use supervisor::SidecarSupervisor;
use ipc::{ActiveStreamState, WakeWordStreamState};
use tauri::Manager;

fn main() {
    let supervisor = SidecarSupervisor::new();
    let stream_state = ActiveStreamState {
        cancel_flag: Arc::new(AtomicBool::new(false)),
    };
    let wakeword_state = WakeWordStreamState::default();

    tauri::Builder::default()
        .manage(supervisor.clone())
        .manage(stream_state)
        .manage(wakeword_state.clone())
        .setup(|app| {
            // Start the background wake-word persistent HTTP/1.1 transport worker
            let app_handle = app.handle().clone();
            let supervisor_state: tauri::State<SidecarSupervisor> = app.state();
            let wakeword_state: tauri::State<WakeWordStreamState> = app.state();
            ipc::start_wake_word_worker(
                app_handle,
                (*supervisor_state).clone(),
                (*wakeword_state).clone(),
            );

            let state: tauri::State<SidecarSupervisor> = app.state();
            let workspace = std::env::current_dir().unwrap_or_else(|_| std::path::PathBuf::from("c:\\Users\\Dell\\OneDrive\\Desktop\\AiraAI"));
            let local_venv = workspace.join(".venv").join("Scripts").join("python.exe");
            let local_venv_str = local_venv.to_string_lossy().to_string();

            let local_script = workspace.join("backend").join("app").join("sidecar.py");
            let local_script_str = local_script.to_string_lossy().to_string();

            let python_candidates = [
                local_venv_str.as_str(),
                "c:\\Users\\Dell\\OneDrive\\Desktop\\AiraAI\\.venv\\Scripts\\python.exe",
                "c:\\Users\\Dell\\AppData\\Local\\Programs\\Python\\Python312\\python.exe",
                "c:\\Users\\Dell\\AppData\\Local\\Programs\\Python\\Python311\\python.exe",
                "C:\\Python314\\python.exe",
                "python",
            ];

            let sidecar_script = if local_script.exists() {
                local_script_str.as_str()
            } else {
                "c:\\Users\\Dell\\OneDrive\\Desktop\\AiraAI\\backend\\app\\sidecar.py"
            };

            for py in &python_candidates {
                if std::path::Path::new(py).exists() || *py == "python" {
                    if let Ok(port) = state.start(py, sidecar_script) {
                        println!("Sidecar successfully bootstrapped on port {}", port);
                        break;
                    }
                }
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            ipc::check_backend_status,
            ipc::send_http_request,
            ipc::start_chat_stream,
            ipc::cancel_chat_stream,
            ipc::stream_wake_word_chunk,
            ipc::mute_wake_word_stream,
            ipc::get_wake_word_metrics,
        ])
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        .run(|app_handle, event| {
            if let tauri::RunEvent::Exit = event {
                let wakeword: tauri::State<WakeWordStreamState> = app_handle.state();
                wakeword.shutdown();
            }
        });
}
