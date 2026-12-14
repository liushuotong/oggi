use crate::bridge::BridgeProcess;
use crate::state::{AppState, Overlay};
use crossterm::event::{KeyCode, KeyEvent, KeyModifiers, MouseEventKind};
use serde_json::{json, Value};
use std::io;

pub(crate) fn handle_key(
    app: &mut AppState,
    bridge: &mut BridgeProcess,
    key: KeyEvent,
) -> io::Result<()> {
    if key.kind == crossterm::event::KeyEventKind::Release {
        return Ok(());
    }
    if let Some(chats) = &mut app.chats {
        match key.code {
            KeyCode::Esc | KeyCode::Left => app.chats = None,
            KeyCode::Char('c') if key.modifiers.contains(KeyModifiers::CONTROL) => app.chats = None,
            _ => {
                if let Some(selection) = chats.key(key) {
                    bridge.send("switch_chat", selection)?;
                    app.chats = None;
                    app.folders = None;
                }
            }
        }
        return Ok(());
    }
    if let Some(picker) = &mut app.folders {
        use crate::workspace::Action;
        match picker.key(key) {
            Action::Stay => {}
            Action::Close => app.folders = None,
            Action::Choose(path) => {
                bridge.send("list_chats", json!({"path": path}))?;
            }
        }
        return Ok(());
    }
    if let Some(doc) = app.document.as_mut() {
        match key.code {
            KeyCode::Esc | KeyCode::Char('q') => app.document = None,
            _ => doc.navigate(key.code),
        }
        return Ok(());
    }
    if app.api.is_some() {
        return crate::api::handle_key(app, bridge, key);
    }
    if key.modifiers.contains(KeyModifiers::CONTROL) && key.code == KeyCode::Char('o') {
        app.activity_open = !app.activity_open;
        if !app.stick_to_bottom {
            app.reanchor_details = !app.reanchor_details;
        }
        return Ok(());
    }
    if matches!(app.overlay, Overlay::None | Overlay::CommandPalette)
        && key.modifiers.contains(KeyModifiers::CONTROL)
    {
        let redo = match key.code {
            KeyCode::Char('z' | 'Z') => Some(key.modifiers.contains(KeyModifiers::SHIFT)),
            KeyCode::Char('y' | 'Y') => Some(true),
            _ => None,
        };
        if let Some(redo) = redo {
            if app.restore_edit(redo) {
                suggest(app);
            }
            return Ok(());
        }
    }
    if key.modifiers.contains(KeyModifiers::CONTROL) && key.code == KeyCode::Char('c') {
        if app.running {
            bridge.send("cancel_current_turn", json!({}))?;
        } else {
            app.should_quit = true;
        }
        return Ok(());
    }
    if key.modifiers.contains(KeyModifiers::CONTROL) && key.code == KeyCode::Char('p') {
        app.palette_candidates = app.commands.clone();
        app.selected = 0;
        app.overlay = Overlay::CommandPalette;
        return Ok(());
    }
    match app.overlay {
        Overlay::CommandPalette => return handle_palette_key(app, bridge, key),
        Overlay::None => {}
        _ => {
            match key.code {
                KeyCode::Esc => app.overlay = Overlay::None,
                KeyCode::Char('q') => app.overlay = Overlay::None,
                _ => {}
            }
            return Ok(());
        }
    }
    match key.code {
        KeyCode::Enter
            if key
                .modifiers
                .intersects(KeyModifiers::SHIFT | KeyModifiers::ALT | KeyModifiers::CONTROL) =>
        {
            insert_text(app, "\n")
        }
        KeyCode::Char('j') if key.modifiers.contains(KeyModifiers::CONTROL) => {
            insert_text(app, "\n")
        }
        KeyCode::Char(ch) => {
            insert_char(app, ch);
            suggest(app);
        }
        KeyCode::Backspace => {
            backspace(app);
            suggest(app);
        }
        KeyCode::Left => {
            app.input_cursor = app.input_cursor.saturating_sub(1);
        }
        KeyCode::Right => {
            app.input_cursor = (app.input_cursor + 1).min(app.input.chars().count());
        }
        KeyCode::Up | KeyCode::Down => {
            if app.history.recall(
                key.code == KeyCode::Up,
                &mut app.input,
                &mut app.input_cursor,
            ) {
                app.undo.clear();
                app.redo.clear();
            }
        }
        KeyCode::Tab if app.input.is_empty() => {
            if let Some(command) = app.suggested_command().map(str::to_owned) {
                app.save_edit();
                app.input = command;
                app.input_cursor = app.input.chars().count();
            }
        }
        KeyCode::Tab if app.input.starts_with('/') => {
            suggest(app);
        }
        KeyCode::Enter => submit_composer(app, bridge)?,
        KeyCode::PageUp => scroll_transcript(app, 8),
        KeyCode::PageDown => scroll_transcript_down(app, 8),
        KeyCode::Home if !app.input.is_empty() => app.input_cursor = 0,
        KeyCode::End if !app.input.is_empty() => app.input_cursor = app.input.chars().count(),
        KeyCode::Home => {
            app.scroll_offset = u16::MAX / 2;
            app.stick_to_bottom = false;
        }
        KeyCode::End => follow_bottom(app),
        KeyCode::Esc => {
            app.history.reset_navigation();
            if !app.input.is_empty() {
                app.save_edit();
            }
            app.input.clear();
            app.input_cursor = 0;
        }
        _ => {}
    }
    Ok(())
}

fn suggest(app: &mut AppState) {
    if let Some(arg) = app.input.strip_prefix("/cd ") {
        app.palette_candidates = app.cd_cache.suggest(&app.workspace, &app.home, arg);
        app.selected = 0;
        app.overlay = if app.palette_candidates.is_empty() {
            Overlay::None
        } else {
            Overlay::CommandPalette
        };
        return;
    }
    let Some(prefix) = app.input.strip_prefix('/') else {
        app.overlay = Overlay::None;
        return;
    };
    app.palette_candidates = app
        .commands
        .iter()
        .filter(|cmd| {
            cmd["name"]
                .as_str()
                .is_some_and(|name| name.starts_with(prefix))
        })
        .cloned()
        .collect();
    app.selected = 0;
    app.overlay = if app.palette_candidates.is_empty() {
        Overlay::None
    } else {
        Overlay::CommandPalette
    };
}

pub(crate) fn paste(app: &mut AppState, text: &str) {
    if let Some(chats) = &mut app.chats {
        chats.insert(text);
        return;
    }
    if let Some(picker) = &mut app.folders {
        picker.insert(text.trim_end_matches(['\r', '\n']));
        return;
    }
    if app.document.is_some() {
        return;
    }
    if let Some(form) = &mut app.api {
        if !form.saving {
            form.insert(text.trim_end_matches(['\r', '\n']));
        }
    } else if matches!(app.overlay, Overlay::None | Overlay::CommandPalette) {
        insert_text(app, &text.replace('\r', ""));
        suggest(app);
    }
}

fn submit_composer(app: &mut AppState, bridge: &mut BridgeProcess) -> io::Result<()> {
    let message = app.input.trim().to_string();
    submit_message(app, bridge, message)
}

fn submit_message(
    app: &mut AppState,
    bridge: &mut BridgeProcess,
    message: String,
) -> io::Result<()> {
    if message.is_empty() {
        return Ok(());
    }
    bridge.send("submit_user_turn", json!({ "message": message }))?;
    app.cd_cache = Default::default();
    app.history.record(message);
    app.undo.clear();
    app.redo.clear();
    app.input.clear();
    app.input_cursor = 0;
    follow_bottom(app);
    Ok(())
}

fn handle_palette_key(
    app: &mut AppState,
    bridge: &mut BridgeProcess,
    key: KeyEvent,
) -> io::Result<()> {
    let folders = app
        .palette_candidates
        .first()
        .is_some_and(|v| v["directory"] == true);
    match key.code {
        KeyCode::Enter if folders => {
            app.overlay = Overlay::None;
            submit_composer(app, bridge)?;
        }
        KeyCode::Left if folders => app.input_cursor = app.input_cursor.saturating_sub(1),
        KeyCode::Right if folders => {
            app.input_cursor = (app.input_cursor + 1).min(app.input.chars().count())
        }
        KeyCode::Esc => app.overlay = Overlay::None,
        KeyCode::Up => {
            if app.selected > 0 {
                app.selected -= 1;
            }
        }
        KeyCode::Down => {
            if app.selected + 1 < app.palette_candidates.len() {
                app.selected += 1;
            }
        }
        KeyCode::Enter => {
            if let Some(candidate) = app.palette_candidates.get(app.selected).cloned() {
                if candidate["usage"].as_str() == Some(app.input.as_str())
                    && candidate["action_on_enter"].as_str() != Some("insert")
                {
                    submit_composer(app, bridge)?;
                } else {
                    dispatch_palette_candidate(app, bridge, &candidate)?;
                }
            } else {
                submit_composer(app, bridge)?;
            }
            app.overlay = Overlay::None;
        }
        KeyCode::Tab => {
            if let Some(candidate) = app.palette_candidates.get(app.selected).cloned() {
                apply_candidate_insert(app, &candidate)?;
                if folders || app.input == "/cd " {
                    suggest(app);
                }
            }
        }
        KeyCode::Char(ch) => {
            insert_char(app, ch);
            suggest(app);
        }
        KeyCode::Backspace => {
            backspace(app);
            suggest(app);
        }
        _ => {}
    }
    Ok(())
}

fn dispatch_palette_candidate(
    app: &mut AppState,
    bridge: &mut BridgeProcess,
    candidate: &Value,
) -> io::Result<()> {
    let action = candidate
        .get("action_on_enter")
        .and_then(Value::as_str)
        .unwrap_or("");
    if action == "insert" {
        return apply_candidate_insert(app, candidate);
    }
    if action == "execute" {
        if let Some(message) = candidate.get("insert_text").and_then(Value::as_str) {
            if !message.is_empty() {
                return submit_message(app, bridge, message.to_owned());
            }
        }
    }
    let kind = candidate
        .get("command_kind")
        .and_then(Value::as_str)
        .unwrap_or("");
    let name = candidate.get("name").and_then(Value::as_str).unwrap_or("");
    match kind {
        "approve_run" => bridge.send(
            "approve_permission",
            json!({ "permission_type": "plan_execution" }),
        ),
        "show_results" | "open_result_path" => bridge.send("open_result_summary", json!({})),
        "show_plan" => {
            bridge.send("refresh_state", json!({}))?;
            app.overlay = Overlay::PlanDetail;
            Ok(())
        }
        "list_sessions" | "switch_session" | "rename_session" => {
            bridge.send("list_sessions", json!({}))?;
            app.overlay = Overlay::Sessions;
            Ok(())
        }
        "list_runs" | "select_run" => {
            bridge.send("list_runs", json!({}))?;
            app.overlay = Overlay::Runs;
            Ok(())
        }
        "show_settings" => {
            app.overlay = Overlay::Settings;
            bridge.send("refresh_state", json!({}))
        }
        "list_models" => {
            app.overlay = Overlay::Settings;
            submit_message(app, bridge, "/model list".to_owned())
        }
        "select_model" => {
            app.overlay = Overlay::None;
            app.save_edit();
            app.input = "/model select ".to_string();
            app.input_cursor = app.input.chars().count();
            Ok(())
        }
        "validate_model_profile" => {
            app.overlay = Overlay::None;
            app.save_edit();
            app.input = "/model validate ".to_string();
            app.input_cursor = app.input.chars().count();
            Ok(())
        }
        "add_model_profile" | "edit_model_profile" => {
            app.overlay = Overlay::Settings;
            bridge.send("refresh_state", json!({}))
        }
        "show_tools" => {
            app.overlay = Overlay::Tools;
            bridge.send("refresh_state", json!({}))
        }
        "show_audit" => {
            app.overlay = Overlay::Audit;
            Ok(())
        }
        "exit" => {
            app.should_quit = true;
            Ok(())
        }
        _ if !name.is_empty() => submit_message(app, bridge, format!("/{name}")),
        _ => Ok(()),
    }
}

pub(crate) fn apply_candidate_insert(app: &mut AppState, candidate: &Value) -> io::Result<()> {
    let insert = candidate
        .get("insert_text")
        .and_then(Value::as_str)
        .or_else(|| candidate.get("usage").and_then(Value::as_str))
        .unwrap_or("");
    if !insert.is_empty() {
        if insert != app.input {
            app.save_edit();
        }
        app.input = insert.to_string();
        app.input_cursor = app.input.chars().count();
    }
    app.overlay = Overlay::None;
    Ok(())
}

fn insert_char(app: &mut AppState, ch: char) {
    insert_text(app, ch.encode_utf8(&mut [0; 4]));
}

fn insert_text(app: &mut AppState, text: &str) {
    if text.is_empty() {
        return;
    }
    app.save_edit();
    let byte_index = char_to_byte_index(&app.input, app.input_cursor);
    app.input.insert_str(byte_index, text);
    app.input_cursor += text.chars().count();
}

fn backspace(app: &mut AppState) {
    if app.input_cursor == 0 {
        return;
    }
    app.save_edit();
    let end = char_to_byte_index(&app.input, app.input_cursor);
    let start = char_to_byte_index(&app.input, app.input_cursor - 1);
    app.input.replace_range(start..end, "");
    app.input_cursor -= 1;
}

fn char_to_byte_index(value: &str, char_index: usize) -> usize {
    value
        .char_indices()
        .nth(char_index)
        .map(|(index, _)| index)
        .unwrap_or(value.len())
}

pub(crate) fn handle_mouse(app: &mut AppState, kind: MouseEventKind) {
    if let Some(chats) = &mut app.chats {
        match kind {
            MouseEventKind::ScrollUp => chats.scroll(-1),
            MouseEventKind::ScrollDown => chats.scroll(1),
            _ => {}
        }
        return;
    }
    if let Some(picker) = &mut app.folders {
        match kind {
            MouseEventKind::ScrollUp => picker.scroll(-1),
            MouseEventKind::ScrollDown => picker.scroll(1),
            _ => {}
        }
        return;
    }
    if let Some(doc) = app.document.as_mut() {
        match kind {
            MouseEventKind::ScrollUp => doc.navigate(KeyCode::Up),
            MouseEventKind::ScrollDown => doc.navigate(KeyCode::Down),
            _ => {}
        }
        return;
    }
    match kind {
        MouseEventKind::ScrollUp => scroll_transcript(app, 3),
        MouseEventKind::ScrollDown => scroll_transcript_down(app, 3),
        _ => {}
    }
}

pub(crate) fn scroll_transcript(app: &mut AppState, amount: u16) {
    app.scroll_offset = app.scroll_offset.saturating_add(amount);
    app.stick_to_bottom = false;
}

fn scroll_transcript_down(app: &mut AppState, amount: u16) {
    app.scroll_offset = app.scroll_offset.saturating_sub(amount);
    if app.scroll_offset == 0 {
        follow_bottom(app);
    }
}

pub(crate) fn follow_bottom(app: &mut AppState) {
    app.scroll_offset = 0;
    app.stick_to_bottom = true;
    app.unseen_message_count = 0;
}
