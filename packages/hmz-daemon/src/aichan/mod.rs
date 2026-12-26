//! Ai-chan: her conversations, each a chat on a host of its own that reaches this daemon over a
//! scoped link, and what each may reach.

mod cli;
mod link;
mod links;
pub mod machine;
pub mod reach;
mod role;
pub mod store;
mod tools;

use std::sync::Arc;

use serde_json::Value;

pub use links::Links;
pub use role::role;
pub use store::{Conversations, Entry};

use crate::api::DaemonApp;

/// What the agent of a conversation is given as.
pub const ROLE: &str = "ai_chan";
/// What her session over her link says it is.
const KIND: &str = "ai-chan";
/// What a conversation may reach, widest first, and what it may change.
pub const SCOPES: [&str; 3] = ["daemon", "workspace", "epic"];
pub const PRESETS: [&str; 2] = [READ_ONLY, "danger-full-access"];
const READ_ONLY: &str = "read-only";

/// How much of what was last said in a conversation is kept as its `latest`.
const LATEST: usize = 120;

/// The conversations of this machine.
pub fn kept(app: &DaemonApp) -> Arc<Conversations> {
    app.part::<Conversations>()
}

/// Has the hosts of `ai:` slots started, and followed, as her conversations are.
pub fn begins(app: &Arc<DaemonApp>) {
    let links = app.part::<Links>();
    links.serves(app);
    let _ = app.hosts.ai.set(links);
}

/// What a conversation's `latest` is of something said in it: one line, cut short.
pub fn preview(said: &str) -> String {
    let said = said.split_whitespace().collect::<Vec<_>>().join(" ");
    said.chars().take(LATEST).collect()
}

/// What she last answered, as her host says it, which waits between turns on it: which wait that
/// is, another each turn, and what she said; or two "".
pub fn heard(status: &Value) -> (String, String) {
    let pending = status["pending"].as_array().into_iter().flatten();
    let last = pending.rev().find(|one| one["mode"] == "listen");
    last.map_or_else(Default::default, |one| {
        let text = |name: &str| one[name].as_str().unwrap_or("");
        (text("question").to_owned(), preview(text("text")))
    })
}

/// Whether her turn is open, as her host says it.
pub fn turning(status: &Value) -> bool {
    match status.get("turn") {
        Some(turn) => turn == "running",
        None => status["state"] == "running" && heard(status).0.is_empty(),
    }
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;

    #[test]
    fn what_she_last_said_is_the_wait_between_her_turns() {
        let status = json!({"turn": "done", "pending": [
            {"question": "q1", "mode": "listen", "text": "first"},
            {"question": "q2", "mode": "listen", "text": " a\n\n b  c "},
            {"question": "q3", "mode": "ask", "text": "which?"},
        ]});
        assert_eq!(heard(&status), ("q2".into(), "a b c".into()));
        assert!(!turning(&status));
        assert!(turning(&json!({"turn": "running"})));
        assert!(turning(&json!({"state": "running", "pending": []})));
        assert_eq!(heard(&json!({})), (String::new(), String::new()));
        assert_eq!(preview(&"é ".repeat(200)).chars().count(), LATEST);
    }
}
