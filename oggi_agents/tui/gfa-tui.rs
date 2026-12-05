use std::env;
use std::io::{self, BufRead, BufReader, Write};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::mpsc::{self, Receiver};
use std::time::{Duration, Instant};

use crossterm::{
    event::{
        self, DisableMouseCapture, EnableMouseCapture, Event as CEvent, KeyCode, KeyEvent,
        KeyModifiers, MouseEventKind,
    },
    execute,
    terminal::{disable_raw_mode, enable_raw_mode, EnterAlternateScreen, LeaveAlternateScreen},
};
use ratatui::{
    backend::{Backend, CrosstermBackend},
    layout::{Constraint, Direction, Layout, Rect},
    style::{Color, Modifier, Style},
    text::{Line, Span},
    widgets::{Block, Borders, Cell, Clear, List, ListItem, Paragraph, Row, Table, Wrap},
    Frame, Terminal,
};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

#[derive(Debug)]
struct CliArgs {
    python: String,
    startup_config: String,
    smoke: bool,
}

#[derive(Debug, Deserialize, Clone)]
struct TuiEvent {
    event_type: String,
    #[serde(default)]
    payload: Value,
}

#[derive(Debug, Serialize)]
struct TuiCommand<'a> {
    command_type: &'a str,
    #[serde(default)]
    payload: Value,
}

struct BridgeProcess {
    child: Child,
    stdin: ChildStdin,
    events: Receiver<TuiEvent>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Overlay {
    None,
    CommandPalette,
    Sessions,
    Runs,
    Results,
    PlanDetail,
    Settings,
    SkillEnv,
    Tools,
    Audit,
}

impl Default for Overlay {
    fn default() -> Self {
        Overlay::None
    }
}

#[derive(Debug, Clone)]
struct ChatMessage {
    role: String,
    text: String,
    item_type: String,
    status: String,
    replace_key: String,
}

#[derive(Debug, Default)]
struct AppState {
    session_name: String,
    session_id: String,
    selected_run_id: String,
    active_agent_mode: String,
    model: String,
    ai_review: String,
    skillenv: String,
    output_root: String,
    no_final_catalog: String,
    running: bool,
    queued_count: usize,
    transcript: Vec<ChatMessage>,
    transient_progress: String,
    planbox: Value,
    plan_detail: Value,
    results: Value,
    tools: Value,
    pending_permissions: Vec<Value>,
    palette_candidates: Vec<Value>,
    settings_message: String,
    settings_payload: Value,
    input: String,
    input_cursor: usize,
    overlay: Overlay,
    selected: usize,
    scroll_offset: u16,
    stick_to_bottom: bool,
    unseen_message_count: usize,
    should_quit: bool,
}

fn main() -> io::Result<()> {
    let args = parse_args();
    let mut bridge = spawn_bridge(&args.python, &args.startup_config)?;
    bridge.send("refresh_state", json!({}))?;
    if args.smoke {
        return run_smoke(bridge);
    }
    run_tui(bridge)
}

fn parse_args() -> CliArgs {
    let mut python = "python3".to_string();
    let mut startup_config = "{}".to_string();
    let mut smoke = false;
    let mut args = env::args().skip(1);
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--python" => {
                if let Some(value) = args.next() {
                    python = value;
                }
            }
            "--startup-config" => {
                if let Some(value) = args.next() {
                    startup_config = value;
                }
            }
            "--smoke" | "--dry-run" => smoke = true,
            "--help" | "-h" => {
                println!(
                    "gfa-tui [--python <python>] [--startup-config <json>] [--smoke]\n\
\n\
User entrypoint: run `gfa-tui` from the active gfa-agent environment, or use \
`gfa chat --ui tui` when you need full CLI options.\n\
\n\
Inside the TUI: Ctrl+P or /commands opens the command palette; slash commands \
open Plan, Results, Settings, SkillEnv, Tools, Audit, and Help. Function keys \
are intentionally not bound because they commonly collide with terminals and \
desktop shortcuts."
                );
                std::process::exit(0);
            }
            _ => {}
        }
    }
    CliArgs {
        python,
        startup_config,
        smoke,
    }
}

fn spawn_bridge(python: &str, startup_config: &str) -> io::Result<BridgeProcess> {
    let mut child = Command::new(python)
        .arg("-m")
        .arg("oggi_agents.bridge")
        .arg("--startup-config")
        .arg(startup_config)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::inherit())
        .spawn()?;
    let stdin = child
        .stdin
        .take()
        .ok_or_else(|| io::Error::new(io::ErrorKind::BrokenPipe, "failed to open bridge stdin"))?;
    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| io::Error::new(io::ErrorKind::BrokenPipe, "failed to open bridge stdout"))?;
    let (tx, rx) = mpsc::channel();
    std::thread::spawn(move || {
        let reader = BufReader::new(stdout);
        for line in reader.lines().flatten() {
            if line.trim().is_empty() {
                continue;
            }
            if let Ok(event) = serde_json::from_str::<TuiEvent>(&line) {
                let _ = tx.send(event);
            }
        }
    });
    Ok(BridgeProcess {
        child,
        stdin,
        events: rx,
    })
}

impl BridgeProcess {
    fn send(&mut self, command_type: &str, payload: Value) -> io::Result<()> {
        let line = serde_json::to_string(&TuiCommand {
            command_type,
            payload,
        })
        .map_err(|err| io::Error::new(io::ErrorKind::InvalidData, err))?;
        writeln!(self.stdin, "{line}")?;
        self.stdin.flush()
    }
}

fn run_smoke(mut bridge: BridgeProcess) -> io::Result<()> {
    let deadline = Instant::now() + Duration::from_secs(8);
    let mut saw_snapshot = false;
    while Instant::now() < deadline {
        if let Ok(event) = bridge.events.recv_timeout(Duration::from_millis(250)) {
            if event.event_type == "state_snapshot" {
                saw_snapshot = true;
                break;
            }
        }
    }
    bridge.send("shutdown", json!({}))?;
    let _ = bridge.child.wait();
    if saw_snapshot {
        println!("gfa-tui smoke ok");
        Ok(())
    } else {
        Err(io::Error::new(
            io::ErrorKind::TimedOut,
            "bridge did not emit state_snapshot",
        ))
    }
}

fn run_tui(mut bridge: BridgeProcess) -> io::Result<()> {
    enable_raw_mode()?;
    let mut stdout = io::stdout();
    execute!(stdout, EnterAlternateScreen, EnableMouseCapture)?;
    let backend = CrosstermBackend::new(stdout);
    let mut terminal = Terminal::new(backend)?;
    let mut app = AppState {
        ai_review: "off".to_string(),
        skillenv: "plan-only".to_string(),
        no_final_catalog: "No HumanReviewRecord: candidate / AI-reviewed outputs only.".to_string(),
        stick_to_bottom: true,
        ..AppState::default()
    };
    let result = run_event_loop(&mut terminal, &mut bridge, &mut app);
    disable_raw_mode()?;
    execute!(
        terminal.backend_mut(),
        DisableMouseCapture,
        LeaveAlternateScreen
    )?;
    terminal.show_cursor()?;
    let _ = bridge.send("shutdown", json!({}));
    let _ = bridge.child.wait();
    result
}

fn run_event_loop<B: Backend>(
    terminal: &mut Terminal<B>,
    bridge: &mut BridgeProcess,
    app: &mut AppState,
) -> io::Result<()> {
    let mut redraw = true;
    loop {
        if let Some(status) = bridge.child.try_wait()? {
            return Err(io::Error::new(io::ErrorKind::BrokenPipe, format!("OGGI bridge exited: {status}")));
        }
        while let Ok(event) = bridge.events.try_recv() {
            apply_event(app, event);
            redraw = true;
        }
        if app.should_quit {
            return Ok(());
        }
        if redraw {
            terminal.draw(|frame| draw_app(frame, app))?;
            redraw = false;
        }
        if event::poll(Duration::from_millis(80))? {
            match event::read()? {
                CEvent::Key(key) => handle_key(app, bridge, key)?,
                CEvent::Mouse(mouse) => handle_mouse(app, mouse.kind),
                _ => {}
            }
            redraw = true;
        }
    }
}

fn apply_event(app: &mut AppState, event: TuiEvent) {
    match event.event_type.as_str() {
        "state_snapshot" => apply_snapshot(app, &event.payload),
        "planbox_update" => app.planbox = event.payload,
        "plan_detail_update" => {
            app.plan_detail = event.payload;
            app.overlay = Overlay::PlanDetail;
        }
        "transcript_delta" => {
            let item = &event.payload["item"];
            append_transcript(
                app,
                ChatMessage {
                    role: str_value(item, "role", "agent"),
                    text: str_value(item, "text", ""),
                    item_type: str_value(item, "item_type", "message"),
                    status: str_value(item, "status", ""),
                    replace_key: str_value(item, "replace_key", ""),
                },
            );
            app.transient_progress.clear();
        }
        "progress_delta" => {
            app.transient_progress = str_value(&event.payload, "message", "");
            if app.transient_progress.is_empty() {
                app.transient_progress = str_value(&event.payload, "stage", "");
            }
            if !app.stick_to_bottom {
                app.unseen_message_count = app.unseen_message_count.saturating_add(1);
            }
        }
        "command_palette_update" => {
            let completion_items = event
                .payload
                .get("completion")
                .and_then(|completion| completion.get("items"))
                .and_then(Value::as_array)
                .cloned()
                .unwrap_or_default();
            app.palette_candidates = if completion_items.is_empty() {
                event
                    .payload
                    .get("candidates")
                    .and_then(Value::as_array)
                    .cloned()
                    .unwrap_or_default()
            } else {
                completion_items
            };
            app.overlay = Overlay::CommandPalette;
            app.selected = event
                .payload
                .get("completion")
                .and_then(|completion| completion.get("selected_index"))
                .and_then(Value::as_u64)
                .unwrap_or(0) as usize;
            if app.selected >= app.palette_candidates.len() {
                app.selected = 0;
            }
        }
        "result_summary" => {
            app.results = event.payload;
            let message = result_message(&app.results);
            append_transcript(app, message);
            app.overlay = Overlay::Results;
        }
        "run_state_update" => {
            append_transcript(app, run_state_message(&event.payload));
        }
        "settings_result" => {
            app.settings_message = setting_message(&event.payload);
            app.settings_payload = event.payload.clone();
            append_transcript(
                app,
                ChatMessage {
                    role: "system".to_string(),
                    text: app.settings_message.clone(),
                    item_type: "notice".to_string(),
                    status: str_value(&event.payload, "status", ""),
                    replace_key: "".to_string(),
                },
            );
        }
        "queued_input_update" => {
            app.queued_count = event
                .payload
                .get("queued_inputs")
                .and_then(Value::as_array)
                .map(|items| items.len())
                .unwrap_or(0);
        }
        "turn_started" => app.running = true,
        "turn_completed" => {
            app.running = false;
            app.transient_progress.clear();
        }
        "soft_interrupt_ack" => {
            app.transient_progress =
                str_value(&event.payload, "message", "Soft interrupt acknowledged.");
            app.queued_count = 0;
        }
        "exit" => app.should_quit = true,
        "error" => {
            app.settings_message = format!(
                "Error: {}",
                str_value(&event.payload, "message", "unknown error")
            );
            append_transcript(
                app,
                ChatMessage {
                    role: "system".to_string(),
                    text: app.settings_message.clone(),
                    item_type: "error".to_string(),
                    status: "failed".to_string(),
                    replace_key: "".to_string(),
                },
            );
        }
        _ => {}
    }
}

fn append_transcript(app: &mut AppState, message: ChatMessage) {
    if !message.replace_key.is_empty() {
        if let Some(existing) = app
            .transcript
            .iter_mut()
            .find(|item| item.replace_key == message.replace_key)
        {
            *existing = message;
            return;
        }
    }
    app.transcript.push(message);
    if app.stick_to_bottom {
        app.scroll_offset = 0;
        app.unseen_message_count = 0;
    } else {
        app.unseen_message_count = app.unseen_message_count.saturating_add(1);
    }
}

fn result_message(results: &Value) -> ChatMessage {
    let mut lines = Vec::new();
    for row in result_rows(results).into_iter().take(6) {
        lines.push(format!("{} | {} | {}", row[0], row[1], row[3]));
    }
    ChatMessage {
        role: "system".to_string(),
        text: lines.join("\n"),
        item_type: "result".to_string(),
        status: str_value(results, "run_status", ""),
        replace_key: "latest_results".to_string(),
    }
}

fn run_state_message(payload: &Value) -> ChatMessage {
    let action_units = payload
        .get("action_units")
        .and_then(Value::as_array)
        .map(|items| {
            items
                .iter()
                .filter_map(Value::as_str)
                .collect::<Vec<_>>()
                .join(", ")
        })
        .filter(|value| !value.is_empty())
        .unwrap_or_else(|| "none".to_string());
    let mut lines = vec![
        format!("Stage: {}", str_value(payload, "stage", "unknown")),
        format!(
            "Plan: {} | Audit: {}",
            str_value(payload, "plan_status", "unknown"),
            str_value(payload, "audit_status", "unknown")
        ),
        format!("ActionUnits: {action_units}"),
        format!(
            "Outputs: {}",
            str_value(payload, "planned_outputs", "planning only")
        ),
        format!(
            "Results: {}",
            str_value(payload, "user_results", "none yet")
        ),
        format!("Execution: {}", str_value(payload, "execution", "not run")),
    ];
    for key in ["context_tools", "toolchain", "questions"] {
        let value = str_value(payload, key, "");
        if !value.is_empty() {
            lines.push(format!("{}: {}", key.replace('_', " "), value));
        }
    }
    ChatMessage {
        role: "run state".to_string(),
        text: lines.join("\n"),
        item_type: "notice".to_string(),
        status: str_value(payload, "stage", ""),
        replace_key: "run_state".to_string(),
    }
}

fn apply_snapshot(app: &mut AppState, payload: &Value) {
    app.session_name = payload["session"]["name"]
        .as_str()
        .unwrap_or("gfa-agent TUI session")
        .to_string();
    app.session_id = payload["session"]["session_id"]
        .as_str()
        .unwrap_or("")
        .to_string();
    app.selected_run_id = payload
        .get("selected_run_id")
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_string();
    app.active_agent_mode = str_value(payload, "active_agent_mode", "analysis");
    app.model = str_value(payload, "active_model_profile_id", "");
    app.ai_review = str_value(payload, "ai_review_mode", "off");
    app.skillenv = str_value(payload, "skillenv_permission", "plan-only");
    app.output_root = str_value(payload, "output_root", "");
    app.running = payload
        .get("running")
        .and_then(Value::as_bool)
        .unwrap_or(false);
    app.planbox = payload.get("planbox").cloned().unwrap_or(Value::Null);
    app.plan_detail = payload.get("plan_display").cloned().unwrap_or(Value::Null);
    app.results = payload
        .get("results_summary")
        .cloned()
        .unwrap_or(Value::Null);
    app.tools = payload.get("tool_status").cloned().unwrap_or(Value::Null);
    app.pending_permissions = payload
        .get("pending_permissions")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    app.queued_count = payload
        .get("queued_inputs")
        .and_then(Value::as_array)
        .map(|items| items.len())
        .unwrap_or(0);
    app.no_final_catalog = str_value(
        payload,
        "no_final_catalog_statement",
        "No HumanReviewRecord: candidate / AI-reviewed outputs only.",
    );
}

fn handle_key(app: &mut AppState, bridge: &mut BridgeProcess, key: KeyEvent) -> io::Result<()> {
    if key.modifiers.contains(KeyModifiers::CONTROL) && key.code == KeyCode::Char('c') {
        if app.running {
            bridge.send("cancel_current_turn", json!({}))?;
        } else {
            app.should_quit = true;
        }
        return Ok(());
    }
    if key.modifiers.contains(KeyModifiers::CONTROL) && key.code == KeyCode::Char('p') {
        bridge.send("query_command_palette", json!({ "query": "" }))?;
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
        KeyCode::Char(ch) => {
            insert_char(app, ch);
        }
        KeyCode::Backspace => {
            backspace(app);
        }
        KeyCode::Left => {
            app.input_cursor = app.input_cursor.saturating_sub(1);
        }
        KeyCode::Right => {
            app.input_cursor = (app.input_cursor + 1).min(app.input.chars().count());
        }
        KeyCode::Tab if app.input.starts_with('/') => {
            bridge.send("query_command_palette", json!({ "query": app.input }))?;
        }
        KeyCode::Enter => submit_composer(app, bridge)?,
        KeyCode::PageUp => scroll_transcript(app, 8),
        KeyCode::PageDown => scroll_transcript_down(app, 8),
        KeyCode::Home => {
            app.scroll_offset = u16::MAX / 2;
            app.stick_to_bottom = false;
        }
        KeyCode::End => follow_bottom(app),
        KeyCode::Esc => {
            app.input.clear();
            app.input_cursor = 0;
        }
        _ => {}
    }
    Ok(())
}

fn submit_composer(app: &mut AppState, bridge: &mut BridgeProcess) -> io::Result<()> {
    let message = app.input.trim().to_string();
    if message.is_empty() {
        return Ok(());
    }
    app.input.clear();
    app.input_cursor = 0;
    follow_bottom(app);
    bridge.send("submit_user_turn", json!({ "message": message }))
}

fn handle_palette_key(
    app: &mut AppState,
    bridge: &mut BridgeProcess,
    key: KeyEvent,
) -> io::Result<()> {
    match key.code {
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
                dispatch_palette_candidate(app, bridge, &candidate)?;
            }
            app.overlay = Overlay::None;
        }
        KeyCode::Tab => {
            if let Some(candidate) = app.palette_candidates.get(app.selected).cloned() {
                apply_candidate_insert(app, &candidate)?;
            }
        }
        KeyCode::Char(ch) => {
            insert_char(app, ch);
            bridge.send("query_command_palette", json!({ "query": app.input }))?;
        }
        KeyCode::Backspace => {
            backspace(app);
            bridge.send("query_command_palette", json!({ "query": app.input }))?;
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
                app.input.clear();
                app.input_cursor = 0;
                follow_bottom(app);
                return bridge.send("submit_user_turn", json!({ "message": message }));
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
            bridge.send("submit_user_turn", json!({ "message": "/model list" }))
        }
        "select_model" => {
            app.overlay = Overlay::None;
            app.input = "/model select ".to_string();
            app.input_cursor = app.input.chars().count();
            Ok(())
        }
        "validate_model_profile" => {
            app.overlay = Overlay::None;
            app.input = "/model validate ".to_string();
            app.input_cursor = app.input.chars().count();
            Ok(())
        }
        "add_model_profile" | "edit_model_profile" => {
            app.overlay = Overlay::Settings;
            bridge.send("refresh_state", json!({}))
        }
        "set_skillenv_permission"
        | "list_skillenv_environments"
        | "select_skillenv_environment"
        | "set_skill_runtime_environment" => {
            app.overlay = Overlay::SkillEnv;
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
        _ if !name.is_empty() => {
            bridge.send("submit_user_turn", json!({ "message": format!("/{name}") }))
        }
        _ => Ok(()),
    }
}

fn apply_candidate_insert(app: &mut AppState, candidate: &Value) -> io::Result<()> {
    let insert = candidate
        .get("insert_text")
        .and_then(Value::as_str)
        .or_else(|| candidate.get("usage").and_then(Value::as_str))
        .unwrap_or("");
    if !insert.is_empty() {
        app.input = insert.to_string();
        app.input_cursor = app.input.chars().count();
    }
    app.overlay = Overlay::None;
    Ok(())
}

fn insert_char(app: &mut AppState, ch: char) {
    let byte_index = char_to_byte_index(&app.input, app.input_cursor);
    app.input.insert(byte_index, ch);
    app.input_cursor += 1;
}

fn backspace(app: &mut AppState) {
    if app.input_cursor == 0 {
        return;
    }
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

fn handle_mouse(app: &mut AppState, kind: MouseEventKind) {
    match kind {
        MouseEventKind::ScrollUp => scroll_transcript(app, 3),
        MouseEventKind::ScrollDown => scroll_transcript_down(app, 3),
        _ => {}
    }
}

fn scroll_transcript(app: &mut AppState, amount: u16) {
    app.scroll_offset = app.scroll_offset.saturating_add(amount);
    app.stick_to_bottom = false;
}

fn scroll_transcript_down(app: &mut AppState, amount: u16) {
    app.scroll_offset = app.scroll_offset.saturating_sub(amount);
    if app.scroll_offset == 0 {
        follow_bottom(app);
    }
}

fn follow_bottom(app: &mut AppState) {
    app.scroll_offset = 0;
    app.stick_to_bottom = true;
    app.unseen_message_count = 0;
}

fn draw_app(frame: &mut Frame, app: &AppState) {
    let size = frame.size();
    let plan_height = planbox_height(app).min(7);
    let layout = Layout::default()
        .direction(Direction::Vertical)
        .constraints([
            Constraint::Length(1),
            Constraint::Min(8),
            Constraint::Length(plan_height),
            Constraint::Length(3),
            Constraint::Length(1),
        ])
        .split(size);
    draw_status(frame, layout[0], app);
    draw_transcript(frame, layout[1], app);
    draw_planbox(frame, layout[2], app);
    draw_composer(frame, layout[3], app);
    draw_footer(frame, layout[4], app);
    match app.overlay {
        Overlay::None => {}
        Overlay::CommandPalette => draw_command_palette(frame, centered_rect(74, 60, size), app),
        Overlay::Results => draw_results(frame, centered_rect(82, 78, size), app),
        Overlay::PlanDetail => draw_plan_detail(frame, centered_rect(86, 78, size), app),
        Overlay::Settings => draw_settings(frame, centered_rect(78, 68, size), app),
        Overlay::SkillEnv => draw_skillenv(frame, centered_rect(82, 72, size), app),
        Overlay::Tools => draw_tools(frame, centered_rect(86, 78, size), app),
        Overlay::Audit => draw_audit(frame, centered_rect(76, 62, size), app),
        Overlay::Sessions => draw_simple_overlay(
            frame,
            centered_rect(76, 62, size),
            "Sessions",
            &app.settings_message,
        ),
        Overlay::Runs => draw_simple_overlay(
            frame,
            centered_rect(76, 62, size),
            "Runs",
            &app.settings_message,
        ),
    }
}

fn draw_status(frame: &mut Frame, area: Rect, app: &AppState) {
    let status = if app.running { "running" } else { "idle" };
    let run = if app.selected_run_id.is_empty() {
        "no run"
    } else {
        app.selected_run_id.as_str()
    };
    let line = Line::from(vec![
        Span::styled(
            " oggi agents ",
            Style::default()
                .fg(Color::Black)
                .bg(Color::Blue)
                .add_modifier(Modifier::BOLD),
        ),
        Span::raw(format!(
            " {} | run: {} | model: {} | {} ",
            app.session_name, run, app.model, status
        )),
    ]);
    frame.render_widget(
        Paragraph::new(line).style(Style::default().bg(Color::DarkGray)),
        area,
    );
}

fn draw_transcript(frame: &mut Frame, area: Rect, app: &AppState) {
    let mut lines: Vec<Line> = Vec::new();
    if app.transcript.is_empty() {
        lines.push(Line::from(Span::styled(
            "Start with a natural-language request. Use /commands or Ctrl+P for the command palette.",
            Style::default().fg(Color::Gray),
        )));
    }
    for message in &app.transcript {
        push_message_cell(&mut lines, message);
    }
    if !app.transient_progress.is_empty() {
        push_message_cell(
            &mut lines,
            &ChatMessage {
                role: "progress".to_string(),
                text: app.transient_progress.clone(),
                item_type: "progress".to_string(),
                status: "running".to_string(),
                replace_key: "transient_progress".to_string(),
            },
        );
    }
    let viewport = area.height.saturating_sub(2) as usize;
    let total = lines.len();
    let max_scroll = total.saturating_sub(viewport);
    let scroll = (app.scroll_offset as usize).min(max_scroll);
    let end = total.saturating_sub(scroll);
    let start = end.saturating_sub(viewport);
    let visible = if total > viewport {
        lines[start..end].to_vec()
    } else {
        lines
    };
    let title = if app.unseen_message_count > 0 && !app.stick_to_bottom {
        format!(
            "Chat - {} new messages, End to follow",
            app.unseen_message_count
        )
    } else if app.scroll_offset > 0 {
        "Chat - history scroll, End to bottom".to_string()
    } else {
        "Chat".to_string()
    };
    frame.render_widget(
        Paragraph::new(visible)
            .block(Block::default().title(title).borders(Borders::ALL))
            .wrap(Wrap { trim: false }),
        area,
    );
}

fn push_message_cell(lines: &mut Vec<Line>, message: &ChatMessage) {
    let color = match message.item_type.as_str() {
        "error" => Color::Red,
        "progress" => Color::Yellow,
        "result" => Color::Magenta,
        "permission" => Color::Yellow,
        "notice" => Color::Blue,
        _ => role_color(&message.role),
    };
    let status = if message.status.is_empty() {
        String::new()
    } else {
        format!(" [{}]", message.status)
    };
    lines.push(Line::from(vec![
        Span::styled("▌ ", Style::default().fg(color)),
        Span::styled(
            format!("{}{}", message.role, status),
            Style::default().fg(color).add_modifier(Modifier::BOLD),
        ),
    ]));
    for body_line in message.text.lines() {
        lines.push(Line::from(vec![
            Span::styled("  ", Style::default().fg(color)),
            Span::raw(body_line.to_string()),
        ]));
    }
    lines.push(Line::from(""));
}

fn draw_planbox(frame: &mut Frame, area: Rect, app: &AppState) {
    let mut lines = Vec::new();
    for item in planbox_items(&app.planbox)
        .into_iter()
        .take(area.height.saturating_sub(2) as usize)
    {
        let status = match item.2.as_str() {
            "running" => "[running]",
            "done" => "[done]",
            _ => "[ ]",
        };
        let detail = if item.3.is_empty() {
            String::new()
        } else {
            format!(" - {}", item.3)
        };
        lines.push(Line::from(vec![
            Span::styled(format!("{status} "), status_style(&item.2)),
            Span::raw(format!("{}. {}{}", item.0, item.1, detail)),
        ]));
    }
    if lines.is_empty() {
        lines.push(Line::from(Span::styled(
            "No registered plan yet. Ask for an analysis plan or run a recipe.",
            Style::default().fg(Color::Gray),
        )));
    }
    frame.render_widget(
        Paragraph::new(lines)
            .block(Block::default().title("PlanBox").borders(Borders::ALL))
            .wrap(Wrap { trim: true }),
        area,
    );
}

fn draw_composer(frame: &mut Frame, area: Rect, app: &AppState) {
    let queued = if app.queued_count > 0 {
        format!(" | queued: {}", app.queued_count)
    } else {
        String::new()
    };
    let text = if app.input.is_empty() {
        "Type message or /command".to_string()
    } else {
        render_input_with_cursor(app)
    };
    frame.render_widget(
        Paragraph::new(text)
            .style(if app.input.is_empty() {
                Style::default().fg(Color::Gray)
            } else {
                Style::default()
            })
            .block(
                Block::default()
                    .title(format!("Composer{queued}"))
                    .borders(Borders::ALL),
            ),
        area,
    );
}

fn render_input_with_cursor(app: &AppState) -> String {
    let mut rendered = String::new();
    for (index, ch) in app.input.chars().enumerate() {
        if index == app.input_cursor {
            rendered.push('▌');
        }
        rendered.push(ch);
    }
    if app.input_cursor >= app.input.chars().count() {
        rendered.push('▌');
    }
    rendered
}

fn draw_footer(frame: &mut Frame, area: Rect, app: &AppState) {
    let footer = format!(
        " /commands or Ctrl+P palette  /plan /results /run /help  mode:{}  Ctrl-C {}  | {}",
        app.active_agent_mode,
        if app.running {
            "soft interrupt"
        } else {
            "quit"
        },
        app.no_final_catalog
    );
    frame.render_widget(
        Paragraph::new(footer).style(Style::default().fg(Color::Gray)),
        area,
    );
}

fn draw_command_palette(frame: &mut Frame, area: Rect, app: &AppState) {
    frame.render_widget(Clear, area);
    let items: Vec<ListItem> = app
        .palette_candidates
        .iter()
        .enumerate()
        .map(|(index, candidate)| {
            let marker = if index == app.selected { "> " } else { "  " };
            let name = candidate
                .get("display_name")
                .and_then(Value::as_str)
                .unwrap_or("");
            let usage = candidate.get("usage").and_then(Value::as_str).unwrap_or("");
            let desc = candidate
                .get("description")
                .and_then(Value::as_str)
                .unwrap_or("");
            let category = candidate
                .get("category")
                .and_then(Value::as_str)
                .unwrap_or("");
            let action = candidate
                .get("action_on_enter")
                .and_then(Value::as_str)
                .unwrap_or("");
            let hint = candidate
                .get("argument_hint")
                .and_then(Value::as_str)
                .unwrap_or("");
            ListItem::new(vec![
                Line::from(vec![
                    Span::styled(marker, Style::default().fg(Color::Yellow)),
                    Span::styled(name, Style::default().add_modifier(Modifier::BOLD)),
                    Span::styled(format!("  {category}"), Style::default().fg(Color::Blue)),
                    Span::raw(format!("  {usage}")),
                    Span::styled(format!("  {action}"), Style::default().fg(Color::Yellow)),
                ]),
                Line::from(Span::styled(
                    format!("   {desc}"),
                    Style::default().fg(Color::Gray),
                )),
                if hint.is_empty() {
                    Line::from("")
                } else {
                    Line::from(Span::styled(
                        format!("   hint: {hint}"),
                        Style::default().fg(Color::DarkGray),
                    ))
                },
            ])
        })
        .collect();
    frame.render_widget(
        List::new(items)
            .block(
                Block::default()
                    .title("Command Palette")
                    .borders(Borders::ALL),
            )
            .style(Style::default().bg(Color::Black)),
        area,
    );
}

fn draw_results(frame: &mut Frame, area: Rect, app: &AppState) {
    frame.render_widget(Clear, area);
    let rows = result_rows(&app.results);
    let table = Table::new(
        rows.into_iter()
            .map(|row| Row::new(row.into_iter().map(Cell::from))),
        [
            Constraint::Length(18),
            Constraint::Length(22),
            Constraint::Length(18),
            Constraint::Min(28),
            Constraint::Min(20),
        ],
    )
    .header(
        Row::new(["group", "artifact_id", "role", "path", "open hint"])
            .style(Style::default().fg(Color::Yellow)),
    )
    .block(Block::default().title("Results").borders(Borders::ALL));
    frame.render_widget(table, area);
}

fn draw_plan_detail(frame: &mut Frame, area: Rect, app: &AppState) {
    frame.render_widget(Clear, area);
    let mut lines = Vec::new();
    lines.push(Line::from(Span::styled(
        "ASCII DAG / ActionUnit status",
        Style::default().fg(Color::Yellow),
    )));
    for (index, item) in plan_detail_rows(&app.plan_detail).iter().enumerate() {
        let branch = if index == 0 { "start" } else { "  |" };
        lines.push(Line::from(format!("{branch} -> {}", item)));
    }
    if lines.len() == 1 {
        lines.push(Line::from("No plan detail available yet."));
    }
    frame.render_widget(
        Paragraph::new(lines)
            .block(Block::default().title("Plan Detail").borders(Borders::ALL))
            .wrap(Wrap { trim: false }),
        area,
    );
}

fn draw_settings(frame: &mut Frame, area: Rect, app: &AppState) {
    let settings_detail = settings_detail_lines(&app.settings_payload);
    let body = format!(
        "Model: {}\nAI review: {}\nOutput root: {}\n\n{}\n{}\nUse /model, /review, /output-dir, /skillenv from the command palette.",
        app.model, app.ai_review, app.output_root, app.settings_message, settings_detail
    );
    draw_simple_overlay(frame, area, "Settings", &body);
}

fn draw_skillenv(frame: &mut Frame, area: Rect, app: &AppState) {
    let body = format!(
        "SkillEnv permission: {}\n\nPending permissions: {}\n\nUse /skillenv allow manual|plan-only|trusted|full.\nFull still means registered SkillEnv tools only.",
        app.skillenv,
        app.pending_permissions.len()
    );
    draw_simple_overlay(frame, area, "SkillEnv", &body);
}

fn draw_tools(frame: &mut Frame, area: Rect, app: &AppState) {
    frame.render_widget(Clear, area);
    let rows: Vec<Row> = app
        .tools
        .get("tools")
        .and_then(Value::as_array)
        .unwrap_or(&Vec::new())
        .iter()
        .take(30)
        .map(|tool| {
            Row::new([
                str_value(tool, "tool_id", ""),
                str_value(tool, "status", ""),
                str_value(tool, "resolved_environment_id", ""),
                str_value(tool, "missing_reason", ""),
            ])
        })
        .collect();
    let table = Table::new(
        rows,
        [
            Constraint::Length(24),
            Constraint::Length(12),
            Constraint::Length(22),
            Constraint::Min(20),
        ],
    )
    .header(
        Row::new(["tool", "status", "conda/env", "missing reason"])
            .style(Style::default().fg(Color::Yellow)),
    )
    .block(Block::default().title("Tools").borders(Borders::ALL));
    frame.render_widget(table, area);
}

fn draw_audit(frame: &mut Frame, area: Rect, app: &AppState) {
    draw_simple_overlay(frame, area, "Audit", &app.no_final_catalog);
}

fn draw_simple_overlay(frame: &mut Frame, area: Rect, title: &str, body: &str) {
    frame.render_widget(Clear, area);
    frame.render_widget(
        Paragraph::new(body.to_string())
            .block(Block::default().title(title).borders(Borders::ALL))
            .wrap(Wrap { trim: false }),
        area,
    );
}

fn centered_rect(percent_x: u16, percent_y: u16, rect: Rect) -> Rect {
    let popup_layout = Layout::default()
        .direction(Direction::Vertical)
        .constraints([
            Constraint::Percentage((100 - percent_y) / 2),
            Constraint::Percentage(percent_y),
            Constraint::Percentage((100 - percent_y) / 2),
        ])
        .split(rect);
    Layout::default()
        .direction(Direction::Horizontal)
        .constraints([
            Constraint::Percentage((100 - percent_x) / 2),
            Constraint::Percentage(percent_x),
            Constraint::Percentage((100 - percent_x) / 2),
        ])
        .split(popup_layout[1])[1]
}

fn planbox_height(app: &AppState) -> u16 {
    let count = planbox_items(&app.planbox).len() as u16;
    (count + 2).clamp(3, 7)
}

fn planbox_items(value: &Value) -> Vec<(usize, String, String, String)> {
    value
        .get("items")
        .and_then(Value::as_array)
        .unwrap_or(&Vec::new())
        .iter()
        .map(|item| {
            (
                item.get("ordinal").and_then(Value::as_u64).unwrap_or(0) as usize,
                str_value(
                    item,
                    "label",
                    str_value(item, "action_unit_id", "").as_str(),
                ),
                str_value(item, "status", "blank"),
                str_value(item, "detail", ""),
            )
        })
        .collect()
}

fn result_rows(value: &Value) -> Vec<Vec<String>> {
    let mut rows = Vec::new();
    if let Some(groups) = value.get("groups").and_then(Value::as_array) {
        for group in groups {
            let group_name = str_value(
                group,
                "display_name",
                str_value(group, "group_id", "").as_str(),
            );
            if let Some(artifacts) = group.get("artifacts").and_then(Value::as_array) {
                for artifact in artifacts {
                    rows.push(vec![
                        group_name.clone(),
                        str_value(artifact, "artifact_id", ""),
                        str_value(artifact, "role", ""),
                        str_value(artifact, "path", ""),
                        str_value(artifact, "open_hint", ""),
                    ]);
                }
            }
        }
    }
    if rows.is_empty() {
        rows.push(vec![
            "summary".to_string(),
            "".to_string(),
            "".to_string(),
            str_value(value, "message", "No results available."),
            "".to_string(),
        ]);
    }
    rows
}

fn plan_detail_rows(value: &Value) -> Vec<String> {
    let items = value
        .get("items")
        .and_then(Value::as_array)
        .unwrap_or(&Vec::new())
        .clone();
    items
        .iter()
        .map(|item| {
            format!(
                "{} [{} / {}] {}",
                str_value(item, "action_unit_id", ""),
                str_value(item, "registration_state", ""),
                str_value(item, "execution_support", ""),
                str_value(item, "blocked_reason", "")
            )
        })
        .collect()
}

fn role_color(role: &str) -> Color {
    match role {
        "user" => Color::Cyan,
        "agent" | "assistant" => Color::Green,
        "system" => Color::Yellow,
        _ => Color::White,
    }
}

fn status_style(status: &str) -> Style {
    match status {
        "running" => Style::default()
            .fg(Color::Yellow)
            .add_modifier(Modifier::BOLD),
        "done" => Style::default().fg(Color::Green),
        _ => Style::default().fg(Color::Gray),
    }
}

fn setting_message(value: &Value) -> String {
    let mut text = String::new();
    if let Some(title) = value.get("title").and_then(Value::as_str) {
        text.push_str(title);
    }
    if let Some(message) = value.get("message").and_then(Value::as_str) {
        if !text.is_empty() {
            text.push_str("\n");
        }
        text.push_str(message);
    }
    let detail = settings_detail_lines(value);
    if !detail.is_empty() {
        if !text.is_empty() {
            text.push_str("\n");
        }
        text.push_str(&detail);
    }
    if text.is_empty() {
        value.to_string()
    } else {
        text
    }
}

fn settings_detail_lines(value: &Value) -> String {
    if let Some(models) = value
        .get("payload")
        .and_then(|payload| payload.get("models"))
        .and_then(Value::as_array)
    {
        let mut lines = vec!["\nModels:".to_string()];
        for model in models {
            lines.push(format!(
                "- {} | {} | {} | status={} | selectable={} | {}",
                str_value(model, "profile_id", ""),
                str_value(model, "provider", ""),
                str_value(model, "model", ""),
                str_value(model, "status", "not_validated"),
                model
                    .get("selectable")
                    .and_then(Value::as_bool)
                    .unwrap_or(false),
                str_value(model, "detail", "")
            ));
        }
        return lines.join("\n") + "\n";
    }
    if let Some(validation) = value
        .get("payload")
        .and_then(|payload| payload.get("validation"))
    {
        return format!(
            "\nValidation: {} | status={} | connectivity={} | {}\n",
            str_value(validation, "profile_id", ""),
            str_value(validation, "status", ""),
            str_value(validation, "connectivity_status", ""),
            str_value(validation, "detail", "")
        );
    }
    String::new()
}

fn str_value(value: &Value, key: &str, default: &str) -> String {
    value
        .get(key)
        .and_then(Value::as_str)
        .unwrap_or(default)
        .to_string()
}

#[cfg(test)]
mod tests {
    use super::*;
    use ratatui::backend::TestBackend;

    #[test]
    fn serializes_tui_command() {
        let command = TuiCommand {
            command_type: "refresh_state",
            payload: json!({}),
        };
        let rendered = serde_json::to_string(&command).unwrap();
        assert!(rendered.contains("refresh_state"));
    }

    #[test]
    fn renders_main_screen_with_running_planbox() {
        let backend = TestBackend::new(100, 30);
        let mut terminal = Terminal::new(backend).unwrap();
        let mut app = AppState::default();
        app.planbox = json!({
            "items": [
                {"ordinal": 1, "label": "Input QC", "status": "done", "detail": ""},
                {"ordinal": 2, "label": "Tree", "status": "running", "detail": "FastTree"}
            ]
        });
        terminal.draw(|frame| draw_app(frame, &app)).unwrap();
        let buffer = format!("{:?}", terminal.backend().buffer());
        assert!(buffer.contains("[running]"));
        assert!(buffer.contains("[done]"));
        assert!(buffer.contains("/commands"));
        assert!(!buffer.contains("F1"));
    }

    #[test]
    fn empty_transcript_points_to_slash_and_ctrl_p_not_function_keys() {
        let backend = TestBackend::new(120, 20);
        let mut terminal = Terminal::new(backend).unwrap();
        let app = AppState::default();

        terminal.draw(|frame| draw_app(frame, &app)).unwrap();

        let buffer = format!("{:?}", terminal.backend().buffer());
        assert!(buffer.contains("/commands"));
        assert!(buffer.contains("Ctrl+P"));
        assert!(!buffer.contains("F1"));
        assert!(!buffer.contains("F2"));
        assert!(!buffer.contains("F3"));
        assert!(!buffer.contains("F4"));
    }

    #[test]
    fn renders_command_palette_candidates() {
        let backend = TestBackend::new(100, 30);
        let mut terminal = Terminal::new(backend).unwrap();
        let mut app = AppState::default();
        app.overlay = Overlay::CommandPalette;
        app.palette_candidates = vec![json!({
            "display_name": "Model settings",
            "usage": "/model list",
            "description": "List models",
            "command_kind": "list_models"
        })];
        terminal.draw(|frame| draw_app(frame, &app)).unwrap();
        let buffer = format!("{:?}", terminal.backend().buffer());
        assert!(buffer.contains("Model settings"));
    }

    #[test]
    fn renders_model_list_in_settings_message() {
        let value = json!({
            "title": "Available models",
            "message": "1 validated model(s) are ready to use.",
            "payload": {
                "models": [{
                    "profile_id": "deterministic_local",
                    "provider": "deterministic",
                    "model": "policy_rules",
                    "status": "validated",
                    "selectable": true,
                    "detail": "model probe returned a valid response"
                }]
            }
        });

        let message = setting_message(&value);

        assert!(message.contains("Available models"));
        assert!(message.contains("deterministic_local"));
        assert!(message.contains("policy_rules"));
    }

    #[test]
    fn tab_completion_inserts_selected_command_text() {
        let mut app = AppState::default();
        app.input = "/mod".to_string();
        app.input_cursor = app.input.len();
        app.palette_candidates = vec![json!({
            "display_name": "Model settings",
            "usage": "/model list",
            "description": "List models",
            "command_kind": "list_models",
            "action_on_enter": "insert",
            "insert_text": "/model "
        })];

        let candidate = app.palette_candidates[0].clone();
        apply_candidate_insert(&mut app, &candidate).unwrap();

        assert_eq!(app.input, "/model ");
        assert_eq!(app.input_cursor, 7);
    }

    #[test]
    fn transcript_scroll_keeps_unseen_message_count_until_follow_bottom() {
        let mut app = AppState {
            stick_to_bottom: true,
            ..AppState::default()
        };
        scroll_transcript(&mut app, 3);
        append_transcript(
            &mut app,
            ChatMessage {
                role: "agent".to_string(),
                text: "new output".to_string(),
                item_type: "message".to_string(),
                status: "".to_string(),
                replace_key: "".to_string(),
            },
        );

        assert!(!app.stick_to_bottom);
        assert_eq!(app.unseen_message_count, 1);
        follow_bottom(&mut app);
        assert!(app.stick_to_bottom);
        assert_eq!(app.unseen_message_count, 0);
    }

    #[test]
    fn renders_results_without_raw_json_dump() {
        let backend = TestBackend::new(120, 30);
        let mut terminal = Terminal::new(backend).unwrap();
        let mut app = AppState::default();
        app.overlay = Overlay::Results;
        app.results = json!({
            "groups": [{
                "group_id": "reports",
                "display_name": "Reports",
                "artifacts": [{
                    "artifact_id": "art_1",
                    "role": "report",
                    "path": "results/reports/report.md",
                    "open_hint": "less results/reports/report.md"
                }]
            }]
        });
        terminal.draw(|frame| draw_app(frame, &app)).unwrap();
        let buffer = format!("{:?}", terminal.backend().buffer());
        assert!(buffer.contains("art_1"));
        assert!(buffer.contains("report.md"));
    }

    #[test]
    fn run_state_event_replaces_compact_status_cell() {
        let mut app = AppState::default();
        apply_event(
            &mut app,
            TuiEvent {
                event_type: "run_state_update".to_string(),
                payload: json!({
                    "stage": "planning",
                    "plan_status": "draft",
                    "audit_status": "pass",
                    "action_units": [],
                    "planned_outputs": "/tmp/gfa/planning",
                    "user_results": "/tmp/gfa/planning/results",
                    "execution": "not run",
                    "context_tools": "data_profile=completed; environment_history=1",
                    "toolchain": "no tool requirements for current plan"
                }),
            },
        );
        apply_event(
            &mut app,
            TuiEvent {
                event_type: "run_state_update".to_string(),
                payload: json!({
                    "stage": "execution",
                    "plan_status": "approved",
                    "audit_status": "pass",
                    "action_units": ["sequence_input_qc"],
                    "planned_outputs": "/tmp/gfa/run",
                    "user_results": "/tmp/gfa/run/results",
                    "execution": "completed"
                }),
            },
        );

        assert_eq!(app.transcript.len(), 1);
        assert_eq!(app.transcript[0].replace_key, "run_state");
        assert!(app.transcript[0].text.contains("Stage: execution"));
        assert!(app.transcript[0].text.contains("ActionUnits: sequence_input_qc"));
    }
}
