//! Black-box tests of the sessions a harness had of its own: which are listed, and which a chat is
//! made of.

mod chatting;
mod common;

use std::os::unix::fs::symlink;
use std::time::{Duration, SystemTime};

use serde_json::{Value, json};

use chatting::{Chat, Home, eventually, refused};

/// The sessions listed for the home's workspace: whose each is, and its id.
fn listed(home: &Home) -> Vec<(String, String)> {
    let of = json!({"workspace": home.workspace()});
    let said = home.client().does("chat.harness.list", of);
    let rows = said["sessions"].as_array().unwrap().iter();
    let text = |one: &Value| one.as_str().unwrap().to_owned();
    rows.map(|one| (text(&one["harness"]), text(&one["id"])))
        .collect()
}

fn own(harness: &str, ident: &str) -> (String, String) {
    (harness.to_owned(), ident.to_owned())
}

fn adopts(home: &Home, ident: &str, agent: &str) -> Value {
    let mut given = json!({
        "workspace": home.workspace(), "harness": "talker", "session": ident,
    });
    if !agent.is_empty() {
        given["agent"] = json!(agent);
    }
    home.client().call("chat.harness.adopt", given)
}

/// How many chats there are, of any workspace, and as much as a directory of them.
fn chats(home: &Home) -> (Value, bool) {
    let listed = home.client().does("chat.list", json!({}))["total"].clone();
    let made = home.env.data.join("hmz/chats");
    let made = walkdir::WalkDir::new(made).into_iter().flatten();
    (
        listed,
        made.into_iter().any(|one| one.file_type().is_file()),
    )
}

/// REQ-DAEMON-001: a session is made no chat where a copy of it could not be gone on with: one that
/// does not say its model where no agent is named, and one whose files are gone. No chat is left.
#[test]
fn req_daemon_001_a_session_that_could_not_go_on_is_made_no_chat() {
    let home = Home::new();
    home.logs("talker", "own-1", json!({}), &["echo before"]);
    let gone = json!({"ident": "own-9", "model": "m"});
    home.logs("talker", "other", gone, &["echo before"]);
    let why = "Own-1 does not say the model it ran on: name an agent for the chat.";
    assert_eq!(refused(&adopts(&home, "own-1", "")), (409, why.to_owned()));
    let why = "Own-9 cannot be continued: its files are gone.";
    assert_eq!(refused(&adopts(&home, "own-9", "")), (409, why.to_owned()));
    assert_eq!(chats(&home), (json!(0), false));
}

/// REQ-DAEMON-001: a session whose own log is a link is made no chat, whatever else of it is there:
/// what the link leads to is not its harness's.
#[test]
fn req_daemon_001_a_session_whose_log_is_a_link_is_made_no_chat() {
    let home = Home::new();
    let log = home.logs("talker", "own-1", json!({"model": "m"}), &["echo before"]);
    let beside = log.with_file_name("own-1");
    std::fs::create_dir(&beside).unwrap();
    std::fs::write(beside.join("more"), "of it").unwrap();
    let kept = home.env.tmp.path().join("kept.jsonl");
    std::fs::rename(&log, &kept).unwrap();
    symlink(&kept, &log).unwrap();
    assert_eq!(listed(&home), [own("talker", "own-1")]);
    let (code, why) = refused(&adopts(&home, "own-1", ""));
    assert_eq!(code, 409);
    assert!(why.contains("reached through no link"), "{why}");
    assert_eq!(chats(&home), (json!(0), false));

    // As a file is, it is.
    std::fs::remove_file(&log).unwrap();
    std::fs::rename(&kept, &log).unwrap();
    assert!(adopts(&home, "own-1", "")["result"]["chat"].is_string());
}

/// REQ-DAEMON-001: a session is gone on with by another model and effort of its harness, and by no
/// other harness.
#[test]
fn req_daemon_001_a_session_is_gone_on_with_by_an_agent_of_its_harness() {
    let home = Home::new();
    home.installs("other", |said| said);
    home.logs("talker", "own-1", json!({"model": "m"}), &["echo before"]);
    let why = "Own-1 is a session of talker, not of other/n.";
    let said = adopts(&home, "own-1", "other/n");
    assert_eq!(refused(&said), (409, why.to_owned()));
    assert_eq!(chats(&home), (json!(0), false));

    let chat = adopts(&home, "own-1", "talker/n:low")["result"]["chat"].clone();
    let chat = chat.as_str().unwrap();
    assert_eq!(home.get(chat)["agent"], json!("talker/n:low"));
    let mut again = Chat::resume(&home, chat, "recall");
    assert_eq!(again.between(), "echo before");
    let agent = &home.last("session.open")["agent"];
    assert_eq!(
        (&agent["model"], &agent["effort"]),
        (&json!("n"), &json!("low"))
    );
}

/// REQ-DAEMON-001: the sessions of a harness that copies none are listed, said not to be
/// continuable, and made no chat.
#[test]
fn req_daemon_001_the_sessions_of_a_harness_that_copies_none_are_listed() {
    let home = Home::new();
    home.told("sole");
    home.renews();
    home.logs("talker", "own-1", json!({"model": "m"}), &["echo before"]);
    let of = json!({"workspace": home.workspace()});
    let row = home.client().does("chat.harness.list", of)["sessions"][0].clone();
    assert_eq!(
        (&row["id"], &row["continuable"]),
        (&json!("own-1"), &json!(false))
    );
    let why = "A session of talker cannot be continued in a chat.";
    assert_eq!(refused(&adopts(&home, "own-1", "")), (409, why.to_owned()));
    assert_eq!(chats(&home), (json!(0), false));
}

/// REQ-DAEMON-001: a session with no title of its own is titled by its id, as a chat.
#[test]
fn req_daemon_001_a_session_with_no_title_is_titled_by_its_id() {
    let home = Home::new();
    home.logs("talker", "own-1", json!({"model": "m"}), &[]);
    let chat = adopts(&home, "own-1", "")["result"]["chat"].clone();
    assert_eq!(home.get(chat.as_str().unwrap())["title"], json!("own-1"));
}

/// REQ-DAEMON-001: the sessions of every harness are listed together, the last written first, and
/// one that cannot say what it had keeps none of the others' from being listed.
#[test]
fn req_daemon_001_the_sessions_of_every_harness_are_listed_together() {
    let home = Home::new();
    home.installs("other", |said| said);
    let now = SystemTime::now();
    for (harness, ident, ago) in [
        ("talker", "own-1", 30),
        ("other", "own-2", 20),
        ("talker", "own-3", 10),
    ] {
        let log = home.logs(harness, ident, json!({"model": "m"}), &[]);
        let log = std::fs::File::options().write(true).open(log).unwrap();
        log.set_modified(now - Duration::from_secs(ago)).unwrap();
    }
    let (first, second, third) = (
        own("talker", "own-3"),
        own("other", "own-2"),
        own("talker", "own-1"),
    );
    assert_eq!(
        listed(&home),
        [first.clone(), second.clone(), third.clone()]
    );
    std::fs::write(home.env.tmp.path().join(".other/unread"), "").unwrap();
    assert_eq!(listed(&home), [first, third]);
    std::fs::remove_file(home.env.tmp.path().join(".other/unread")).unwrap();
    std::fs::write(home.told("unread"), "").unwrap();
    assert_eq!(listed(&home), [second]);
}

/// REQ-DAEMON-001: the sessions a harness had are told a page at a time, with how many there are of
/// all; and one made a chat is no longer among them.
#[test]
fn req_daemon_001_the_sessions_of_harnesses_are_listed_a_page_at_a_time() {
    let home = Home::new();
    let now = SystemTime::now();
    for (ident, ago) in [("own-1", 30), ("own-2", 20), ("own-3", 10)] {
        let log = home.logs("talker", ident, json!({"model": "m"}), &["echo before"]);
        let log = std::fs::File::options().write(true).open(log).unwrap();
        log.set_modified(now - Duration::from_secs(ago)).unwrap();
    }
    let page = |more: Value| {
        let mut of = json!({"workspace": home.workspace()});
        for (name, one) in more.as_object().unwrap() {
            of[name] = one.clone();
        }
        let said = home.client().does("chat.harness.list", of);
        let rows = said["sessions"].as_array().unwrap().iter();
        let ids: Vec<Value> = rows.map(|one| one["id"].clone()).collect();
        json!([ids, said["total"], said["offset"], said["limit"]])
    };
    let all = json!([["own-3", "own-2", "own-1"], 3, 0, 50]);
    assert_eq!(page(json!({})), all);
    assert_eq!(
        page(json!({"offset": 1, "limit": 1})),
        json!([["own-2"], 3, 1, 1])
    );
    assert!(adopts(&home, "own-2", "")["result"]["chat"].is_string());
    assert_eq!(page(json!({})), json!([["own-3", "own-1"], 2, 0, 50]));
}

/// REQ-DAEMON-001: a harness of a package has no program to look for, and its sessions are listed
/// until what it needs is gone.
#[test]
fn req_daemon_001_a_harness_of_a_package_is_listed_without_a_program() {
    let home = Home::new();
    home.logs("talker", "own-1", json!({"model": "m"}), &[]);
    let cli = home.told("cli");
    home.renews();
    assert_eq!(listed(&home), []);
    home.told("packaged");
    home.renews();
    assert_eq!(listed(&home), [own("talker", "own-1")]);
    std::fs::remove_file(cli).unwrap();
    home.told("missing");
    home.renews();
    assert_eq!(listed(&home), []);
}

/// REQ-DAEMON-001: a harness whose home is within Humanize's own data keeps there what Humanize
/// had of it, which is no session of its own.
#[test]
fn req_daemon_001_a_harness_kept_in_humanizes_data_has_no_sessions_of_its_own() {
    let mut home = Home::new();
    let log = home.logs("talker", "own-1", json!({"model": "m"}), &[]);
    let moved = |home: &mut Home, to: &std::path::Path| {
        home.daemon.take();
        std::fs::create_dir_all(to.join("logs")).unwrap();
        std::fs::copy(&log, to.join("logs/own-2.jsonl")).unwrap();
        let mut command = home.env.cmd();
        command.env("TALKER_HOME", to);
        home.daemon = Some(home.env.spawns(command));
    };
    let elsewhere = home.env.tmp.path().join("elsewhere");
    moved(&mut home, &elsewhere);
    assert_eq!(listed(&home), [own("talker", "own-2")]);
    let within = home.env.data.join("hmz/kept");
    moved(&mut home, &within);
    assert_eq!(listed(&home), []);
}

/// REQ-DAEMON-001: a session an epic, a chat of another workspace or Ai-chan opened is none its
/// harness had of its own, though another harness has one of the same id that is.
#[test]
fn req_daemon_001_what_humanize_opened_is_no_session_of_a_harnesss_own() {
    let home = Home::new();
    home.installs("other", |said| said);
    let there = home.env.tmp.path().join("there");
    std::fs::create_dir(&there).unwrap();
    let given = json!({"agent": "talker/m:high", "task": "echo one"});
    let mut client = home.client();
    let mut elsewhere = given.clone();
    elsewhere["workspace"] = json!(there);
    client.does("chat.start", elsewhere);
    // Ai-chan runs on Linux alone.
    let has_her = cfg!(target_os = "linux");
    if has_her {
        let hers = json!({"scope": "daemon", "nous": "talker/m:high", "task": "hello"});
        client.does("aichan.create", hers);
    }
    let named = || {
        let heard = home.heard().into_iter();
        let named = heard.filter_map(|one| {
            let open = one["method"] == "session.open";
            let id = one["params"]["session_id"].as_str().filter(|_| open)?;
            Some(format!("conversation-{}", &id[..8]))
        });
        Some(named.collect::<Vec<_>>()).filter(|one| one.len() == 1 + usize::from(has_her))
    };
    let mut ours = eventually("opened", named);
    ours.push("of-an-epic".to_owned());
    let epic = home
        .env
        .data
        .join("hmz/epics/-there/20260101T000000.000000Z-abcdef");
    std::fs::create_dir_all(&epic).unwrap();
    let at = "2026-01-01T00:00:00.000Z";
    let lines = [
        json!({"event": "began", "at": at, "flow": "f", "task": "", "workspace": "/there"}),
        json!({"event": "opened", "at": at, "agent": "a", "backend": "talker",
               "name": "a", "session": "of-an-epic", "where": "sessions/talker"}),
    ];
    let lines = lines.map(|one| format!("{one}\n")).concat();
    std::fs::write(epic.join("epic.jsonl"), lines).unwrap();

    for one in &ours {
        home.logs("talker", one, json!({"model": "m"}), &[]);
    }
    home.logs("talker", "own-1", json!({"model": "m"}), &[]);
    home.logs("other", "of-an-epic", json!({"model": "m"}), &[]);
    // Each is written down as its first turn names it.
    let written = || {
        let kept = home.env.data.join("hmz/chats");
        let kept = walkdir::WalkDir::new(kept).into_iter().flatten();
        let kept = kept.filter(|one| one.file_name() == "chat.jsonl");
        let said: String = kept
            .map(|one| std::fs::read_to_string(one.path()).unwrap())
            .collect();
        (said.matches("\"opened\"").count() == 1 + usize::from(has_her)).then_some(())
    };
    eventually("written down", written);
    let mut all = listed(&home);
    all.sort();
    let expected = [own("other", "of-an-epic"), own("talker", "own-1")];
    assert_eq!(all, expected, "{ours:?}");
}
