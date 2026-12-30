//! What is said to a chat, what it is set to, and what its frontends are told of it.

use crate::wire::harness::{How, NativeCommand, Sigil};

use super::*;
use crate::chat::RESERVED;
use crate::seam::fake::Takes;

type Refused = (Option<i64>, String);

fn native(sigil: Sigil, name: &str, how: How) -> NativeCommand {
    NativeCommand {
        sigil,
        name: name.into(),
        about: format!("{name} it"),
        how,
    }
}

fn no(code: i64, why: &str) -> Refused {
    (Some(code), why.to_owned())
}

/// The prompt of a turn, and whether it is the harness's own command.
fn turn(had: &Had, at: usize) -> (String, bool) {
    let asked = had.agent.requests();
    (asked[at].prompt.clone(), asked[at].native)
}

/// REQ-DAEMON-016: a command of the harness's own said while a turn is open waits for a turn of its
/// own, and is never put into the open one as words.
#[tokio::test]
async fn a_native_line_waits_for_a_turn_of_its_own() {
    let had = Had::with(FakeAgent::new("Otter", [Takes::Waits]));
    had.agent
        .lists(vec![native(Sigil::Slash, "compact", How::Call)]);
    let alice = had.client();
    had.starts("hello").await;
    had.turned(1, true).await;
    had.says("/compact now").await.unwrap();
    tokio::time::sleep(Duration::from_millis(50)).await;
    // Steered with it, the turn would have answered it.
    had.turned(1, true).await;
    assert_eq!(alice.last("waiting")["queued"][0]["text"], "/compact now");
    had.asks(json!({"do": "stop"})).await.unwrap();
    had.turned(2, false).await;
    assert_eq!(turn(&had, 1), ("/compact now".into(), true));
}

/// REQ-DAEMON-016: the same said before the chat's first conversation is open, which lists the
/// commands: words said then go with the first message, and what the harness takes as no words does
/// not.
#[tokio::test]
async fn a_native_line_said_before_there_is_a_conversation_is_a_turn_of_its_own() {
    let had = Had::with(FakeAgent::new("Otter", []));
    had.agent.lists(vec![
        native(Sigil::Slash, "compact", How::Call),
        native(Sigil::Slash, "login", How::Refuse),
        native(Sigil::Bang, "", How::Pass),
    ]);
    had.agent.shuts(true);
    let alice = had.client();
    had.starts("hello").await;
    for said in ["/compact now", "/login", "!ls", "/unheard of"] {
        had.says(said).await.unwrap();
    }
    had.agent.shuts(false);
    until("all is taken", || {
        alice.last("waiting")["queued"] == json!([]) && had.host.status()["turn"] == "done"
    })
    .await;
    let asked: Vec<_> = (0..had.agent.asked().len())
        .map(|at| turn(&had, at))
        .collect();
    let all = [
        ("hello\n\n/unheard of", false),
        ("/compact now", true),
        ("!ls", true),
    ];
    assert_eq!(asked, all.map(|one| (one.0.to_owned(), one.1)));
    let told = |one: &Value| {
        one["text"]
            .as_str()
            .is_some_and(|one| one.starts_with("/login is"))
    };
    assert!(alice.of("asked").iter().any(told));
}

/// REQ-DAEMON-016: a line that names a flow is refused, and what the chat prefers decides a name
/// that is a skill of the harness's too.
#[tokio::test]
async fn a_line_that_names_a_flow_is_refused() {
    let flows = &[("both", "a flow"), ("ship", "ships it")];
    let had = Had::over(FakeAgent::new("Otter", []), flows, None);
    had.agent
        .lists(vec![native(Sigil::Dollar, "both", How::Pass)]);
    had.starts("hello").await;
    had.turned(1, false).await;
    let refused = |name: &str| {
        no(
            400,
            &format!("{name} names a flow, which the frontend starts"),
        )
    };
    assert_eq!(had.says("$ship it").await, Err(refused("$ship")));
    had.says("$both once").await.unwrap();
    had.turned(2, false).await;
    assert_eq!(turn(&had, 1), ("$both once".into(), true));
    had.asks(json!({"do": "set", "prefer": "flow"}))
        .await
        .unwrap();
    assert_eq!(had.says("$both twice").await, Err(refused("$both")));
    had.asks(json!({"do": "set", "prefer": "native"}))
        .await
        .unwrap();
    had.says("$both twice").await.unwrap();
    had.turned(3, false).await;
    assert_eq!(turn(&had, 2), ("$both twice".into(), true));
}

/// REQ-DAEMON-016: what a line can start with is told whole, the harness's first, then hmz's own,
/// then the flows, with what `$` prefers and who says so; and what a chat cannot be set to is
/// refused, and changes nothing.
#[tokio::test]
async fn what_a_chat_can_be_told_and_is_set_to_is_told_whole() {
    let had = Had::over(FakeAgent::new("Otter", []), &[("ship", "ships it")], None);
    had.agent
        .lists(vec![native(Sigil::Slash, "compact", How::Call)]);
    let given = json!({
        "do": "start", "by": "test", "agent": "talker/m", "task": "hello",
        "permission": "read-only",
    });
    had.asks(given).await.unwrap();
    had.turned(1, false).await;
    let entry = |sigil: &str, name: &str, about: &str, how: &str, source: &str| json!({"sigil": sigil, "name": name, "about": about, "how": how, "source": source});
    let mut entries = vec![entry("/", "compact", "compact it", "call", "native")];
    entries.extend(RESERVED.iter().map(|name| entry("/", name, "", "", "hmz")));
    entries.push(entry("$", "ship", "ships it", "", "flow"));
    let told = |prefer: &str, from: &str, permission: &str| {
        members(json!({
            "entries": entries, "prefer": prefer, "prefer_from": from, "permission": permission,
            "listed": true,
        }))
    };
    let commands = || had.asks(json!({"do": "commands"}));
    assert_eq!(
        commands().await.unwrap(),
        told("native", "settings", "read-only")
    );

    let set = |said: Value| {
        let mut said = members(said);
        said.insert("do".into(), json!("set"));
        had.asks(Value::Object(said))
    };
    let why = "permission is read-only, workspace-write or danger-full-access";
    let wrong = set(json!({"permission": "sudo", "prefer": "flow"})).await;
    assert_eq!(wrong, Err(no(400, why)));
    let wrong = set(json!({"prefer": "skill", "permission": "workspace-write"})).await;
    assert_eq!(wrong, Err(no(400, "prefer is native or flow")));
    assert_eq!(
        commands().await.unwrap(),
        told("native", "settings", "read-only")
    );

    set(json!({"prefer": "flow"})).await.unwrap();
    set(json!({"permission": "workspace-write"})).await.unwrap();
    assert_eq!(
        commands().await.unwrap(),
        told("flow", "chat", "workspace-write")
    );
}

/// REQ-DAEMON-001: a chat is carried on by neither another harness nor another account.
#[tokio::test]
async fn a_chat_keeps_its_harness_and_its_account() {
    let had = Had::with(FakeAgent::new("Otter", []));
    installs(&had.places, "other");
    let account = had.places.data.join("providers/talker/work");
    std::fs::create_dir_all(&account).unwrap();
    std::fs::write(account.join("provider.json"), "{\"way\": \"env\"}").unwrap();
    had.starts("hello").await;
    had.turned(1, false).await;
    for (agent, why) in [
        (
            "other/m",
            "a chat keeps its harness, and this one is had with talker; start a new chat to talk \
             to other",
        ),
        (
            "talker@work/m",
            "a chat keeps the account it runs as, this machine's own; start a new chat to run as \
             work",
        ),
    ] {
        let wrong = had.asks(json!({"do": "agent", "agent": agent})).await;
        assert_eq!(wrong, Err(no(409, why)));
    }
    let agent = lock(&had.host.state).chatting().unwrap().1.agent();
    assert_eq!(agent, "talker/m:auto");
}

/// REQ-DAEMON-001: her conversation is the daemon's to start, with the reach it keeps for it, and no
/// frontend's, whatever it says.
#[tokio::test]
async fn a_frontend_starts_no_conversation_on_a_host_of_hers() {
    let had = Had::with(FakeAgent::new("Otter", []));
    let host = had.beside("ai:0a");
    let alice = attaches(&host);
    let hers = json!({"id": 1, "scope": "daemon", "preset": "read-only"});
    for more in [json!({"ai": hers}), json!({})] {
        let mut given = json!({"agent": "talker/m", "task": "hello"});
        given.as_object_mut().unwrap().extend(members(more));
        let why = "an Ai-chan host has her own conversation";
        let refused = json!({"ok": false, "why": why, "code": 409});
        assert_eq!(alice.asks("chat.start", given).await, refused);
    }
    assert!(alice.of("started").is_empty());
    assert!(had.agent.sessions().0.is_empty());
}

/// REQ-DAEMON-032: a host has one chat, once, and says so where it has none.
#[tokio::test]
async fn a_host_has_one_chat() {
    let had = Had::with(FakeAgent::new("Otter", []));
    let stops = || had.asks(json!({"do": "stop"}));
    assert_eq!(stops().await, Err(no(409, "no chat is going here")));
    had.starts("hello").await;
    had.turned(1, false).await;
    let given = json!({"do": "start", "by": "test", "agent": "talker/m", "task": "hello"});
    let going = no(409, "a chat is already going on chat:0a");
    assert_eq!(had.asks(given.clone()).await, Err(going.clone()));
    had.says("").await.unwrap();
    until("it ended", || had.host.status()["state"] == "idle").await;
    assert_eq!(had.asks(given).await, Err(going));
    assert_eq!(had.agent.sessions().0.len(), 1);
}

/// REQ-DAEMON-019: what a frontend is told as a chat starts, as one is carried on, which goes by
/// its name and never by its path, and as a command runs beside its assistant.
#[tokio::test]
async fn what_a_chat_tells_is_told_whole() {
    let had = Had::with(FakeAgent::new("Otter", []));
    had.agent.lists(vec![native(Sigil::Bang, "", How::Emulate)]);
    let alice = had.client();
    let name = had.starts("hello").await;
    had.turned(1, false).await;
    let started = |client: &Client| {
        let mut said = client.last("started");
        let said = said.as_object_mut().unwrap();
        for when in ["began", "at"] {
            assert!(said.shift_remove(when).unwrap().is_f64(), "{when}");
        }
        json!(said)
    };
    let expected = |task: &str, resume: Value| {
        json!({
            "type": "started", "seq": 1, "run": 1, "kind": "chat", "flow": "", "ref": "",
            "task": task, "by": "test", "client": "", "roles": ["assistant"], "names": {},
            "outworlders": [], "agents": {"assistant": "talker/m"}, "envs": {}, "params": null,
            "budget": null, "profile_flow": false, "profile_environment": false, "backup": [],
            "resume": resume,
        })
    };
    assert_eq!(started(&alice), expected("hello", json!(null)));

    had.says("!ls").await.unwrap();
    until("it ran", || !alice.of("shell").is_empty()).await;
    let mut shell = alice.last("shell");
    let seq = shell.as_object_mut().unwrap().shift_remove("seq");
    assert!(seq.is_some());
    // This agent cannot say what holds it, so nothing is run beside it.
    let why = "ls: it could not be confined: what holds this session cannot be said";
    assert_eq!(
        shell,
        json!({
            "type": "shell", "run": 1, "key": "Otter/1", "command": "ls", "out": "", "err": why,
            "status": 126,
        })
    );

    until("it listens", || {
        had.host.status()["pending"][0]["mode"] == "listen"
    })
    .await;
    had.says("").await.unwrap();
    until("it ended", || had.host.status()["state"] == "idle").await;
    let again = had.beside("chat:0b");
    let alice = attaches(&again);
    let given = json!({
        "do": "start", "by": "test", "agent": "talker/m", "task": "go on", "resume": name,
    });
    let answer = again
        .chatted(members(given))
        .await
        .map_err(|no| no.why)
        .unwrap();
    assert_eq!(
        (&answer["chat"], &answer["slot"]),
        (&json!(name), &json!("chat:0b"))
    );
    assert_eq!(started(&alice), expected("go on", json!(name)));
}
