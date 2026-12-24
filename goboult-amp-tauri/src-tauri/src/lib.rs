use std::sync::Mutex;
use tauri::{
    menu::{Menu, MenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    AppHandle, Emitter, Manager, RunEvent, State, WindowEvent,
};
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;

struct SidecarState {
    child: Mutex<Option<CommandChild>>,
}

#[tauri::command]
fn send_cmd(state: State<'_, SidecarState>, payload: String) -> Result<(), String> {
    let mut guard = state.child.lock().map_err(|e| e.to_string())?;
    if let Some(child) = guard.as_mut() {
        let line = format!("{}\n", payload);
        child.write(line.as_bytes()).map_err(|e| e.to_string())?;
        Ok(())
    } else {
        Err("Sidecar is not running".to_string())
    }
}

fn spawn_sidecar(app: &AppHandle) {
    let sidecar_cmd = match app.shell().sidecar("goboult-sidecar") {
        Ok(cmd) => cmd,
        Err(e) => {
            eprintln!("[Tauri] Failed to create sidecar command: {e}");
            return;
        }
    };

    let (mut rx, child) = match sidecar_cmd.spawn() {
        Ok(pair) => pair,
        Err(e) => {
            eprintln!("[Tauri] Failed to spawn sidecar: {e}");
            return;
        }
    };

    if let Some(state) = app.try_state::<SidecarState>() {
        if let Ok(mut guard) = state.child.lock() {
            *guard = Some(child);
        }
    }

    let handle = app.clone();
    tauri::async_runtime::spawn(async move {
        while let Some(event) = rx.recv().await {
            match event {
                CommandEvent::Stdout(line_bytes) => {
                    let line = String::from_utf8_lossy(&line_bytes).trim().to_string();
                    if !line.is_empty() {
                        let _ = handle.emit("sidecar-event", line);
                    }
                }
                CommandEvent::Stderr(err_bytes) => {
                    let line = String::from_utf8_lossy(&err_bytes).trim().to_string();
                    if !line.is_empty() {
                        eprintln!("[sidecar stderr] {line}");
                    }
                }
                CommandEvent::Terminated(_) => {
                    let _ = handle.emit(
                        "sidecar-event",
                        r#"{"type":"status","state":"disconnected"}"#.to_string(),
                    );
                    break;
                }
                _ => {}
            }
        }
    });
}

fn stop_sidecar(app: &AppHandle) {
    if let Some(state) = app.try_state::<SidecarState>() {
        if let Ok(mut guard) = state.child.lock() {
            if let Some(mut child) = guard.take() {
                let _ = child.write(b"{\"cmd\":\"quit\"}\n");
                let _ = child.kill();
            }
        }
    }
}

fn show_main_window(app: &AppHandle) {
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.show();
        let _ = win.unminimize();
        let _ = win.set_focus();
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_shell::init())
        .manage(SidecarState {
            child: Mutex::new(None),
        })
        .invoke_handler(tauri::generate_handler![send_cmd])
        .setup(|app| {
            spawn_sidecar(app.handle());

            let show_i = MenuItem::with_id(app, "show", "Show Goboult Amp", true, None::<&str>)?;
            let release_i =
                MenuItem::with_id(app, "release", "Release for Phone", true, None::<&str>)?;
            let quit_i = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&show_i, &release_i, &quit_i])?;

            let mut tray_builder = TrayIconBuilder::new()
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "show" => show_main_window(app),
                    "release" => {
                        if let Some(state) = app.try_state::<SidecarState>() {
                            if let Ok(mut guard) = state.child.lock() {
                                if let Some(child) = guard.as_mut() {
                                    let _ = child.write(b"{\"cmd\":\"disconnect\"}\n");
                                }
                            }
                        }
                        let _ = app.emit(
                            "sidecar-event",
                            r#"{"type":"status","state":"phone_mode"}"#.to_string(),
                        );
                    }
                    "quit" => {
                        stop_sidecar(app);
                        app.exit(0);
                    }
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        show_main_window(tray.app_handle());
                    }
                });

            if let Some(icon) = app.default_window_icon() {
                tray_builder = tray_builder.icon(icon.clone());
            }

            tray_builder.build(app)?;
            Ok(())
        })
        .on_window_event(|window, event| {
            // Hide to tray instead of quitting when clicking X
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let _ = window.hide();
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application");

    app.run(|app_handle, event| {
        if let RunEvent::ExitRequested { .. } | RunEvent::Exit = event {
            stop_sidecar(app_handle);
        }
    });
}