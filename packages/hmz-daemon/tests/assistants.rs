//! Black-box tests of a chat's assistant: what it is opened with, what it keeps as it is carried
//! on, and what its chat leaves behind.

mod chatting;
mod common;

use std::path::PathBuf;

use serde_json::{Value, json};

use chatting::{Chat, Home, eventually, lines, refused};

/// What a conversation that is a new one begins with, for why the last could not go on.
fn anew(why: &str) -> String {
    format!("This conversation could not be carried on ({why}), so this is a new one.")
}

const NO_COPY: &str = "talker cannot fork a session";

fn count(written: &[Value], event: &str) -> usize {
    written.iter().filter(|one| one["event"] == event).count()
}

/// Every conversation opened so far, as each was asked for.
fn opened(home: &Home) -> Vec<Value> {
    let heard = home.heard().into_iter();
    let opens = heard.filter(|one| one["method"] == "session.open");
    opens.map(|one| one["params"].clone()).collect()
}

/// Puts a session of the harness's own where it keeps them.
fn logged(home: &Home, ident: &str, more: Value) -> PathBuf {
    let logs = home.env.tmp.path().join(".talker/logs");
    std::fs::create_dir_all(&logs).unwrap();
    let mut first = json!({"cwd": home.workspace(), "title": ident, "model": "m"});
    for (name, one) in more.as_object().unwrap() {
        first[name] = one.clone();
    }
    let said = json!({"prompt": format!("echo {ident}")});
    let at = logs.join(format!("{ident}.jsonl"));
    std::fs::write(&at, format!("{first}\n{said}\n")).unwrap();
    at
}

/// REQ-DAEMON-016, REQ-DAEMON-032: an assistant is held to the permission its chat was given,
/// `workspace-write` where none was, which is not written down; it reaches the web, is given no
/// skills, and remembers nothing of other conversations; and all that was opened is closed.
#[test]
fn req_daemon_016_an_assistant_is_opened_as_its_chat_says() {
    let home = Home::new();
    for (given, held) in [
        (json!({}), "workspace-write"),
        (json!({"permission": "workspace-write"}), "workspace-write"),
        (json!({"permission": "read-only"}), "read-only"),
        (
            json!({"permission": "danger-full-access"}),
            "danger-full-access",
        ),
    ] {
        let mut whole = json!({"agent": "talker/m:high", "task": "echo one"});
        whole["permission"] = given["permission"].clone();
        if whole["permission"].is_null() {
            whole.as_object_mut().unwrap().remove("permission");
        }
        let mut chat = Chat::with(&home, whole);
        chat.between();
        let one = home.last("session.open");
        assert_eq!(one["permission"]["preset"], json!(held), "{one}");
        assert_eq!(one["permission"]["network"], json!(true), "{one}");
        assert!(one["permission"]["granular"].is_null(), "{one}");
        assert_eq!(one["skills"], json!([]), "{one}");
        assert_eq!(one["agent"]["memory"], json!(false), "{one}");
        assert!(one["hooks"].to_string().contains("ask"), "{one}");
        let written = home.written(&chat.chat);
        let kept = &written[0]["permission"];
        if held == "workspace-write" {
            assert!(kept.is_null(), "{kept}");
        } else {
            assert_eq!(*kept, json!(held));
        }
        chat.ends();
        chat.leaves(&home);
        let id = one["session_id"].clone();
        eventually("closed", || {
            let mut heard = home.heard().into_iter();
            let closed =
                |one: &Value| one["method"] == "session.close" && one["params"]["session_id"] == id;
            heard.any(|one| closed(&one)).then_some(())
        });
    }
}

/// REQ-DAEMON-032: a conversation carried on that cannot take its first turn is put down for a new
/// one, which says why and is given what was said.
#[test]
fn req_daemon_032_a_conversation_that_cannot_go_on_loses_no_message() {
    let home = Home::new();
    let chat = home.had(&["echo one"]);
    home.told("stale");
    let mut again = Chat::resume(&home, &chat, "echo two");
    assert_eq!(again.between(), format!("{}\n\ntwo", anew("It is stale.")));
    assert_eq!(home.prompts(), ["echo one", "echo two", "echo two"]);
    let last = opened(&home).pop().unwrap();
    assert!(last["carry_on"].is_null(), "{last}");
}

/// REQ-DAEMON-032: a conversation lost is said to be, wherever it was, and only where one was.
#[test]
fn req_daemon_032_a_conversation_is_said_lost_only_where_one_was() {
    let home = Home::new();
    // Set before anything was said to it: there is none yet to lose.
    let mut chat = Chat::start(&home, "!true");
    chat.between();
    home.told("sole");
    let set = chat.calls("chat.set", json!({"permission": "read-only"}));
    assert_eq!(set["result"], json!({}), "{set}");
    let said = chat.answered("echo one");
    assert!(said.ends_with("\necho one"), "{said}");
    assert!(!said.contains("could not be carried on"), "{said}");

    let set = chat.calls("chat.set", json!({"permission": "workspace-write"}));
    assert_eq!(set["result"], json!({}), "{set}");
    let said = chat.answered("echo two");
    assert_eq!(said, format!("{}\n\ntwo", anew(NO_COPY)));

    let there = home.env.workspace.join("there");
    std::fs::create_dir(&there).unwrap();
    let env = json!({"env": format!("local{}", there.display())});
    let moved = chat.calls("chat.move", env);
    assert!(moved.get("result").is_some(), "{moved}");
    let said = chat.answered("where");
    assert_eq!(said, format!("{}\n\n{}", anew(NO_COPY), there.display()));
    chat.ends();
    chat.leaves(&home);

    // One whose record holds none goes on in a new one, and says so.
    std::fs::remove_file(home.env.tmp.path().join(".talker/sole")).unwrap();
    let record = home.record(&chat.chat);
    let kept = lines(&record.join("chat.jsonl")).into_iter();
    let kept = kept.filter(|one| one["event"] != "opened");
    let kept: String = kept.map(|one| format!("{one}\n")).collect();
    std::fs::write(record.join("chat.jsonl"), kept).unwrap();
    let mut again = Chat::resume(&home, &chat.chat, "recall");
    let said = again.between();
    assert!(said.contains("so this is a new one."), "{said}");
    assert!(!said.contains("echo two"), "{said}");
}

/// REQ-DAEMON-032: a chat of another workspace is not carried on, nor made anew.
#[test]
fn req_daemon_032_a_chat_of_another_workspace_is_not_carried_on() {
    let home = Home::new();
    let chat = home.had(&["echo one"]);
    let other = home.env.tmp.path().join("other");
    std::fs::create_dir(&other).unwrap();
    let given = json!({"workspace": other, "resume": chat, "task": "echo two"});
    let said = home.client().call("chat.start", given);
    let other = other.canonicalize().unwrap();
    let why = format!("{chat} is not a chat of {}.", other.display());
    assert_eq!(refused(&said), (404, why));
    assert_eq!(
        home.client().does("chat.list", json!({}))["total"],
        json!(1)
    );
    assert_eq!(home.prompts(), ["echo one"]);
}

/// REQ-DAEMON-001: a chat going whose harness has no `/model` is opened again at the new one, with
/// its conversation.
#[test]
fn req_daemon_001_a_harness_that_keeps_its_model_is_opened_again() {
    let home = Home::new();
    let given = json!({"agent": "talker/fixed:high", "task": "echo one"});
    let mut chat = Chat::with(&home, given);
    chat.between();
    let first = home.last("session.open")["session_id"].clone();
    let given = json!({"chat": chat.chat, "agent": "talker/n:low"});
    home.client().does("chat.agent", given);
    assert!(chat.answered("recall").starts_with("echo one"));
    let last = home.last("session.open");
    assert_eq!(
        (&last["agent"]["model"], &last["agent"]["effort"]),
        (&json!("n"), &json!("low"))
    );
    assert!(last["carry_on"]["id"].is_string(), "{last}");
    assert_eq!(home.last("session.close")["session_id"], first);
    assert_eq!(home.get(&chat.chat)["agent"], json!("talker/n:low"));
}

/// REQ-DAEMON-032: a chat its host lets go of ends stopped, with what it cost written down, and
/// nothing is written after its end; one carried on with nothing said leaves its record as it was,
/// and one set to what it is writes nothing.
#[test]
fn req_daemon_032_what_the_end_of_a_chat_leaves_in_its_record() {
    let lists = tempfile::tempdir().unwrap();
    let source = lists.path().join("published.json");
    let list = json!({"currency": "USD", "unit": "per 1M tokens", "versions": [
        {"date": "2026-09-01", "models": [{"id": "m", "pricingItems": [
            {"category": "input_tokens", "price": 100}, {"category": "output_tokens", "price": 1000},
        ]}]},
    ]});
    std::fs::write(&source, list.to_string()).unwrap();
    let home = Home::set(&format!("prices = {source:?}\n[chat]\ntitles = false\n"));
    // The first chat of a machine has the list fetched for those after it.
    home.had(&["echo none"]);
    let kept = home.env.runtime().join("hmz/prices.json");
    eventually("priced", || kept.exists().then_some(()));
    let given = json!({"agent": "talker/m", "task": "echo one"});
    let mut chat = Chat::with(&home, given);
    chat.between();
    let opens = opened(&home).len();
    let before = home.written(&chat.chat);
    let same = json!({"permission": "workspace-write"});
    assert_eq!(chat.calls("chat.set", same)["result"], json!({}));
    // `/model` alone asks after it, and changes nothing.
    assert_eq!(chat.answered("/model"), "runs m");
    let written = home.written(&chat.chat);
    assert_eq!(count(&written, "set"), count(&before, "set"), "{written:?}");
    chat.answered("echo two");
    assert_eq!(opened(&home).len(), opens);

    let name = chat.chat.clone();
    home.client().does("hosts.stop", chat.slot());
    chat.leaves(&home);
    let written = home.written(&name);
    let end = written.last().unwrap();
    assert_eq!(
        (&end["event"], &end["how"]),
        (&json!("ended"), &json!("stopped"))
    );
    let usage = written.iter().rfind(|one| one["event"] == "usage").unwrap();
    let turns = usage["output_tokens"].as_f64().unwrap() / 3.0;
    let of_one = 10.0 * 100.0 / 1e6 + 3.0 * 1000.0 / 1e6;
    let cost = usage["cost"].as_f64().unwrap();
    assert!(
        turns > 0.0 && (cost - turns * of_one).abs() < 1e-9,
        "{usage}"
    );
    let began = &written[0];
    for none in ["flow", "params", "budget"] {
        assert!(began.get(none).is_none(), "{began}");
    }
    let set = chat.calls("chat.set", json!({"prefer": "flow"}));
    assert_eq!(refused(&set).0, 409, "{set}");
    assert_eq!(home.written(&name), written);

    let mut again = Chat::resume(&home, &name, "");
    again.between();
    home.client().does("hosts.stop", again.slot());
    again.leaves(&home);
    assert_eq!(home.written(&name), written);
}

/// REQ-DAEMON-001: a session is not made a chat where its log is a link or is gone, where it says
/// no model and none is given, or by an agent of another harness; another model is taken, and the
/// harness's own log is left as it was. One that says no line is titled by its name.
#[test]
fn req_daemon_001_a_session_that_cannot_go_on_is_made_no_chat() {
    let home = Home::new();
    let own = logged(&home, "own-1", json!({"title": ""}));
    let gone = logged(&home, "own-2", json!({}));
    let linked = logged(&home, "own-3", json!({}));
    logged(&home, "own-4", json!({"model": ""}));
    let elsewhere = home.env.tmp.path().join("elsewhere.jsonl");
    std::fs::rename(&linked, &elsewhere).unwrap();
    std::os::unix::fs::symlink(&elsewhere, &linked).unwrap();
    std::fs::create_dir_all(linked.with_file_name("own-3")).unwrap();
    std::fs::write(linked.with_file_name("own-3").join("more"), "").unwrap();
    let was = std::fs::read(&own).unwrap();
    let other = json!({"source": common::double("harness")});
    home.client().does("harnessdrivers.install", other);
    let adopts = |session: &str, agent: Option<&str>| {
        let mut given = json!({
            "workspace": home.workspace(), "harness": "talker", "session": session,
        });
        if let Some(agent) = agent {
            given["agent"] = json!(agent);
        }
        home.client().call("chat.harness.adopt", given)
    };
    for (session, agent, why) in [
        ("own-3", None, "its log is not a regular file"),
        ("own-4", None, "does not say the model it ran on"),
        (
            "own-1",
            Some("double/m"),
            "is a session of talker, not of double/m",
        ),
    ] {
        let (code, said) = refused(&adopts(session, agent));
        assert_eq!(code, 409, "{said}");
        assert!(said.contains(why), "{said}");
    }
    std::fs::remove_file(gone).unwrap();
    assert_eq!(refused(&adopts("own-2", None)).0, 404);
    let none = home.client().does("chat.list", json!({}));
    assert_eq!(none["total"], json!(0), "{none}");

    let made = adopts("own-1", Some("talker/other:low"))["result"]["chat"].clone();
    let made = made.as_str().unwrap();
    let row = home.get(made);
    assert_eq!(
        (&row["agent"], &row["title"]),
        (&json!("talker/other:low"), &json!("own-1"))
    );
    let mut chat = Chat::resume(&home, made, "recall");
    assert_eq!(chat.between(), "echo own-1");
    chat.answered("echo more");
    assert_eq!(std::fs::read(&own).unwrap(), was);
}

/// REQ-DAEMON-001: the sessions of every harness are one list, last written first, a page of it at
/// a time; one that cannot say its own does not keep the others off it; and one no copy of which
/// can be carried on is listed so, and is made no chat.
#[test]
fn req_daemon_001_the_sessions_of_every_harness_are_one_list() {
    let home = Home::new();
    let tmp = home.env.tmp.path();
    for (id, was, is) in [
        ("other", "\"carried\": True", "\"carried\": False"),
        (
            "broken",
            "def adoptable(home: Path, workspace: str) -> list[dict[str, Any]]:\n",
            "def adoptable(home: Path, workspace: str) -> list[dict[str, Any]]:\n    \
             raise base.RefusedError(\"InternalError\", \"It cannot say.\")\n",
        ),
    ] {
        let package = tmp.join(id);
        std::fs::create_dir(&package).unwrap();
        for file in ["base.py", "harness_driver.py", "hmz.toml", "host.py"] {
            let said = std::fs::read_to_string(tmp.join("talker").join(file)).unwrap();
            let mut said = said
                .replace("\"tlk\"", &format!("\"{id}-alias\""))
                .replace("\"talker\"", &format!("\"{id}\""))
                .replace(".talker", &format!(".{id}"));
            if file == "harness_driver.py" {
                assert_eq!(said.matches(was).count(), 1, "{was}");
                said = said.replace(was, is);
            }
            std::fs::write(package.join(file), said).unwrap();
        }
        let given = json!({ "source": package });
        home.client().does("harnessdrivers.install", given);
        std::fs::create_dir(tmp.join(format!(".{id}"))).unwrap();
    }
    logged(&home, "own-1", json!({"updated": 100}));
    logged(&home, "own-2", json!({"updated": 300}));
    let of_other = logged(&home, "own-3", json!({"updated": 200}));
    let there = tmp.join(".other/logs");
    std::fs::create_dir(&there).unwrap();
    std::fs::rename(of_other, there.join("own-3.jsonl")).unwrap();

    let listed = |more: Value| {
        let mut given = json!({"workspace": home.workspace()});
        for (name, one) in more.as_object().unwrap() {
            given[name] = one.clone();
        }
        let said = home.client().does("chat.harness.list", given);
        assert_eq!(said["total"], json!(3), "{said}");
        let rows = said["sessions"].as_array().unwrap().iter();
        let rows = rows.map(|one| json!([one["harness"], one["id"], one["continuable"]]));
        rows.collect::<Vec<_>>()
    };
    let all = [
        json!(["talker", "own-2", true]),
        json!(["other", "own-3", false]),
        json!(["talker", "own-1", true]),
    ];
    assert_eq!(listed(json!({})), all);
    assert_eq!(listed(json!({"offset": 1, "limit": 1})), all[1..2]);
    assert_eq!(listed(json!({"offset": 2})), all[2..]);

    let given = json!({"workspace": home.workspace(), "harness": "other", "session": "own-3"});
    let said = home.client().call("chat.harness.adopt", given);
    let why = "A session of other cannot be continued in a chat.";
    assert_eq!(refused(&said), (409, why.to_owned()));
}

/// REQ-DAEMON-001: a chat keeps the harness and the account it runs as, and says what to do for
/// another; one that a process of no host has open keeps its model as well.
#[test]
fn req_daemon_001_a_chat_keeps_its_harness_and_its_account() {
    let home = Home::new();
    let mut client = home.client();
    client.does(
        "harnessdrivers.install",
        json!({"source": common::double("harness")}),
    );
    let chat = home.had(&["echo one"]);
    let account = home.env.data.join("hmz/providers/talker/work");
    std::fs::create_dir_all(&account).unwrap();
    let said = json!({"way": "key", "env": {"KEY": "x"}, "args": [], "made": ""});
    std::fs::write(account.join("provider.json"), said.to_string()).unwrap();
    let mut gives = |chat: &str, agent: &str| {
        let given = json!({"chat": chat, "agent": agent});
        refused(&client.call("chat.agent", given))
    };
    let harness = "a chat keeps its harness, and this one is had with talker; start a new chat to \
                   talk to double";
    assert_eq!(gives(&chat, "double/m"), (409, harness.to_owned()));
    let account = "a chat keeps the account it runs as, this machine's own; start a new chat to \
                   run as work";
    assert_eq!(gives(&chat, "talker@work/m"), (409, account.to_owned()));

    let held = home.record(&chat).join(".held");
    let held = std::fs::File::options()
        .create(true)
        .truncate(false)
        .write(true)
        .open(held)
        .unwrap();
    held.lock().unwrap();
    let open = format!("Chat {chat} has a turn open; change its model once it is done.");
    assert_eq!(gives(&chat, "talker/n:low"), (409, open));
    drop(held);
    assert_eq!(home.get(&chat)["agent"], json!("talker/m:high"));
}

/// REQ-DAEMON-016: what a `$` name that is a flow and a skill is read as is what the chat prefers,
/// as it was started with, set to or carried on with, and else what the person does.
#[test]
fn req_daemon_016_a_name_that_is_both_goes_by_what_is_preferred() {
    let said = "prefer = \"native\"";
    let home = Home::set(&format!("[chat]\ntitles = false\n{said}\n"));
    let at = home.env.workspace.join(".hmz/flows/own");
    std::fs::create_dir_all(&at).unwrap();
    let flow = "format = \"0\"\ntype = \"flow\"\nid = \"own\"\nname = \"own\"\n\
                [entries.main]\nfunction = \"__init__:main\"\n";
    std::fs::write(at.join("hmz.toml"), flow).unwrap();
    std::fs::write(home.told("named"), "@local/own").unwrap();
    let line = json!({"text": "$@local/own it"});
    let flows = (
        400,
        "$@local/own names a flow, which the frontend starts".to_owned(),
    );
    let native = |chat: &mut Chat| {
        assert_eq!(chat.answered("$@local/own it"), "$@local/own it");
        assert_eq!(home.last("turn.start")["native"], json!(true));
    };

    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    native(&mut chat);
    // The person's, read anew for each line.
    let settings = std::fs::read_to_string(home.env.settings_toml()).unwrap();
    let changed = settings.replace(said, "prefer = \"flow\"");
    std::fs::write(home.env.settings_toml(), changed).unwrap();
    assert_eq!(refused(&chat.calls("chat.say", line.clone())), flows);
    assert_eq!(
        chat.calls("chat.set", json!({"prefer": "native"}))["result"],
        json!({})
    );
    native(&mut chat);
    chat.ends();
    chat.leaves(&home);
    let mut again = Chat::resume(&home, &chat.chat, "echo two");
    again.between();
    native(&mut again);

    std::fs::write(home.env.settings_toml(), settings).unwrap();
    let given = json!({"agent": "talker/m:high", "task": "echo one", "prefer": "flow"});
    let mut chat = Chat::with(&home, given);
    chat.between();
    assert_eq!(refused(&chat.calls("chat.say", line)), flows);
    // As it is started, a line that names a flow is words: no frontend took it for one.
    for (prefer, native) in [("native", true), ("flow", false)] {
        let mut given = json!({"agent": "talker/m:high", "task": "$@local/own it"});
        given["prefer"] = json!(prefer);
        Chat::with(&home, given).between();
        assert_eq!(home.last("turn.start")["native"], json!(native));
    }
}

/// Those that have a conversation of Ai-chan's, who runs on Linux alone, under bubblewrap.
#[cfg(target_os = "linux")]
mod with_hers {
    use std::fs::Permissions;
    use std::os::unix::fs::PermissionsExt;
    use std::path::Path;

    use super::*;

    /// Makes a conversation of Ai-chan's, follows it, and gives its place in the list.
    fn hers(home: &Home, task: &str) -> (Chat, i64) {
        let given = json!({"scope": "daemon", "nous": "talker/m:high", "task": task});
        let made = home.client().does("aichan.create", given);
        let text = |name: &str| made[name].as_str().unwrap().to_owned();
        let mut chat = Chat::follows(home, &text("workspace"), &text("slot"));
        chat.between();
        (chat, made["id"].as_i64().unwrap())
    }

    /// REQ-DAEMON-016: a harness is given only what its driver says it takes: no question of its own
    /// to ask where it cannot, and none of her tools where it takes none.
    #[test]
    fn req_daemon_016_a_harness_is_given_only_what_it_takes() {
        let home = Home::new();
        let manifest = home.env.data.join("hmz/harnessdrivers/talker/hmz.toml");
        let said = std::fs::read_to_string(&manifest).unwrap();
        hers(&home, "echo one");
        let whole = home.last("session.open");
        assert!(!whole["hooks"].as_array().unwrap().is_empty(), "{whole}");
        assert_eq!(whole["clis"], json!(["hmz-ai"]), "{whole}");
        assert_eq!(whole["tools"], json!([]), "{whole}");
        assert_eq!(whole["agent"]["fence_backend"], json!("bwrap"), "{whole}");

        let less = said
            .replace("\"ask-user-hook\", ", "")
            .replace("[\"cli\"]", "[]");
        assert_ne!(said, less);
        std::fs::write(&manifest, less).unwrap();
        hers(&home, "echo one");
        let least = home.last("session.open");
        assert_eq!(least["hooks"], json!([]), "{least}");
        assert_eq!(least["clis"], json!([]), "{least}");
        assert_eq!(least["tools"], json!([]), "{least}");
    }

    /// REQ-DAEMON-001: what a chat of any workspace, an epic or Ai-chan opened is no session of the
    /// harness's own, by the harness it was opened at; and a conversation of hers that her host alone
    /// says is hers is on no list of chats.
    #[test]
    fn req_daemon_001_what_was_opened_here_is_no_session_of_the_harness() {
        let home = Home::new();
        let sessions = |chat: &str| {
            let written = home.written(chat).into_iter();
            let opened = written.filter(|one| one["event"] == "opened");
            let ids = opened.map(|one| one["session"].as_str().unwrap().to_owned());
            ids.collect::<Vec<_>>()
        };
        let (mut one, _) = hers(&home, "echo one");
        let of_hers = home.client().does("hosts.status", one.slot())["chat"].clone();
        let of_hers = of_hers.as_str().unwrap().to_owned();
        let mut idents = sessions(&of_hers);

        let other = home.env.tmp.path().join("other");
        std::fs::create_dir(&other).unwrap();
        let given = json!({"workspace": other, "agent": "talker/m", "task": "echo two"});
        let chat = home.client().does("chat.start", given)["chat"].clone();
        let chat = chat.as_str().unwrap();
        let of_chat = || Some(sessions(chat)).filter(|ids| !ids.is_empty());
        idents.extend(eventually("opened", of_chat));
        assert_eq!(idents.len(), 2);

        // An epic that opened one of each harness.
        let epic = home
            .env
            .data
            .join("hmz/epics/-other/20260101T000000.000Z-aaaaaa");
        std::fs::create_dir_all(&epic).unwrap();
        let mut said = String::new();
        for (backend, session) in [("talker", "of-an-epic"), ("another", "own")] {
            let mut opened = home.written(chat).into_iter();
            let mut opened = opened.rfind(|one| one["event"] == "opened").unwrap();
            (opened["backend"], opened["session"]) = (json!(backend), json!(session));
            said += &format!("{opened}\n");
        }
        std::fs::write(epic.join("epic.jsonl"), said).unwrap();
        idents.push("of-an-epic".to_owned());

        for one in &idents {
            logged(&home, one, json!({}));
        }
        logged(&home, "own", json!({}));
        let of = json!({"workspace": home.workspace()});
        let listed = home.client().does("chat.harness.list", of);
        assert_eq!(listed["total"], json!(1), "{listed}");
        assert_eq!(listed["sessions"][0]["id"], json!("own"));

        // As her entry stands until it is written down which chat it is.
        let kept = Path::new(&one.workspace).join("conversations.yaml");
        let said = std::fs::read_to_string(&kept).unwrap();
        assert!(said.contains(&of_hers), "{said}");
        std::fs::write(&kept, said.replace(&of_hers, "")).unwrap();
        let listed = home.client().does("chat.list", json!({}));
        assert!(!listed.to_string().contains(&of_hers), "{listed}");
        std::fs::write(&kept, said).unwrap();
        one.ends();
    }

    /// REQ-DAEMON-032: she is briefed ahead of the first words of every conversation, one put in for
    /// one that is lost among them, and never ahead of a command of her harness's own.
    #[test]
    fn req_daemon_032_she_is_briefed_at_the_first_words_of_every_conversation() {
        let home = Home::new();
        let (mut chat, _) = hers(&home, "/echo hello");
        assert_eq!(home.prompts(), ["/echo hello"]);
        let briefed = |nth: usize, words: &str| {
            let prompt = home.prompts().remove(nth);
            assert!(prompt.starts_with("You are Ai-chan, "), "{prompt}");
            assert!(prompt.ends_with(&format!("\n\n{words}")), "{prompt}");
        };
        chat.answered("echo one");
        briefed(1, "echo one");
        home.told("sole");
        assert_eq!(chat.answered("leave"), "gone");
        assert_eq!(home.prompts()[2], "leave");
        let pid = home.env.tmp.path().join(".talker/pid");
        let process = Path::new("/proc").join(std::fs::read_to_string(pid).unwrap());
        eventually("gone", || (!process.exists()).then_some(()));
        let said = chat.answered("echo two");
        assert!(said.starts_with(&anew("nothing of it is kept")), "{said}");
        briefed(home.prompts().len() - 1, "echo two");
        assert_eq!(chat.answered("echo three"), "three");
    }

    /// REQ-DAEMON-001: a conversation her host refuses remembers no nous and is not kept; a title she
    /// is given is cut at what one holds; and the setting she is shown to write is one there is.
    #[test]
    fn req_daemon_001_what_is_kept_of_a_conversation_of_hers() {
        let home = Home::new();
        let given = |nous: &str| json!({"scope": "daemon", "nous": nous, "task": "echo one"});
        let settings = std::fs::read(home.env.settings_toml()).unwrap();
        // Where her link cannot be made, her host is not started.
        let machine = home.env.runtime().join("hmz");
        let mode = |mode| std::fs::set_permissions(&machine, Permissions::from_mode(mode)).unwrap();
        let mut client = home.client();
        mode(0o500);
        let said = client.call("aichan.create", given("talker/m:high"));
        mode(0o700);
        let (code, why) = refused(&said);
        assert_eq!(code, 409, "{why}");
        assert!(why.starts_with("Ai-chan could not start: "), "{why}");
        assert_eq!(std::fs::read(home.env.settings_toml()).unwrap(), settings);
        let listed = client.does("aichan.list", json!({}));
        assert_eq!(listed["conversations"], json!([]), "{listed}");

        let (_chat, id) = hers(&home, "echo two");
        let long = json!({"id": id, "title": "é".repeat(300)});
        home.client().does("aichan.rename", long);
        let listed = home.client().does("aichan.list", json!({}));
        let mut listed = listed["conversations"].as_array().unwrap().iter();
        let title = listed.find(|one| one["id"] == json!(id)).unwrap()["title"].clone();
        assert_eq!(title.as_str().unwrap().chars().count(), 240);

        let tools: Value = serde_json::from_str(include_str!("../src/aichan/tools.json")).unwrap();
        let mut tools = tools.as_array().unwrap().iter();
        let sets = tools.find(|one| one["name"] == "settings_set").unwrap();
        let about = &sets["takes"]["properties"]["values"]["description"];
        let (_, example) = about.as_str().unwrap().split_once("e.g. ").unwrap();
        let example: Value = serde_json::from_str(example.trim_end_matches('.')).unwrap();
        let set = home.client().call("settings.set", example);
        assert!(set.get("result").is_some(), "{set}");
    }
}
