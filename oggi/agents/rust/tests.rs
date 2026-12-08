use crate::bridge::{TuiCommand, TuiEvent};
use crate::input::{apply_candidate_insert, follow_bottom, scroll_transcript};
use crate::state::{
    append_transcript, apply_event, setting_message, AppState, ChatMessage, Overlay,
};
use crate::ui::draw_app;
use ratatui::backend::TestBackend;
use ratatui::Terminal;
use serde_json::json;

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
    terminal.draw(|frame| draw_app(frame, &mut app)).unwrap();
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
    let mut app = AppState::default();

    terminal.draw(|frame| draw_app(frame, &mut app)).unwrap();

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
    terminal.draw(|frame| draw_app(frame, &mut app)).unwrap();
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
    terminal.draw(|frame| draw_app(frame, &mut app)).unwrap();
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
                "planned_outputs": "/tmp/oggi/planning",
                "user_results": "/tmp/oggi/planning/results",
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
                "planned_outputs": "/tmp/oggi/run",
                "user_results": "/tmp/oggi/run/results",
                "execution": "completed"
            }),
        },
    );

    assert_eq!(app.transcript.len(), 1);
    assert_eq!(app.transcript[0].replace_key, "run_state");
    assert!(app.transcript[0].text.contains("Stage: execution"));
    assert!(app.transcript[0]
        .text
        .contains("ActionUnits: sequence_input_qc"));
}

#[test]
fn home_is_labelled_and_secret_entry_is_masked() {
    for (width, height) in [(60, 16), (134, 48)] {
        let mut terminal = Terminal::new(TestBackend::new(width, height)).unwrap();
        let mut app = AppState {
            session_name: "~".into(),
            ..Default::default()
        };
        terminal.draw(|f| draw_app(f, &mut app)).unwrap();
        let screen = format!("{:?}", terminal.backend().buffer());
        assert!(screen.contains("workspace: ~"));
        assert!(!screen.contains("/api"));
        assert!(!screen.contains("oggi"));
        assert!(!screen.contains("PlanBox"));
        let mut form = crate::api::ApiForm::new(
            &json!({"order":["openai"],"provider":"openai","profiles":{"openai":{"base_url":"https://example.test/v1","model":"model"}}}),
        );
        form.picking = false;
        form.active = 2;
        form.cursor = 0;
        form.insert("test-private-value");
        app.api = Some(form);
        terminal.draw(|f| draw_app(f, &mut app)).unwrap();
        let screen = format!("{:?}", terminal.backend().buffer());
        assert!(screen.contains("••••"));
        assert!(!screen.contains("test-private-value"));
    }
}

#[test]
fn deepseek_setup_focuses_key_and_picker_replaces_retired_models() {
    let mut data = json!({"provider":"pi:deepseek","order":["pi:deepseek"],
        "profiles":{"pi:deepseek":{"label":"DeepSeek","model":"retired","models":["retired"]}}});
    let mut form = crate::api::ApiForm::new(&data);
    form.picking = false;
    assert!(form.key_only());
    assert_eq!(form.active, 2);
    data["model_only"] = json!(true);
    let mut picker = crate::api::ApiForm::new(&data);
    picker.update_models(&json!({"provider":"pi:deepseek","models":["flash","pro"]}));
    assert_eq!(picker.model_matches(), vec!["flash", "pro"]);
}

#[test]
fn composer_uses_terminal_background_through_right_edge() {
    let mut terminal = Terminal::new(TestBackend::new(120, 30)).unwrap();
    let mut app = AppState {
        input: "你好".into(),
        ..Default::default()
    };
    terminal.draw(|frame| draw_app(frame, &mut app)).unwrap();
    let buffer = terminal.backend().buffer();
    for y in 25..28 {
        for x in 0..120 {
            assert_eq!(buffer[(x, y)].bg, ratatui::style::Color::Reset);
        }
    }
}

#[test]
fn markdown_reply_styles_text_and_preserves_literal_code() {
    let mut app = AppState::default();
    apply_event(
        &mut app,
        TuiEvent {
            event_type: "transcript_delta".into(),
            payload: json!({"item":{"role":"agent","item_type":"markdown",
            "text":"## Inputs\n\n**Genome** and `sample_id`\n\n```txt\n**literal**\n```\n\n| A | B |\n|---|---|\n| 水稻 | rice |"}}),
        },
    );
    let mut terminal = Terminal::new(TestBackend::new(48, 25)).unwrap();
    terminal.draw(|frame| draw_app(frame, &mut app)).unwrap();
    let buffer = terminal.backend().buffer();
    let screen = format!("{buffer:?}");
    for expected in ["Inputs", "Genome", "sample_id", "**literal**", "rice", "│"] {
        assert!(screen.contains(expected), "{screen}");
    }
    assert!(
        !screen.contains("**Genome**") && !screen.contains("## Inputs") && !screen.contains("```")
    );
    assert!(
        buffer
            .content
            .iter()
            .any(|cell| cell.symbol() == "G"
                && cell.modifier.contains(ratatui::style::Modifier::BOLD))
    );
}

#[test]
fn document_reader_starts_at_top_and_reaches_the_last_line() {
    let mut app = AppState::default();
    apply_event(
        &mut app,
        TuiEvent {
            event_type: "markdown_document".into(),
            payload: json!({"title":"Report.md","text":format!("# First section\n\n{}\nLast section", "paragraph\n\n".repeat(20))}),
        },
    );
    let mut terminal = Terminal::new(TestBackend::new(42, 12)).unwrap();
    terminal.draw(|frame| draw_app(frame, &mut app)).unwrap();
    assert!(format!("{:?}", terminal.backend().buffer()).contains("First section"));
    app.document
        .as_mut()
        .unwrap()
        .navigate(crossterm::event::KeyCode::End);
    terminal.draw(|frame| draw_app(frame, &mut app)).unwrap();
    assert!(format!("{:?}", terminal.backend().buffer()).contains("Last section"));
}

#[test]
fn reports_measured_session_cache_at_bottom_right() {
    for width in [40, 100] {
        let mut screen = Terminal::new(TestBackend::new(width, 15)).unwrap();
        let mut app = AppState::default();
        app.cache = json!({"requests":2, "hit":64, "miss":32});
        screen.draw(|frame| draw_app(frame, &mut app)).unwrap();
        let buffer = screen.backend().buffer();
        let bottom: String = (0..width).map(|x| buffer[(x, 14)].symbol()).collect();
        assert!(bottom.ends_with("cache 64/96 tok (67%)"), "{bottom}");
        app.cache = json!({"requests":0,"hit":0,"miss":0});
        screen.draw(|frame| draw_app(frame, &mut app)).unwrap();
        let buffer = screen.backend().buffer();
        let bottom: String = (0..width).map(|x| buffer[(x, 14)].symbol()).collect();
        assert!(bottom.ends_with("cache —"));
    }
}

#[test]
fn footer_displays_manifest_id_and_status_without_ending_the_turn() {
    let backend = TestBackend::new(120, 20);
    let mut terminal = Terminal::new(backend).unwrap();
    let mut app = AppState::default();
    apply_event(
        &mut app,
        TuiEvent {
            event_type: "turn_started".into(),
            payload: json!({}),
        },
    );
    for status in ["running", "completed", "failed", "cancelled", "blocked"] {
        apply_event(
            &mut app,
            TuiEvent {
                event_type: "state_snapshot".into(),
                payload: json!({"selected_run_id":"run-test", "run_status":status, "planbox":{"items":[{"label":"mafft", "ordinal":1, "status":status}]}}),
            },
        );
        terminal.draw(|frame| draw_app(frame, &mut app)).unwrap();
        let line: String = (0..120)
            .map(|x| terminal.backend().buffer()[(x, 18)].symbol())
            .collect();
        assert!(
            line.contains(&format!("run: run-test [{}]", status)),
            "{}",
            line
        );
        assert!(app.running);
        let grid = format!("{:?}", terminal.backend().buffer());
        assert!(grid.contains(&format!("[{}] 1. mafft", status)));
    }
}
