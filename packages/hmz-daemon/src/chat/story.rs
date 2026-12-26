//! A chat as its record tells it, whole: what its row says, and what carrying it on goes on from.

use std::io::{self, ErrorKind};
use std::path::{Path, PathBuf};

use serde_json::{Map, Value, json};

use crate::epic::{Agent, CHATTED, SESSIONS};

/// One line of a record.
pub type Line = Map<String, Value>;

/// One session a chat opened.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Session {
    pub agent: String,
    pub backend: String,
    /// The account, or `local` for this machine's own.
    pub provider: String,
    pub ident: String,
    pub name: String,
    pub at: String,
    pub parent: String,
    /// Where it is kept, from the chat's directory where it is kept in it.
    pub kept: String,
    pub harness: String,
}

/// A chat, read off its record.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Story {
    /// Its directory, whose name is the chat's.
    pub at: PathBuf,
    pub task: String,
    pub workspace: String,
    pub began: String,
    /// When its record was last written.
    pub updated: String,
    /// How it last ended, or "" for one going, or whose process went.
    pub how: String,
    /// When it was last carried on, or "".
    pub reopened: String,
    pub agents: Vec<Agent>,
    /// Every session it opened, the oldest first.
    pub sessions: Vec<Session>,
    /// What every opening of it spent, or None where none says.
    pub spent: Option<Line>,
    pub backup: Vec<String>,
    /// How the last backup to each target went, by target.
    pub backed: Line,
    pub prefer: String,
    /// As its record gives it, or "" for a chat's own.
    pub permission: String,
    /// The title set, or else the one generated, or else its first line.
    pub title: String,
    pub archived: bool,
    pub workdir: String,
    pub env: String,
    pub forked: String,
    pub adopted: String,
    /// Whether it was copied as history, from storage of an earlier release.
    pub migrated: bool,
}

fn unread(why: &str) -> io::Error {
    io::Error::new(ErrorKind::InvalidData, why.to_owned())
}

/// The lines of a record, read whole, or none for one nothing was written to. What follows the
/// last newline is what a process was writing as it went, and no line.
pub fn recorded(data: &[u8]) -> io::Result<Vec<Line>> {
    if data.iter().all(|one| *one == b'\n') {
        return Ok(Vec::new());
    }
    let whole = data.iter().rposition(|one| *one == b'\n').unwrap_or(0);
    let lines = data[..whole].split(|one| *one == b'\n');
    let lines: Result<Vec<Line>, _> = lines
        .filter(|one| !one.is_empty())
        .map(serde_json::from_slice)
        .collect();
    let lines = lines.map_err(|_| unread("it is not whole"))?;
    let began = |one: &Line| is(one, "began");
    match lines.split_first() {
        Some((first, rest)) if began(first) => {
            if rest.iter().any(began) {
                return Err(unread("it says it began more than once"));
            }
            Ok(lines)
        }
        _ => Err(unread("it does not say it began")),
    }
}

fn is(line: &Line, event: &str) -> bool {
    line.get("event").and_then(Value::as_str) == Some(event)
}

fn text(line: &Line, name: &str) -> String {
    let said = line.get(name).and_then(Value::as_str);
    said.unwrap_or("").to_owned()
}

fn texts(said: Option<&Value>) -> Vec<String> {
    let said = said.and_then(Value::as_array).into_iter().flatten();
    said.filter_map(|one| one.as_str().map(str::to_owned))
        .collect()
}

fn agent(said: &Line) -> Agent {
    Agent {
        role: text(said, "agent"),
        backend: text(said, "backend"),
        model: text(said, "model"),
        effort: text(said, "effort"),
        provider: text(said, "provider"),
        name: text(said, "name"),
    }
}

/// The first line of what happened on this machine: nothing before the last import did.
pub(super) fn here(lines: &[Line]) -> usize {
    let imported = lines.iter().rposition(|one| is(one, "imported"));
    imported.map_or(0, |at| at + 1)
}

/// The session a line says was opened, or None for one whose names are no names of files.
pub(super) fn session(said: &Line, imported: bool) -> Option<Session> {
    let component = |name: &str| {
        let one = text(said, name);
        let plain = !one.is_empty() && one != "." && one != "..";
        (plain && !one.contains(['/', '\\', '\0', '*', '?', '['])).then_some(one)
    };
    let backend = component("backend")?;
    let kept = PathBuf::from(text(said, "where"));
    let first = kept.components().next();
    let first = first.map(|one| one.as_os_str().to_string_lossy().into_owned());
    if kept.is_relative()
        && first.is_some_and(|one| {
            // Among the chat's own files, a log could take the place of its record.
            one == CHATTED || kept.components().any(|one| one.as_os_str() == "..")
        })
    {
        return None;
    }
    let provider = text(said, "provider");
    let ident = if imported {
        component("session")?
    } else {
        Some(text(said, "session")).filter(|one| !one.is_empty())?
    };
    Some(Session {
        agent: text(said, "agent"),
        provider: if provider.is_empty() {
            crate::epic::LOCAL.to_owned()
        } else {
            provider
        },
        ident,
        name: component("name")?,
        at: text(said, "at"),
        parent: text(said, "parent"),
        kept: if imported && kept.is_absolute() {
            format!("{SESSIONS}/{backend}")
        } else {
            text(said, "where")
        },
        harness: text(said, "harness"),
        backend,
    })
}

impl Session {
    /// The directory it is kept under, laid out as its CLI lays out its home.
    pub fn kept_in(&self, chat: &Path) -> PathBuf {
        if self.kept.is_empty() {
            return chat.join(SESSIONS).join(&self.name);
        }
        chat.join(&self.kept)
    }
}

impl Story {
    /// The chat a directory holds: None where it holds none, and an error for a record there
    /// that cannot be read.
    pub fn read(at: &Path) -> io::Result<Option<Self>> {
        let data = match std::fs::read(at.join(CHATTED)) {
            Err(why) if matches!(why.kind(), ErrorKind::NotFound | ErrorKind::NotADirectory) => {
                return Ok(None);
            }
            data => data?,
        };
        Ok(Self::told(at, &recorded(&data)?))
    }

    pub fn told(at: &Path, lines: &[Line]) -> Option<Self> {
        let began = lines.first()?;
        let last_of = |event: &str| lines.iter().rposition(|one| is(one, event));
        let opening = last_of("reopened");
        let here = here(lines);
        let ended = lines[opening.unwrap_or(0)..].iter().rev();
        let ended = ended.clone().find(|one| is(one, "ended"));
        let set = |name: &str| {
            let mut said = lines.iter().rev();
            said.find_map(|one| {
                let sets = is(one, "began") || is(one, "set");
                one.get(name).filter(|_| sets)
            })
        };
        let said = |name: &str| set(name).and_then(Value::as_str).unwrap_or("").to_owned();
        let task = text(began, "task");
        let first = task.trim().lines().next().unwrap_or("").trim_end();
        let titles = [said("title"), said("auto_title"), first.to_owned()];
        let agents = set("agents").and_then(Value::as_array);
        let agents = agents.into_iter().flatten().filter_map(Value::as_object);
        let opened = lines.iter().enumerate().filter(|one| is(one.1, "opened"));
        let backed = lines[here..].iter().filter(|one| is(one, "backed"));
        let backed = backed.map(|one| {
            let how = json!({
                "at": text(one, "at"), "ok": one.get("ok") == Some(&json!(true)),
                "error": text(one, "error"), "why": text(one, "why"),
            });
            (text(one, "to"), how)
        });
        Some(Self {
            at: at.to_owned(),
            workspace: text(began, "workspace"),
            began: text(began, "at"),
            updated: lines.last().map_or(String::new(), |one| text(one, "at")),
            how: ended.map_or(String::new(), |one| text(one, "how")),
            reopened: opening.map_or(String::new(), |at| text(&lines[at], "at")),
            agents: agents.map(agent).collect(),
            sessions: opened
                .filter_map(|(at, one)| session(one, at < here))
                .collect(),
            spent: spent(lines),
            backup: texts(began.get("backup").filter(|_| here == 0)),
            backed: backed.collect(),
            prefer: said("prefer"),
            permission: said("permission"),
            title: titles
                .into_iter()
                .find(|one| !one.is_empty())
                .unwrap_or_default(),
            archived: set("archived") == Some(&json!(true)),
            workdir: text(began, "workdir"),
            env: said("env"),
            forked: text(began, "forked"),
            adopted: text(began, "adopted"),
            migrated: lines.iter().any(|one| is(one, "migrated")),
            task,
        })
    }

    pub fn name(&self) -> String {
        let name = self.at.file_name().unwrap_or_default();
        name.to_string_lossy().into_owned()
    }

    /// The assistant, as the chat goes on with it.
    pub fn assistant(&self) -> Option<&Agent> {
        self.agents.last()
    }
}

/// A sum of dollars or seconds as a record writes one: finite, and not below zero.
fn sum(said: Option<&Value>) -> Option<f64> {
    let said = said.and_then(Value::as_f64);
    said.filter(|one| one.is_finite() && *one >= 0.0)
}

/// What every opening of a chat spent, key by key; None where none of them says. A cost only
/// where each says one exactly: the sum of the rest is none.
fn spent(lines: &[Line]) -> Option<Line> {
    // Of each opening, its last `usage`, or else its last `spending`.
    let mut openings: Vec<(Option<&Line>, bool)> = vec![(None, false)];
    for one in lines {
        let last = openings.last_mut().expect("never empty");
        if is(one, "reopened") {
            openings.push((None, false));
        } else if is(one, "usage") {
            *last = (Some(one), true);
        } else if is(one, "spending") && !last.1 {
            last.0 = Some(one);
        }
    }
    let said: Vec<&Line> = openings.iter().filter_map(|one| one.0).collect();
    if said.is_empty() {
        return None;
    }
    let mut spent = Line::new();
    let exact = openings.iter().map(|(one, _)| {
        let one = one.filter(|one| !one.contains_key("accounted_cost"))?;
        sum(one.get("cost"))
    });
    let cost: Option<f64> = exact.sum();
    if let Some(cost) = cost.filter(|one| one.is_finite()) {
        spent.insert("cost".into(), json!(cost));
    }
    let tokens = said
        .iter()
        .filter_map(|one| one.get("output_tokens")?.as_u64());
    if let Some(tokens) = tokens.reduce(|one, more| one.saturating_add(more)) {
        spent.insert("output_tokens".into(), json!(tokens));
    }
    let seconds = said.iter().filter_map(|one| sum(one.get("seconds")));
    if let Some(seconds) = seconds.reduce(|one, more| one + more) {
        spent.insert("seconds".into(), json!(seconds));
    }
    Some(spent)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn story(lines: &[Value]) -> Story {
        let said: String = lines.iter().map(|one| format!("{one}\n")).collect();
        let lines = recorded(said.as_bytes()).unwrap();
        Story::told(Path::new("/chats/w/one"), &lines).unwrap()
    }

    fn began() -> Value {
        json!({
            "event": "began", "at": "1", "task": "\n first line \nmore", "workspace": "/w",
            "agents": [{"agent": "assistant", "backend": "h", "model": "m", "effort": "auto"}],
            "backup": ["home"],
        })
    }

    #[test]
    fn a_chat_is_what_the_last_line_to_say_each_says() {
        let one = story(&[began()]);
        assert_eq!((one.title.as_str(), one.how.as_str()), ("first line", ""));
        assert_eq!(one.backup, ["home"]);
        assert_eq!(one.spent, None);

        let lines = [
            began(),
            json!({"event": "set", "at": "2", "title": "Named"}),
            json!({"event": "set", "at": "3", "auto_title": "Generated", "archived": true}),
            json!({"event": "ended", "at": "4", "how": "failed"}),
            json!({"event": "reopened", "at": "5"}),
            json!({"event": "set", "at": "6", "archived": false, "permission": "read-only"}),
        ];
        let one = story(&lines);
        // A title set is never undone by one generated.
        assert_eq!(one.title, "Named");
        assert_eq!((one.how.as_str(), one.reopened.as_str()), ("", "5"));
        assert_eq!((one.archived, one.updated.as_str()), (false, "6"));
        assert_eq!(one.permission, "read-only");
        assert_eq!(one.assistant().unwrap().spec(), "h/m:auto");
    }

    #[test]
    fn what_a_chat_spent_is_a_cost_only_where_every_opening_says_one() {
        let usage = |said: Value| {
            let mut line = json!({"event": "usage"});
            line.as_object_mut()
                .unwrap()
                .extend(said.as_object().unwrap().clone());
            line
        };
        let exact = usage(json!({"cost": 0.25, "output_tokens": 3, "seconds": 1.5}));
        let again = json!({"event": "reopened"});
        let one = story(&[began(), exact.clone(), again.clone(), exact.clone()]);
        let all = json!({"cost": 0.5, "output_tokens": 6, "seconds": 3.0});
        assert_eq!(json!(one.spent), all);

        let accounted = usage(json!({"accounted_cost": 0.25, "output_tokens": 1}));
        let one = story(&[began(), exact.clone(), again.clone(), accounted]);
        assert_eq!(
            json!(one.spent),
            json!({"output_tokens": 4, "seconds": 1.5})
        );

        // One killed says what its turns had spent, and one that said nothing leaves no cost.
        let killed = json!({"event": "spending", "cost": 1.0, "output_tokens": 2});
        let one = story(&[began(), killed.clone(), killed]);
        assert_eq!(json!(one.spent), json!({"cost": 1.0, "output_tokens": 2}));
        let one = story(&[began(), exact, again]);
        assert_eq!(
            json!(one.spent),
            json!({"output_tokens": 3, "seconds": 1.5})
        );
    }

    #[test]
    fn a_backup_and_a_session_of_another_machine_are_not_this_ones() {
        let opened = |at: &str, session: &str| {
            json!({
                "event": "opened", "at": at, "agent": "a", "backend": "h", "session": session,
                "name": "a-h", "where": "/elsewhere/h", "provider": "local",
            })
        };
        let one = story(&[
            began(),
            opened("2", "s1"),
            opened("3", "../s"),
            json!({"event": "backed", "to": "home", "ok": true, "at": "4"}),
            json!({"event": "imported", "at": "5"}),
            opened("6", "a/b"),
            json!({"event": "backed", "to": "there", "ok": false, "at": "7", "error": "no"}),
        ]);
        assert!(one.backup.is_empty());
        let kept: Vec<_> = one
            .sessions
            .iter()
            .map(|one| (one.ident.as_str(), one.kept.as_str()))
            .collect();
        assert_eq!(kept, [("s1", "sessions/h"), ("a/b", "/elsewhere/h")]);
        let there = json!({"at": "7", "ok": false, "error": "no", "why": ""});
        assert_eq!(json!(one.backed), json!({ "there": there }));
    }

    #[test]
    fn a_record_is_read_whole_or_not_at_all() {
        let first = began().to_string();
        assert!(recorded(b"\n\n").unwrap().is_empty());
        // What a process was writing as it went is no line.
        let torn = format!("{first}\n\n{{\"event\": \"se");
        assert_eq!(recorded(torn.as_bytes()).unwrap().len(), 1);
        for (said, why) in [
            (format!("{first}\nno\n"), "it is not whole"),
            (format!("{first}\n[]\n"), "it is not whole"),
            ("{\"event\": \"set\"}\n".into(), "it does not say it began"),
            (first.clone(), "it does not say it began"),
            (
                format!("{first}\n{first}\n"),
                "it says it began more than once",
            ),
        ] {
            assert_eq!(recorded(said.as_bytes()).unwrap_err().to_string(), why);
        }
    }
}
