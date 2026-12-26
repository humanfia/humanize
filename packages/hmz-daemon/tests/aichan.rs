//! Black-box tests of Ai-chan's conversations: made, listed, carried on and forgotten, and held
//! to what each may reach over its scoped link.
//!
//! She runs on Linux alone, under bubblewrap: on a Mac her making is refused, and what is refused
//! before that is held to.

mod chatting;
mod common;

use std::os::unix::fs::PermissionsExt;
use std::path::PathBuf;

use serde_json::{Value, json};

use chatting::{Chat, Home, eventually, refused};
use common::RpcClient;

/// A conversation made, by what `aichan.create` answered, and its host followed.
struct Made {
    id: i64,
    chat: Chat,
}

fn made(home: &Home, more: Value) -> Made {
    let mut given = json!({"scope": "daemon", "nous": "talker/m:high", "task": "hello"});
    for (name, one) in more.as_object().unwrap() {
        given[name] = one.clone();
    }
    let said = home.client().does("aichan.create", given);
    let text = |name: &str| said[name].as_str().unwrap().to_owned();
    let mut chat = Chat::follows(home, &text("workspace"), &text("slot"));
    chat.between();
    let id = said["id"].as_i64().unwrap();
    Made { id, chat }
}

fn link(home: &Home, slot: &str) -> PathBuf {
    let name = slot.strip_prefix("ai:").unwrap();
    home.env.runtime().join(format!("hmz/ai-{name}.sock"))
}

fn hello(client: &mut RpcClient, kind: &str) -> Value {
    let client_of = json!({"name": "", "kind": kind});
    client.call(
        "session.hello",
        json!({"protocol": "4.16.0", "client": client_of}),
    )
}

/// A session over her scoped link, as her tools open one.
fn hers(home: &Home, slot: &str) -> RpcClient {
    let mut client = RpcClient::connect(&link(home, slot));
    assert!(hello(&mut client, "ai-chan").get("result").is_some());
    client
}

fn listed(home: &Home) -> Vec<Value> {
    let said = home.client().does("aichan.list", json!({}));
    said["conversations"].as_array().unwrap().clone()
}

/// What a call of hers is refused 403 with, which the contract states once for every method.
fn no(ai: &mut RpcClient, method: &str, params: Value) -> String {
    let asked = json!({"jsonrpc": "2.0", "id": 0, "method": method, "params": params});
    ai.send_raw(&asked.to_string());
    let mut said = ai.read_json();
    // What a host she is attached to tells comes between.
    while said.get("method").is_some() {
        said = ai.read_json();
    }
    let (code, why) = refused(&said);
    assert_eq!(code, 403, "{method}: {why}");
    why
}

/// REQ-DAEMON-001: a conversation is a chat on a host of its own, and none of its workspace's.
#[test]
#[cfg_attr(target_os = "macos", ignore = "nothing holds her there")]
fn req_daemon_001_a_conversation_is_made_listed_renamed_and_forgotten() {
    let home = Home::new();
    let mut one = made(&home, json!({"task": "hello  there\nand more"}));
    assert_eq!(one.id, 1);
    let machine = PathBuf::from(&one.chat.workspace);
    assert_eq!(machine.parent().unwrap(), home.env.data.join("hmz/ai"));
    // effects.yaml: named for this machine, among those that mount one home.
    if let Ok(named) = std::fs::read_to_string("/etc/machine-id") {
        assert_eq!(machine.file_name().unwrap(), named.trim());
    }

    // What she is given, and what holds her to it.
    let opened = home.last("session.open");
    let scratch = machine.join("1");
    assert_eq!(opened["placement"]["workdir"], json!(scratch), "{opened}");
    let mode = std::fs::metadata(&scratch).unwrap().permissions().mode();
    assert_eq!(mode & 0o777, 0o700);
    let permission = &opened["permission"];
    assert_eq!(permission["preset"], json!("danger-full-access"));
    assert_eq!(permission["network"], json!(true));
    let mine = home.env.runtime().join("hmz");
    let granted = json!([
        {"path": "/", "access": "none"}, {"path": "/", "access": "read"},
        {"path": ".", "access": "write"}, {"path": mine, "access": "none"},
    ]);
    assert_eq!(permission["granular"], granted);
    assert!(opened.to_string().contains("hmz-ai"), "{opened}");
    let prompt = &home.prompts()[0];
    assert!(prompt.starts_with("You are Ai-chan, "), "{prompt}");
    assert!(prompt.ends_with("The user says:\n\nhello  there\nand more"));

    let slot = one.chat.slot.clone();
    let row = eventually("answered", || {
        let row = listed(&home).remove(0);
        let latest = row["latest"].as_str().unwrap().to_owned();
        latest.starts_with("You are Ai-chan").then_some(row)
    });
    assert_eq!(row["title"], json!("hello  there"));
    assert_eq!(
        (&row["scope"], &row["epic"], &row["preset"], &row["state"]),
        (
            &json!("daemon"),
            &json!(""),
            &json!("read-only"),
            &json!("waiting")
        )
    );
    assert_eq!(
        (&row["slot"], &row["nous"]),
        (&json!(slot), &json!("talker/m:high"))
    );
    assert_eq!(row["latest"].as_str().unwrap().chars().count(), 120);
    let kept = std::fs::read_to_string(home.env.settings_toml()).unwrap();
    assert!(kept.contains("ai_chan = \"talker/m:high\""), "{kept}");

    // Kept as a chat is, read by its name, and on nobody's list of them.
    let hers = home.client().does("hosts.status", one.chat.slot());
    let hers = hers["chat"].as_str().unwrap().to_owned();
    let unlisted = || {
        for archived in [false, true] {
            let said = home
                .client()
                .does("chat.list", json!({"archived": archived}));
            assert_eq!(said["total"], json!(0));
        }
        for method in ["rename", "fork", "archive", "unarchive", "backup", "delete"] {
            let mut given = json!({"chat": hers});
            if method == "rename" {
                given["title"] = json!("mine");
            }
            let said = home.client().call(&format!("chat.{method}"), given);
            let none = format!("There is no chat {hers}.");
            assert_eq!(refused(&said), (404, none), "{method}");
        }
        let given = json!({"workspace": machine, "resume": hers, "task": "as a chat"});
        let why = format!("{hers} is not a chat of {}.", machine.display());
        let said = home.client().call("chat.start", given);
        assert_eq!(refused(&said), (404, why));
    };
    unlisted();
    assert_eq!(home.get(&hers)["slot"], json!(slot));
    // Nor while only her host says whose it is.
    let kept = machine.join("conversations.yaml");
    let said = std::fs::read_to_string(&kept).unwrap();
    assert!(said.contains(&hers), "{said}");
    std::fs::write(&kept, said.replace(&hers, "another")).unwrap();
    let chats = home.client().does("chat.list", json!({}));
    let given = json!({"chat": hers, "title": "mine"});
    let renamed = home.client().call("chat.rename", given);
    std::fs::write(&kept, said).unwrap();
    assert_eq!(chats["total"], json!(0));
    let none = format!("There is no chat {hers}.");
    assert_eq!(refused(&renamed), (404, none));

    let renamed = json!({"id": 1, "title": "  Two\n words "});
    assert_eq!(home.client().does("aichan.rename", renamed), json!({}));
    assert_eq!(listed(&home)[0]["title"], json!("Two words"));
    let long = json!({"id": 1, "title": "x".repeat(300)});
    home.client().does("aichan.rename", long);
    assert_eq!(listed(&home)[0]["title"], json!("x".repeat(240)));
    let blank = home
        .client()
        .call("aichan.rename", json!({"id": 1, "title": " "}));
    let says = "A conversation's title says something.";
    assert_eq!(refused(&blank), (400, says.to_owned()));

    // Without a nous said, the one last used.
    let said = home
        .client()
        .does("aichan.create", json!({"scope": "daemon", "task": "two"}));
    assert_eq!(said["id"], json!(2));
    let ids: Vec<Value> = listed(&home).iter().map(|one| one["id"].clone()).collect();
    assert_eq!(ids, [json!(2), json!(1)]);

    assert_eq!(
        home.client().does("aichan.forget", json!({"id": 1})),
        json!({})
    );
    assert_eq!(listed(&home).len(), 1);
    assert!(!scratch.exists());
    eventually("gone", || (!link(&home, &slot).exists()).then_some(()));
    one.chat.client = home.client();
    let again = one.chat.calls("epic.attach", json!({}));
    let none = format!("There is no Ai-chan conversation {slot}.");
    assert_eq!(refused(&again), (404, none));
    unlisted();
    assert!(home.record(&hers).join("chat.jsonl").is_file());
    for method in ["aichan.forget", "aichan.rename"] {
        let mut given = json!({"id": 1});
        if method == "aichan.rename" {
            given["title"] = json!("x");
        }
        let said = home.client().call(method, given);
        assert_eq!(refused(&said), (404, "There is no Ai-chan #1.".to_owned()));
    }
}

/// REQ-DAEMON-001: a conversation is made only as it can be, and nothing is kept of one refused.
#[test]
fn req_daemon_001_a_conversation_said_wrongly_is_refused() {
    let home = Home::new();
    let of = home.workspace();
    let asks = |more: Value| {
        let mut given = json!({"scope": "daemon", "task": "hi"});
        for (name, one) in more.as_object().unwrap() {
            given[name] = one.clone();
        }
        refused(&home.client().call("aichan.create", given))
    };
    let nous = "talker/m";
    for (given, why) in [
        (
            json!({"scope": "room"}),
            "An Ai-chan's scope is daemon, workspace or epic.",
        ),
        (
            json!({"scope": "workspace"}),
            "A workspace scope names its workspace.",
        ),
        (
            json!({"scope": "epic"}),
            "A epic scope names its workspace.",
        ),
        (
            json!({"workspace": of}),
            "A daemon scope names no workspace and no epic.",
        ),
        (
            json!({"scope": "workspace", "workspace": of, "epic": "e"}),
            "A workspace scope names no epic.",
        ),
        (
            json!({"scope": "epic", "workspace": of}),
            "An epic scope names its epic.",
        ),
        (
            json!({"preset": "workspace-write"}),
            "An Ai-chan's preset is read-only or danger-full-access.",
        ),
        (
            json!({}),
            "Name Ai-chan's nous: the ai_chan setting names none.",
        ),
        (
            json!({"nous": "nothing"}),
            "nothing is not a nous or an agent spec.",
        ),
        (
            json!({"nous": nous, "task": " \n"}),
            "Tell Ai-chan something to start with.",
        ),
    ] {
        assert_eq!(asks(given), (400, why.to_owned()));
    }
    let gone = json!({"scope": "epic", "workspace": of, "epic": "none", "nous": nous});
    assert_eq!(asks(gone), (404, format!("There is no epic none in {of}.")));
    assert!(listed(&home).is_empty());
    let settings = std::fs::read_to_string(home.env.settings_toml()).unwrap();
    assert!(!settings.contains("ai_chan"));

    // Attached to by hand, a slot of no conversation is none.
    let slot = json!({"workspace": of, "slot": "ai:0a"});
    let said = home.client().call("epic.attach", slot);
    assert_eq!(
        refused(&said),
        (404, "There is no Ai-chan conversation ai:0a.".to_owned())
    );
}

/// REQ-DAEMON-001: a conversation is titled with the first line of what began it, whichever
/// character ends that line.
#[test]
#[cfg_attr(target_os = "macos", ignore = "nothing holds her there")]
fn req_daemon_001_a_conversation_is_titled_with_its_first_line() {
    let home = Home::new();
    for task in ["one\rtwo", "\u{2028} one \u{2028}two", "one\u{85}two"] {
        made(&home, json!({ "task": task }));
        assert_eq!(listed(&home)[0]["title"], json!("one"), "{task:?}");
    }
}

/// REQ-DAEMON-001: what cannot be written down is a failure of the daemon's own, and is not
/// answered as though it were done.
#[test]
#[cfg_attr(target_os = "macos", ignore = "nothing holds her there")]
fn req_daemon_001_a_conversation_that_cannot_be_written_down_is_a_failure() {
    let home = Home::new();
    let one = made(&home, json!({"task": "hello"}));
    let at = PathBuf::from(&one.chat.workspace);
    let kept = at.join("conversations.yaml");
    let said = std::fs::read(&kept).unwrap();
    std::fs::write(&kept, "{").unwrap();
    let given = json!({"scope": "daemon", "task": "two", "nous": "talker/m"});
    let refusal = refused(&home.client().call("aichan.create", given));
    assert_eq!(refusal.0, -32603, "{refusal:?}");
    let why = "The conversation cannot be written down: ";
    assert!(refusal.1.contains(why), "{refusal:?}");
    std::fs::write(&kept, &said).unwrap();
    std::fs::write(at.join("forgotten.yaml"), "{").unwrap();
    let refusal = refused(&home.client().call("aichan.forget", json!({"id": one.id})));
    assert_eq!(refusal.0, -32603, "{refusal:?}");
    let why = "It cannot be forgotten: ";
    assert!(refusal.1.contains(why), "{refusal:?}");
    assert_eq!(std::fs::read(&kept).unwrap(), said);
}

/// REQ-DAEMON-001: nothing but bubblewrap keeps her harness from the daemon's own socket, so a
/// machine set to Landlock refuses her.
#[test]
#[cfg_attr(target_os = "macos", ignore = "nothing holds her there")]
fn req_daemon_001_landlock_cannot_hold_her() {
    let was = "ai_chan = \"talker/slow\"\n[sandbox]\nbackend = \"landlock\"\n";
    let home = Home::set(was);
    let given = json!({"scope": "daemon", "nous": "talker/m", "task": "hi"});
    let (code, why) = refused(&home.client().call("aichan.create", given));
    assert_eq!(code, 409);
    assert!(
        why.ends_with("set sandbox.backend to bwrap or auto"),
        "{why}"
    );
    assert!(listed(&home).is_empty());
    // Nor is she remembered as made with a nous she was not.
    let settings = std::fs::read_to_string(home.env.settings_toml()).unwrap();
    assert_eq!(settings, was);
}

/// REQ-DAEMON-001 REQ-DAEMON-021: what comes over her link is held to her reach, by the first
/// rule that holds, and the lists she is answered are cut to it.
#[test]
#[cfg_attr(target_os = "macos", ignore = "nothing holds her there")]
fn req_daemon_001_a_conversation_is_held_to_its_workspace() {
    let home = Home::new();
    let mine = home.workspace();
    let other = home.env.tmp.path().join("other");
    std::fs::create_dir(&other).unwrap();
    let other = other.canonicalize().unwrap().to_string_lossy().into_owned();
    let ours = home.had(&["echo one"]);
    let given = json!({"workspace": other, "agent": "talker/m", "task": "echo two"});
    let elsewhere = home.client().does("chat.start", given);
    let theirs = elsewhere["chat"].as_str().unwrap().to_owned();
    let held = made(&home, json!({"scope": "workspace", "workspace": mine}));
    let slot = held.chat.slot.clone();
    assert_eq!(held.chat.workspace, mine);

    let at = link(&home, &slot);
    let mode = std::fs::metadata(&at).unwrap().permissions().mode();
    assert_eq!(mode & 0o777, 0o600);
    let wrong = hello(&mut RpcClient::connect(&home.env.sock()), "ai-chan");
    let only = "Only Ai-chan says hello as ai-chan.";
    assert_eq!(refused(&wrong), (403, only.to_owned()));
    let wrong = hello(&mut RpcClient::connect(&at), "cli");
    assert_eq!(refused(&wrong), (403, "This link is Ai-chan's.".to_owned()));
    let mut ai = hers(&home, &slot);

    let mut refuses = |method: &str, params: Value, why: &str| {
        assert_eq!(no(&mut ai, method, params), why);
    };
    refuses(
        "secrets.list",
        json!({}),
        "Ai-chan cannot call secrets.list.",
    );
    refuses("aichan.list", json!({}), "Ai-chan cannot call aichan.list.");
    let to = json!({"workspace": other, "slot": slot});
    refuses(
        "hosts.stop",
        to,
        "Ai-chan cannot reach an Ai-chan conversation.",
    );
    let to = json!({"workspace": other});
    let out = format!("hosts.stop is out of Ai-chan's scope: the host of {other}.");
    refuses("hosts.stop", to.clone(), &out);
    let out = format!("flows.list is out of Ai-chan's scope: the workspace {other}.");
    refuses("flows.list", to, &out);
    let out = "settings.set is out of Ai-chan's scope: the daemon.";
    refuses("settings.set", json!({"details": true}), out);
    let out = "Ai-chan is read-only, and hosts.stop changes things.";
    refuses("hosts.stop", json!({"workspace": mine}), out);
    for new in ["exec:", "chat:"] {
        let new = json!({"workspace": mine, "slot": new});
        let out = "Ai-chan is read-only, and epic.attach changes things.";
        refuses("epic.attach", new, out);
    }
    let scratch = json!({"slot": "chat:", "scratch": true});
    let out = "epic.attach is out of Ai-chan's scope: the daemon.";
    refuses("epic.attach", scratch, out);
    let out = "chat.get is out of Ai-chan's scope: the daemon.";
    refuses("chat.get", json!({"chat": ours}), out);
    // An epic or a chat is hers by where it was had, not by the workspace a call names.
    let out = format!("runs.get is out of Ai-chan's scope: the epic {theirs}.");
    refuses("runs.get", json!({"name": theirs}), &out);
    let of = |workspace: &str, epic: &str| json!({"workspace": workspace, "epic": epic});
    let out = format!("btw.list is out of Ai-chan's scope: the epic {theirs}.");
    refuses("btw.list", of(&mine, &theirs), &out);
    let out = format!("btw.list is out of Ai-chan's scope: the workspace {other}.");
    refuses("btw.list", of(&other, &ours), &out);
    // Refused before an answer kept for the user is looked for: they are one device.
    let named = json!({"workspace": mine, "idem": "once"});
    home.client().does("workspaces.add", named.clone());
    let out = "Ai-chan is read-only, and workspaces.add changes things.";
    refuses("workspaces.add", named, out);

    // What she reaches and only reads, she is answered, and of nothing else.
    let said = ai.call("runs.get", json!({"name": ours}));
    assert_ne!(said["error"]["code"], json!(403), "{said}");
    let chats = ai.does("chat.list", json!({"workspace": mine}));
    assert_eq!(
        (&chats["total"], &chats["chats"][0]["id"]),
        (&json!(1), &json!(ours))
    );
    let mut going = Chat::start(&home, "!while [ ! -e landed ]; do sleep 0.05; done");
    let all = home.client().does("hosts.list", json!({}));
    assert!(all["held"].as_array().unwrap().len() >= 2);
    // The host of the chat that ended there may be up still, and is hers to see.
    for (method, list) in [("hosts.list", "held"), ("hosts.running", "running")] {
        let seen = ai.does(method, json!({}))[list].clone();
        let listed = seen.as_array().unwrap();
        let mut seen = listed.iter();
        let chat = |one: &Value| one["slot"].as_str().unwrap().starts_with("chat:");
        assert!(seen.all(|one| one["workspace"] == json!(mine) && chat(one)));
        let ours = |one: &Value| one["slot"] == json!(going.slot);
        assert!(listed.iter().any(ours), "{method}: {listed:?}");
    }
    std::fs::write(home.env.workspace.join("landed"), "").unwrap();
    going.between();
    let kept = ai.does("workspaces.list", json!({}))["workspaces"].clone();
    let kept = kept.as_array().unwrap().iter();
    let kept: Vec<&Value> = kept.map(|one| &one["path"]).collect();
    assert_eq!(kept, [&json!(mine)]);

    // Which chats are conversations of hers is not known, so none is reached.
    let mut found = walkdir::WalkDir::new(home.env.tmp.path()).into_iter();
    let kept =
        found.find_map(|one| Some(one.ok()?).filter(|one| one.file_name() == "conversations.yaml"));
    let kept = kept.unwrap().into_path();
    let said = std::fs::read(&kept).unwrap();
    std::fs::write(&kept, "{").unwrap();
    let chats = ai.does("chat.list", json!({"workspace": mine}));
    assert_eq!(chats["total"], json!(0), "{chats}");
    std::fs::write(&kept, said).unwrap();

    // Forgotten, her link and what is on it go.
    home.client().does("aichan.forget", json!({"id": held.id}));
    let mut said = String::new();
    let read = std::io::BufRead::read_line(&mut ai.reader, &mut said);
    assert!(matches!(read, Ok(0) | Err(_)), "{said}");
}

/// REQ-DAEMON-001: one of an epic reaches that epic alone, wherever it is.
#[test]
#[cfg_attr(target_os = "macos", ignore = "nothing holds her there")]
fn req_daemon_001_a_conversation_of_an_epic_reaches_it_alone() {
    let home = Home::new();
    let mine = home.workspace();
    let mut ours = Chat::start(&home, "echo one");
    ours.between();
    let other = home.had(&["echo two"]);
    let held = made(
        &home,
        json!({
            "scope": "epic", "workspace": mine, "epic": ours.chat,
            "preset": "danger-full-access",
        }),
    );
    let mut ai = hers(&home, &held.chat.slot);
    let named = |chat: &str| json!({"name": chat});
    let said = ai.call("runs.get", named(&ours.chat));
    assert_ne!(said["error"]["code"], json!(403), "{said}");
    let out = format!("runs.get is out of Ai-chan's scope: the epic {other}.");
    assert_eq!(no(&mut ai, "runs.get", named(&other)), out);
    let out = format!("flows.list is out of Ai-chan's scope: the workspace {mine}.");
    assert_eq!(no(&mut ai, "flows.list", json!({"workspace": mine})), out);
    let held = ai.does("hosts.list", json!({}))["held"].clone();
    assert_eq!(held.as_array().unwrap().len(), 1, "{held}");
    assert_eq!(held[0]["slot"], json!(ours.slot));
    assert_eq!(
        ai.does("workspaces.list", json!({}))["workspaces"],
        json!([])
    );
    let said = json!({"workspace": mine, "slot": ours.slot, "text": "echo by her"});
    ai.does("chat.say", said);
    assert_eq!(ours.between(), "by her");
    // Of the user's session, a subscription is none of hers.
    let sub = json!({"sub": ours.sub, "text": "echo"});
    assert_eq!(refused(&ai.call("epic.say", sub)).0, 410);
    // A host of another is not hers to see, to join or to stop; and none, its own among them, is
    // hers to start an epic on, which would be another.
    let theirs = Chat::start(&home, "echo two");
    for method in ["hosts.status", "epic.attach", "chat.stop"] {
        let out = format!(
            "{method} is out of Ai-chan's scope: the host {} of {mine}.",
            theirs.slot
        );
        assert_eq!(no(&mut ai, method, theirs.slot()), out);
    }
    let own = ai.does("hosts.status", ours.slot());
    assert_eq!(own["chat"], json!(ours.chat));
    ours.say("wait");
    ours.hears("text");
    let running = ai.does("hosts.running", json!({}))["running"].clone();
    ours.client.does("chat.stop", ours.slot());
    ours.between();
    let running: Vec<&Value> = running
        .as_array()
        .unwrap()
        .iter()
        .map(|one| &one["slot"])
        .collect();
    assert_eq!(running, [&json!(ours.slot)]);
    let joined = ai.does("epic.attach", ours.slot());
    // One of her own session is, and is answered as anybody's is.
    let said = json!({"sub": joined["sub"], "text": "echo of hers"});
    let chats = "say it to the chat with chat.say";
    assert_eq!(refused(&ai.call("epic.say", said)), (409, chats.to_owned()));
    let new = json!({"sub": joined["sub"], "flow": "goal", "task": "x"});
    let out = format!("epic.start is out of Ai-chan's scope: the workspace {mine}.");
    assert_eq!(no(&mut ai, "epic.start", new), out);
}

/// REQ-DAEMON-001: whatever her scope, no conversation of hers is reached, nor is an aside whose
/// agent or directory the call chooses, which its host would confine by no reach.
#[test]
#[cfg_attr(target_os = "macos", ignore = "nothing holds her there")]
fn req_daemon_001_the_widest_reach_has_its_ends() {
    let home = Home::new();
    let mut ours = Chat::start(&home, "echo one");
    ours.between();
    let held = made(&home, json!({"preset": "danger-full-access"}));
    let hers_too = home.client().does("hosts.status", held.chat.slot())["chat"].clone();
    let mut ai = hers(&home, &held.chat.slot);
    let out = format!(
        "runs.get is out of Ai-chan's scope: the epic {}.",
        hers_too.as_str().unwrap()
    );
    assert_eq!(no(&mut ai, "runs.get", json!({"name": hers_too})), out);
    let said = ai.call("runs.get", json!({"name": ours.chat}));
    assert_ne!(said["error"]["code"], json!(403), "{said}");

    let joined = ai.does("epic.attach", ours.slot());
    let sub = joined["sub"].as_str().unwrap().to_owned();
    for chosen in ["runs", "recall", "kept", "cwd"] {
        let mut asked = json!({"sub": sub, "prompt": "?"});
        asked[chosen] = json!("/x");
        let out = "Ai-chan cannot call epic.aside.";
        assert_eq!(no(&mut ai, "epic.aside", asked), out, "{chosen}");
    }
    // A session of its last epic, and a side conversation that is open, stay hers to ask.
    for asked in [
        json!({"sub": sub, "key": "a/1", "fork": true, "prompt": "?"}),
        json!({"sub": sub, "side": "s1", "prompt": "?", "cwd": ""}),
    ] {
        let said = ai.call("epic.aside", asked);
        assert_ne!(said["error"]["code"], json!(403), "{said}");
    }

    // A machine described in the call is reached as it says, which is no reading.
    let held = made(&home, json!({}));
    let mut ai = hers(&home, &held.chat.slot);
    let mut named = json!({"driver": "ssh", "name": "box"});
    let said = ai.call("runtimes.check", named.clone());
    assert_ne!(said["error"]["code"], json!(403), "{said}");
    named["config"] = json!({});
    let out = "Ai-chan is read-only, and runtimes.check changes things.";
    assert_eq!(no(&mut ai, "runtimes.check", named), out);
}

/// REQ-DAEMON-001 INV-DAEMON-002: an epic of hers is on nobody's list of the epics, though only
/// her host says whose it is; and epics that cannot be listed are said to be so to her as well,
/// and never as none.
#[test]
#[cfg_attr(target_os = "macos", ignore = "nothing holds her there")]
fn req_daemon_001_epics_are_listed_without_hers_and_never_to_her_as_none() {
    let home = Home::new();
    let mine = home.workspace();
    let held = made(&home, json!({}));
    let hers_is = home.client().does("hosts.status", held.chat.slot())["epic"].clone();
    let hers_is = hers_is.as_str().unwrap();
    let plain = |one: char| {
        if one.is_ascii_alphanumeric() {
            one
        } else {
            '-'
        }
    };
    let flat: String = mine.chars().map(plain).collect();
    let kept = home.env.data.join("hmz/epics").join(flat);
    for name in ["20260102T000000.000Z-aaaaaa", hers_is] {
        let at = kept.join(name);
        std::fs::create_dir_all(&at).unwrap();
        let began = json!({
            "event": "began", "at": "2026-01-02T03:04:05Z", "flow": "ralph", "task": "hello",
            "workspace": mine, "agents": [],
        });
        let ended = json!({"event": "ended", "at": "2026-01-02T03:04:06Z", "how": "done"});
        std::fs::write(at.join("epic.jsonl"), format!("{began}\n{ended}\n")).unwrap();
    }
    // Of the files of hers, none says so any more.
    let all = walkdir::WalkDir::new(home.env.data.join("hmz/ai")).into_iter();
    let mut lists = all.flatten().map(walkdir::DirEntry::into_path);
    let list = lists
        .find(|one| one.ends_with("conversations.yaml"))
        .unwrap();
    let said = std::fs::read_to_string(&list).unwrap();
    assert!(said.contains(hers_is), "{said}");
    std::fs::write(&list, said.replace(hers_is, "another")).unwrap();
    let said = home.client().does("runs.list", json!({"workspace": mine}));
    assert_eq!(said["runs"].as_array().unwrap().len(), 1, "{said}");
    assert_eq!(said["runs"][0]["name"], "20260102T000000.000Z-aaaaaa");
    assert_eq!(said["counts"], json!({"done": 1}));

    let mut ai = hers(&home, &held.chat.slot);
    let listed = ai.does("runs.list", json!({"workspace": mine}));
    assert_eq!(listed["total"], 1, "{listed}");
    let may = |mode| {
        std::fs::set_permissions(&kept, std::fs::Permissions::from_mode(mode)).unwrap();
    };
    may(0o300);
    if std::fs::read_dir(&kept).is_ok() {
        may(0o755);
        eprintln!("not asked: whoever runs this may read anywhere");
        return;
    }
    let refused = ai.call("runs.list", json!({"workspace": mine}));
    may(0o755);
    assert_eq!(refused["error"]["code"], 503, "{refused}");
    assert_eq!(refused["error"]["data"], json!({"unreadable": true}));
}

/// REQ-DAEMON-032: a conversation whose chat an earlier release kept as an epic is refused until
/// that is moved: begun anew, it would lose the record it has. Nor is that record hers to read.
#[test]
#[cfg_attr(target_os = "macos", ignore = "nothing holds her there")]
fn req_daemon_032_a_conversation_kept_as_an_epic_is_not_begun_anew() {
    let home = Home::new();
    let mine = home.workspace();
    let held = made(&home, json!({"scope": "workspace", "workspace": mine}));
    let mut ai = hers(&home, &held.chat.slot);
    let old = home.env.data.join("hmz/epics/before/old");
    std::fs::create_dir_all(&old).unwrap();
    let began = json!({
        "event": "began", "at": "2026-01-02T03:04:05Z", "flow": "chat", "task": "hello",
        "workspace": mine, "agents": [],
    });
    let began = format!("{began}\n");
    std::fs::write(old.join("epic.jsonl"), &began).unwrap();
    let out = "runs.get is out of Ai-chan's scope: the epic old.";
    assert_eq!(no(&mut ai, "runs.get", json!({"name": "old"})), out);

    let slot = held.chat.slot();
    let hers = home.client().does("hosts.status", slot.clone())["chat"].clone();
    home.client().does("hosts.stop", slot.clone());
    eventually("folded", || {
        (listed(&home)[0]["state"] == "folded").then_some(())
    });
    let mut found = walkdir::WalkDir::new(home.env.data.join("hmz/ai")).into_iter();
    let kept =
        found.find_map(|one| Some(one.ok()?).filter(|one| one.file_name() == "conversations.yaml"));
    let kept = kept.unwrap().into_path();
    let said = std::fs::read_to_string(&kept).unwrap();
    let said = said.replace(hers.as_str().unwrap(), "old");
    std::fs::write(&kept, &said).unwrap();
    let prompts = home.prompts().len();
    let (code, why) = refused(&home.client().call("epic.attach", slot));
    assert_eq!(code, 404, "{why}");
    assert!(why.starts_with("There is no chat old: "), "{why}");
    assert_eq!(std::fs::read_to_string(&kept).unwrap(), said);
    assert_eq!(home.prompts().len(), prompts);
    // Nor is the epic itself written to.
    assert_eq!(std::fs::read_dir(&old).unwrap().count(), 1);
    assert_eq!(
        std::fs::read_to_string(old.join("epic.jsonl")).unwrap(),
        began
    );
}

/// REQ-DAEMON-001: her tools are the daemon's methods, over her link, and a call she is refused
/// fails alone.
#[test]
#[cfg_attr(target_os = "macos", ignore = "nothing holds her there")]
fn req_daemon_001_her_program_calls_the_daemon_over_her_link() {
    let home = Home::new();
    let mut one = made(&home, json!({}));
    let told = one.chat.answered("told HUMANIZE_AICHAN_LINK");
    let slot = one.chat.slot()["slot"].as_str().unwrap().to_owned();
    assert_eq!(told, link(&home, &slot).to_string_lossy());
    let mut runs = |words: &str| one.chat.answered(&format!("tool hmz-ai {words}"));
    let said = runs("hmz-call --method workspaces.list");
    assert!(said.starts_with("0 {\"here\": \"\", "), "{said}");
    let said = runs("hmz-methods --prefix chat.r");
    assert!(said.contains("\"method\": \"chat.rename\""), "{said}");
    let said = runs("overview");
    assert!(said.contains("\"running\": {\"running\": []"), "{said}");
    let said = runs(r#"settings-set --values '{"details": true}'"#);
    let why = "1 hmz-ai: Refused: Ai-chan is read-only, and settings.set changes things.";
    assert_eq!(said, why);
    assert!(runs("start").starts_with("2 usage: hmz-ai start"));

    // The daemon she spoke to goes, and the next one is reached on the same link.
    let (host, mut home) = (one.chat.slot(), home);
    home.daemon.take();
    home.daemon = Some(home.env.spawn_foreground());
    let mut again = eventually("taken on again", || {
        let held = home.client().does("hosts.list", json!({}));
        let held = held["held"].as_array().unwrap().len() == 1;
        held.then(|| {
            let of = |name: &str| host[name].as_str().unwrap();
            Chat::follows(&home, of("workspace"), of("slot"))
        })
    });
    // All that was said before is told again first.
    while !again.between().starts_with("2 usage: hmz-ai start") {}
    let said = again.answered("tool hmz-ai hmz-call --method workspaces.list");
    assert!(said.starts_with("0 {\"here\": \"\", "), "{said}");
}

/// REQ-DAEMON-001: her harness is held by bubblewrap to her scope at her preset, and to her own
/// directory, and is handed the program that is her tools and not them again.
#[test]
fn req_daemon_001_her_harness_is_held_to_her_scope() {
    let home = Home::new();
    let mine = home.workspace();
    let of = |preset: &str| json!({"scope": "workspace", "workspace": mine, "preset": preset});
    let everywhere = json!({"preset": "danger-full-access"});
    for (given, root, access) in [
        (of("read-only"), &*mine, "read"),
        (of("danger-full-access"), &mine, "write"),
        (everywhere, "/", "write"),
    ] {
        made(&home, given);
        let opened = home.last("session.open");
        let permission = &opened["permission"];
        let machine = home.env.runtime().join("hmz");
        let granted = json!([
            {"path": "/", "access": "none"}, {"path": root, "access": access},
            {"path": ".", "access": "write"}, {"path": machine, "access": "none"},
        ]);
        assert_eq!(permission["granular"], granted);
        assert_eq!(permission["network"], json!(true));
        assert_eq!(opened["agent"]["fence_backend"], json!("bwrap"), "{opened}");
        assert_eq!(opened["clis"], json!(["hmz-ai"]));
        assert_eq!(opened["tools"], json!([]));
    }
}

/// REQ-DAEMON-001: a tool that names no workspace is of her scope: of every workspace where that
/// is the daemon, though her host runs in one, and else of hers.
#[test]
fn req_daemon_001_a_tool_that_names_no_workspace_is_of_her_scope() {
    let home = Home::new();
    let mine = home.workspace();
    let flat = mine.replace(|one: char| !one.is_ascii_alphanumeric(), "-");
    let name = "20260102T000000.000Z-aaaaaa";
    let at = home.env.data.join("hmz/epics").join(flat).join(name);
    std::fs::create_dir_all(&at).unwrap();
    let began = json!({
        "event": "began", "at": "2026-01-02T03:04:05Z", "flow": "ralph", "task": "hello",
        "workspace": mine, "agents": [],
    });
    std::fs::write(at.join("epic.jsonl"), format!("{began}\n")).unwrap();
    let chat = Chat::start(&home, "wait");
    std::fs::write(home.env.workspace.join("a.txt"), "kept here").unwrap();

    let mut widest = made(&home, json!({})).chat;
    let said = widest.answered("tool hmz-ai epics-list");
    assert!(said.starts_with("0 ") && said.contains(name), "{said}");

    let held = json!({"scope": "workspace", "workspace": mine});
    let mut hers = made(&home, held).chat;
    let mut runs = |words: &str| hers.answered(&format!("tool hmz-ai {words}"));
    let said = runs("epics-list");
    assert!(said.starts_with("0 ") && said.contains(name), "{said}");
    let said = runs(&format!(
        "env-read --slot {} --env workspace --path a.txt",
        chat.slot
    ));
    assert!(
        said.starts_with("0 ") && said.contains("kept here"),
        "{said}"
    );

    // A host that holds nothing has no session to ask.
    let mut client = home.client();
    client.does("epic.attach", json!({"workspace": mine, "slot": "exec:"}));
    let all = client.does("hosts.list", json!({}))["held"].clone();
    let mut all = all.as_array().unwrap().iter();
    let idle = all.find_map(|one| one["slot"].as_str().filter(|one| one.starts_with("exec:")));
    let idle = idle.unwrap();
    let said = runs(&format!(
        "ask-session --slot {idle} --key a/1 --question how"
    ));
    let why = format!("The host {idle} holds no epic to ask a session of.");
    assert_eq!(said, format!("1 hmz-ai: LookupError: {why}"));
}

/// REQ-DAEMON-032: her conversation is spoken to as a chat is, but keeps what it was made with.
#[test]
#[cfg_attr(target_os = "macos", ignore = "nothing holds her there")]
fn req_daemon_032_a_conversation_is_said_to_as_a_chat_is() {
    let home = Home::new();
    let mut one = made(&home, json!({}));
    let chat = &mut one.chat;
    let read = chat.calls("chat.commands", json!({}))["result"].clone();
    assert_eq!(
        (&read["permission"], &read["prefer"]),
        (&json!(null), &json!("native"))
    );
    let mut refuses = |method: &str, more: Value, why: &str| {
        assert_eq!(refused(&chat.calls(method, more)), (409, why.to_owned()));
    };
    let keeps = "an Ai-chan conversation keeps its permission";
    refuses("chat.set", json!({"permission": "read-only"}), keeps);
    let there = json!({"env": format!("local{}", home.workspace())});
    refuses(
        "chat.move",
        there,
        "an Ai-chan conversation works where it was made",
    );
    let resting = "Ai-chan is not answering, so there is nothing to stop";
    refuses("chat.stop", json!({}), resting);
    // REQ-DAEMON-042: she runs no flow, so that flows change while she answers.
    chat.say("wait");
    chat.hears("text");
    let going = home.client().does("hosts.status", chat.slot());
    assert_eq!(going["state"], "running", "{going}");
    let none = json!({"flow": "none"});
    let said = home.client().does("flowverses.uninstall", none);
    assert_eq!(said["said"], "none was not installed");
    chat.say("a word");
    chat.between();
    let set = chat.calls("chat.set", json!({"prefer": "flow"}));
    assert_eq!(set["result"], json!({}), "{set}");
    // Briefed once, with the first message alone.
    assert_eq!(chat.answered("echo again"), "again");
    let kept = "Ai-chan's nous does not change while the conversation lasts; to change it, make \
                another conversation.";
    assert_eq!(chat.answered("/model x"), kept);
    let (model, at) = (listed(&home)[0]["nous"].clone(), home.workspace());
    assert_eq!(model, json!("talker/m:high"));
    let settings = std::fs::read_to_string(home.env.settings_toml()).unwrap();
    assert!(!settings.contains(&at), "{settings}");
}

/// REQ-DAEMON-032: a conversation whose host went is carried on by attaching to its slot, on a
/// host of it that waits for what is said next.
#[test]
#[cfg_attr(target_os = "macos", ignore = "nothing holds her there")]
fn req_daemon_032_a_conversation_is_carried_on_by_attaching_to_it() {
    let home = Home::new();
    let mut one = made(&home, json!({"task": "echo first"}));
    assert_eq!(one.chat.answered("echo second"), "second");
    let row = eventually("written down", || {
        let row = listed(&home).remove(0);
        (row["latest"] == "second").then_some(row)
    });
    let hers = home.client().does("hosts.status", one.chat.slot())["chat"].clone();
    let written = || home.written(hers.as_str().unwrap());
    home.client().does("hosts.stop", one.chat.slot());
    eventually("folded", || {
        (listed(&home)[0]["state"] == "folded").then_some(())
    });
    assert_eq!(listed(&home)[0]["latest"], json!("second"));

    let (workspace, slot) = (one.chat.workspace.clone(), one.chat.slot.clone());
    let mut again = Chat::follows(&home, &workspace, &slot);
    again.between();
    let kept = listed(&home).remove(0);
    assert_eq!(
        (&kept["state"], &kept["latest"]),
        (&json!("waiting"), &json!("second"))
    );
    assert_eq!(kept["updated"], row["updated"]);
    let recalled = again.answered("recall");
    assert!(recalled.ends_with("echo first\necho second"), "{recalled}");
    let events = written();
    let opened = events.iter().filter(|one| one["event"] == "reopened");
    assert_eq!(opened.count(), 1);
    let status = home.client().does("hosts.status", again.slot());
    assert_eq!(status["chat"], hers);
}

/// REQ-DAEMON-032: one that cannot be gone on with is a new one to her harness, which is told
/// again who she is; and so is one whose record is gone, which waits for what is said.
#[test]
fn req_daemon_032_a_conversation_begun_anew_is_briefed_again() {
    let home = Home::new();
    // A command of her harness's own is briefed with nothing, and the words after it are.
    let mut one = made(&home, json!({"task": "/echo x"}));
    one.chat.answered("echo first");
    let prompts = home.prompts();
    assert_eq!(prompts[0], "/echo x");
    let briefing = prompts[1].strip_suffix("echo first").unwrap().to_owned();
    assert!(briefing.starts_with("You are Ai-chan, "), "{briefing}");
    let (workspace, slot) = (one.chat.workspace.clone(), one.chat.slot.clone());
    let record = || {
        let of = json!({"workspace": workspace, "slot": slot});
        let hers = home.client().does("hosts.status", of.clone())["chat"].clone();
        home.client().does("hosts.stop", of);
        eventually("folded", || {
            (listed(&home)[0]["state"] == "folded").then_some(())
        });
        home.record(hers.as_str().unwrap())
    };

    // One her harness cannot go on with, once it is told what she is to do next.
    record();
    let mut again = Chat::follows(&home, &workspace, &slot);
    again.between();
    again.answered("lost it is gone");
    let last = home.prompts().pop().unwrap();
    assert_eq!(last, format!("{briefing}lost it is gone"));

    std::fs::remove_dir_all(record().join("sessions/talker")).unwrap();
    let mut again = Chat::follows(&home, &workspace, &slot);
    again.between();
    again.answered("echo second");
    let last = home.prompts().pop().unwrap();
    assert_eq!(last, format!("{briefing}echo second"));

    std::fs::remove_dir_all(record()).unwrap();
    let taken = home.prompts().len();
    let mut anew = Chat::follows(&home, &workspace, &slot);
    anew.between();
    assert_eq!(home.prompts().len(), taken);
    anew.answered("echo third");
    let last = home.prompts().pop().unwrap();
    assert_eq!(last, format!("{briefing}echo third"));
}

/// REQ-DAEMON-032: a conversation kept without what was last said in it says what she last said,
/// read out of its record once and written down, or its task where she said nothing.
#[test]
#[cfg_attr(target_os = "macos", ignore = "nothing holds her there")]
fn req_daemon_032_what_she_last_said_is_read_out_of_an_older_record() {
    let home = Home::new();
    let logged = json!({"source": common::double("traces")});
    home.client().does("harnessdrivers.install", logged);
    let mut records = Vec::new();
    for task in ["echo first", "echo other"] {
        let mut one = made(&home, json!({"task": task}));
        let hers = home.client().does("hosts.status", one.chat.slot())["chat"].clone();
        one.chat.ends();
        records.push((one.id, home.record(hers.as_str().unwrap())));
    }
    eventually("folded", || {
        let all = listed(&home);
        all.iter().all(|one| one["state"] == "folded").then_some(())
    });
    let words = [
        json!([
            {"category": "message", "name": "said", "start": 20.0, "end": 21.0,
             "args": {"text": "Her last\n words"}},
            {"category": "message", "name": "said", "start": 10.0, "end": 11.0,
             "args": {"text": "Her first"}},
        ]),
        json!([{"category": "turn", "name": "turn 1", "start": 5.0, "end": 6.0, "args": {}}]),
    ];
    // As they would stand had a CLI with logs of its own been driven.
    for ((id, at), actions) in records.iter().zip(words) {
        let ident = format!("one-{id}");
        let record = at.join("chat.jsonl");
        let mut lines = String::new();
        for mut one in chatting::lines(&record) {
            if one["event"] == "opened" {
                one["backend"] = json!("logged");
                one["session"] = json!(ident);
                one["where"] = json!("sessions/logged");
            }
            lines += &format!("{one}\n");
            // Its other conversations are of one that is here no more, and of one that does not load.
            for other in ["gone", "dumb"] {
                if one["event"] == "opened" {
                    (one["backend"], one["session"]) = (json!(other), json!("elsewhere"));
                    one["where"] = json!(format!("sessions/{other}"));
                    lines += &format!("{one}\n");
                }
            }
        }
        std::fs::write(record, lines).unwrap();
        let logs = at.join("sessions/logged/logs");
        std::fs::create_dir_all(&logs).unwrap();
        let session = json!({
            "key": format!("logged:{ident}"), "backend": "logged", "ident": ident,
            "label": "main", "title": ident, "args": {}, "actions": actions,
        });
        std::fs::write(logs.join(format!("{ident}.json")), session.to_string()).unwrap();
    }

    let kept = PathBuf::from(listed(&home)[0]["workspace"].as_str().unwrap());
    let kept = kept.join("conversations.yaml");
    let read = || -> Vec<Value> {
        serde_yaml_ng::from_str(&std::fs::read_to_string(&kept).unwrap()).unwrap()
    };
    let mut older = read();
    for one in &mut older {
        let one = one.as_object_mut().unwrap();
        assert!(one.remove("latest").is_some());
        one.remove("updated");
    }
    let mut lost = older[0].clone();
    (lost["id"], lost["slot"]) = (json!(9), json!("ai:0123456789ab"));
    lost["record"] = json!("20200101T000000.000000Z-abcdef");
    older.push(lost);
    std::fs::write(&kept, json!(older).to_string()).unwrap();

    // Nor is anything written down of one whose harness cannot say just then, whether or not
    // another of its harnesses is here.
    let unsaid = || {
        assert!(listed(&home).iter().all(|one| one["latest"] == ""));
        assert!(read().iter().all(|one| one.get("latest").is_none()));
    };
    let dumb = home.env.data.join("hmz/harnessdrivers/dumb");
    std::fs::create_dir_all(&dumb).unwrap();
    let manifest = std::fs::read_to_string(common::double("traces").join("hmz.toml")).unwrap();
    let manifest = manifest.replace("\"logged\"", "\"dumb\"");
    std::fs::write(dumb.join("hmz.toml"), manifest).unwrap();
    unsaid();
    std::fs::remove_dir_all(&dumb).unwrap();
    let logs = records.iter().map(|(id, at)| {
        let log = at.join(format!("sessions/logged/logs/one-{id}.json"));
        let said = std::fs::read(&log).unwrap();
        std::fs::write(&log, "{").unwrap();
        (log, said)
    });
    let logs: Vec<_> = logs.collect();
    unsaid();
    for (log, said) in logs {
        std::fs::write(log, said).unwrap();
    }

    let rows = listed(&home);
    let latest: Vec<&Value> = rows.iter().rev().map(|one| &one["latest"]).collect();
    assert_eq!(latest, ["Her last words", "echo other", ""]);
    assert!(rows.iter().all(|one| one["updated"] == one["created"]));
    let now = read();
    let latest: Vec<_> = now.iter().map(|one| one.get("latest")).collect();
    // One whose record cannot be read is read the next time.
    let words = [json!("Her last words"), json!("echo other")];
    assert_eq!(latest, [Some(&words[0]), Some(&words[1]), None]);
}

/// REQ-DAEMON-024: a conversation and a chat that are to be remembered in a settings file that
/// cannot be read are refused, naming it, before anything of them is there; a chat that is not is
/// started.
#[test]
fn req_daemon_024_nothing_is_started_that_cannot_be_remembered() {
    let home = Home::new();
    let at = home.env.settings_toml();
    let broken = std::fs::read_to_string(&at).unwrap() + "details = [\n";
    std::fs::write(&at, &broken).unwrap();
    let why = format!(
        "Something went wrong here: {} cannot be read: correct or remove it",
        at.display()
    );
    let agent = "talker/m:high";
    let chat = json!({"workspace": home.workspace(), "agent": agent, "task": "echo one"});
    let mut remembered = chat.clone();
    remembered["remember"] = json!(true);
    let hers = json!({"scope": "daemon", "nous": agent, "task": "echo one"});
    let mut client = home.client();
    for (method, given) in [("aichan.create", hers), ("chat.start", remembered)] {
        assert_eq!(refused(&client.call(method, given)), (-32603, why.clone()));
    }
    assert_eq!(client.does("hosts.list", json!({}))["held"], json!([]));
    assert_eq!(listed(&home), Vec::<Value>::new());
    assert_eq!(client.does("chat.list", json!({}))["total"], json!(0));

    client.does("chat.start", chat);
    assert_eq!(std::fs::read_to_string(&at).unwrap(), broken);
}

/// REQ-DAEMON-001: no conversation is made where nothing can hold her harness.
#[cfg(target_os = "macos")]
#[test]
fn req_daemon_001_a_mac_cannot_hold_her() {
    let home = Home::new();
    let given = json!({"scope": "daemon", "nous": "talker/m", "task": "hi"});
    let refusal = refused(&home.client().call("aichan.create", given));
    let why = "Ai-chan runs on Linux, under bubblewrap, and not yet on macOS";
    assert_eq!(refusal, (409, why.to_owned()));
    assert!(listed(&home).is_empty());
}
