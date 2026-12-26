//! New chats made from a conversation there is: a chat's, forked, or one a harness had of its own.

use std::fs::{File, OpenOptions};
use std::io;
use std::os::fd::{AsRawFd, FromRawFd};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::{OpenOptionsExt, PermissionsExt, symlink};
use std::path::{Component, Path, PathBuf};

use serde_json::{Map, Value, json};

use super::ASSISTANT;
use super::story::{Line, Story, here, recorded, session};
use crate::epic::{Agent, CHATTED, LOCAL, SESSIONS, called, now, stamp, under};

/// Why a chat an earlier release left in its own storage cannot be gone on from.
pub fn historical(name: &str) -> String {
    format!("{name} worked in an earlier directory left in place by hmz migrate")
}

fn io_why(why: &io::Error) -> String {
    let said = why.to_string();
    said.split(" (os error").next().unwrap_or("").to_owned()
}

/// The directory of a new chat, made beside those of its workspace.
fn made(beside: &Path) -> io::Result<PathBuf> {
    let name = format!("{}-{}", stamp(), hex::encode(rand::random::<[u8; 3]>()));
    std::fs::create_dir_all(beside)?;
    let at = beside.join(name);
    std::fs::create_dir(&at)?;
    Ok(at)
}

/// Writes the whole of a chat's record: that it began, what it opened, and that it rests, having
/// spent nothing being made.
fn written(at: &Path, began: Map<String, Value>, opened: Vec<Line>) -> io::Result<()> {
    let first = |event: &str| {
        let mut line = Map::new();
        line.insert("event".into(), json!(event));
        line.insert("at".into(), json!(now()));
        line
    };
    let mut lines = vec![first("began")];
    lines[0].extend(began);
    lines.extend(opened);
    let mut usage = first("usage");
    // Said, since an opening that says no cost is one whose cost is not known.
    usage.insert("cost".into(), json!(0.0));
    usage.insert("output_tokens".into(), json!(0));
    usage.insert("seconds".into(), json!(0.0));
    let mut ended = first("ended");
    ended.insert("how".into(), json!("stopped"));
    lines.extend([usage, ended]);
    let style = hmz_wire::pyjson::Style::DEFAULT;
    let lines = lines.into_iter().map(|one| {
        let line = hmz_wire::pyjson::dumps(&Value::Object(one), style);
        line + "\n"
    });
    // Under another name until it is whole: nothing lists a chat with no record.
    let beside = at.join(".chat.jsonl.new");
    std::fs::write(&beside, lines.collect::<String>())?;
    std::fs::rename(beside, at.join(CHATTED))
}

/// A new chat that goes on from a copy of the conversation one has kept so far, or why there can
/// be none.
pub fn forked(chat: &Path) -> Result<String, String> {
    let name = chat.file_name().unwrap_or_default().to_string_lossy();
    let lines = std::fs::read(chat.join(CHATTED)).and_then(|data| recorded(&data));
    let lines = lines.unwrap_or_default();
    let Some(story) = Story::told(chat, &lines) else {
        return Err(format!("{name} is not a chat"));
    };
    if story.migrated {
        return Err(historical(&name));
    }
    let last = story.sessions.last();
    if last.is_none_or(|one| !one.kept_in(chat).starts_with(chat)) {
        return Err(format!(
            "{name} cannot be forked: its conversation is not kept in the chat"
        ));
    }
    let unmade = |why: &io::Error| format!("{name} cannot be forked: {}", io_why(why));
    let at = made(chat.parent().unwrap_or(chat)).map_err(|why| unmade(&why))?;
    let agents: Vec<Value> = story.agents.iter().map(Agent::to_json).collect();
    let mut began = Map::new();
    for (key, one) in [
        ("task", json!(story.task)),
        ("workspace", json!(story.workspace)),
        ("agents", json!(agents)),
        ("title", json!(story.title)),
        ("forked", json!(name)),
    ] {
        began.insert(key.into(), one);
    }
    if !story.backup.is_empty() {
        began.insert("backup".into(), json!(story.backup));
    }
    for (key, one) in [
        ("prefer", &story.prefer),
        ("permission", &story.permission),
        ("workdir", &story.workdir),
        ("env", &story.env),
    ] {
        if !one.is_empty() {
            began.insert(key.into(), json!(one));
        }
    }
    let copied = copied(&chat.join(SESSIONS), &at.join(SESSIONS));
    let copied = copied.and_then(|()| written(&at, began, kept(&lines)));
    if let Err(why) = copied {
        let _ = std::fs::remove_dir_all(&at);
        return Err(unmade(&why));
    }
    let at = at.file_name().unwrap_or_default();
    Ok(at.to_string_lossy().into_owned())
}

/// The `opened` of each session kept in the chat, and every `held` of it, in their order.
fn kept(lines: &[Line]) -> Vec<Line> {
    let mut names = Vec::new();
    let is = |one: &Line, event: &str| one.get("event") == Some(&json!(event));
    let mut kept = Vec::new();
    let here = here(lines);
    for (at, one) in lines.iter().enumerate() {
        let name = one.get("name").cloned();
        let opened = is(one, "opened").then(|| session(one, at < here)).flatten();
        let opened = opened.filter(|one| Path::new(&one.kept).is_relative());
        if let Some(opened) = opened {
            names.push(name);
            let mut one = one.clone();
            // Where the copy keeps it: its own record says of no import.
            if one.contains_key("where") {
                one.insert("where".into(), json!(opened.kept));
            }
            kept.push(one);
        } else if is(one, "held") && names.contains(&name) {
            kept.push(one.clone());
        }
    }
    kept
}

/// Copies a directory whole, its links as links.
fn copied(from: &Path, to: &Path) -> io::Result<()> {
    for one in walkdir::WalkDir::new(from) {
        let one = one?;
        let within = one.path().strip_prefix(from).expect("walked from there");
        let into = to.join(within);
        let kind = one.file_type();
        if kind.is_dir() {
            std::fs::create_dir_all(&into)?;
        } else if kind.is_symlink() {
            symlink(std::fs::read_link(one.path())?, &into)?;
        } else if kind.is_file() {
            std::fs::copy(one.path(), &into)?;
            timed(&File::open(one.path())?, &into);
        }
    }
    Ok(())
}

/// Gives a copy the times of what it is a copy of, where they can be set.
fn timed(from: &File, to: &Path) {
    let times = from.metadata().and_then(|said| {
        let times = std::fs::FileTimes::new().set_modified(said.modified()?);
        Ok(times.set_accessed(said.accessed()?))
    });
    if let (Ok(times), Ok(to)) = (times, OpenOptions::new().write(true).open(to)) {
        let _ = to.set_times(times);
    }
}

/// A session a harness had of its own: its id, and every file of it, by where it is under the
/// harness's home.
pub struct Own<'a> {
    pub ident: &'a str,
    pub home: &'a Path,
    pub files: &'a [PathBuf],
}

/// A new chat of a workspace that goes on from a copy of a session, its assistant `agent`.
pub fn adopted(
    chats: &Path,
    workspace: &Path,
    agent: &Agent,
    own: &Own,
    title: &str,
) -> Result<String, String> {
    let ident = own.ident;
    let unmade = |why: io::Error| format!("{ident} cannot be continued: {}", io_why(&why));
    let at = made(&under(chats, workspace)).map_err(unmade)?;
    let copies = || {
        let kept = at.join(SESSIONS).join(&agent.backend);
        for file in own.files {
            let from = beneath(own.home, file)?;
            let said = from.metadata()?;
            let into = kept.join(file);
            std::fs::create_dir_all(into.parent().unwrap_or(&kept))?;
            let mode = said.permissions().mode() & 0o777;
            let copy = OpenOptions::new()
                .write(true)
                .create_new(true)
                .mode(mode | 0o200)
                .open(&into);
            io::copy(&mut &from, &mut copy?)?;
            timed(&from, &into);
        }
        let mut began = Map::new();
        began.insert("task".into(), json!(title));
        began.insert("workspace".into(), json!(workspace.to_string_lossy()));
        began.insert("agents".into(), json!([agent.to_json()]));
        began.insert("title".into(), json!(title));
        let from = format!("{}:{ident}", agent.backend);
        began.insert("adopted".into(), json!(from));
        let provider = match agent.provider.as_str() {
            "" => LOCAL,
            said => said,
        };
        let opened = json!({
            "event": "opened", "at": now(), "agent": ASSISTANT, "backend": agent.backend,
            "provider": provider, "session": ident,
            "name": called(ASSISTANT, &agent.backend, &agent.provider, ident),
            "where": format!("{SESSIONS}/{}", agent.backend),
        });
        written(
            &at,
            began,
            opened.as_object().cloned().into_iter().collect(),
        )
    };
    if let Err(why) = copies() {
        let _ = std::fs::remove_dir_all(&at);
        return Err(unmade(why));
    }
    let at = at.file_name().unwrap_or_default();
    Ok(at.to_string_lossy().into_owned())
}

/// Opens a regular file of a directory, no name below it followed where it is a link: so that
/// what whoever writes there put in its place meanwhile is never read.
fn beneath(home: &Path, file: &Path) -> io::Result<File> {
    let opened = |within: Option<&File>, name: &std::ffi::OsStr, flags: i32| {
        let name = std::ffi::CString::new(name.as_bytes())?;
        let within = within.map_or(libc::AT_FDCWD, AsRawFd::as_raw_fd);
        let flags = flags | libc::O_RDONLY | libc::O_CLOEXEC | libc::O_NONBLOCK;
        // SAFETY: a plain system call on a name that ends in a NUL and a descriptor open here.
        let fd = unsafe { libc::openat(within, name.as_ptr(), flags) };
        if fd < 0 {
            return Err(io::Error::last_os_error());
        }
        // SAFETY: opened just now, and nobody else's.
        Ok(unsafe { File::from_raw_fd(fd) })
    };
    let mut at = opened(None, home.canonicalize()?.as_os_str(), libc::O_DIRECTORY)?;
    let mut names = file.components().peekable();
    while let Some(name) = names.next() {
        let Component::Normal(name) = name else {
            return Err(io::Error::from(io::ErrorKind::InvalidInput));
        };
        let within = if names.peek().is_some() {
            libc::O_DIRECTORY
        } else {
            0
        };
        at = opened(Some(&at), name, within | libc::O_NOFOLLOW)?;
    }
    if !at.metadata()?.is_file() {
        return Err(io::Error::other("it is no regular file"));
    }
    Ok(at)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn agent() -> Agent {
        Agent {
            role: ASSISTANT.into(),
            backend: "h".into(),
            model: "m".into(),
            effort: "auto".into(),
            name: ASSISTANT.into(),
            ..Agent::default()
        }
    }

    #[test]
    fn a_session_is_copied_into_a_chat_that_rests_and_forks() {
        let root = tempfile::tempdir().unwrap();
        let (home, chats) = (root.path().join("home"), root.path().join("chats"));
        std::fs::create_dir_all(home.join("logs/deep")).unwrap();
        std::fs::write(home.join("logs/deep/s1.jsonl"), "said").unwrap();
        let files = [PathBuf::from("logs/deep/s1.jsonl")];
        let own = Own {
            ident: "s1",
            home: &home,
            files: &files,
        };
        let workspace = Path::new("/w");
        let name = adopted(&chats, workspace, &agent(), &own, "Before").unwrap();
        let at = under(&chats, workspace).join(&name);
        let story = Story::read(&at).unwrap().unwrap();
        assert_eq!(
            (story.adopted.as_str(), story.how.as_str()),
            ("h:s1", "stopped")
        );
        assert_eq!(story.title, "Before");
        assert_eq!(story.spent.unwrap()["cost"], json!(0.0));
        let kept = story.sessions[0].kept_in(&at).join("logs/deep/s1.jsonl");
        assert_eq!(std::fs::read_to_string(kept).unwrap(), "said");

        symlink("/nowhere", at.join("sessions/h/link")).unwrap();
        let fork = forked(&at).unwrap();
        assert!(fork > name);
        let at = at.with_file_name(fork);
        let copy = Story::read(&at).unwrap().unwrap();
        assert_eq!((copy.forked, copy.adopted.as_str()), (name, ""));
        assert_eq!(copy.sessions, story.sessions);
        let link = std::fs::read_link(at.join("sessions/h/link")).unwrap();
        assert_eq!(link, Path::new("/nowhere"));
    }

    /// What was opened before the import names a home of the machine it came from.
    #[test]
    fn a_fork_of_a_chat_from_elsewhere_keeps_its_conversation() {
        let root = tempfile::tempdir().unwrap();
        let at = root.path().join("one");
        std::fs::create_dir_all(at.join("sessions/h")).unwrap();
        let lines = [
            json!({"event": "began", "task": "t", "workspace": "/w", "agents": []}),
            json!({"event": "opened", "backend": "h", "session": "s1", "name": "n",
                "where": "/theirs/.h"}),
            json!({"event": "held", "name": "n"}),
            json!({"event": "imported"}),
            json!({"event": "opened", "backend": "h", "session": "s2", "name": "o",
                "where": "/mine/.h"}),
            json!({"event": "opened", "backend": "h", "session": "s3", "name": "p",
                "where": "sessions/h"}),
        ];
        let lines: String = lines.iter().map(|one| format!("{one}\n")).collect();
        std::fs::write(at.join(CHATTED), lines).unwrap();
        let fork = at.with_file_name(forked(&at).unwrap());
        let copy = Story::read(&fork).unwrap().unwrap();
        let kept = copy.sessions.iter().map(|one| (&*one.ident, &*one.kept));
        let kept: Vec<_> = kept.collect();
        assert_eq!(kept, [("s1", "sessions/h"), ("s3", "sessions/h")]);
    }

    #[test]
    fn nothing_reached_through_a_link_is_copied() {
        let root = tempfile::tempdir().unwrap();
        let (home, chats) = (root.path().join("home"), root.path().join("chats"));
        std::fs::create_dir_all(&home).unwrap();
        std::fs::write(root.path().join("secret"), "secret").unwrap();
        symlink(root.path().join("secret"), home.join("s1")).unwrap();
        symlink(root.path(), home.join("up")).unwrap();
        for file in ["s1", "up/secret", "../secret", "none"] {
            let files = [PathBuf::from(file)];
            let own = Own {
                ident: "s1",
                home: &home,
                files: &files,
            };
            let why = adopted(&chats, Path::new("/w"), &agent(), &own, "").unwrap_err();
            assert!(why.starts_with("s1 cannot be continued: "), "{why}");
        }
        let left = std::fs::read_dir(under(&chats, Path::new("/w"))).unwrap();
        assert_eq!(left.count(), 0);
    }

    #[test]
    fn what_keeps_no_conversation_is_not_forked() {
        let root = tempfile::tempdir().unwrap();
        let at = root.path().join("one");
        std::fs::create_dir(&at).unwrap();
        assert_eq!(forked(&at).unwrap_err(), "one is not a chat");
        let began = json!({"event": "began", "task": "t", "workspace": "/w", "agents": []});
        std::fs::write(at.join(CHATTED), format!("{began}\n")).unwrap();
        let none = "one cannot be forked: its conversation is not kept in the chat";
        assert_eq!(forked(&at).unwrap_err(), none);
        let gone = json!({"event": "migrated"});
        std::fs::write(at.join(CHATTED), format!("{began}\n{gone}\n")).unwrap();
        assert_eq!(forked(&at).unwrap_err(), historical("one"));
        assert_eq!(std::fs::read_dir(root.path()).unwrap().count(), 1);
    }
}
