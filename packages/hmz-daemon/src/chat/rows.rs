//! A chat as `chat.*` answers it: its row, and the whole of it.

use std::path::Path;

use serde_json::{Map, Value, json};

use super::PERMISSION;
use super::figures::labelled;
use super::shelf::folderless;
use crate::api::workspace::resolved;
use crate::epic::{CHATTED, Had, Kept};
use crate::places::Places;

/// How long a title is, at most.
pub const TITLE: usize = 240;

pub fn cut(said: &str, most: usize) -> String {
    said.chars().take(most).collect()
}

/// How a chat stands: where a host holds it, as that host says, `going` being whether another
/// process does where none does.
struct Standing<'a> {
    status: Option<&'a Value>,
    going: bool,
}

impl Standing<'_> {
    /// The questions its assistant waits on mid-turn, each `<run>:<question>`.
    fn asking(&self) -> Vec<String> {
        let pending = self.status.and_then(|one| one["pending"].as_array());
        let asked = pending
            .into_iter()
            .flatten()
            .filter(|one| one["mode"] == "ask");
        let run = self.status.and_then(|one| one["run"].as_u64()).unwrap_or(0);
        asked
            .map(|one| format!("{run}:{}", one["question"].as_str().unwrap_or("")))
            .collect()
    }

    fn state(&self, story: &Had) -> &'static str {
        match self.status {
            None if story.how == "failed" => "failed",
            None if self.going => "going",
            None => "resting",
            Some(_) if !self.asking().is_empty() => "asking",
            Some(status) if status["turn"] == "running" => "turn",
            Some(_) => "going",
        }
    }
}

/// One chat as a chat row.
pub fn row(places: &Places, story: &Had, status: Option<&Value>, going: bool) -> Value {
    let stands = Standing { status, going };
    let assistant = story.agents.last();
    let workspace = match story.workspace.as_str() {
        "" => String::new(),
        said => resolved(Path::new(said)),
    };
    let mut workdir = match story.workdir.as_str() {
        "" => workspace.clone(),
        said => said.to_owned(),
    };
    // Where the host says it works, which is ahead of its record until something is said.
    let held = status.and_then(|one| one["env"].as_str());
    let placed = held.filter(|one| !one.is_empty()).unwrap_or(&story.env);
    let env = if placed.is_empty() {
        format!("local/{}", workdir.trim_start_matches('/'))
    } else {
        let at = placed.split_once('/').map_or("", |one| one.1);
        workdir = if at.starts_with('~') {
            at.to_owned()
        } else {
            format!("/{at}")
        };
        placed.to_owned()
    };
    json!({
        "id": story.name(),
        "title": cut(&story.title, TITLE),
        "workspace": workspace,
        "folderless": folderless(places, &workspace),
        "workdir": workdir,
        "env": env,
        "agent": assistant.map_or(String::new(), |one| one.spec()),
        "model": assistant.map_or("", |one| &one.model),
        "began": story.began,
        "updated": story.updated,
        "state": stands.state(story),
        "slot": status.map_or(&json!(""), |one| &one["slot"]),
        "asking": stands.asking(),
        "permission": match story.permission.as_str() {
            "" => PERMISSION,
            said => said,
        },
        "archived": story.archived,
        "spent": labelled(story.spent.as_ref()),
    })
}

/// One chat, whole, but for its trace.
pub fn detail(places: &Places, story: &Had, status: Option<&Value>, going: bool) -> Value {
    let agents = story.agents.iter().map(|one| {
        let name = if one.name.is_empty() {
            &one.role
        } else {
            &one.name
        };
        json!({
            "name": name, "role": one.role, "runs": one.spec(), "backend": one.backend,
            "model": one.model, "effort": one.effort, "provider": one.provider,
        })
    });
    let sessions = story.sessions.iter().map(|one| {
        // As an earlier release wrote where its harness ran.
        let harness = match one.harness.as_str() {
            "self" => "env",
            said => said,
        };
        json!({
            "agent": one.agent, "backend": one.backend, "provider": one.provider,
            "ident": one.ident, "name": one.name, "at": one.opened, "flow": "",
            "parent": one.parent, "record": CHATTED, "where": one.at, "harness": harness,
        })
    });
    let before = |one: &&Kept| one.opened < story.reopened;
    let more = json!({
        "at": story.at,
        "task": story.task,
        "prefer": story.prefer,
        "forked": story.forked,
        "adopted": story.adopted,
        "agents": agents.collect::<Vec<_>>(),
        "sessions": sessions.collect::<Vec<_>>(),
        "earlier": story.sessions.iter().filter(before).count(),
        "backup": story.backup,
        "backed": story.backed,
    });
    let mut whole = row(places, story, status, going);
    if let (Value::Object(whole), Value::Object(more)) = (&mut whole, more) {
        whole.extend::<Map<_, _>>(more);
    }
    whole
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::epic::read_chat;

    #[test]
    fn a_row_is_what_the_record_and_the_host_holding_it_say() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        let lines = |more: &str| {
            let began = json!({
                "event": "began", "at": "1", "task": "x".repeat(300), "workspace": "/no/w",
                "workdir": "/no/w/tree",
            });
            let at = tempfile::tempdir().unwrap();
            std::fs::write(at.path().join(CHATTED), format!("{began}\n{more}")).unwrap();
            read_chat(at.path()).unwrap().unwrap()
        };
        let story = lines("");
        let said = row(&places, &story, None, false);
        assert_eq!(said["title"].as_str().unwrap().len(), TITLE);
        assert_eq!(said["workdir"], json!("/no/w/tree"));
        assert_eq!(said["env"], json!("local/no/w/tree"));
        assert_eq!(
            (&said["state"], &said["agent"]),
            (&json!("resting"), &json!(""))
        );
        assert_eq!(said["spent"], Value::Null);
        assert_eq!(row(&places, &story, None, true)["state"], json!("going"));

        let failed = lines("{\"event\": \"ended\", \"how\": \"failed\"}\n");
        assert_eq!(row(&places, &failed, None, false)["state"], json!("failed"));

        // A host is ahead of the record.
        let asked = |mode: &str| json!([{"question": "q1", "mode": mode}]);
        let mut status = json!({
            "slot": "chat:1", "run": 2, "turn": "running", "env": "ssh@box/~/repo",
            "pending": asked("ask"),
        });
        let said = row(&places, &failed, Some(&status), false);
        assert_eq!(
            (&said["state"], &said["slot"]),
            (&json!("asking"), &json!("chat:1"))
        );
        assert_eq!(said["asking"], json!(["2:q1"]));
        assert_eq!(
            (&said["env"], &said["workdir"]),
            (&status["env"], &json!("~/repo"))
        );
        status["pending"] = asked("listen");
        assert_eq!(
            row(&places, &story, Some(&status), false)["state"],
            json!("turn")
        );
        status["turn"] = json!("done");
        assert_eq!(
            row(&places, &story, Some(&status), false)["state"],
            json!("going")
        );
    }
}
