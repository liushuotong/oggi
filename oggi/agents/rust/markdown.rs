use crossterm::event::KeyCode;
use ratatui::{
    layout::{Constraint, Layout},
    style::{Color, Modifier, Style},
    text::Text,
    widgets::{Paragraph, Wrap},
    Frame,
};
use tui_markdown::{from_str_with_options, Options, StyleSheet};

#[derive(Clone)]
struct TerminalStyle;

impl StyleSheet for TerminalStyle {
    fn heading(&self, _level: u8) -> Style {
        Style::default()
            .fg(Color::Reset)
            .add_modifier(Modifier::BOLD)
    }
    fn heading_marker(&self, _level: u8) -> &str {
        ""
    }
    fn code(&self) -> Style {
        Style::default().add_modifier(Modifier::ITALIC)
    }
    fn code_block_fence(&self) -> &str {
        ""
    }
}

pub(crate) fn render(source: &str, width: u16) -> Text<'_> {
    let mut text = from_str_with_options(source, &Options::new(TerminalStyle).table_width(width));
    // The upstream renderer also assigns its own colors to links and alerts.
    for line in &mut text.lines {
        line.style.fg = None;
        line.style.bg = None;
        for span in &mut line.spans {
            span.style.fg = None;
            span.style.bg = None;
        }
    }
    text
}

/// Source ranges let the composer style Markdown without changing the editable text.
pub(crate) fn source_styles(
    source: &str,
) -> impl Iterator<Item = (std::ops::Range<usize>, Style)> + '_ {
    use pulldown_cmark::{Event, Options, Parser, Tag};
    Parser::new_ext(source, Options::ENABLE_STRIKETHROUGH)
        .into_offset_iter()
        .filter_map(|(event, range)| {
            let style = match event {
                Event::Start(Tag::Heading { .. }) => TerminalStyle.heading(1),
                Event::Start(Tag::Strong) => Style::default().add_modifier(Modifier::BOLD),
                Event::Start(Tag::Emphasis) => Style::default().add_modifier(Modifier::ITALIC),
                Event::Start(Tag::Strikethrough) => {
                    Style::default().add_modifier(Modifier::CROSSED_OUT)
                }
                Event::Start(Tag::Link { .. }) => Style::default()
                    .fg(Color::Reset)
                    .add_modifier(Modifier::UNDERLINED),
                Event::Start(Tag::CodeBlock(_)) | Event::Code(_) => TerminalStyle.code(),
                _ => return None,
            };
            Some((range, style))
        })
}

#[derive(Default)]
pub(crate) struct Document {
    pub title: String,
    pub source: String,
    offset: u16,
    last: u16,
    page: u16,
}

impl Document {
    pub fn new(title: String, source: String) -> Self {
        Self {
            title,
            source,
            ..Self::default()
        }
    }

    pub fn navigate(&mut self, key: KeyCode) {
        self.offset = match key {
            KeyCode::Home => 0,
            KeyCode::End => self.last,
            KeyCode::Up => self.offset.saturating_sub(1),
            KeyCode::Down => self.offset.saturating_add(1),
            KeyCode::PageUp => self.offset.saturating_sub(self.page),
            KeyCode::PageDown | KeyCode::Char(' ') => self.offset.saturating_add(self.page),
            _ => self.offset,
        }
        .min(self.last);
    }

    pub fn draw(&mut self, frame: &mut Frame) {
        let [title, body, footer] = Layout::vertical([
            Constraint::Length(1),
            Constraint::Min(1),
            Constraint::Length(1),
        ])
        .areas(frame.area());
        let content = Paragraph::new(render(&self.source, body.width)).wrap(Wrap { trim: false });
        self.page = body.height.saturating_sub(1).max(1);
        self.last = content
            .line_count(body.width.max(1))
            .saturating_sub(body.height as usize)
            .min(u16::MAX as usize) as u16;
        self.offset = self.offset.min(self.last);
        frame.render_widget(
            Paragraph::new(self.title.as_str())
                .style(Style::default().add_modifier(Modifier::BOLD)),
            title,
        );
        frame.render_widget(content.scroll((self.offset, 0)), body);
        frame.render_widget(
            Paragraph::new("↑↓ scroll   PgUp/PgDn page   Esc back")
                .style(Style::default().add_modifier(Modifier::DIM)),
            footer,
        );
    }
}
