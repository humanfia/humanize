//! Black-box tests of what a chat goes on in from one turn to the next: what it is held to, what
//! it is set to, and what is said where its conversation cannot go on.

mod chatting;
mod common;

use std::fs::Permissions;
use std::os::unix::fs::PermissionsExt;

use serde_json::{Value, json};

use chatting::{Chat, Home, eventually, refused};

const NO_COPY: &str = "This conversation could not be carried on (talker cannot fork a session), \
                       so this is a new one.";

/// What every conversation of a home was opened with, in order.
fn opened(home: &Home) -> Vec<Value> {
    let heard = home.heard().into_iter();
    let opened = heard.filter(|one| one["method"] == "session.open");
    opened.map(|one| one["params"].clone()).collect()
}

/// The lines of a chat's record of an event.
fn of(home: &Home, chat: &str, event: &str) -> Vec<Value> {
    let written = home.written(chat).into_iter();
    written.filter(|one| one["event"] == event).collect()
}

/// REQ-DAEMON-016: a chat's assistant is opened in its workspace, held to the permission the chat
/// was started with, with the web and with neither skills nor memory, which is written down only
/// where it is another than every chat's; and its session is closed as the chat ends.
#[test]
fn req_daemon_016_an_assistant_is_held_to_the_chats_permission() {
    let home = Home::new();
    for preset in ["", "read-only", "workspace-write", "danger-full-access"] {
        let mut given = json!({"agent": "talker/m:high", "task": "echo one"});
        if !preset.is_empty() {
            given["permission"] = json!(preset);
        }
        let mut chat = Chat::with(&home, given);
        chat.between();
        let one = opened(&home).pop().unwrap();
        let usual = matches!(preset, "" | "workspace-write");
        let preset = if usual { "workspace-write" } else { preset };
        assert_eq!(
            one["permission"],
            json!({"preset": preset, "network": true}),
            "{one}"
        );
        assert_eq!(one["placement"]["workdir"], json!(home.workspace()));
        assert_eq!(one["skills"], json!([]), "{one}");
        assert!(
            one["memory"].is_null() && one["carry_on"].is_null(),
            "{one}"
        );
        let began = &home.written(&chat.chat)[0];
        let kept = began.get("permission").and_then(Value::as_str);
        assert_eq!(kept, (!usual).then_some(preset), "{began}");
        assert_eq!(home.get(&chat.chat)["permission"], json!(preset));
        chat.ends();
        let closed = home.last("session.close");
        assert_eq!(closed["session_id"], one["session_id"]);
    }
}

/// REQ-DAEMON-032: a conversation carried on that its harness finds, as its first turn is taken,
/// cannot go on, is put down for a new one, which takes the same message and says why.
#[test]
fn req_daemon_032_a_first_turn_that_cannot_go_on_is_taken_in_a_new_conversation() {
    let home = Home::new();
    let chat = home.had(&["echo one"]);
    let mut again = Chat::resume(&home, &chat, "lost there is none of it");
    let said = "This conversation could not be carried on (there is none of it), so this is a new \
                one.\n\nlost there is none of it";
    assert_eq!(again.between(), said);
    let [_, carried, anew] = &opened(&home)[..] else {
        panic!("not three conversations")
    };
    assert!(carried["carry_on"].is_object() && anew["carry_on"].is_null());
    assert_eq!(again.answered("recall"), "lost there is none of it");
    assert_eq!(again.ends()["how"], json!("stopped"));
}

/// REQ-DAEMON-001: a chat whose harness has no command to change its model by goes on, once it is
/// given another, in its conversation opened again at that one.
#[test]
fn req_daemon_001_a_model_no_command_changes_is_had_in_the_conversation_opened_again() {
    let home = Home::new();
    home.told("plain");
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    let given = json!({"chat": chat.chat, "agent": "talker/n:low"});
    home.client().does("chat.agent", given);
    // Written down at once, and by the name its sessions are written down under.
    let set = of(&home, &chat.chat, "set");
    let agent = &set[0]["agents"][0];
    assert_eq!(
        (&agent["model"], &agent["effort"]),
        (&json!("n"), &json!("low"))
    );
    assert_eq!(agent["name"], of(&home, &chat.chat, "opened")[0]["agent"]);
    assert_eq!(opened(&home).len(), 1);

    assert_eq!(chat.answered("recall"), "echo one");
    assert_eq!(chat.answered("echo two"), "two");
    let [first, second] = &opened(&home)[..] else {
        panic!("not two conversations")
    };
    assert_eq!(second["agent"]["model"], json!("n"));
    assert_eq!(second["agent"]["effort"], json!("low"));
    assert!(second["carry_on"]["id"].is_string(), "{second}");
    let ids = home.heard().into_iter();
    let closed = ids.filter(|one| one["method"] == "session.close");
    let closed: Vec<Value> = closed
        .map(|one| one["params"]["session_id"].clone())
        .collect();
    assert_eq!(closed, [first["session_id"].clone()]);
    assert_eq!(home.prompts(), ["echo one", "recall", "echo two"]);
    assert_eq!(of(&home, &chat.chat, "set").len(), 1);
}

/// REQ-DAEMON-001: a chat whose harness carries no conversation on keeps its model and its effort,
/// and says what to do instead.
#[test]
fn req_daemon_001_a_harness_that_forks_nothing_keeps_its_model() {
    let home = Home::new();
    home.installs("other", |said| said.replace(", \"fork\"", ""));
    let given = json!({"agent": "other/m:high", "task": "echo one"});
    let mut chat = Chat::with(&home, given);
    chat.between();
    let gives = |agent: &str| {
        let given = json!({"chat": chat.chat, "agent": agent});
        home.client().call("chat.agent", given)
    };
    let why = "other cannot carry a conversation on with another model or effort; start a new \
               chat for another";
    for agent in ["other/n:high", "other/m:low"] {
        assert_eq!(refused(&gives(agent)), (409, why.to_owned()));
    }
    assert!(gives("other/m:high").get("result").is_some());
    assert_eq!(home.get(&chat.chat)["agent"], json!("other/m:high"));
    assert!(of(&home, &chat.chat, "set").is_empty());
}

/// REQ-DAEMON-001: so does one whose driver says it copies none, whatever its manifest names, both
/// while the chat is held and once it has ended.
#[test]
fn req_daemon_001_a_driver_that_copies_nothing_keeps_its_model() {
    let home = Home::new();
    home.told("sole");
    home.renews();
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    let name = chat.chat.clone();
    let gives = |agent: &str| {
        let given = json!({"chat": name, "agent": agent});
        home.client().call("chat.agent", given)
    };
    let why = "talker cannot carry a conversation on with another model or effort; start a new \
               chat for another";
    assert_eq!(refused(&gives("talker/n:high")), (409, why.to_owned()));
    assert!(gives("talker/m:high").get("result").is_some());
    chat.ends();
    assert_eq!(refused(&gives("talker/n:high")), (409, why.to_owned()));
    assert!(gives("talker/m:high").get("result").is_some());
    assert_eq!(home.get(&chat.chat)["agent"], json!("talker/m:high"));
    assert!(of(&home, &chat.chat, "set").is_empty());
}

/// REQ-DAEMON-016: a permission set before any turn was taken loses no conversation, there being
/// none yet, and nothing is said of one.
#[test]
fn req_daemon_016_a_permission_set_before_a_turn_loses_no_conversation() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "!true");
    chat.between();
    let set = chat.calls("chat.set", json!({"permission": "danger-full-access"}));
    assert_eq!(set["result"], json!({}), "{set}");
    let answered = chat.answered("hello");
    // Its harness hears what the command printed, and no more.
    assert!(answered.starts_with("<bash-input>true"), "{answered}");
    assert!(answered.ends_with("\nhello"), "{answered}");
    let all = opened(&home);
    assert_eq!(all.len(), 2);
    assert_eq!(all[1]["permission"]["preset"], json!("danger-full-access"));
}

/// REQ-DAEMON-016: a conversation that cannot go on under the permission the chat is set to is a
/// new one under that permission, saying why.
#[test]
fn req_daemon_016_a_permission_a_conversation_cannot_go_on_under_begins_a_new_one() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    home.told("sole");
    chat.calls("chat.set", json!({"permission": "danger-full-access"}));
    assert_eq!(chat.answered("echo two"), format!("{NO_COPY}\n\ntwo"));
    let last = opened(&home).pop().unwrap();
    assert_eq!(last["permission"]["preset"], json!("danger-full-access"));
    assert!(last["carry_on"].is_null(), "{last}");
    assert_eq!(
        home.get(&chat.chat)["permission"],
        json!("danger-full-access")
    );
    assert_eq!(chat.answered("recall"), "echo two");
}

/// REQ-DAEMON-001: a conversation that cannot go on where the chat is moved to is a new one there,
/// which says why ahead of its first answer.
#[test]
fn req_daemon_001_a_conversation_that_cannot_go_where_a_chat_does_is_a_new_one() {
    let home = Home::new();
    let there = home.env.workspace.join("there");
    std::fs::create_dir(&there).unwrap();
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    home.told("sole");
    let env = format!("local{}", there.display());
    let moved = chat.calls("chat.move", json!({"env": env}));
    assert_eq!(moved["result"], json!({"env": env}), "{moved}");
    let said = format!("{NO_COPY}\n\n{}", there.display());
    assert_eq!(chat.answered("where"), said);
    assert_eq!(chat.answered("recall"), "where");
    assert_eq!(home.get(&chat.chat)["env"], json!(env));
}

/// REQ-DAEMON-016: a chat set to what its record cannot say is refused so, 409, and set to it again
/// once its record can be written is written of: it is carried on held to it.
#[test]
fn req_daemon_016_what_a_record_could_not_say_it_says_once_it_can() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    let record = home.record(&chat.chat).join("chat.jsonl");
    let mode = |mode| std::fs::set_permissions(&record, Permissions::from_mode(mode)).unwrap();
    mode(0o444);
    let why = format!("[Errno 13] Permission denied: '{}'", record.display());
    let sets = |chat: &mut Chat| chat.calls("chat.set", json!({"permission": "read-only"}));
    for _ in 0..2 {
        assert_eq!(refused(&sets(&mut chat)), (409, why.clone()));
    }
    mode(0o644);
    assert!(of(&home, &chat.chat, "set").is_empty());
    for _ in 0..2 {
        assert_eq!(sets(&mut chat)["result"], json!({}));
    }
    chat.ends();
    let set = of(&home, &chat.chat, "set");
    assert_eq!(set.len(), 1, "{set:?}");
    assert_eq!(set[0]["permission"], json!("read-only"));
    assert_eq!(home.get(&chat.chat)["permission"], json!("read-only"));
}

/// REQ-DAEMON-016: a chat refused a permission its record cannot say is not set to what it was to
/// prefer with it; and once its record says it, it says both.
#[test]
fn req_daemon_016_a_permission_refused_leaves_the_preference() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    let record = home.record(&chat.chat).join("chat.jsonl");
    let mode = |mode| std::fs::set_permissions(&record, Permissions::from_mode(mode)).unwrap();
    let both = json!({"permission": "read-only", "prefer": "flow"});
    let was = chat.calls("chat.commands", json!({}));
    mode(0o444);
    assert_eq!(refused(&chat.calls("chat.set", both.clone())).0, 409);
    let now = chat.calls("chat.commands", json!({}));
    for of in ["prefer", "prefer_from"] {
        assert!(was["result"][of].is_string(), "{was}");
        assert_eq!(now["result"][of], was["result"][of]);
    }
    mode(0o644);
    assert_eq!(chat.calls("chat.set", both)["result"], json!({}));
    let now = chat.calls("chat.commands", json!({}));
    assert_eq!(now["result"]["prefer"], json!("flow"));
    chat.ends();
    let set = of(&home, &chat.chat, "set");
    assert_eq!(set.len(), 2, "{set:?}");
    assert_eq!(set[0]["permission"], json!("read-only"));
    assert_eq!(set[1]["prefer"], json!("flow"));
}

/// REQ-DAEMON-016: a chat set to the permission it has is changed in nothing: its record says no
/// more, and its conversation goes on as it is.
#[test]
fn req_daemon_016_a_permission_set_to_what_it_is_changes_nothing() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    let set = chat.calls("chat.set", json!({"permission": "workspace-write"}));
    assert_eq!(set["result"], json!({}), "{set}");
    assert_eq!(chat.answered("echo two"), "two");
    assert_eq!(opened(&home).len(), 1);
    assert!(of(&home, &chat.chat, "set").is_empty());
}

/// REQ-DAEMON-016: a model or an effort only asked after leaves a chat's agent as it was, one with
/// no effort too, and the agent its workspace's next chat is offered.
#[test]
fn req_daemon_016_a_model_asked_after_changes_nothing() {
    let home = Home::new();
    let given = json!({"agent": "talker/m", "task": "echo one"});
    let mut chat = Chat::with(&home, given);
    chat.between();
    assert_eq!(chat.answered("/model"), "runs m");
    chat.answered("/effort");
    assert!(of(&home, &chat.chat, "set").is_empty());
    assert_eq!(home.get(&chat.chat)["agent"], json!("talker/m:auto"));
    let settings = std::fs::read_to_string(home.env.settings_toml()).unwrap();
    assert!(!settings.contains("talker/m"), "{settings}");
}

/// REQ-DAEMON-032: a chat whose record kept no conversation is gone on with in a new one, which
/// says so.
#[test]
fn req_daemon_032_a_chat_with_no_conversation_kept_goes_on_in_a_new_one() {
    let home = Home::new();
    let chat = home.had(&["echo one"]);
    let record = home.record(&chat).join("chat.jsonl");
    let kept = std::fs::read_to_string(&record).unwrap();
    let kept = kept.lines().filter(|one| !one.contains("\"opened\""));
    let kept: String = kept.map(|one| format!("{one}\n")).collect();
    std::fs::write(&record, kept).unwrap();
    let mut again = Chat::resume(&home, &chat, "echo two");
    let said = "This conversation could not be carried on (it was not kept as it stopped), so \
                this is a new one.\n\ntwo";
    assert_eq!(again.between(), said);
}

/// REQ-DAEMON-032: a chat keeps what it prefers from where it is begun, and carried on; and what it
/// spent is what every opening of it did.
#[test]
fn req_daemon_032_a_chat_carried_on_keeps_its_preference_and_what_it_spent() {
    let home = Home::new();
    let given = json!({"agent": "talker/m:high", "task": "echo one", "prefer": "flow"});
    let mut chat = Chat::with(&home, given);
    chat.between();
    assert_eq!(home.written(&chat.chat)[0]["prefer"], json!("flow"));
    chat.answered("echo two");
    chat.ends();
    let row = home.stands(&chat.chat, "resting");
    assert_eq!(
        (&row["prefer"], &row["spent"]["output_tokens"]),
        (&json!("flow"), &json!(6))
    );
    let mut again = Chat::resume(&home, &chat.chat, "echo three");
    again.between();
    let commands = again.calls("chat.commands", json!({}))["result"].clone();
    assert_eq!(
        (&commands["prefer"], &commands["prefer_from"]),
        (&json!("flow"), &json!("chat"))
    );
    again.ends();
    let row = home.stands(&chat.chat, "resting");
    assert_eq!(
        (&row["prefer"], &row["spent"]["output_tokens"]),
        (&json!("flow"), &json!(9)),
        "{row}"
    );
    assert!(of(&home, &chat.chat, "set").is_empty());
}

/// REQ-DAEMON-016: a `/model` said first is no turn by which a harness has listed all it takes: a
/// name it has not listed is said to it as words until one is.
#[test]
fn req_daemon_016_a_model_said_first_is_no_turn_to_list_commands_by() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "/model n");
    assert_eq!(chat.between(), "now n");
    assert_eq!(chat.answered("/nope now"), "/nope now");
    let again = chat.calls("chat.say", json!({"text": "/nope again"}));
    let why = "/nope cannot be said here: no such command: /nope";
    assert_eq!(refused(&again), (400, why.to_owned()));
    assert_eq!(home.prompts(), ["/model n", "/nope now"]);
}

/// REQ-DAEMON-019: the conversation whose turn is open is told as working, and none once it ends.
#[test]
fn req_daemon_019_the_conversation_in_its_turn_is_told_as_working() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "wait");
    let mut tells = |working: &dyn Fn(&Value) -> Value| {
        chat.until("sessions", |one| {
            one["type"] == "sessions" && one["working"] == working(&one["open"])
        })
    };
    let one = tells(&|open| match open.as_array().unwrap().len() {
        1 => open.clone(),
        _ => json!("none is open"),
    });
    assert_eq!(one["run"], json!(1), "{one}");
    chat.say("a word");
    let over = chat.until("sessions", |said| {
        said["type"] == "sessions" && said["working"] == json!([])
    });
    assert_eq!(over["open"], one["open"]);
}

/// REQ-DAEMON-030, "Steering an open turn": what is said as a turn begins, before its harness has
/// anywhere to put a word or has heard of the turn, goes into that turn once it has, and once.
#[test]
fn req_daemon_030_a_line_said_before_its_turn_is_at_its_harness_goes_into_it() {
    for why in ["between-turns", "no-turn"] {
        let home = Home::new();
        let early = home.told("early");
        std::fs::write(&early, why).unwrap();
        let mut chat = Chat::start(&home, "wait");
        let working = |one: &Value| one["type"] == "sessions" && one["working"] != json!([]);
        let whose = chat.until("turn", working)["working"][0].clone();
        chat.say("a word");
        let steers = || {
            let heard = home.heard().into_iter();
            heard.filter(|one| one["method"] == "turn.steer").count()
        };
        // A second time: the first was refused, by the harness and not for want of a turn there.
        eventually(why, || (steers() > 1).then_some(()));
        std::fs::remove_file(early).unwrap();

        let over = |one: &Value| one["type"] == "sessions" && one["working"] == json!([]);
        chat.until("end of the turn", over);
        let said = |one: &&Value| one["type"] == "said" && one["text"] == "a word";
        let said: Vec<_> = chat.seen.iter().filter(said).collect();
        assert_eq!(said.len(), 1, "{why}: {said:?}");
        assert_eq!(said[0]["key"], whose, "{why}");
        assert_eq!(home.prompts(), ["wait"]);
        assert!(!chat.seen.iter().any(|one| one["type"] == "refused"));
    }
}

/// REQ-DAEMON-030, "The turn ends as a line is handed over": a turn is not over before a line still
/// being put into it has come back, which is the next turn's: till then the chat is not deleted.
#[test]
fn req_daemon_030_a_turn_is_over_once_the_line_put_into_it_has_come_back() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "wait");
    chat.hears("text");
    let landing = home.told("landing");
    chat.say("echo a word");
    eventually("the line is at the harness", || {
        let mut heard = home.heard().into_iter();
        heard.find(|one| one["method"] == "turn.steer")
    });
    let stopped = chat.calls("chat.stop", json!({}));
    assert_eq!(stopped["result"], json!({}), "{stopped}");
    chat.hears("ends");
    let named = json!({"chat": chat.chat});
    let (code, why) = refused(&home.client().call("chat.delete", named.clone()));
    assert_eq!(code, 409, "{why}");
    assert!(why.contains("has a turn open"), "{why}");
    let listens = |one: &Value| one["type"] == "asked";
    assert!(!chat.seen.iter().any(listens));
    std::fs::remove_file(landing).unwrap();
    chat.between();
    assert_eq!(chat.between(), "a word");
    assert_eq!(home.prompts(), ["wait", "echo a word"]);
    assert_eq!(home.client().does("chat.delete", named), json!({}));
    assert!(!chat.seen.iter().any(|one| one["type"] == "dropped"));
}
