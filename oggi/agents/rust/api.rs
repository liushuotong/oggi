use crate::{bridge::BridgeProcess, state::AppState};
use crossterm::event::{KeyCode, KeyEvent, KeyModifiers};
use serde_json::json;
use std::io;

#[derive(Default)]
pub(crate) struct ApiForm {
    pub fields: [String; 3],
    pub active: usize,
    pub cursor: usize,
    pub error: String,
    pub saving: bool,
}

impl ApiForm {
    pub fn new(base: String, model: String) -> Self {
        Self {
            cursor: base.chars().count(),
            fields: [base, model, String::new()],
            ..Self::default()
        }
    }

    fn index(&self) -> usize {
        let field = &self.fields[self.active];
        field
            .char_indices()
            .nth(self.cursor)
            .map_or(field.len(), |(at, _)| at)
    }

    pub fn insert(&mut self, value: &str) {
        let text: String = value.chars().filter(|ch| !ch.is_control()).collect();
        let index = self.index();
        self.fields[self.active].insert_str(index, &text);
        self.cursor += text.chars().count();
    }

    fn focus(&mut self, active: usize) {
        self.active = active;
        self.cursor = self.fields[active].chars().count();
    }
}

pub fn handle_key(app: &mut AppState, bridge: &mut BridgeProcess, key: KeyEvent) -> io::Result<()> {
    let form = app.api.as_mut().unwrap();
    if form.saving {
        return Ok(());
    }
    match key.code {
        KeyCode::Esc => app.api = None,
        KeyCode::BackTab | KeyCode::Up => form.focus((form.active + 2) % 3),
        KeyCode::Tab | KeyCode::Down => form.focus((form.active + 1) % 3),
        KeyCode::Enter if form.active < 2 => form.focus(form.active + 1),
        KeyCode::Enter => {
            bridge.send("save_api", json!({"base_url": form.fields[0], "model": form.fields[1], "api_key": form.fields[2]}))?;
            form.saving = true;
        }
        KeyCode::Left => form.cursor = form.cursor.saturating_sub(1),
        KeyCode::Right => {
            form.cursor = (form.cursor + 1).min(form.fields[form.active].chars().count())
        }
        KeyCode::Home => form.cursor = 0,
        KeyCode::End => form.cursor = form.fields[form.active].chars().count(),
        KeyCode::Backspace if form.cursor > 0 => {
            let end = form.index();
            form.cursor -= 1;
            let start = form.index();
            form.fields[form.active].replace_range(start..end, "");
        }
        KeyCode::Char('u') if key.modifiers.contains(KeyModifiers::CONTROL) => {
            form.fields[form.active].clear();
            form.cursor = 0;
        }
        KeyCode::Char(ch) if !key.modifiers.contains(KeyModifiers::CONTROL) => {
            form.insert(&ch.to_string())
        }
        _ => {}
    }
    Ok(())
}
