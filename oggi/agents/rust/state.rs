use crate::bridge::TuiEvent;
use serde_json::Value;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Overlay {
    None,
    CommandPalette,
    Sessions,
    Runs,
    Results,
    PlanDetail,
    Settings,
    Tools,
    Audit,
}

impl Default for Overlay {
    fn default() -> Self {
        Overlay::None
    }
}

#[derive(Debug, Clone)]
pub(crate) struct ChatMessage {
    pub(crate) turn_id: u64,
    pub(crate) role: String,
    pub(crate) text: String,
    pub(crate) item_type: String,
    pub(crate) status: String,
    pub(crate) replace_key: String,
}

#[derive(Default)]
pub(crate) struct InputHistory {
    entries: Vec<String>,
    position: Option<usize>,
    draft: (String, usize),
}

impl InputHistory {
    pub fn record(&mut self, message: String) {
        if message.split_whitespace().next() == Some("/api") {
            self.reset_navigation();
            return;
        }
        if self.entries.len() == 100 {
            self.entries.remove(0);
        }
        self.entries.push(message);
        self.reset_navigation();
    }

    pub fn reset_navigation(&mut self) {
        self.position = None;
        self.draft = Default::default();
    }

    pub fn recall(&mut self, older: bool, input: &mut String, cursor: &mut usize) -> bool {
        if self.entries.is_empty() {
            return false;
        }
        let index = match (self.position, older) {
            (None, false) => return false,
            (None, true) => {
                self.draft = (std::mem::take(input), *cursor);
                self.entries.len() - 1
            }
            (Some(i), true) => i.saturating_sub(1),
            (Some(i), false) if i + 1 == self.entries.len() => {
                (*input, *cursor) = std::mem::take(&mut self.draft);
                self.position = None;
                return true;
            }
            (Some(i), false) => i + 1,
        };
        self.position = Some(index);
        input.clone_from(&self.entries[index]);
        *cursor = input.chars().count();
        true
    }

    pub fn next_command(&self) -> Option<&str> {
        let last = self.entries.last()?;
        if !last.starts_with('/') || self.position.is_some() {
            return None;
        }
        let mut counts = std::collections::BTreeMap::new();
        let mut observations = 0;
        for pair in self.entries.windows(2).filter(|pair| &pair[0] == last) {
            observations += 1;
            let next = pair[1].as_str();
            if next.starts_with('/') && !next.contains('\n') {
                *counts.entry(next).or_insert(0) += 1;
            }
        }
        counts
            .into_iter()
            .find(|(_, n)| *n >= 2 && *n * 2 > observations)
            .map(|(command, _)| command)
    }
}

#[derive(Default)]
pub(crate) struct AppState {
    pub(crate) workspace: std::path::PathBuf,
    pub(crate) home: std::path::PathBuf,
    pub(crate) folders: Option<crate::workspace::Picker>,
    pub(crate) chats: Option<crate::workspace::Chats>,
    pub(crate) cd_cache: crate::workspace::Completions,
    pub(crate) session_name: String,
    pub(crate) session_id: String,
    pub(crate) resuming_chat: bool,
    pub(crate) new_chat_notice: bool,
    pub(crate) selected_run_id: String,
    pub(crate) run_status: String,
    pub(crate) active_agent_mode: String,
    pub(crate) model: String,
    pub(crate) effort: String,
    pub(crate) plan_mode: bool,
    pub(crate) cache: Value,
    pub(crate) ai_review: String,
    pub(crate) output_root: String,
    pub(crate) no_final_catalog: String,
    pub(crate) running: bool,
    pub(crate) started: Option<std::time::Instant>,
    pub(crate) queued_count: usize,
    pub(crate) document: Option<crate::markdown::Document>,
    pub(crate) transcript: Vec<ChatMessage>,
    pub(crate) active_turn: u64,
    pub(crate) reveal: Option<crate::reveal::Reveal>,
    pub(crate) cancelled_turn: Option<u64>,
    pub(crate) reanchor_details: bool,
    pub(crate) activity_open: bool,
    pub(crate) planbox: Value,
    pub(crate) plan_detail: Value,
    pub(crate) results: Value,
    pub(crate) tools: Value,
    pub(crate) palette_candidates: Vec<Value>,
    pub(crate) settings_message: String,
    pub(crate) settings_payload: Value,
    pub(crate) commands: Vec<Value>,
    pub(crate) api: Option<crate::api::ApiForm>,
    pub(crate) input: String,
    pub(crate) input_cursor: usize,
    pub(crate) history: InputHistory,
    pub(crate) undo: std::collections::VecDeque<(String, usize)>,
    pub(crate) redo: Vec<(String, usize)>,
    pub(crate) overlay: Overlay,
    pub(crate) selected: usize,
    pub(crate) scroll_offset: u16,
    pub(crate) stick_to_bottom: bool,
    pub(crate) unseen_message_count: usize,
    pub(crate) should_quit: bool,
}

impl AppState {
    fn add_detail(&mut self, turn_id: u64, kind: &str, text: String) {
        if text.is_empty() {
            return;
        }
        let last = self
            .transcript
            .iter_mut()
            .rev()
            .find(|m| m.turn_id == turn_id);
        let tool_result = matches!(kind, "tool_ok" | "tool_warn" | "tool_error");
        if let Some(block) =
            last.filter(|m| m.item_type == kind || (tool_result && m.item_type == "tool"))
        {
            block.item_type = kind.into();
            if kind != "thinking" {
                block.text.push('\n');
            }
            block.text.push_str(&text);
            // Keep the tail of long provider streams without splitting a UTF-8 character.
            if block.text.len() > 65536 {
                let mut start = block.text.len() - 49152;
                while !block.text.is_char_boundary(start) {
                    start += 1;
                }
                block.text.replace_range(..start, "…\n");
            }
        } else {
            append_transcript(
                self,
                ChatMessage {
                    turn_id,
                    role: "agent".into(),
                    text,
                    item_type: kind.into(),
                    status: String::new(),
                    replace_key: String::new(),
                },
            );
        }
    }
    pub fn save_edit(&mut self) {
        if self.undo.len() == 64 {
            self.undo.pop_front();
        }
        self.undo.push_back((self.input.clone(), self.input_cursor));
        self.redo.clear();
    }

    pub fn restore_edit(&mut self, redo: bool) -> bool {
        let saved = if redo {
            self.redo.pop()
        } else {
            self.undo.pop_back()
        };
        let Some((text, cursor)) = saved else {
            return false;
        };
        let previous = (
            std::mem::replace(&mut self.input, text),
            std::mem::replace(&mut self.input_cursor, cursor),
        );
        if redo {
            self.undo.push_back(previous);
        } else {
            self.redo.push(previous);
        }
        true
    }

    pub fn suggested_command(&self) -> Option<&str> {
        if self.input.is_empty()
            && !self.running
            && self.scroll_offset == 0
            && self.overlay == Overlay::None
            && self.api.is_none()
            && self.document.is_none()
        {
            self.history.next_command()
        } else {
            None
        }
    }
}

pub(crate) fn apply_event(app: &mut AppState, event: TuiEvent) {
    let turn_id = event.payload["turn_id"].as_u64().unwrap_or(0);
    match event.event_type.as_str() {
        "workspace_open" => app.folders = Some(crate::workspace::Picker::new(&event.payload)),
        "chats_open" => app.chats = Some(crate::workspace::Chats::new(event.payload)),
        "workspace_close" => {
            app.folders = None;
            app.chats = None;
        }
        "api_open" => app.api = Some(crate::api::ApiForm::new(&event.payload)),
        "model_choices" => {
            if let Some(form) = &mut app.api {
                form.update_models(&event.payload);
            }
        }
        "api_saved" => app.api = None,
        "api_error" => {
            if let Some(form) = &mut app.api {
                form.saving = false;
                form.error = str_value(&event.payload, "message", "Could not save settings");
            }
        }
        "cache_usage" => app.cache = event.payload,
        "state_snapshot" => apply_snapshot(app, &event.payload),
        "planbox_update" => app.planbox = event.payload,
        "plan_detail_update" => {
            app.plan_detail = event.payload;
            app.overlay = Overlay::PlanDetail;
        }
        "markdown_document" => {
            app.document = Some(crate::markdown::Document::new(
                str_value(&event.payload, "title", ""),
                str_value(&event.payload, "text", ""),
            ));
        }
        "transcript_reset" => {
            app.reveal = None;
            // A follow-up typed while restoring still belongs to the next turn.
            if event.payload["conversation"] == true {
                app.new_chat_notice = event.payload["new_chat"] == true;
                app.resuming_chat = !app.new_chat_notice;
                app.folders = None;
                app.chats = None;
                app.history = InputHistory::default();
                app.undo.clear();
                app.redo.clear();
                app.transcript
                    .retain(|message| turn_id != 0 && message.turn_id > turn_id);
                app.unseen_message_count = 0;
            } else {
                app.transcript.retain(|message| message.turn_id >= turn_id);
            }
            app.scroll_offset = 0;
            app.stick_to_bottom = true;
        }
        "answer_delta" => app.answer_chunk(turn_id, event.payload["text"].as_str().unwrap_or("")),
        "transcript_delta" => {
            let item = &event.payload["item"];
            if event.payload["restored"] == true && item["role"] == "user" {
                app.history.record(str_value(item, "text", ""));
            }
            app.add_message(
                ChatMessage {
                    turn_id,
                    role: str_value(item, "role", "agent"),
                    text: str_value(item, "text", ""),
                    item_type: str_value(item, "item_type", "message"),
                    status: str_value(item, "status", ""),
                    replace_key: str_value(item, "replace_key", ""),
                },
                event.payload["restored"] == true,
            );
        }
        "thinking_delta" => {
            app.add_detail(turn_id, "thinking", str_value(&event.payload, "text", ""))
        }
        "execution_detail" => {
            append_transcript(app, execution_detail(&event.payload, turn_id));
        }
        "progress_delta" => {
            let text = event.payload["message"]
                .as_str()
                .or_else(|| event.payload["stage"].as_str())
                .unwrap_or("");
            let phase = event.payload["phase"].as_str().unwrap_or("activity");
            app.add_detail(turn_id, phase, text.to_string());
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
            let message = result_message(&app.results, turn_id);
            append_transcript(app, message);
            app.overlay = Overlay::Results;
        }
        "run_state_update" => {
            append_transcript(app, run_state_message(&event.payload, turn_id));
        }
        "settings_result" => {
            app.settings_message = setting_message(&event.payload);
            app.settings_payload = event.payload.clone();
            append_transcript(
                app,
                ChatMessage {
                    turn_id,
                    role: "system".to_string(),
                    text: app.settings_message.clone(),
                    item_type: "notice".to_string(),
                    status: str_value(&event.payload, "status", ""),
                    replace_key: "".to_string(),
                },
            );
        }
        "queued_input_update" => {
            app.queued_count = event.payload["count"].as_u64().unwrap_or(0) as usize;
        }
        "turn_started" => {
            app.reveal = None;
            app.cancelled_turn = None;
            app.running = true;
            app.started = Some(std::time::Instant::now());
            app.active_turn = turn_id;
        }
        "turn_completed" => {
            app.running = false;
            app.started = None;
            app.active_turn = 0;
        }
        "soft_interrupt_ack" => {
            app.cancelled_turn = Some(app.active_turn);
            app.reveal = None;
            app.add_detail(
                app.active_turn,
                "activity",
                str_value(&event.payload, "message", "Cancelling…"),
            );
        }
        "exit" => app.should_quit = true,
        "error" => {
            if turn_id == app.active_turn {
                app.reveal = None;
            }
            app.settings_message = format!(
                "Error: {}",
                str_value(&event.payload, "message", "unknown error")
            );
            append_transcript(
                app,
                ChatMessage {
                    turn_id,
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

pub(crate) fn append_transcript(app: &mut AppState, message: ChatMessage) -> usize {
    if !message.replace_key.is_empty() {
        if let Some(index) = app.transcript.iter().position(|item| {
            item.turn_id == message.turn_id && item.replace_key == message.replace_key
        }) {
            app.transcript[index] = message;
            return index;
        }
    }
    let position = if message.turn_id == 0 {
        app.transcript.len()
    } else {
        app.transcript
            .iter()
            .rposition(|m| m.turn_id == message.turn_id)
            .map_or(app.transcript.len(), |i| i + 1)
    };
    if let Some(r) = &mut app.reveal {
        if position <= r.index {
            r.index += 1;
        }
    }
    app.transcript.insert(position, message);
    if app.stick_to_bottom {
        app.scroll_offset = 0;
        app.unseen_message_count = 0;
    } else {
        app.unseen_message_count = app.unseen_message_count.saturating_add(1);
    }
    position
}

fn execution_detail(payload: &Value, turn_id: u64) -> ChatMessage {
    let id = str_value(payload, "id", "");
    let status = str_value(payload, "status", "running");
    let title = str_value(payload, "title", "Tool");
    let mut text = status.clone();
    if let Some(ms) = payload["elapsed_ms"].as_u64() {
        if ms < 1000 {
            text.push_str(&format!(" · {ms} ms"));
        } else {
            text.push_str(&format!(" · {:.2} s", ms as f64 / 1000.0));
        }
    }
    text.push_str(" · ");
    text.push_str(&title);
    for (field, label) in [("output", "Output"), ("error", "Error")] {
        if let Some(value) = payload[field].as_str().filter(|s| !s.is_empty()) {
            text.push_str(&format!("\n{label}:\n{}", value.trim_end()));
        }
    }
    // Never send escape sequences from captured subprocess output to the terminal.
    text.retain(|c| !c.is_control() || c == '\n' || c == '\t');
    ChatMessage {
        turn_id,
        role: "agent".into(),
        text,
        item_type: "execution".into(),
        status,
        replace_key: if id.is_empty() {
            String::new()
        } else {
            format!("execution:{id}")
        },
    }
}

fn result_message(results: &Value, turn_id: u64) -> ChatMessage {
    let mut lines = Vec::new();
    for row in result_rows(results).into_iter().take(6) {
        lines.push(format!("{} | {} | {}", row[0], row[1], row[3]));
    }
    ChatMessage {
        turn_id,
        role: "system".to_string(),
        text: lines.join("\n"),
        item_type: "result".to_string(),
        status: str_value(results, "run_status", ""),
        replace_key: "latest_results".to_string(),
    }
}

fn run_state_message(payload: &Value, turn_id: u64) -> ChatMessage {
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
        format!("Steps: {action_units}"),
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
        turn_id,
        role: "run state".to_string(),
        text: lines.join("\n"),
        item_type: "notice".to_string(),
        status: str_value(payload, "stage", ""),
        replace_key: "run_state".to_string(),
    }
}

fn apply_snapshot(app: &mut AppState, payload: &Value) {
    app.commands = payload["commands"].as_array().cloned().unwrap_or_default();
    app.workspace = str_value(&payload["session"], "workspace", "").into();
    app.home = str_value(&payload["session"], "home", "").into();
    app.session_name = payload["session"]["name"]
        .as_str()
        .unwrap_or("")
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
    app.run_status = str_value(payload, "run_status", "");
    app.active_agent_mode = str_value(payload, "active_agent_mode", "analysis");
    app.effort = str_value(payload, "thinking_effort", "");
    app.plan_mode = payload["plan_mode"].as_bool().unwrap_or(false);
    app.cache = payload["cache_usage"].clone();
    app.model = str_value(
        payload,
        "model_label",
        profile_display(&payload["active_model_profile_id"]),
    );
    app.ai_review = str_value(payload, "ai_review_mode", "off");
    app.output_root = str_value(payload, "output_root", "");
    app.running = payload
        .get("running")
        .and_then(Value::as_bool)
        .unwrap_or(app.running);
    app.planbox = payload.get("planbox").cloned().unwrap_or(Value::Null);
    app.plan_detail = payload.get("plan_display").cloned().unwrap_or(Value::Null);
    app.results = payload
        .get("results_summary")
        .cloned()
        .unwrap_or(Value::Null);
    app.tools = payload.get("tool_status").cloned().unwrap_or(Value::Null);
    if let Some(items) = payload.get("queued_inputs").and_then(Value::as_array) {
        app.queued_count = items.len();
    }
    app.no_final_catalog = str_value(payload, "no_final_catalog_statement", "oggi agents");
}

pub(crate) fn result_rows(value: &Value) -> Vec<Vec<String>> {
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

pub(crate) fn setting_message(value: &Value) -> String {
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
        "No settings details available.".to_string()
    } else {
        text
    }
}

fn profile_display(value: &Value) -> &str {
    let id = value.as_str().unwrap_or("");
    id.strip_prefix("api/pi:")
        .or_else(|| id.strip_prefix("pi:"))
        .unwrap_or(id)
}

pub(crate) fn settings_detail_lines(value: &Value) -> String {
    if let Some(models) = value
        .get("payload")
        .and_then(|payload| payload.get("models"))
        .and_then(Value::as_array)
    {
        let mut lines = vec!["\nModels:".to_string()];
        for model in models {
            lines.push(format!(
                "- {} | {} | {} | status={} | selectable={} | {}",
                profile_display(&model["profile_id"]),
                profile_display(&model["provider"]),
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
            profile_display(&validation["profile_id"]),
            str_value(validation, "status", ""),
            str_value(validation, "connectivity_status", ""),
            str_value(validation, "detail", "")
        );
    }
    String::new()
}

pub(crate) fn str_value(value: &Value, key: &str, default: &str) -> String {
    value
        .get(key)
        .and_then(Value::as_str)
        .unwrap_or(default)
        .to_string()
}
