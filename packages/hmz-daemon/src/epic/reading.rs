//! A chat read back off its own record.

use std::io::{self, ErrorKind};
use std::path::{Path, PathBuf};

use serde_json::{Map, Value};

use super::{CHATTED, under};

/// One agent a run was given, as its record says it.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Agent {
    pub role: String,
    pub backend: String,
    pub model: String,
    /// `auto` for the CLI's own default.
    pub effort: String,
    /// The account, or "" for this machine's own.
    pub provider: String,
    /// What the agent is called, which its sessions are written down under.
    pub name: String,
}

impl Agent {
    /// What it runs, as `-a` spells one after its role.
    pub fn spec(&self) -> String {
        let effort = if self.effort.is_empty() {
            "auto"
        } else {
            &self.effort
        };
        let at = if self.provider.is_empty() { "" } else { "@" };
        let (cli, provider, model) = (&self.backend, &self.provider, &self.model);
        format!("{cli}{at}{provider}/{model}:{effort}")
    }

    pub fn to_json(&self) -> Value {
        serde_json::json!({
            "agent": self.role, "backend": self.backend, "model": self.model,
            "effort": self.effort, "provider": self.provider, "name": self.name,
        })
    }

    fn read(said: &Value) -> Self {
        let text = |name: &str| said[name].as_str().unwrap_or("").to_owned();
        Self {
            role: text("agent"),
            backend: text("backend"),
            model: text("model"),
            effort: text("effort"),
            provider: text("provider"),
            name: text("name"),
        }
    }
}

/// One session a run opened.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Kept {
    pub backend: String,
    pub ident: String,
    /// Where it is kept, from the record's directory where it is kept in it.
    pub at: String,
}

/// The directory one session of a chat is kept under.
pub fn where_kept(chat: &Path, session: &Kept) -> PathBuf {
    chat.join(&session.at)
}

/// A chat, as its record tells it.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Had {
    pub at: PathBuf,
    pub task: String,
    pub workspace: String,
    pub agents: Vec<Agent>,
    pub sessions: Vec<Kept>,
    pub prefer: String,
    pub permission: String,
    pub workdir: String,
    pub env: String,
    pub ai: bool,
}

/// The events of a record read whole: none for one nothing was written to.
fn events(data: &[u8]) -> io::Result<Vec<Map<String, Value>>> {
    let unread = |why: &str| io::Error::new(ErrorKind::InvalidData, why.to_owned());
    let mut said = Vec::new();
    for line in data
        .split(|one| *one == b'\n')
        .filter(|one| !one.is_empty())
    {
        said.push(serde_json::from_slice::<Map<String, Value>>(line));
    }
    // One that a process died writing is no line yet; any other has to be one.
    if !data.ends_with(b"\n") && said.len() > 1 && said.last().is_some_and(Result::is_err) {
        said.pop();
    }
    let said: Result<Vec<_>, _> = said.into_iter().collect();
    let said = said.map_err(|_| unread("it is not whole"))?;
    let began = |one: &Map<String, Value>| one.get("event") == Some(&Value::from("began"));
    match said.split_first() {
        Some((first, _)) if !began(first) => Err(unread("it does not say it began")),
        Some((_, rest)) if rest.iter().any(began) => Err(unread("it says it began more than once")),
        _ => Ok(said),
    }
}

/// What a chat was: None for a directory that holds no chat, and an error for a record there
/// that cannot be read.
pub fn read_chat(at: &Path) -> io::Result<Option<Had>> {
    let data = match std::fs::read(at.join(CHATTED)) {
        Err(why) if matches!(why.kind(), ErrorKind::NotFound | ErrorKind::NotADirectory) => {
            return Ok(None);
        }
        data => data?,
    };
    let events = events(&data)?;
    let Some(began) = events.first() else {
        return Ok(None);
    };
    let is = |one: &Map<String, Value>, event: &str| {
        one.get("event").and_then(Value::as_str) == Some(event)
    };
    let text = |one: &Map<String, Value>, name: &str| {
        one.get(name)
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_owned()
    };
    // What the last line to say each says, `began` among them.
    let last = |name: &str| {
        let mut set = events
            .iter()
            .rev()
            .filter(|one| is(one, "began") || is(one, "set"));
        set.find_map(|one| one.get(name))
    };
    let said = |name| last(name).and_then(Value::as_str).unwrap_or("").to_owned();
    let agents = last("agents").and_then(Value::as_array);
    let opened = events.iter().filter(|one| is(one, "opened"));
    Ok(Some(Had {
        at: at.to_owned(),
        task: text(began, "task"),
        workspace: text(began, "workspace"),
        agents: agents.into_iter().flatten().map(Agent::read).collect(),
        sessions: opened
            .map(|one| Kept {
                backend: text(one, "backend"),
                ident: text(one, "session"),
                at: text(one, "where"),
            })
            .collect(),
        prefer: said("prefer"),
        permission: said("permission"),
        workdir: text(began, "workdir"),
        env: said("env"),
        ai: began.get("ai") == Some(&Value::Bool(true)),
    }))
}

/// The directory of a chat of a workspace, by its name.
pub fn find_chat(chats: &Path, workspace: &Path, name: &str) -> Option<PathBuf> {
    let plain = !name.is_empty() && !name.starts_with('.') && !name.contains(['/', '\\', '\0']);
    let at = under(chats, workspace).join(name);
    (plain && at.join(CHATTED).is_file()).then_some(at)
}
