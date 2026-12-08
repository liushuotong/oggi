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
    pub(crate) role: String,
    pub(crate) text: String,
    pub(crate) item_type: String,
    pub(crate) status: String,
    pub(crate) replace_key: String,
}

#[derive(Default)]
pub(crate) struct AppState {
    pub(crate) session_name: String,
    pub(crate) session_id: String,
    pub(crate) selected_run_id: String,
    pub(crate) run_status: String,
    pub(crate) active_agent_mode: String,
    pub(crate) model: String,
    pub(crate) effort: String,
    pub(crate) cache: Value,
    pub(crate) ai_review: String,
    pub(crate) output_root: String,
    pub(crate) no_final_catalog: String,
    pub(crate) running: bool,
    pub(crate) queued_count: usize,
    pub(crate) document: Option<crate::markdown::Document>,
    pub(crate) transcript: Vec<ChatMessage>,
    pub(crate) transient_progress: String,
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
    pub(crate) overlay: Overlay,
    pub(crate) selected: usize,
    pub(crate) scroll_offset: u16,
    pub(crate) stick_to_bottom: bool,
    pub(crate) unseen_message_count: usize,
    pub(crate) should_quit: bool,
}

pub(crate) fn apply_event(app: &mut AppState, event: TuiEvent) {
    match event.event_type.as_str() {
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

pub(crate) fn append_transcript(app: &mut AppState, message: ChatMessage) {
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
    app.commands = payload["commands"].as_array().cloned().unwrap_or_default();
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
    app.cache = payload["cache_usage"].clone();
    app.model = str_value(payload, "active_model_profile_id", "");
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
    app.queued_count = payload
        .get("queued_inputs")
        .and_then(Value::as_array)
        .map(|items| items.len())
        .unwrap_or(0);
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
        value.to_string()
    } else {
        text
    }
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

pub(crate) fn str_value(value: &Value, key: &str, default: &str) -> String {
    value
        .get(key)
        .and_then(Value::as_str)
        .unwrap_or(default)
        .to_string()
}
