//! Every conversation there is on this machine, and the chats of those forgotten.

use std::io::ErrorKind;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

use anyhow::Context as _;
use serde_json::{Map, Value, json};

use super::machine::machine_id;
use crate::api::{DaemonApp, Part};
use crate::places::{atomic_write, make_private_dir};
use crate::session::lock;
use crate::store::secrets::utc_stamp;

/// One conversation, as it is kept: `id`, `title`, `scope`, `workspace`, `epic`, `nous`,
/// `preset`, `slot`, `latest`, `record`, `created` and `updated`.
pub type Entry = Map<String, Value>;

const KEPT: &str = "conversations.yaml";
const FORGOTTEN: &str = "forgotten.yaml";

pub struct Conversations {
    /// What holds them, which is the workspace of one that reaches the whole daemon.
    pub at: PathBuf,
    writing: Mutex<()>,
}

impl Part for Conversations {
    fn new(app: &DaemonApp) -> Self {
        Self::within(app.places.ai_dir().join(machine_id()))
    }
}

/// The text of one key of a conversation, or "".
pub fn text<'a>(one: &'a Entry, name: &str) -> &'a str {
    one.get(name).and_then(Value::as_str).unwrap_or("")
}

pub fn ident(one: &Entry) -> u64 {
    one.get("id").and_then(Value::as_u64).unwrap_or(0)
}

/// One scalar, its text in the double quotes of YAML with everything but ASCII escaped, as JSON
/// escapes it but for what JSON takes two escapes for, which YAML does not read.
fn scalar(one: &Value) -> String {
    let Value::String(one) = one else {
        return one.to_string();
    };
    let one: String = one
        .chars()
        .map(|one| match u32::from(one) {
            0x20..0x7f if !matches!(one, '"' | '\\') => one.to_string(),
            code @ ..0x10000 => format!("\\u{code:04x}"),
            code => format!("\\U{code:08x}"),
        })
        .collect();
    format!("\"{one}\"")
}

/// A list as YAML writes one, whose every reader reads its scalars alike: bare, a moment would be
/// read as one, and `no` as false.
fn yaml(held: &[Value]) -> String {
    let lines = held.iter().map(|one| match one {
        Value::Object(one) if !one.is_empty() => {
            let keys = one.iter().enumerate();
            let keys = keys.map(|(at, (key, value))| {
                let lead = if at == 0 { "- " } else { "  " };
                format!("{lead}{key}: {}\n", scalar(value))
            });
            keys.collect()
        }
        one => format!("- {}\n", scalar(one)),
    });
    let lines: String = lines.collect();
    if lines.is_empty() {
        return "[]\n".to_owned();
    }
    lines
}

impl Conversations {
    pub fn within(at: PathBuf) -> Self {
        Self {
            at,
            writing: Mutex::default(),
        }
    }

    /// The directory of its own a conversation works in.
    pub fn scratch(&self, ident: u64) -> PathBuf {
        self.at.join(ident.to_string())
    }

    /// What one of its files lists: nothing where there is none, and refused where it cannot be
    /// read, so that it is never written over as though it held nothing.
    fn read(&self, name: &str) -> anyhow::Result<Vec<Value>> {
        let at = self.at.join(name);
        let cannot = || format!("{} cannot be read: correct or remove it", at.display());
        let said = match std::fs::read_to_string(&at) {
            Err(why) if why.kind() == ErrorKind::NotFound => return Ok(Vec::new()),
            said => said.with_context(cannot)?,
        };
        let said: Option<Vec<Value>> = serde_yaml_ng::from_str(&said).with_context(cannot)?;
        Ok(said.unwrap_or_default())
    }

    /// Every conversation, in the order made.
    pub fn all(&self) -> Vec<Entry> {
        self.kept().unwrap_or_default()
    }

    fn kept(&self) -> anyhow::Result<Vec<Entry>> {
        let held = self.read(KEPT)?.into_iter();
        let held = held.filter_map(|one| match one {
            Value::Object(one) => Some(one),
            _ => None,
        });
        let held = held.filter(|one| one.get("id").is_some_and(Value::is_u64));
        Ok(held.collect())
    }

    pub fn of(&self, slot: &str) -> Option<Entry> {
        let mut held = self.all().into_iter();
        held.find(|one| text(one, "slot") == slot)
    }

    /// Whether a slot is no conversation's any more, as what keeps them says. Refused where that
    /// cannot be read, and false where there is none: it says of nothing that it was forgotten.
    pub fn lacks(&self, slot: &str) -> anyhow::Result<bool> {
        let is_there = self.at.join(KEPT).try_exists()?;
        let held = self.read(KEPT)?;
        Ok(is_there && !held.iter().any(|one| one["slot"] == slot))
    }

    /// The chat of every conversation that has one, kept or forgotten, by its name.
    pub fn records(&self) -> anyhow::Result<Vec<String>> {
        let kept = self.kept()?;
        let kept = kept.iter().map(|one| text(one, "record").to_owned());
        let forgotten = self.read(FORGOTTEN)?.into_iter();
        let forgotten = forgotten.filter_map(|one| one.as_str().map(str::to_owned));
        let all = kept.chain(forgotten);
        Ok(all.filter(|one| !one.is_empty()).collect())
    }

    /// As many of them as can be read: what is forgotten stays hidden where what is kept cannot
    /// be read, and the other way about.
    pub fn hidden(&self) -> Vec<String> {
        let kept = self.all().into_iter();
        let kept = kept.map(|one| text(&one, "record").to_owned());
        let forgotten = self.read(FORGOTTEN).unwrap_or_default().into_iter();
        let forgotten = forgotten.filter_map(|one| one.as_str().map(str::to_owned));
        let all = kept.chain(forgotten);
        all.filter(|one| !one.is_empty()).collect()
    }

    pub fn holds(&self, record: &str) -> bool {
        self.hidden().iter().any(|one| one == record)
    }

    /// Keeps a new conversation, `said` every key but those that are this one's to say, with a
    /// directory of its own.
    pub fn made(&self, said: Entry) -> anyhow::Result<Entry> {
        let _alone = lock(&self.writing);
        let mut held = self.kept()?;
        let next = held.iter().map(ident).max().unwrap_or(0) + 1;
        let now = utc_stamp();
        let mut made = Entry::new();
        made.insert("id".into(), json!(next));
        made.extend(said);
        for (key, value) in [("record", ""), ("created", &now), ("updated", &now)] {
            made.insert(key.into(), json!(value));
        }
        make_private_dir(&self.at)?;
        make_private_dir(&self.scratch(next))?;
        held.push(made.clone());
        self.writes(&held)?;
        Ok(made)
    }

    /// Writes down what changed of a conversation, where it is not forgotten.
    pub fn changed(&self, slot: &str, said: Entry) -> anyhow::Result<()> {
        let _alone = lock(&self.writing);
        let mut held = self.kept()?;
        let Some(one) = held.iter_mut().find(|one| text(one, "slot") == slot) else {
            return Ok(());
        };
        one.extend(said);
        self.writes(&held)
    }

    /// Forgets a conversation and its directory. `record` is its chat, as its host says it, where
    /// none is written down yet.
    pub fn forgot(&self, slot: &str, record: &str) -> anyhow::Result<()> {
        let _alone = lock(&self.writing);
        let mut held = self.kept()?;
        let Some(at) = held.iter().position(|one| text(one, "slot") == slot) else {
            return Ok(());
        };
        let gone = held.remove(at);
        let record = match text(&gone, "record") {
            "" => record,
            own => own,
        };
        if !record.is_empty() {
            // First, so that there is never a chat of hers that no file says is.
            let mut forgotten = self.read(FORGOTTEN)?;
            forgotten.push(json!(record));
            self.puts(FORGOTTEN, &forgotten)?;
        }
        self.writes(&held)?;
        // Ahead of the next one made, which may be given its id and so its directory.
        let _ = std::fs::remove_dir_all(self.scratch(ident(&gone)));
        Ok(())
    }

    /// Keeps the chat of a conversation forgotten before it was known off every list of chats.
    pub fn hides(&self, record: &str) -> anyhow::Result<()> {
        let _alone = lock(&self.writing);
        let mut forgotten = self.read(FORGOTTEN)?;
        if forgotten.iter().any(|one| one == record) {
            return Ok(());
        }
        forgotten.push(json!(record));
        self.puts(FORGOTTEN, &forgotten)
    }

    /// Has nothing written until this is let go of.
    #[cfg(test)]
    pub fn stalls(&self) -> std::sync::MutexGuard<'_, ()> {
        lock(&self.writing)
    }

    fn writes(&self, held: &[Entry]) -> anyhow::Result<()> {
        let held: Vec<Value> = held.iter().cloned().map(Value::Object).collect();
        self.puts(KEPT, &held)
    }

    fn puts(&self, name: &str, held: &[Value]) -> anyhow::Result<()> {
        make_private_dir(&self.at)?;
        let at: &Path = &self.at.join(name);
        atomic_write(at, yaml(held).as_bytes(), 0o600)
    }
}

#[cfg(test)]
mod tests {
    use std::os::unix::fs::PermissionsExt;

    use super::*;

    fn entry(said: Value) -> Entry {
        said.as_object().cloned().unwrap()
    }

    #[test]
    fn conversations_are_kept_one_after_another_and_forgotten_for_good() {
        let root = tempfile::tempdir().unwrap();
        let kept = Conversations::within(root.path().join("ai/m"));
        assert!(kept.all().is_empty());
        let first = kept
            .made(entry(
                json!({"title": "no: \"é\"\n\u{7f}\u{1f600}\\", "slot": "ai:1"}),
            ))
            .unwrap();
        let second = kept
            .made(entry(json!({"title": "2001-01-01", "slot": "ai:2"})))
            .unwrap();
        assert_eq!((ident(&first), ident(&second)), (1, 2));
        assert_eq!(kept.all(), [first.clone(), second.clone()]);
        assert!(kept.scratch(1).is_dir());
        let mode = |at: PathBuf| std::fs::metadata(at).unwrap().permissions().mode() & 0o777;
        assert_eq!(mode(kept.at.join(KEPT)), 0o600);
        assert_eq!(mode(kept.scratch(1)), 0o700);

        kept.changed("ai:1", entry(json!({"record": "a-chat"})))
            .unwrap();
        kept.changed("ai:9", entry(json!({"record": "none"})))
            .unwrap();
        assert_eq!(kept.records().unwrap(), ["a-chat"]);
        kept.forgot("ai:1", "another").unwrap();
        kept.forgot("ai:2", "named-late").unwrap();
        kept.forgot("ai:2", "again").unwrap();
        assert!(kept.all().is_empty() && !kept.scratch(1).exists());
        // Still hers, though there is no conversation.
        assert_eq!(kept.records().unwrap(), ["a-chat", "named-late"]);
        // One that cannot be read hides nothing less of the other.
        std::fs::write(kept.at.join(KEPT), "{").unwrap();
        assert!(kept.records().is_err() && kept.holds("a-chat"));
        std::fs::write(kept.at.join(KEPT), "[]").unwrap();
        // One more than the greatest kept.
        assert_eq!(ident(&kept.made(Entry::new()).unwrap()), 1);
    }

    proptest::proptest! {
        #[test]
        fn whatever_is_said_is_read_back(said in proptest::collection::vec("(?s).*", 0..4)) {
            let held: Vec<Value> = said.iter().map(|one| json!({"title": one, "id": 7})).collect();
            let read: Vec<Value> = serde_yaml_ng::from_str(&yaml(&held)).unwrap();
            proptest::prop_assert_eq!(read, held);
        }
    }

    /// As the daemon before this one wrote them.
    #[test]
    fn what_was_kept_before_is_read() {
        let root = tempfile::tempdir().unwrap();
        let said = "- id: 3\n  title: Hello\n  slot: ai:0a\n  created: '2026-01-02T03:04:05Z'\n\
                    - nothing\n- id: x\n";
        std::fs::write(root.path().join(KEPT), said).unwrap();
        let kept = Conversations::within(root.path().to_owned());
        let one = kept.of("ai:0a").unwrap();
        assert_eq!(
            (ident(&one), text(&one, "created")),
            (3, "2026-01-02T03:04:05Z")
        );
        assert_eq!(kept.all().len(), 1);
        std::fs::write(root.path().join(KEPT), "a: [").unwrap();
        assert!(kept.all().is_empty());
        // And never written over.
        assert!(kept.made(Entry::new()).is_err());
        assert!(kept.changed("ai:0a", Entry::new()).is_err());
        assert!(kept.forgot("ai:0a", "").is_err());
        let left = std::fs::read_to_string(root.path().join(KEPT)).unwrap();
        assert_eq!(left, "a: [");
    }
}
