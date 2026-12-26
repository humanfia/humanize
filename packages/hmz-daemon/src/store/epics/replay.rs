//! What a resumable run's journal holds, replayed as the engine that goes on from it does.

use std::collections::HashMap;
use std::io::{self, ErrorKind};
use std::path::Path;

use serde_json::{Map, Value};

use super::framed::{Event, framed, repr, truth};
use super::read::{brief, recorded, unread};
use super::{RESUME, journal, name_of};

const VERSION: i64 = 1;

/// One flow call as a journal left it.
struct Kept {
    state: Map<String, Value>,
}

/// What an earlier run left in its journal.
#[derive(Default)]
pub(super) struct Past {
    /// The call at the top, or None for a run that saved no progress.
    pub root: Option<i64>,
    calls: HashMap<i64, Kept>,
    /// How many calls each call made with each digest.
    under: HashMap<(i64, String), i64>,
}

/// A journal a run goes on from: every line a record the engine takes, the first its header.
/// One with no line saved nothing.
pub(super) fn replayable(data: &[u8]) -> Result<Past, String> {
    let (records, whole) = framed(data);
    if !whole {
        return Err("a line is not a record".into());
    }
    let mut past = Past::default();
    let Some((first, rest)) = records.split_first() else {
        return Ok(past);
    };
    let header = first.len() == 2
        && first.get("t").and_then(Value::as_str) == Some("journal")
        && first.get("v").and_then(Value::as_i64) == Some(VERSION);
    if !header {
        return Err(format!(
            "it does not begin as a journal of version {VERSION} does"
        ));
    }
    for (at, one) in rest.iter().enumerate() {
        // Named by where it is and its kind: what a flow kept is never said.
        replays(&mut past, one).map_err(|why| {
            let kind = match one.get("t") {
                Some(Value::String(kind)) => brief(kind),
                _ => "None".to_owned(),
            };
            format!(
                "record {} ({kind}) is no record replay takes ({why})",
                at + 1
            )
        })?;
    }
    Ok(past)
}

fn replays(past: &mut Past, one: &Event) -> Result<(), String> {
    let missing = |name: &str| format!("'{name}'");
    let number = |name: &str, least: i64| {
        let said = one.get(name).ok_or_else(|| missing(name))?;
        let number = said
            .as_i64()
            .ok_or_else(|| format!("{} is no integer", repr(said)))?;
        if number < least {
            return Err(format!("{number} is below {least}"));
        }
        Ok(number)
    };
    let string = |name: &str| {
        let said = one.get(name).ok_or_else(|| missing(name))?;
        said.as_str()
            .ok_or_else(|| format!("{} is no string", repr(said)))
    };
    let kind = one.get("t").and_then(Value::as_str).unwrap_or("");
    if kind == "call" {
        let (id, parent, digest) = (number("id", 1)?, number("parent", 0)?, string("digest")?);
        let seq = number("seq", 0)?;
        if one.contains_key("ref") {
            string("ref")?;
        }
        let made = past.under.entry((parent, digest.to_owned())).or_default();
        let known = parent == 0 || past.calls.contains_key(&parent);
        if past.calls.contains_key(&id)
            || !known
            || (parent == 0 && past.root.is_some())
            || seq != *made
        {
            return Err("a call no run makes".into());
        }
        *made += 1;
        past.calls.insert(id, Kept { state: Map::new() });
        if parent == 0 {
            past.root = Some(id);
        }
        return Ok(());
    }
    let noted: &[&str] = match kind {
        "set" | "del" | "end" => &[],
        "session" => &["role", "harness", "model", "session"],
        "tmp" => &["env", "kind", "name", "chain", "workdir"],
        _ => return Err("a record of no kind a run writes down".into()),
    };
    let id = number("id", 1)?;
    let kept = past.calls.get_mut(&id);
    let kept = kept.ok_or("a record of a call never made")?;
    match kind {
        "set" => {
            let value = one.get("value").ok_or_else(|| missing("value"))?;
            kept.state.insert(string("key")?.to_owned(), value.clone());
        }
        "del" => {
            kept.state.shift_remove(string("key")?);
        }
        "end" if one.get("ok").is_some_and(|ok| !ok.is_boolean()) => {
            return Err(format!("{} is no truth value", repr(&one["ok"])));
        }
        _ => {
            for name in noted {
                if one.get(*name).is_some_and(|said| !said.is_null()) {
                    string(name)?;
                }
            }
        }
    }
    Ok(())
}

/// What an epic's own flow kept, or an error where that cannot be told: a journal that cannot
/// be read whole, or that is not there of a flow that keeps one from its start.
pub fn state(at: &Path) -> io::Result<Map<String, Value>> {
    let name = name_of(at);
    let resumable = || -> io::Result<bool> {
        let events = recorded(&std::fs::read(journal(at))?)?;
        Ok(events
            .first()
            .is_some_and(|began| truth(began.get("resumable"))))
    };
    let data = match std::fs::read(at.join(RESUME)) {
        Err(why) if why.kind() == ErrorKind::NotFound => {
            if resumable()? {
                return Err(unread(format!(
                    "{name} keeps no {RESUME}, which its flow keeps"
                )));
            }
            return Ok(Map::new());
        }
        data => data?,
    };
    let past = replayable(&data)
        .map_err(|why| unread(format!("{name}'s {RESUME} cannot be read whole ({why})")))?;
    // Kept from the first with its header: one with no line lost what it held.
    if framed(&data).0.is_empty() && resumable()? {
        return Err(unread(format!("{name}'s {RESUME} holds no line")));
    }
    let Past {
        root, mut calls, ..
    } = past;
    let root = root.and_then(|root| calls.remove(&root));
    Ok(root.map(|one| one.state).unwrap_or_default())
}

#[cfg(test)]
mod tests {
    use super::*;

    const CALL: &str =
        r#"{"t": "call", "id": 1, "parent": 0, "digest": "d", "seq": 0, "ref": "f"}"#;

    fn past(lines: &[&str]) -> Result<Past, String> {
        let header = r#"{"t": "journal", "v": 1}"#;
        let said = [&[header], lines].concat().join("\n");
        replayable(format!("{said}\n").as_bytes())
    }

    #[test]
    fn what_a_run_kept_is_replayed() {
        let set = r#"{"t": "set", "id": 1, "key": "a", "value": 1}"#;
        let other = r#"{"t": "set", "id": 1, "key": "b", "value": [2]}"#;
        let gone = r#"{"t": "del", "id": 1, "key": "a"}"#;
        let said = past(&[CALL, set, other, gone, r#"{"t": "end", "id": 1}"#]).unwrap();
        assert_eq!(
            Value::Object(said.calls[&said.root.unwrap()].state.clone()),
            serde_json::json!({"b": [2]})
        );
        assert!(replayable(b"").unwrap().root.is_none());
        assert!(past(&[]).unwrap().root.is_none());
    }

    #[test]
    fn what_no_run_writes_is_refused() {
        for (lines, why) in [
            (vec![CALL, CALL], "a call no run makes"),
            (
                vec![r#"{"t": "set", "id": 1, "key": "a", "value": 1}"#],
                "never made",
            ),
            (vec![CALL, r#"{"t": "odd", "id": 1}"#], "of no kind"),
            (
                vec![CALL, r#"{"t": "end", "id": 1, "ok": 1}"#],
                "no truth value",
            ),
            (vec![r#"{"t": "call", "id": true}"#], "is no integer"),
            (vec!["[]"], "a line is not a record"),
        ] {
            let said = past(&lines).err().unwrap();
            assert!(said.contains(why), "{said}");
        }
        assert!(replayable(b"{\"t\": \"journal\", \"v\": 2}\n").is_err());
    }
}
