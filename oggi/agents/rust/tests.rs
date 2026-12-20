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
fn undo_and_redo_restore_paste_and_cursor_as_one_edit() {
    let mut app = AppState::default();
    crate::input::paste(&mut app, "草稿");
    app.input_cursor = 1;
    crate::input::paste(&mut app, "ABC\r\n🙂");
    assert_eq!(app.input, "草ABC\n🙂稿");
    assert!(app.restore_edit(false));
    assert_eq!((app.input.as_str(), app.input_cursor), ("草稿", 1));
    assert!(app.restore_edit(true));
    assert_eq!((app.input.as_str(), app.input_cursor), ("草ABC\n🙂稿", 6));
    assert!(app.restore_edit(false));
    crate::input::paste(&mut app, "新");
    assert!(!app.restore_edit(true));
}

#[test]
fn input_history_restores_unicode_draft_and_cursor() {
    let mut history = crate::state::InputHistory::default();
    for entry in ["/plan", "查一下基因组", "/api private-value"] {
        history.record(entry.to_owned());
    }
    let (mut text, mut cursor) = ("未写完".to_owned(), 1);
    for (older, expected) in [
        (true, "查一下基因组"),
        (true, "/plan"),
        (true, "/plan"),
        (false, "查一下基因组"),
    ] {
        history.recall(older, &mut text, &mut cursor);
        assert_eq!(text, expected);
        assert_eq!(cursor, expected.chars().count());
    }
    text.push('!');
    history.recall(false, &mut text, &mut cursor);
    assert_eq!((text.as_str(), cursor), ("未写完", 1));
}

#[test]
fn next_command_requires_a_repeated_majority_and_an_idle_composer() {
    let mut app = AppState::default();
    for entry in ["/plan", "/check", "/plan"] {
        app.history.record(entry.into());
    }
    assert_eq!(app.suggested_command(), None);
    for entry in ["/check", "/plan"] {
        app.history.record(entry.into());
    }
    assert_eq!(app.suggested_command(), Some("/check"));
    app.overlay = Overlay::CommandPalette;
    assert_eq!(app.suggested_command(), None);
    app.overlay = Overlay::None;
    app.input = "草稿".into();
    assert_eq!(app.suggested_command(), None);
    app.input.clear();
    for entry in ["/results", "/plan", "/results", "/plan"] {
        app.history.record(entry.into());
    }
    assert_eq!(app.suggested_command(), None);
}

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
fn footer_shows_provider_name_instead_of_internal_route() {
    let mut app = AppState::default();
    apply_event(
        &mut app,
        TuiEvent {
            event_type: "state_snapshot".into(),
            payload: json!({"active_model_profile_id": "api/pi:deepseek/deepseek-flash",
                        "model_label": "DeepSeek · deepseek-flash", "thinking_effort": "high"}),
        },
    );
    let mut terminal = Terminal::new(TestBackend::new(100, 20)).unwrap();
    terminal.draw(|frame| draw_app(frame, &mut app)).unwrap();
    let buffer = terminal.backend().buffer();
    let footer: String = (0..100).map(|x| buffer[(x, 18)].symbol()).collect();
    assert!(footer.contains("DeepSeek · deepseek-flash · effort high"));
    assert!(!footer.contains("pi:"));
    apply_event(
        &mut app,
        TuiEvent {
            event_type: "state_snapshot".into(),
            payload: json!({"active_model_profile_id":"api/pi:deepseek/deepseek-flash"}),
        },
    );
    assert_eq!(app.model, "deepseek/deepseek-flash");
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
    let catalog = json!({"payload":{"models":[{"profile_id":"api/pi:google/example","provider":"pi:google","model":"example"}]}});
    assert!(!setting_message(&catalog).contains("pi:"));
    assert!(!setting_message(&json!({"internal":"pi:example"})).contains("pi:"));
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
            turn_id: 0,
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
    assert!(app.transcript[0].text.contains("Steps: sequence_input_qc"));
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
fn chatgpt_picker_filters_labels_and_submits_only_listed_ids() {
    let data = json!({"provider":"chatgpt","model_only":true,"order":["chatgpt"],
        "profiles":{"chatgpt":{"label":"ChatGPT","model":"m2","models":[]}}});
    let mut picker = crate::api::ApiForm::new(&data);
    picker.picking = false;
    picker.update_models(&json!({"provider":"chatgpt","models":["m1","m2"],
        "labels":{"m1":"First model","m2":"Second model"}}));
    assert_eq!(picker.model_matches(), vec!["m2", "m1"]);
    picker.insert("first");
    assert_eq!(picker.model_matches(), vec!["m1"]);
    picker.insert("x");
    assert!(picker.model_matches().is_empty());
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

#[test]
fn expanded_details_follow_their_own_prompt_and_reply_when_inputs_queue() {
    let mut app = AppState {
        stick_to_bottom: true,
        ..Default::default()
    };
    let mut send = |kind: &str, id, mut payload: serde_json::Value| {
        payload["turn_id"] = json!(id);
        apply_event(
            &mut app,
            TuiEvent {
                event_type: kind.into(),
                payload,
            },
        );
    };
    let msg = |role, text| json!({"item":{"role":role, "text":text}});
    send("transcript_delta", 1, msg("user", "first question"));
    send("turn_started", 1, json!({}));
    send("thinking_delta", 1, json!({"text":"first "}));
    send("transcript_delta", 2, msg("user", "second question"));
    send("thinking_delta", 1, json!({"text":"thought"}));
    send("progress_delta", 1, json!({"message":"inspect files"}));
    send("transcript_delta", 1, msg("agent", "first answer"));
    send("turn_started", 2, json!({}));
    send("thinking_delta", 2, json!({"text":"second thought"}));
    send("transcript_delta", 2, msg("agent", "second answer"));
    send("turn_completed", 2, json!({}));
    let mut now = std::time::Instant::now();
    while app.animating() {
        now += std::time::Duration::from_millis(16);
        assert!(app.advance_answer(now));
    }

    for width in [44, 100] {
        let mut terminal = Terminal::new(TestBackend::new(width, 35)).unwrap();
        for expanded in [false, true, false] {
            app.activity_open = expanded;
            terminal.draw(|f| draw_app(f, &mut app)).unwrap();
            let buf = terminal.backend().buffer();
            let rendered = (0..35)
                .map(|y| (0..width).map(|x| buf[(x, y)].symbol()).collect::<String>())
                .collect::<Vec<_>>()
                .join("\n");
            let expected = if expanded {
                vec![
                    "first question",
                    "first thought",
                    "inspect files",
                    "first answer",
                    "second question",
                    "second thought",
                    "second answer",
                ]
            } else {
                assert!(!rendered.contains("thought") && !rendered.contains("inspect files"));
                vec![
                    "first question",
                    "Thinking",
                    "Activity",
                    "first answer",
                    "second question",
                    "Thinking",
                    "second answer",
                ]
            };
            let mut rest = rendered.as_str();
            for text in expected {
                rest = rest
                    .split_once(text)
                    .unwrap_or_else(|| panic!("missing {text}: {rendered}"))
                    .1;
            }
        }
    }
}

#[test]
fn tool_states_keep_text_labels_on_neutral_foregrounds() {
    use ratatui::style::Color;
    let mut app = AppState::default();
    let mut send = |kind: &str, payload| {
        apply_event(
            &mut app,
            TuiEvent {
                event_type: kind.into(),
                payload,
            },
        )
    };
    send("turn_started", json!({"turn_id":1}));
    for (phase, tool) in [
        ("tool_ok", "papers"),
        ("tool_warn", "abstract"),
        ("tool_error", "archive"),
    ] {
        send(
            "progress_delta",
            json!({"turn_id":1,"phase":"tool","message":tool}),
        );
        send(
            "progress_delta",
            json!({"turn_id":1,"phase":phase,"message":tool}),
        );
    }
    send(
        "progress_delta",
        json!({"turn_id":1,"phase":"waiting","message":"Waiting for model"}),
    );
    let mut terminal = Terminal::new(TestBackend::new(100, 25)).unwrap();
    terminal.draw(|f| draw_app(f, &mut app)).unwrap();
    let buf = terminal.backend().buffer();
    for (label, color) in [
        ("Tool completed", Color::Reset),
        ("Partial result", Color::Reset),
        ("Tool failed", Color::Reset),
        ("Waiting for model", Color::Reset),
    ] {
        let matched = (0..25).any(|y| {
            let colored: String = (0..100)
                .filter(|&x| buf[(x, y)].fg == color)
                .map(|x| buf[(x, y)].symbol())
                .collect();
            colored.contains(label)
        });
        assert!(matched, "missing status {label}");
    }
}

#[test]
fn markdown_draft_keeps_its_syntax_and_caret_and_sent_question_renders_it() {
    use ratatui::style::{Color, Modifier};
    let input = "# 标题\n**bold** and `foo`";
    let mut app = AppState {
        input: input.into(),
        input_cursor: input.chars().count(),
        ..AppState::default()
    };
    let mut terminal = Terminal::new(TestBackend::new(52, 20)).unwrap();
    terminal.draw(|f| draw_app(f, &mut app)).unwrap();
    let buf = terminal.backend().buffer();
    let screen = format!("{buf:?}");
    assert!(screen.contains("**bold** and `foo`"));
    assert!(buf
        .content
        .iter()
        .any(|c| c.symbol() == "b" && c.modifier.contains(Modifier::BOLD)));
    assert!(buf.content.iter().any(|c| c.symbol() == "f"
        && c.fg == Color::Reset
        && c.modifier.contains(Modifier::ITALIC)));
    let divider = (0..20).find(|&y| buf[(1, y)].symbol() == "─").unwrap();
    assert_eq!(buf[(0, divider)].symbol(), " ");
    assert_eq!(buf[(50, divider)].symbol(), "─");
    assert_eq!(buf[(51, divider)].symbol(), " ");
    use ratatui::backend::Backend;
    let cursor = terminal.backend_mut().get_cursor_position().unwrap();
    assert_eq!(cursor.x, 3 + "**bold** and `foo`".len() as u16);
    assert_eq!(cursor.y, divider + 2);
    app.input.clear();
    app.input_cursor = 0;
    apply_event(
        &mut app,
        TuiEvent {
            event_type: "transcript_delta".into(),
            payload: json!({"item":{"role":"user","text":input}}),
        },
    );
    terminal.draw(|f| draw_app(f, &mut app)).unwrap();
    let buf = terminal.backend().buffer();
    let screen = format!("{buf:?}");
    assert!(screen.contains("› 标题") && screen.contains("bold and foo"));
    assert!(!screen.contains("**bold**") && !screen.contains("# 标题"));
}

fn has_home_mark(terminal: &Terminal<TestBackend>) -> bool {
    terminal
        .backend()
        .buffer()
        .content
        .iter()
        .any(|cell| cell.modifier.contains(ratatui::style::Modifier::REVERSED))
}

#[test]
fn home_mark_is_centered_and_only_shown_on_an_empty_roomy_screen() {
    for (width, height, visible) in [(120, 30, true), (60, 16, false), (30, 30, false)] {
        let mut terminal = Terminal::new(TestBackend::new(width, height)).unwrap();
        let mut app = AppState::default();
        terminal.draw(|f| draw_app(f, &mut app)).unwrap();
        let buffer = terminal.backend().buffer();
        assert_eq!(buffer[(3, 1)].symbol(), "/");
        if width >= 60 {
            assert_eq!(buffer[(3, 2)].symbol(), "/");
        }
        assert_eq!(has_home_mark(&terminal), visible);
        if visible {
            let ink = ratatui::style::Modifier::REVERSED;
            assert!(buffer[(56, 7)].modifier.contains(ink));
            assert!(buffer[(63, 19)].modifier.contains(ink));
        }
        app.input = "hello".into();
        terminal.draw(|f| draw_app(f, &mut app)).unwrap();
        assert!(!has_home_mark(&terminal));
    }
}

#[test]
fn only_new_chats_show_the_mark_after_a_switch() {
    let mut terminal = Terminal::new(TestBackend::new(120, 30)).unwrap();
    let mut app = AppState::default();
    for new_chat in [false, true, false] {
        apply_event(
            &mut app,
            TuiEvent {
                event_type: "transcript_reset".into(),
                payload: json!({"conversation":true, "new_chat":new_chat}),
            },
        );
        for text in ["notice", "first message"] {
            apply_event(
                &mut app,
                TuiEvent {
                    event_type: "transcript_delta".into(),
                    payload: json!({"item":{"role":"agent","text":text}}),
                },
            );
            terminal.draw(|f| draw_app(f, &mut app)).unwrap();
            assert_eq!(has_home_mark(&terminal), new_chat && text == "notice");
        }
    }
}

fn reply_event(app: &mut AppState, kind: &str, payload: serde_json::Value) {
    apply_event(
        app,
        TuiEvent {
            event_type: kind.into(),
            payload,
        },
    );
}

#[test]
fn streamed_answer_reconciles_in_place_ahead_of_queued_prompt() {
    let mut app = AppState {
        stick_to_bottom: true,
        ..Default::default()
    };
    reply_event(&mut app, "turn_started", json!({"turn_id":1}));
    reply_event(&mut app, "answer_delta", json!({"turn_id":1,"text":"中🙂"}));
    let now = std::time::Instant::now() + std::time::Duration::from_millis(16);
    assert!(app.advance_answer(now));
    assert_eq!(app.visible_len(0), "中".len());
    reply_event(
        &mut app,
        "transcript_delta",
        json!({"turn_id":2,"item":{"role":"user","text":"next"}}),
    );
    reply_event(&mut app, "answer_delta", json!({"turn_id":1,"text":"en"}));
    assert_eq!(app.transcript[0].text, "中🙂en");
    reply_event(
        &mut app,
        "transcript_delta",
        json!({"turn_id":1,"item":{"role":"agent","text":"中🙂end","item_type":"markdown"}}),
    );
    assert_eq!(app.visible_len(0), "中".len());
    assert_eq!(app.transcript.len(), 2);
    assert_eq!(app.transcript[0].text, "中🙂end");
    assert_eq!(app.transcript[1].text, "next");
    reply_event(&mut app, "turn_started", json!({"turn_id":2}));
    assert_eq!(app.visible_len(0), "中🙂end".len());
}

#[test]
fn animation_pauses_on_scroll_and_restored_turns_are_immediate() {
    let mut app = AppState {
        stick_to_bottom: true,
        ..Default::default()
    };
    reply_event(
        &mut app,
        "transcript_delta",
        json!({"turn_id":3,"item":{"role":"agent","text":"test"}}),
    );
    reply_event(&mut app, "turn_completed", json!({"turn_id":3}));
    assert!(app.animating());
    scroll_transcript(&mut app, 4);
    let now = std::time::Instant::now() + std::time::Duration::from_millis(16);
    assert!(!app.advance_answer(now));
    assert_eq!(app.scroll_offset, 4);
    follow_bottom(&mut app);
    assert!(app.advance_answer(now + std::time::Duration::from_millis(16)));
    assert_eq!(app.visible_len(0), 1);
    reply_event(
        &mut app,
        "transcript_reset",
        json!({"turn_id":4,"conversation":true}),
    );
    reply_event(
        &mut app,
        "transcript_delta",
        json!({"turn_id":4,"restored":true,"item":{"role":"agent","text":"历史"}}),
    );
    assert!(!app.animating());
    assert_eq!(app.visible_len(0), "历史".len());
}

#[test]
fn cancellation_stops_pending_reveal_and_late_chunks() {
    let mut app = AppState {
        stick_to_bottom: true,
        ..Default::default()
    };
    reply_event(&mut app, "turn_started", json!({"turn_id":1}));
    reply_event(
        &mut app,
        "answer_delta",
        json!({"turn_id":1,"text":"visible"}),
    );
    reply_event(&mut app, "soft_interrupt_ack", json!({}));
    reply_event(
        &mut app,
        "answer_delta",
        json!({"turn_id":1,"text":"ignored"}),
    );
    assert!(!app.animating());
    assert_eq!(app.transcript.len(), 2);
    assert_eq!(app.transcript[0].text, "visible");
}

#[test]
fn neutral_markdown_including_links_and_alerts() {
    let mut app = AppState::default();
    reply_event(
        &mut app,
        "transcript_delta",
        json!({"item":{"role":"agent","item_type":"markdown","text":"# title\n[link](https://example.com)\n\n> [!NOTE]\n> info"}}),
    );
    let mut terminal = Terminal::new(TestBackend::new(70, 22)).unwrap();
    terminal.draw(|frame| draw_app(frame, &mut app)).unwrap();
    use ratatui::style::Color;
    for cell in &terminal.backend().buffer().content {
        assert_eq!(cell.fg, Color::Reset);
        assert_eq!(cell.bg, Color::Reset);
    }
}

#[test]
fn execution_updates_merge_per_turn_and_hide_output_until_expanded() {
    let mut app = AppState::default();
    reply_event(
        &mut app,
        "execution_detail",
        json!({"turn_id":1,"id":"a","title":"mafft","status":"running"}),
    );
    reply_event(
        &mut app,
        "execution_detail",
        json!({"turn_id":2,"id":"a","title":"iqtree","status":"running"}),
    );
    reply_event(
        &mut app,
        "execution_detail",
        json!({"turn_id":1,"id":"a","title":"mafft","status":"failed","elapsed_ms":1234,"output":"partial alignment","error":"bad input"}),
    );
    assert_eq!(app.transcript.len(), 2);
    let mut terminal = Terminal::new(TestBackend::new(65, 22)).unwrap();
    for open in [false, true] {
        app.activity_open = open;
        terminal.draw(|f| draw_app(f, &mut app)).unwrap();
        let screen = format!("{:?}", terminal.backend().buffer());
        assert!(screen.contains("failed · 1.23 s · mafft"));
        assert!(screen.contains("running · iqtree"));
        assert_eq!(screen.contains("bad input"), open);
        assert_eq!(screen.contains("partial alignment"), open);
    }
}
