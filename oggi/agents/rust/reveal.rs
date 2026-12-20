// The bridge schedules one worker at a time. Keep its full answer in the
// transcript and reveal a UTF-8 prefix, never mutating history on a timer.
use crate::state::{append_transcript, AppState, ChatMessage};
use std::time::{Duration, Instant};

#[derive(Debug)]
pub(crate) struct Reveal {
    pub index: usize,
    end: usize,
    streamed: bool,
    last: Instant,
}

impl Reveal {
    fn new(index: usize, streamed: bool) -> Self {
        Self {
            index,
            end: 0,
            streamed,
            last: Instant::now(),
        }
    }
}

impl AppState {
    pub fn answer_chunk(&mut self, turn_id: u64, chunk: &str) {
        if chunk.is_empty() || self.cancelled_turn == Some(turn_id) {
            return;
        }
        if let Some(index) = self.provisional(turn_id) {
            self.transcript[index].text.push_str(chunk);
            return;
        }
        let index = append_transcript(
            self,
            ChatMessage {
                turn_id,
                role: "agent".into(),
                text: chunk.to_string(),
                item_type: "markdown".into(),
                status: String::new(),
                replace_key: String::new(),
            },
        );
        self.reveal = Some(Reveal::new(index, true));
    }

    fn provisional(&self, turn_id: u64) -> Option<usize> {
        let r = self.reveal.as_ref()?;
        (r.streamed && self.transcript[r.index].turn_id == turn_id).then_some(r.index)
    }

    pub fn add_message(&mut self, message: ChatMessage, restored: bool) {
        let id = message.turn_id;
        if !restored && message.role == "agent" {
            if let Some(index) = self.provisional(id) {
                let r = self.reveal.as_mut().unwrap();
                let shown = &self.transcript[index].text[..r.end];
                // A sanitized or reformatted answer may differ from the stream.
                // Never replay an already displayed prefix or slice a split glyph.
                if !message.text.starts_with(shown) {
                    r.end = message.text.len();
                }
                r.streamed = false;
                self.transcript[index] = message;
                return;
            }
            if id != 0
                && self.cancelled_turn != Some(id)
                && message.replace_key.is_empty()
                && matches!(message.item_type.as_str(), "markdown" | "message")
            {
                let index = append_transcript(self, message);
                self.reveal = Some(Reveal::new(index, false));
                return;
            }
        }
        append_transcript(self, message);
    }

    pub fn visible_len(&self, index: usize) -> usize {
        let text = &self.transcript[index].text;
        match &self.reveal {
            Some(r) if r.index == index => r.end,
            _ => text.len(),
        }
    }

    pub fn animating(&self) -> bool {
        self.stick_to_bottom
            && self
                .reveal
                .as_ref()
                .is_some_and(|r| r.end < self.transcript[r.index].text.len())
    }

    pub fn advance_answer(&mut self, now: Instant) -> bool {
        let Some(r) = self.reveal.as_mut() else {
            return false;
        };
        let text = &self.transcript[r.index].text;
        if !self.stick_to_bottom || r.end == text.len() {
            r.last = now;
            return false;
        }
        let elapsed = now.saturating_duration_since(r.last);
        if elapsed < Duration::from_millis(15) {
            return false;
        }
        r.last = now;
        let pending = &text[r.end..];
        // One code point per normal frame. Catch up on large tool outputs,
        // long pasted documents and delayed frames without a long playback tail.
        let count = pending.chars().count();
        let frames = (elapsed.as_millis() as usize / 15).clamp(1, 8);
        let step = (1 + count / 38) * frames;
        r.end += pending
            .char_indices()
            .nth(step)
            .map_or(pending.len(), |(i, _)| i);
        true
    }
}
