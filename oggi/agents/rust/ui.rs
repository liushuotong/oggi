use crate::state::{result_rows, settings_detail_lines, str_value, AppState, ChatMessage, Overlay};
use ratatui::{
    layout::{Constraint, Direction, Layout, Rect},
    style::{Color, Modifier, Style},
    text::{Line, Span},
    widgets::{Block, Borders, Cell, Clear, List, ListItem, Paragraph, Row, Table, Wrap},
    Frame,
};
use serde_json::Value;

pub(crate) fn draw_app(frame: &mut Frame, app: &AppState) {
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
