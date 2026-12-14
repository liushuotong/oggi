use crate::{bridge::BridgeProcess, state::AppState};
use crossterm::event::{KeyCode, KeyEvent, KeyModifiers};
use serde_json::{json, Value};
use std::io;

pub(crate) struct ApiForm {
    profiles: Value,
    order: Vec<String>,
    pub provider: String,
    pub picking: bool,
    pub model_only: bool,
    pub query: String,
    pub selected: usize,
    pub model_index: usize,
    pub fields: [String; 3],
    pub active: usize,
    pub cursor: usize,
    pub error: String,
    pub saving: bool,
    pub retain_key: bool,
}

impl ApiForm {
    pub fn new(data: &Value) -> Self {
        let order: Vec<String> = data["order"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(|id| id.as_str().map(str::to_owned))
            .collect();
        let current = data["provider"].as_str().unwrap_or("openai").to_string();
        let mut form = Self {
            model_index: 0,
            profiles: data["profiles"].clone(),
            selected: order.iter().position(|id| id == &current).unwrap_or(0),
            order,
            fields: Default::default(),
            provider: current.clone(),
            picking: true,
            model_only: data["model_only"].as_bool().unwrap_or(false),
            query: String::new(),
            active: 0,
            cursor: 0,
            saving: false,
            retain_key: false,
            error: data["notice"].as_str().unwrap_or("").to_string(),
        };
        form.choose(&current);
        form
    }

    pub fn label(&self, id: &str) -> &str {
        self.profiles[id]["label"]
            .as_str()
            .unwrap_or("Custom endpoint")
    }

    pub fn choices(&self) -> Vec<&String> {
        let query = self.query.to_lowercase();
        self.order
            .iter()
            .filter(|id| {
                id.trim_start_matches("pi:").to_lowercase().contains(&query)
                    || self.label(id).to_lowercase().contains(&query)
            })
            .collect()
    }

    pub fn managed(&self) -> bool {
        self.provider.starts_with("pi:") || self.provider == "chatgpt"
    }

    pub fn key_only(&self) -> bool {
        !self.model_only && self.provider == "pi:deepseek"
    }

    fn choose(&mut self, id: &str) {
        let data = &self.profiles[id];
        self.provider = id.to_string();
        self.retain_key = data["has_key"].as_bool().unwrap_or(false);
        self.fields = [
            data["base_url"].as_str().unwrap_or("").into(),
            data["model"].as_str().unwrap_or("").into(),
            String::new(),
        ];
        if self.model_only {
            self.fields[1].clear();
            self.focus(1);
        } else {
            self.focus(if self.key_only() {
                2
            } else {
                usize::from(self.managed())
            });
        }
    }

    fn index(&self) -> usize {
        self.fields[self.active]
            .char_indices()
            .nth(self.cursor)
            .map_or(self.fields[self.active].len(), |(at, _)| at)
    }

    pub fn insert(&mut self, value: &str) {
        let text: String = value.chars().filter(|ch| !ch.is_control()).collect();
        if self.picking {
            self.query.push_str(&text);
            self.selected = 0;
            return;
        }
        self.model_index = 0;
        let index = self.index();
        self.fields[self.active].insert_str(index, &text);
        self.cursor += text.chars().count();
    }

    fn focus(&mut self, active: usize) {
        self.model_index = 0;
        self.active = active;
        self.cursor = self.fields[active].chars().count();
    }

    pub fn model_label<'a>(&'a self, id: &'a str) -> &'a str {
        self.profiles[&self.provider]["labels"][id]
            .as_str()
            .unwrap_or(id)
    }

    pub fn model_matches(&self) -> Vec<&str> {
        let query = self.fields[1].to_lowercase();
        let mut matches: Vec<_> = self.profiles[&self.provider]["models"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(Value::as_str)
            .filter(|id| {
                id.to_lowercase().contains(&query)
                    || self.model_label(id).to_lowercase().contains(&query)
            })
            .collect();
        let typed = self.fields[1].trim();
        if self.model_only && !self.managed() && !typed.is_empty() && !matches.contains(&typed) {
            matches.push(typed);
        }
        matches
    }

    pub fn update_models(&mut self, payload: &Value) {
        if !self.model_only || payload["provider"].as_str() != Some(self.provider.as_str()) {
            return;
        }
        if let Some(models) = payload["models"].as_array() {
            let profile = &mut self.profiles[&self.provider];
            profile["labels"] = payload["labels"].clone();
            let preferred = profile["model"].as_str().unwrap_or("").to_owned();
            let mut ids = Vec::new();
            if models.iter().any(|id| id.as_str() == Some(&preferred)) {
                ids.push(json!(preferred));
            }
            ids.extend(
                models
                    .iter()
                    .filter(|id| id.as_str() != Some(&preferred))
                    .cloned(),
            );
            profile["models"] = Value::Array(ids);
            self.model_index = self
                .model_index
                .min(self.model_matches().len().saturating_sub(1));
        }
        self.error = payload["error"].as_str().unwrap_or("").to_string();
    }

    fn save(&mut self, bridge: &mut BridgeProcess) -> io::Result<()> {
        if self.model_only {
            if let Some(model) = self.model_matches().get(self.model_index) {
                bridge.send(
                    "use_model",
                    json!({"provider":self.provider, "model":model}),
                )?;
                self.saving = true;
            }
            return Ok(());
        }
        let key = if self.retain_key && self.fields[2].is_empty() {
            None
        } else {
            Some(&self.fields[2])
        };
        bridge.send("save_api", json!({"provider":self.provider, "base_url":self.fields[0],"model":self.fields[1],"api_key":key}))?;
        self.saving = true;
        Ok(())
    }
}

pub fn handle_key(app: &mut AppState, bridge: &mut BridgeProcess, key: KeyEvent) -> io::Result<()> {
    let form = app.api.as_mut().unwrap();
    if form.saving {
        return Ok(());
    }
    if form.picking {
        match key.code {
            KeyCode::Esc => app.api = None,
            KeyCode::Up => form.selected = form.selected.saturating_sub(1),
            KeyCode::Down => {
                form.selected = (form.selected + 1).min(form.choices().len().saturating_sub(1))
            }
            KeyCode::Char('s')
                if !form.model_only && key.modifiers.contains(KeyModifiers::CONTROL) =>
            {
                if let Some(id) = form.choices().get(form.selected).cloned().cloned() {
                    form.choose(&id);
                    form.picking = false;
                    if !form.fields[1].is_empty() {
                        form.save(bridge)?;
                    }
                }
            }
            KeyCode::Enter => {
                if let Some(id) = form.choices().get(form.selected).cloned().cloned() {
                    form.choose(&id);
                    form.picking = false;
                    if form.model_only {
                        form.error.clear();
                        if id == "chatgpt" {
                            form.profiles[&id]["models"] = json!([]);
                            form.error = "Loading ChatGPT models…".into();
                        }
                        bridge.send(
                            "list_model_choices",
                            json!({"provider":id, "refresh":id == "openai"}),
                        )?;
                    }
                }
            }
            KeyCode::Backspace => {
                form.query.pop();
                form.selected = 0;
            }
            KeyCode::Char(ch) if !key.modifiers.contains(KeyModifiers::CONTROL) => {
                form.insert(&ch.to_string())
            }
            _ => {}
        }
        return Ok(());
    }
    let first = if form.key_only() {
        2
    } else {
        usize::from(form.managed())
    };
    match key.code {
        KeyCode::Esc => {
            form.picking = true;
            form.query.clear();
            form.selected = form
                .order
                .iter()
                .position(|id| id == &form.provider)
                .unwrap_or(0);
        }
        KeyCode::Enter if form.model_only => form.save(bridge)?,
        KeyCode::F(5) if form.model_only && form.provider == "openai" => {
            form.error = "Loading endpoint models…".into();
            bridge.send(
                "list_model_choices",
                json!({"provider":"openai","refresh":true}),
            )?;
        }
        KeyCode::Tab | KeyCode::BackTab if form.model_only => {}
        KeyCode::BackTab => form.focus(if form.active == first {
            2
        } else {
            form.active - 1
        }),
        KeyCode::Up if form.active == 1 => form.model_index = form.model_index.saturating_sub(1),
        KeyCode::Down if form.active == 1 => {
            form.model_index =
                (form.model_index + 1).min(form.model_matches().len().saturating_sub(1))
        }
        KeyCode::Right if form.active == 1 && form.cursor == form.fields[1].chars().count() => {
            if let Some(id) = form
                .model_matches()
                .get(form.model_index)
                .map(|id| id.to_string())
            {
                form.fields[1] = id;
                form.focus(1);
            }
        }
        KeyCode::Tab => form.focus(if form.active == 2 {
            first
        } else {
            form.active + 1
        }),
        KeyCode::Enter if form.active < 2 => form.focus(form.active + 1),
        KeyCode::Enter => form.save(bridge)?,
        KeyCode::Char('s') if key.modifiers.contains(KeyModifiers::CONTROL) => form.save(bridge)?,
        KeyCode::Left => form.cursor = form.cursor.saturating_sub(1),
        KeyCode::Right => {
            form.cursor = (form.cursor + 1).min(form.fields[form.active].chars().count())
        }
        KeyCode::Home => form.cursor = 0,
        KeyCode::End => form.cursor = form.fields[form.active].chars().count(),
        KeyCode::Backspace if form.cursor > 0 => {
            let end = form.index();
            form.model_index = 0;
            form.cursor -= 1;
            let start = form.index();
            form.fields[form.active].replace_range(start..end, "");
        }
        KeyCode::Char('u') if key.modifiers.contains(KeyModifiers::CONTROL) => {
            form.model_index = 0;
            form.fields[form.active].clear();
            form.cursor = 0;
            if form.active == 2 {
                form.retain_key = false;
            }
        }
        KeyCode::Char(ch) if !key.modifiers.contains(KeyModifiers::CONTROL) => {
            form.insert(&ch.to_string())
        }
        _ => {}
    }
    Ok(())
}
