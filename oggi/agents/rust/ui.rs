use crate::state::{result_rows, settings_detail_lines, str_value, AppState, Overlay};
use ratatui::{
    layout::{Constraint, Direction, Layout, Rect},
    style::{Color, Modifier, Style},
    text::{Line, Span},
    widgets::{Block, Borders, Cell, Clear, Paragraph, Row, Table, Wrap},
    Frame,
};
use serde_json::Value;

pub(crate) fn draw_app(frame: &mut Frame, app: &mut AppState) {
    if let Some(doc) = app.document.as_mut() {
        doc.draw(frame);
        return;
    }
    let size = frame.area();
    let palette = app.overlay == Overlay::CommandPalette && app.api.is_none();
    let menu_height = if palette {
        app.palette_candidates.len().min(8) as u16
    } else {
        0
    };
    let (text, cursor) = if let Some(form) = &app.api {
        let text = if form.picking {
            form.query.clone()
        } else if form.active == 2 {
            "•".repeat(form.fields[2].chars().count())
        } else {
            form.fields[form.active].clone()
        };
        (
            text,
            if form.picking {
                form.query.chars().count()
            } else {
                form.cursor
            },
        )
    } else {
        (app.input.clone(), app.input_cursor)
    };
    let width = usize::from(size.width.saturating_sub(4).max(1));
    let (rows, x, y) = editor_rows(&text, cursor, width);
    let layout = Layout::default()
        .direction(Direction::Vertical)
        .constraints([
            Constraint::Min(1),
            Constraint::Length(if app.api.is_none() {
                planbox_items(&app.planbox).len().min(4) as u16
            } else {
                0
            }),
            Constraint::Length(menu_height.min(size.height.saturating_sub(7))),
            Constraint::Length(rows.len().min(6) as u16 + 2),
            Constraint::Length(1),
            Constraint::Length(1),
        ])
        .split(size);
    if let Some(form) = &app.api {
        draw_api(frame, layout[0], form);
    } else {
        draw_transcript(frame, layout[0], app);
        draw_planbox(frame, layout[1], app);
        if palette {
            draw_command_palette(frame, layout[2], app);
        }
    }
    draw_composer(frame, layout[3], &rows, x, y);
    let dim = Style::default().add_modifier(Modifier::DIM);
    let summary = if let Some(form) = &app.api {
        if form.picking {
            "  Filter providers".to_string()
        } else if form.saving {
            "  Saving…".to_string()
        } else if form.model_only {
            "  Filter models".to_string()
        } else {
            format!(
                "  Editing {}",
                ["base URL", "model", "API key"][form.active]
            )
        }
    } else {
        let run = if app.selected_run_id.is_empty() {
            String::new()
        } else {
            format!("run: {} [{}]   ·   ", app.selected_run_id, app.run_status)
        };
        format!(
            "  {}{}{}   ·   workspace: {}",
            run,
            if app.model.is_empty() {
                "offline"
            } else {
                &app.model
            },
            if app.effort.is_empty() {
                String::new()
            } else {
                format!(" · effort {}", app.effort)
            },
            app.session_name
        )
    };
    frame.render_widget(Paragraph::new(summary).style(dim), layout[4]);
    let hint = if let Some(form) = &app.api {
        if form.model_only {
            if form.picking {
                "  ↑↓ select   Enter choose provider   Esc close"
            } else if form.provider == "openai" {
                "  ↑↓ select   Enter use   F5 load endpoint models   Esc back"
            } else {
                "  ↑↓ select   Enter use   Esc back"
            }
        } else if form.key_only() && !form.picking {
            "  Enter save key and detect model   Esc providers"
        } else if form.picking {
            "  ↑↓ select   Enter configure   Ctrl+S use saved   Esc close"
        } else {
            "  Enter next / save   Ctrl+S use   Tab field   Esc providers"
        }
    } else if palette {
        "  ↑↓ select   Tab complete   Enter choose   Esc close"
    } else if app.running {
        "  Working   Ctrl+C interrupt"
    } else if app.scroll_offset > 0 {
        "  Reading history   End return to latest"
    } else {
        "  / commands   Ctrl+P menu"
    };
    let hit = app.cache["hit"].as_u64().unwrap_or(0);
    let total = hit.saturating_add(app.cache["miss"].as_u64().unwrap_or(0));
    let cache = if app.cache["requests"].as_u64().unwrap_or(0) == 0 {
        "cache —".to_string()
    } else if total == 0 {
        "cache 0/0 tok".to_string()
    } else {
        format!(
            "cache {hit}/{total} tok ({:.0}%)",
            100.0 * hit as f64 / total as f64
        )
    };
    let cache_width = cache.len() as u16 + 1;
    let footer =
        Layout::horizontal([Constraint::Min(0), Constraint::Length(cache_width)]).split(layout[5]);
    frame.render_widget(Paragraph::new(hint).style(dim), footer[0]);
    frame.render_widget(Paragraph::new(cache).right_aligned().style(dim), footer[1]);
    match app.overlay {
        Overlay::None | Overlay::CommandPalette => {}
        Overlay::Results => draw_results(frame, centered_rect(82, 78, size), app),
        Overlay::PlanDetail => draw_plan_detail(frame, centered_rect(86, 78, size), app),
        Overlay::Settings => draw_settings(frame, centered_rect(78, 68, size), app),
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

fn draw_api(frame: &mut Frame, area: Rect, form: &crate::api::ApiForm) {
    let dim = Style::default().add_modifier(Modifier::DIM);
    let mut lines = vec![
        Line::from(""),
        Line::styled(
            if form.model_only {
                "  Select model"
            } else {
                "  API connection"
            },
            Style::default().add_modifier(Modifier::BOLD),
        ),
        Line::styled(
            if form.picking {
                "  Select a provider".to_string()
            } else {
                format!("  {}", form.label(&form.provider))
            },
            dim,
        ),
        Line::default(),
    ];
    if form.picking {
        if !form.error.is_empty() {
            lines.push(Line::styled(
                format!("  {}", form.error),
                Style::default().fg(Color::Yellow),
            ));
        }
        let height = usize::from(area.height).saturating_sub(lines.len()).max(1);
        let start = (form.selected + 1).saturating_sub(height);
        for (index, id) in form.choices().iter().enumerate().skip(start).take(height) {
            lines.push(Line::from(format!(
                "{}{}",
                if form.selected == index { "› " } else { "  " },
                form.label(id)
            )));
        }
        frame.render_widget(Paragraph::new(lines), area);
        return;
    }
    if form.model_only {
        if !form.error.is_empty() {
            lines.push(Line::styled(format!("  {}", form.error), dim));
        }
        let height = usize::from(area.height).saturating_sub(lines.len()).max(1);
        let start = (form.model_index + 1).saturating_sub(height);
        let models = form.model_matches();
        if models.is_empty() {
            lines.push(Line::styled("  No matching models", dim));
        }
        for (i, id) in models.iter().enumerate().skip(start).take(height) {
            lines.push(Line::from(format!(
                "{}{}",
                if i == form.model_index { "› " } else { "  " },
                id
            )));
        }
        frame.render_widget(Paragraph::new(lines), area);
        return;
    }
    for (i, (label, hint)) in [
        ("Base URL", "https://host/v1"),
        ("Model", "model ID"),
        (
            "API key",
            if form.retain_key {
                "saved · Ctrl+U clears"
            } else {
                "optional"
            },
        ),
    ]
    .iter()
    .enumerate()
    {
        if (i == 0 && form.managed()) || (i == 1 && form.key_only()) {
            continue;
        }
        let value = if form.fields[i].is_empty() {
            hint.to_string()
        } else if i == 2 {
            "••••••".into()
        } else {
            form.fields[i].clone()
        };
        lines.push(Line::from(vec![
            Span::raw(if i == form.active { "› " } else { "  " }),
            Span::raw(format!("{label:<10}")),
            Span::styled(value, dim),
        ]));
    }
    if form.active == 1 {
        let matches = form.model_matches();
        if !matches.is_empty() {
            lines.push(Line::styled("  Type to filter · ↑↓ select · → fill", dim));
            for (index, id) in matches
                .iter()
                .enumerate()
                .skip((form.model_index + 1).saturating_sub(5))
                .take(5)
            {
                lines.push(Line::styled(
                    format!(
                        "  {} {id}",
                        if index == form.model_index {
                            "›"
                        } else {
                            " "
                        }
                    ),
                    dim,
                ));
            }
        }
    }
    if !form.error.is_empty() {
        lines.push(Line::styled(
            format!("  {}", form.error),
            Style::default().fg(Color::Red),
        ));
    }
    frame.render_widget(Paragraph::new(lines).wrap(Wrap { trim: false }), area);
}

fn draw_transcript(frame: &mut Frame, area: Rect, app: &AppState) {
    let dim = Style::default().add_modifier(Modifier::DIM);
    let mut lines = Vec::new();
    if app.transcript.is_empty() && app.input.is_empty() && app.overlay == Overlay::None {
        lines.push(Line::default());
        for (name, help) in [
            ("/workflow", "Draft an analysis"),
            ("/commands", "Browse commands"),
        ] {
            lines.push(Line::from(vec![
                Span::raw(format!("  {name:<12}")),
                Span::styled(help, dim),
            ]));
        }
    }
    for message in &app.transcript {
        if message.item_type == "markdown" {
            for mut line in
                crate::markdown::render(&message.text, area.width.saturating_sub(2)).lines
            {
                line.spans.insert(0, Span::raw("  "));
                lines.push(line);
            }
            lines.push(Line::default());
            continue;
        }
        let (mark, style) = if message.item_type == "error" || message.status == "failed" {
            ("! ", Style::default().fg(Color::Red))
        } else if message.role == "user" {
            ("› ", Style::default().add_modifier(Modifier::BOLD))
        } else {
            ("  ", Style::default())
        };
        for (i, line) in message.text.lines().enumerate() {
            lines.push(Line::from(vec![
                Span::styled(if i == 0 { mark } else { "  " }, style),
                Span::styled(line, style),
            ]));
        }
        lines.push(Line::default());
    }
    if !app.transient_progress.is_empty() {
        lines.push(Line::styled(&*app.transient_progress, dim));
    }
    let paragraph = Paragraph::new(lines).wrap(Wrap { trim: false });
    let hidden = paragraph
        .line_count(area.width.max(1))
        .saturating_sub(area.height.into())
        .min(u16::MAX as usize) as u16;
    frame.render_widget(
        paragraph.scroll((hidden.saturating_sub(app.scroll_offset), 0)),
        area,
    );
}

fn draw_planbox(frame: &mut Frame, area: Rect, app: &AppState) {
    let mut lines = Vec::new();
    for item in planbox_items(&app.planbox)
        .into_iter()
        .take(area.height as usize)
    {
        let status = match item.2.as_str() {
            "running" => "[running]",
            "done" => "[done]",
            "completed" => "[completed]",
            "failed" => "[failed]",
            "blocked" => "[blocked]",
            "cancelled" => "[cancelled]",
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
    frame.render_widget(Paragraph::new(lines), area);
}

fn editor_rows(text: &str, cursor: usize, width: usize) -> (Vec<String>, usize, usize) {
    use unicode_width::UnicodeWidthChar;
    let mut rows = vec![String::new()];
    let (mut col, mut caret) = (0, (0, 0));
    for (index, ch) in text.chars().chain(std::iter::once('\0')).enumerate() {
        let cells = ch.width().unwrap_or(0);
        if col >= width || (cells > 0 && col + cells > width) {
            rows.push(String::new());
            col = 0;
        }
        if index == cursor {
            caret = (col, rows.len() - 1);
        }
        if ch == '\n' {
            rows.push(String::new());
            col = 0;
        } else if ch != '\0' {
            rows.last_mut().unwrap().push(ch);
            col += cells;
        }
    }
    (rows, caret.0, caret.1)
}

fn draw_composer(frame: &mut Frame, area: Rect, rows: &[String], x: usize, y: usize) {
    frame.render_widget(
        Block::default()
            .borders(Borders::TOP)
            .border_style(Style::default().add_modifier(Modifier::DIM)),
        area,
    );
    if area.height < 3 || area.width < 4 {
        return;
    }
    let height = area.height as usize - 2;
    let first = (y + 1).saturating_sub(height);
    let lines: Vec<_> = rows
        .iter()
        .skip(first)
        .take(height)
        .enumerate()
        .map(|(i, row)| {
            Line::from(format!(
                " {} {row}",
                if i == 0 && first == 0 { "›" } else { " " }
            ))
        })
        .collect();
    frame.render_widget(
        Paragraph::new(lines),
        Rect::new(area.x, area.y + 1, area.width, area.height - 2),
    );
    frame.set_cursor_position((area.x + 3 + x as u16, area.y + 1 + (y - first) as u16));
}

fn draw_command_palette(frame: &mut Frame, area: Rect, app: &AppState) {
    let first = (app.selected + 1).saturating_sub(area.height.into());
    let lines: Vec<_> = app
        .palette_candidates
        .iter()
        .enumerate()
        .skip(first)
        .take(area.height as usize)
        .map(|(index, cmd)| {
            let label = cmd["display_name"]
                .as_str()
                .or_else(|| cmd["usage"].as_str())
                .unwrap_or("");
            let selected = index == app.selected;
            let style = if selected {
                Style::default()
                    .fg(Color::LightCyan)
                    .add_modifier(Modifier::BOLD)
            } else {
                Style::default()
            };
            Line::from(vec![
                Span::styled(
                    format!(" {} {label:<14}", if selected { "›" } else { " " }),
                    style,
                ),
                Span::styled(
                    str_value(cmd, "description", ""),
                    Style::default().add_modifier(Modifier::DIM),
                ),
            ])
        })
        .collect();
    frame.render_widget(Paragraph::new(lines), area);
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
        "Model: {}\nAI review: {}\nOutput root: {}\n\n{}\n{}\nUse /model to choose the session model.",
        app.model, app.ai_review, app.output_root, app.settings_message, settings_detail
    );
    draw_simple_overlay(frame, area, "Settings", &body);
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

fn status_style(status: &str) -> Style {
    match status {
        "running" => Style::default()
            .fg(Color::Yellow)
            .add_modifier(Modifier::BOLD),
        "done" | "completed" => Style::default().fg(Color::Green),
        "blocked" | "failed" => Style::default().fg(Color::Red),
        "cancelled" => Style::default().fg(Color::Yellow),
        _ => Style::default().fg(Color::Gray),
    }
}
