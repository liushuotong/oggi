//! Local directory navigation. The bridge commits a move only after Enter.
use crossterm::event::{KeyCode, KeyEvent, KeyModifiers};
use ratatui::{
    layout::{Constraint, Layout},
    style::{Color, Modifier, Style},
    text::{Line, Span},
    widgets::Paragraph,
    Frame,
};
use serde_json::{json, Value};
use std::{
    fs, io,
    path::{Path, PathBuf, MAIN_SEPARATOR},
};
use unicode_width::{UnicodeWidthChar, UnicodeWidthStr};

pub(crate) fn tail(text: &str, width: usize) -> String {
    if text.width() <= width {
        return text.to_owned();
    }
    if width == 0 {
        return String::new();
    }
    let mut remaining = width - 1;
    let mut start = text.len();
    for (at, ch) in text.char_indices().rev() {
        let Some(left) = remaining.checked_sub(ch.width().unwrap_or(0)) else {
            break;
        };
        start = at;
        remaining = left;
    }
    format!("…{}", &text[start..])
}

fn directories(root: &Path) -> io::Result<Vec<String>> {
    let mut names = Vec::new();
    for entry in fs::read_dir(root)?.flatten() {
        let Ok(kind) = entry.file_type() else {
            continue;
        };
        if kind.is_dir() || (kind.is_symlink() && entry.path().is_dir()) {
            if let Ok(name) = entry.file_name().into_string() {
                if !name.chars().any(char::is_control) {
                    names.push(name);
                }
            }
        }
    }
    names.sort_by_cached_key(|s| s.to_lowercase());
    Ok(names)
}

fn split_path<'a>(base: &Path, home: &Path, text: &'a str) -> (PathBuf, &'a str, &'a str) {
    let at = text.rfind(std::path::is_separator).map_or(0, |i| i + 1);
    let (prefix, leaf) = text.split_at(at);
    let folder = match Path::new(prefix).strip_prefix("~") {
        Ok(rest) => home.join(rest),
        Err(_) => base.join(prefix),
    };
    (folder, prefix, leaf)
}

#[derive(Default)]
pub(crate) struct Completions {
    root: PathBuf,
    names: Vec<String>,
}

impl Completions {
    pub fn suggest(&mut self, base: &Path, home: &Path, arg: &str) -> Vec<Value> {
        let arg = arg.trim_start().trim_start_matches(['"', '\'']);
        if arg == "-" || base.as_os_str().is_empty() {
            return vec![];
        }
        let (folder, prefix, leaf) = split_path(base, home, arg);
        if folder != self.root {
            self.names = directories(&folder).unwrap_or_default();
            self.root = folder;
        }
        let needle = leaf.to_lowercase();
        self.names
            .iter()
            .filter(|n| {
                (!n.starts_with('.') || leaf.starts_with('.'))
                    && n.to_lowercase().starts_with(&needle)
            })
            .take(80)
            .map(|n| {
                let text = format!("/cd {prefix}{n}{MAIN_SEPARATOR}");
                json!({"usage":text,"display_name":format!("{n}{MAIN_SEPARATOR}"),
                    "insert_text":text,"action_on_enter":"execute","directory":true})
            })
            .collect()
    }
}

struct Entry {
    path: PathBuf,
    label: String,
    kind: &'static str,
}

pub(crate) struct Picker {
    base: PathBuf,
    home: PathBuf,
    recent: Vec<PathBuf>,
    entries: Vec<Entry>,
    selected: usize,
    query: String,
    error: String,
    cache: Completions,
}

pub(crate) enum Action {
    Stay,
    Close,
    Choose(PathBuf),
}

impl Picker {
    pub fn new(payload: &Value) -> Self {
        let mut picker = Self {
            base: PathBuf::from(payload["path"].as_str().unwrap_or(".")),
            home: PathBuf::from(payload["home"].as_str().unwrap_or("")),
            recent: payload["recent"]
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(Value::as_str)
                .map(PathBuf::from)
                .collect(),
            entries: Vec::new(),
            selected: 0,
            query: String::new(),
            error: String::new(),
            cache: Completions::default(),
        };
        picker.refresh();
        picker
    }

    fn refresh(&mut self) {
        self.selected = 0;
        self.error.clear();
        self.entries.clear();
        let (folder, prefix, leaf) = split_path(&self.base, &self.home, &self.query);
        let query = leaf.to_lowercase();
        let mut add = |path: PathBuf, label: String, kind| {
            if label.to_lowercase().contains(&query) && !label.chars().any(char::is_control) {
                self.entries.push(Entry { path, label, kind });
            }
        };
        if leaf.is_empty() {
            add(folder.clone(), folder.display().to_string(), "Chats");
        }
        if prefix.is_empty() {
            for path in &self.recent {
                add(path.clone(), path.display().to_string(), "Recent");
            }
            if let Some(parent) = folder.parent() {
                add(parent.to_owned(), "..".into(), "Parent");
            }
            if self.home != folder {
                add(self.home.clone(), "~".into(), "Home");
            }
        }
        if self.cache.root != folder {
            match directories(&folder) {
                Ok(names) => {
                    self.cache = Completions {
                        root: folder.clone(),
                        names,
                    }
                }
                Err(e) => {
                    self.error = e.to_string();
                    self.entries.clear();
                    return;
                }
            }
        }
        for name in &self.cache.names {
            if !name.starts_with('.') || leaf.starts_with('.') {
                add(
                    folder.join(name),
                    format!("{name}{MAIN_SEPARATOR}"),
                    "Folder",
                );
            }
        }
        if !self.query.is_empty() {
            let exact = if self.query == "~" {
                self.home.clone()
            } else {
                folder.join(leaf)
            };
            if let Some(index) = self.entries.iter().position(|e| e.path == exact) {
                self.selected = index;
            }
        }
    }

    pub fn insert(&mut self, text: &str) {
        self.query.extend(text.chars().filter(|c| !c.is_control()));
        self.refresh();
    }

    pub fn scroll(&mut self, delta: isize) {
        self.selected = self
            .selected
            .saturating_add_signed(delta)
            .min(self.entries.len().saturating_sub(1));
    }

    pub fn key(&mut self, key: KeyEvent) -> Action {
        let control = key.modifiers.contains(KeyModifiers::CONTROL);
        let dest = match key.code {
            KeyCode::Esc => return Action::Close,
            KeyCode::Char('c') if control => return Action::Close,
            KeyCode::Enter => {
                if let Some(entry) = self.entries.get(self.selected) {
                    return Action::Choose(entry.path.clone());
                }
                return Action::Stay;
            }
            KeyCode::Tab | KeyCode::Right => {
                self.entries.get(self.selected).map(|e| e.path.clone())
            }
            KeyCode::Left => self.base.parent().map(Path::to_owned),
            KeyCode::Backspace if self.query.is_empty() => self.base.parent().map(Path::to_owned),
            _ => {
                match key.code {
                    KeyCode::Up => self.scroll(-1),
                    KeyCode::Down => self.scroll(1),
                    KeyCode::PageUp => self.scroll(-8),
                    KeyCode::PageDown => self.scroll(8),
                    KeyCode::Home => self.selected = 0,
                    KeyCode::End => self.selected = self.entries.len().saturating_sub(1),
                    KeyCode::Char('u') if control => {
                        self.query.clear();
                        self.refresh();
                    }
                    KeyCode::Backspace => {
                        self.query.pop();
                        self.refresh();
                    }
                    KeyCode::Char(ch) if !control => self.insert(&ch.to_string()),
                    _ => {}
                }
                return Action::Stay;
            }
        };
        if let Some(path) = dest {
            self.base = path;
            self.query.clear();
            self.cache = Completions::default();
            self.refresh();
        }
        Action::Stay
    }

    pub fn draw(&self, frame: &mut Frame) {
        let area = frame.area();
        let layout = Layout::vertical([
            Constraint::Length(4),
            Constraint::Min(1),
            Constraint::Length(2),
        ])
        .split(area);
        let accent = Style::default()
            .fg(Color::LightCyan)
            .add_modifier(Modifier::BOLD);
        let muted = Style::default().add_modifier(Modifier::DIM);
        let head = vec![
            Line::from(vec![
                Span::styled("  Workspace   ", accent),
                Span::raw(tail(
                    &self.base.to_string_lossy(),
                    area.width.saturating_sub(14) as usize,
                )),
            ]),
            Line::default(),
            Line::from(vec![
                Span::styled("  Find  ", muted),
                Span::raw(tail(&self.query, area.width.saturating_sub(9) as usize)),
                Span::styled("▏", accent),
            ]),
        ];
        frame.render_widget(Paragraph::new(head), layout[0]);
        let start = (self.selected + 1).saturating_sub(layout[1].height as usize);
        let mut lines: Vec<Line> = self
            .entries
            .iter()
            .enumerate()
            .skip(start)
            .take(layout[1].height as usize)
            .map(|(i, e)| {
                let active = i == self.selected;
                Line::from(vec![
                    Span::styled(if active { "› " } else { "  " }, accent),
                    Span::styled(format!("{:<13}", e.kind), muted),
                    Span::styled(
                        tail(&e.label, area.width.saturating_sub(15) as usize),
                        if active { accent } else { Style::default() },
                    ),
                ])
            })
            .collect();
        if self.entries.is_empty() {
            lines.push(Line::styled(
                if self.error.is_empty() {
                    "  No matching folders".to_string()
                } else {
                    format!("  {}", self.error)
                },
                muted,
            ));
        }
        frame.render_widget(Paragraph::new(lines), layout[1]);
        let preview = self
            .entries
            .get(self.selected)
            .map(|e| {
                format!(
                    "  {}",
                    tail(
                        &e.path.to_string_lossy(),
                        area.width.saturating_sub(2) as usize
                    )
                )
            })
            .unwrap_or_default();
        frame.render_widget(
            Paragraph::new(vec![
                Line::from(preview),
                Line::styled(
                    "  ↑↓ select   → browse   ← parent   Enter open workspace / chats   Esc cancel",
                    muted,
                ),
            ]),
            layout[2],
        );
    }
}

pub(crate) struct Chats {
    path: String,
    rows: Vec<Value>,
    matches: Vec<usize>,
    query: String,
    selected: usize,
    skipped: u64,
}

impl Chats {
    pub fn new(data: Value) -> Self {
        let mut rows = data["chats"].as_array().cloned().unwrap_or_default();
        if data["move"] == true {
            rows.insert(
                0,
                json!({"id":"move","title":"Continue this chat in the selected folder"}),
            );
        }
        rows.push(json!({"id":"new","title":"New conversation"}));
        Self {
            path: data["path"].as_str().unwrap_or_default().to_string(),
            skipped: data["skipped"].as_u64().unwrap_or(0),
            matches: (0..rows.len()).collect(),
            rows,
            query: String::new(),
            selected: 0,
        }
    }

    fn filter(&mut self) {
        self.selected = 0;
        let query = self.query.to_lowercase();
        self.matches = (0..self.rows.len())
            .filter(|i| {
                self.rows[*i]["title"]
                    .as_str()
                    .unwrap_or_default()
                    .to_lowercase()
                    .contains(&query)
            })
            .collect();
    }

    pub fn insert(&mut self, text: &str) {
        self.query.extend(text.chars().filter(|c| !c.is_control()));
        self.filter();
    }

    pub fn scroll(&mut self, n: isize) {
        self.selected = self
            .selected
            .saturating_add_signed(n)
            .min(self.matches.len().saturating_sub(1));
    }

    pub fn key(&mut self, key: KeyEvent) -> Option<Value> {
        let control = key.modifiers.contains(KeyModifiers::CONTROL);
        let id = match key.code {
            KeyCode::Enter => self.rows[*self.matches.get(self.selected)?]["id"].as_str()?,
            KeyCode::Char('n') if control => "new",
            _ => {
                match key.code {
                    KeyCode::Up => self.scroll(-1),
                    KeyCode::Down => self.scroll(1),
                    KeyCode::PageUp => self.scroll(-8),
                    KeyCode::PageDown => self.scroll(8),
                    KeyCode::Home => self.selected = 0,
                    KeyCode::End => self.selected = self.matches.len().saturating_sub(1),
                    KeyCode::Char('u') if control => {
                        self.query.clear();
                        self.filter();
                    }
                    KeyCode::Backspace => {
                        self.query.pop();
                        self.filter();
                    }
                    KeyCode::Char(ch) if !control => self.insert(&ch.to_string()),
                    _ => {}
                }
                return None;
            }
        };
        Some(json!({"id":id,"path":self.path}))
    }

    pub fn draw(&self, frame: &mut Frame) {
        let size = frame.area();
        let blocks = Layout::vertical([
            Constraint::Length(4),
            Constraint::Min(1),
            Constraint::Length(2),
        ])
        .split(size);
        let accent = Style::default()
            .fg(Color::LightCyan)
            .add_modifier(Modifier::BOLD);
        let dim = Style::default().add_modifier(Modifier::DIM);
        let width = usize::from(size.width);
        let head = vec![
            Line::from(vec![
                Span::styled("  Conversations   ", accent),
                Span::raw(tail(&self.path, width.saturating_sub(18))),
            ]),
            Line::default(),
            Line::from(vec![
                Span::styled("  Search  ", dim),
                Span::raw(tail(&self.query, width.saturating_sub(11))),
                Span::styled("▏", accent),
            ]),
        ];
        frame.render_widget(Paragraph::new(head), blocks[0]);
        let height = usize::from(blocks[1].height);
        let start = (self.selected + 1).saturating_sub(height);
        let mut lines = Vec::new();
        let mut detail = String::new();
        for (pos, index) in self.matches.iter().enumerate().skip(start).take(height) {
            let row = &self.rows[*index];
            let active = self.selected == pos;
            let title = row["title"].as_str().unwrap_or_default();
            let tag = match row["id"].as_str() {
                Some("new") => "New",
                Some("move") => "Move",
                Some("saved") => "Manual",
                _ if row["current"] == true => "Current",
                _ if row["draft"].as_u64().unwrap_or(0) > 0 => "Draft",
                _ => "Chat",
            };
            let mut spans = vec![Span::styled(if active { "› " } else { "  " }, accent)];
            if width >= 60 {
                spans.push(Span::styled(
                    format!("{:<18}", row["time"].as_str().unwrap_or("")),
                    dim,
                ));
            }
            spans.push(Span::styled(
                format!("{tag:<10}"),
                if active { accent } else { dim },
            ));
            spans.push(Span::styled(
                title,
                if active { accent } else { Style::default() },
            ));
            lines.push(Line::from(spans));
            if active && row["messages"].is_number() {
                detail = format!(
                    "  {} messages   ·   {} steps   ·   {}",
                    row["messages"],
                    row["draft"],
                    row["time"].as_str().unwrap_or_default()
                );
            }
        }
        if lines.is_empty() {
            lines.push(Line::styled("  No matching conversations", dim));
        }
        if self.skipped > 0 {
            detail.push_str(&format!("   {} unreadable", self.skipped));
        }
        frame.render_widget(Paragraph::new(lines), blocks[1]);
        frame.render_widget(
            Paragraph::new(vec![
                Line::from(detail),
                Line::styled("  ↑↓ select   Enter open   Ctrl+N new   Esc back", dim),
            ]),
            blocks[2],
        );
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn press(code: KeyCode) -> KeyEvent {
        KeyEvent::new(code, KeyModifiers::NONE)
    }
    #[test]
    fn navigation_and_tab_use_session_root() {
        let root = std::env::temp_dir().join(format!("oggi-picker-{}", std::process::id()));
        fs::create_dir(&root).unwrap();
        let path = root.join("Plant data");
        fs::create_dir_all(path.join("水稻")).unwrap();
        fs::write(root.join("Plant.txt"), b"").unwrap();
        let mut picker = Picker::new(&json!({"path":root,"home":root,"recent":[]}));
        picker.insert("plant");
        assert_eq!(picker.entries.len(), 1);
        picker.key(press(KeyCode::Right));
        assert_eq!(picker.base, path);
        picker.insert("水");
        assert!(
            matches!(picker.key(press(KeyCode::Enter)),Action::Choose(p) if p==path.join("水稻"))
        );
        picker.key(press(KeyCode::Left));
        assert_eq!(picker.base, root);
        assert!(matches!(picker.key(press(KeyCode::Esc)), Action::Close));
        let mut cache = Completions::default();
        let completions = cache.suggest(&root, &root, "Pla");
        assert_eq!(completions.len(), 1);
        assert_eq!(
            completions[0]["insert_text"],
            format!("/cd Plant data{MAIN_SEPARATOR}")
        );
        assert_eq!(cache.suggest(&path, &root, "~/Pla").len(), 1);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn chats_filter_chinese_titles_and_open_the_selected_id() {
        let mut chats = Chats::new(json!({"path":"/project", "chats":[
            {"id":"first","title":"Family analysis"},
            {"id":"other","title":"水稻基因组"}
        ]}));
        chats.insert("水稻");
        assert_eq!(chats.key(press(KeyCode::Enter)).unwrap()["id"], "other");
        chats.insert("none");
        assert!(chats.key(press(KeyCode::Enter)).is_none());
        let new = chats
            .key(KeyEvent::new(KeyCode::Char('n'), KeyModifiers::CONTROL))
            .unwrap();
        assert_eq!(new, json!({"path":"/project","id":"new"}));
    }

    #[test]
    fn short_path_keeps_last_folder() {
        assert_eq!(tail("/long/水稻", 6), "…/水稻");
        assert_eq!(tail("abc", 3), "abc");
    }
}
