//! Black-box tests of chats beyond their first opening: carried on, kept, listed, changed, moved,
//! forked, deleted and made from a harness's own sessions.

mod chatting;
mod common;

use std::os::unix::fs::PermissionsExt;
use std::path::Path;
use std::process::Command;

use serde_json::{Value, json};

use chatting::{Chat, Home, eventually, refused};
use common::RpcClient;
use common::partial::Partial;
use common::processes::is_there;

fn events(written: &[Value]) -> Vec<&str> {
    let events = written.iter().map(|one| one["event"].as_str().unwrap());
    events.collect()
}

fn count(written: &[Value], event: &str) -> usize {
    events(written).iter().filter(|one| **one == event).count()
}

/// REQ-DAEMON-032: a chat carried on goes on with what was said before, in the same record, under
/// the permission it had.
#[test]
fn req_daemon_032_a_chat_goes_on_with_what_was_said_before() {
    let home = Home::new();
    let given = json!({"agent": "talker/m:high", "task": "echo one", "permission": "read-only"});
    let mut chat = Chat::with(&home, given);
    chat.between();
    assert_eq!(chat.answered("echo two"), "two");
    chat.ends();
    let rests = home.stands(&chat.chat, "resting");
    assert_eq!(rests["slot"], json!(""));

    let mut again = Chat::resume(&home, &chat.chat, "recall");
    assert_eq!(again.chat, chat.chat);
    assert_ne!(again.slot, chat.slot);
    assert_eq!(again.between(), "echo one\necho two");
    let row = home.get(&chat.chat);
    assert_eq!(row["state"], json!("going"));
    assert_eq!(row["slot"], json!(again.slot));
    assert_eq!(row["permission"], json!("read-only"));
    assert_eq!(row["earlier"], json!(1), "{row}");
    assert_eq!(row["task"], json!("echo one"));
    again.ends();

    let written = home.written(&chat.chat);
    assert_eq!(count(&written, "began"), 1);
    assert_eq!(count(&written, "reopened"), 1);
    assert_eq!(count(&written, "ended"), 2);
    let opened = home.heard().into_iter();
    let opened: Vec<_> = opened
        .filter(|one| one["method"] == "session.open")
        .map(|one| one["params"].clone())
        .collect();
    assert_eq!(opened.len(), 2);
    assert_eq!(opened[1]["permission"]["preset"], json!("read-only"));
    assert_eq!(opened[0]["agent"]["name"], opened[1]["agent"]["name"]);
}

/// REQ-DAEMON-032: a conversation no longer there is not said to go on: a new one says why.
#[test]
fn req_daemon_032_a_conversation_lost_says_why_ahead_of_a_new_one() {
    let home = Home::new();
    let chat = home.had(&["echo one"]);
    std::fs::remove_dir_all(home.record(&chat).join("sessions/talker")).unwrap();
    let mut again = Chat::resume(&home, &chat, "echo two");
    let lost = "This conversation could not be carried on (nothing of it is kept), so this is a \
                new one.\n\ntwo";
    assert_eq!(again.between(), lost);
    assert_eq!(again.answered("recall"), "echo two");
}

const NOT_KEPT: &str = "This conversation could not be carried on (nothing of it is kept), so this \
                        is a new one.";

/// REQ-DAEMON-032: a chat whose harness goes in the middle of a turn, and finds nothing again in
/// another process, goes on in a new conversation, which that turn is not taken in again.
#[test]
fn req_daemon_032_a_conversation_lost_with_its_process_is_a_new_one() {
    let home = Home::new();
    home.told("sole");
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    chat.say("die");
    let said = chat.between();
    let lost = format!("{NOT_KEPT}\n\nThat turn could not be taken: ");
    assert!(said.starts_with(&lost), "{said}");
    assert!(!said[lost.len()..].contains("fork"), "{said}");
    chat.say("echo two");
    assert_eq!(chat.between(), "two");
    chat.say("recall");
    assert_eq!(chat.between(), "echo two");
    let died = home.prompts().iter().filter(|one| *one == "die").count();
    assert_eq!(died, 1);
    chat.ends();
    assert_eq!(count(&home.written(&chat.chat), "opened"), 2);
}

/// REQ-DAEMON-032: what is said once that process has gone is taken in the new conversation, also
/// where only the turn itself finds that there is nothing to go on with.
#[test]
fn req_daemon_032_a_conversation_lost_between_turns_takes_what_is_said() {
    let twice = ["leave", "echo two", "echo two"];
    for (found, prompts) in [("sole", &["leave", "echo two"][..]), ("missing", &twice)] {
        let home = Home::new();
        home.told(found);
        let mut chat = Chat::start(&home, "leave");
        assert_eq!(chat.between(), "gone");
        left(&home);
        chat.say("echo two");
        assert_eq!(chat.between(), format!("{NOT_KEPT}\n\ntwo"));
        assert_eq!(chat.answered("recall"), "echo two");
        assert_eq!(home.prompts()[..prompts.len()], *prompts);
    }
}

/// REQ-DAEMON-032: so it is with a harness that says of itself that it goes on with none, whatever it
/// refuses it as: what is said next is taken in a new conversation, and not refused for good.
#[test]
fn req_daemon_032_a_harness_that_goes_on_with_none_begins_anew() {
    let home = Home::new();
    home.told("once");
    let mut chat = Chat::start(&home, "leave");
    assert_eq!(chat.between(), "gone");
    left(&home);
    chat.say("echo two");
    let anew = "This conversation could not be carried on (talker cannot go on with a session), so \
                this is a new one.\n\ntwo";
    assert_eq!(chat.between(), anew);
    assert_eq!(chat.answered("recall"), "echo two");
    assert_eq!(home.prompts(), ["leave", "echo two", "recall"]);
}

/// REQ-DAEMON-032: a chat carried on whose first turn goes with its harness, and finds its
/// conversation still had by another process, keeps that and says so: the agent that had the turn
/// may have acted on it, and no other is given it. One that nobody had is taken in a new one, be it
/// the first or the one after such a turn.
#[test]
fn req_daemon_032_a_turn_an_agent_had_is_given_to_no_other() {
    let home = Home::new();
    let chat = home.had(&["echo one"]);
    let mut again = Chat::resume(&home, &chat, "die elsewhere");
    let said = again.between();
    assert!(said.starts_with("That turn could not be taken: "), "{said}");
    assert!(!said.contains("in use"), "{said}");
    assert_eq!(
        home.prompts(),
        ["echo one", "die elsewhere", "die elsewhere"]
    );
    let heard = home.heard().into_iter();
    let opens = heard.filter(|one| one["method"] == "session.open");
    let anew = opens.filter(|one| one["params"]["carry_on"].is_null());
    assert_eq!(anew.count(), 1);
    std::fs::remove_file(home.told("elsewhere")).unwrap();
    assert_eq!(again.answered("recall"), "echo one");
    again.ends();

    home.told("elsewhere");
    let mut again = Chat::resume(&home, &chat, "echo two");
    let anew = "This conversation could not be carried on (It is already in use.), so this is a \
                new one.\n\ntwo";
    assert_eq!(again.between(), anew);
    again.ends();

    std::fs::remove_file(home.told("elsewhere")).unwrap();
    let mut again = Chat::resume(&home, &chat, "die elsewhere");
    let said = again.between();
    assert!(said.starts_with("That turn could not be taken: "), "{said}");
    assert_eq!(again.answered("echo two"), anew);
    assert_eq!(again.answered("recall"), "echo two");
}

/// Has the chat's harness go once it has answered, and waits until it has.
fn left(home: &Home) {
    let pid = home.env.tmp.path().join(".talker/pid");
    let pid = eventually("its pid", || std::fs::read_to_string(&pid).ok());
    let pid = pid.trim().parse().unwrap();
    eventually("gone", || (!is_there(pid)).then_some(()));
}

/// REQ-DAEMON-032: the person may stop what they said while another conversation is being opened
/// for it, and it is not said there.
#[test]
fn req_daemon_032_a_turn_is_stopped_while_another_conversation_is_opened() {
    let home = Home::new();
    home.told("sole");
    let mut chat = Chat::start(&home, "leave");
    chat.between();
    left(&home);
    let slow = home.told("slow");
    chat.say("echo two");
    eventually("another opened", || {
        let heard = home.heard().into_iter();
        let opens = heard.filter(|one| one["method"] == "session.open");
        (opens.count() == 3).then_some(())
    });
    let status = chat.calls("hosts.status", json!({}));
    assert_eq!(status["result"]["turn"], json!("running"), "{status}");
    let stopped = chat.calls("chat.stop", json!({}));
    assert!(stopped.get("result").is_some(), "{stopped}");
    assert_eq!(chat.between(), "That turn was stopped.");
    std::fs::remove_file(slow).unwrap();
    chat.say("echo three");
    assert_eq!(chat.between(), format!("{NOT_KEPT}\n\nthree"));
    assert_eq!(home.prompts(), ["leave", "echo three"]);
}

/// How often a harness was asked something.
fn counted(home: &Home, method: &str) -> usize {
    let heard = home.heard().into_iter();
    heard.filter(|one| one["method"] == method).count()
}

/// Stops a chat whose first turn is yet to be at its harness, and answers what it then shows.
fn stopped_early(chat: &mut Chat) -> String {
    let status = chat.calls("hosts.status", json!({}));
    assert_eq!(status["result"]["turn"], json!("running"), "{status}");
    let stopped = chat.calls("chat.stop", json!({}));
    assert_eq!(stopped["result"], json!({}), "{stopped}");
    let shown = chat.between();
    let none = chat.calls("chat.stop", json!({}));
    assert_eq!(refused(&none).0, 409, "{none}");
    shown
}

/// openrpc.json, `chat.stop`: the turn that begins a chat is open while its conversation is being
/// opened: stopped then, no agent is given it, and the chat takes the next line.
#[test]
fn req_daemon_032_a_chat_is_stopped_before_its_first_turn() {
    let home = Home::new();
    let slow = home.told("slow");
    let mut chat = Chat::start(&home, "echo one");
    eventually("being opened", || {
        (counted(&home, "session.open") == 1).then_some(())
    });
    assert_eq!(stopped_early(&mut chat), "That turn was stopped.");
    // The next is stopped as well, with the agent the chat was given meanwhile.
    let given = json!({"chat": chat.chat, "agent": "talker/n:high"});
    home.client().does("chat.agent", given);
    chat.say("echo two");
    eventually("being opened again", || {
        (counted(&home, "session.open") == 2).then_some(())
    });
    assert_eq!(home.last("session.open")["agent"]["model"], json!("n"));
    assert_eq!(stopped_early(&mut chat), "That turn was stopped.");
    std::fs::remove_file(slow).unwrap();
    assert_eq!(chat.answered("echo three"), "three");
    assert_eq!(home.prompts(), ["echo three"]);
    assert_eq!(chat.answered("recall"), "echo three");
}

/// openrpc.json, `chat.stop`, `chat.say`: a chat stopped before its first turn has begun, whose next
/// is a turn that fails or a conversation that cannot be opened: that is said, as of any other turn
/// but the first, and the chat takes the next line.
#[test]
fn req_daemon_032_a_chat_stopped_before_its_first_turn_outlives_one_that_fails() {
    for shuts in [false, true] {
        let home = Home::new();
        let slow = home.told("slow");
        let mut chat = Chat::start(&home, "echo one");
        eventually("being opened", || {
            (counted(&home, "session.open") == 1).then_some(())
        });
        assert_eq!(stopped_early(&mut chat), "That turn was stopped.");
        let shut = shuts.then(|| home.told("shut"));
        std::fs::remove_file(slow).unwrap();
        let (line, why) = if shuts {
            ("echo two", "It is shut.")
        } else {
            ("fail HarnessUnrecoverable Not now.", "Not now.")
        };
        let said = chat.answered(line);
        assert!(said.contains(why), "{said}");
        if let Some(shut) = shut {
            std::fs::remove_file(shut).unwrap();
        }
        assert_eq!(chat.answered("echo three"), "three");
        chat.ends();
        home.stands(&chat.chat, "resting");
    }
}

/// openrpc.json, `chat.stop`: so is the turn that carries a chat on, said as it is carried on or to
/// one that stood by, and what was said in it before is not lost.
#[test]
fn req_daemon_032_a_chat_carried_on_is_stopped_before_its_first_turn() {
    let home = Home::new();
    let chat = home.had(&["echo one"]);
    for stands in [false, true] {
        let before = counted(&home, "session.open");
        let mut again = Chat::resume(&home, &chat, if stands { "" } else { "echo two" });
        if stands {
            again.between();
        }
        let slow = home.told("slow");
        if stands {
            again.say("echo two");
        }
        eventually("being opened", || {
            (counted(&home, "session.open") > before).then_some(())
        });
        assert_eq!(stopped_early(&mut again), "That turn was stopped.");
        std::fs::remove_file(slow).unwrap();
        assert_eq!(again.answered("recall").lines().next(), Some("echo one"));
        again.ends();
        home.stands(&chat, "resting");
    }
    assert_eq!(home.prompts(), ["echo one", "recall", "recall"]);
}

/// Starts a chat on a slot that is known, whose harness does not say yet whether it can be had, and
/// gives what its start is answered.
fn starts_unsure(home: &Home) -> (Value, std::thread::JoinHandle<Value>) {
    let at = json!({"workspace": home.workspace(), "slot": "chat:0a"});
    let mut given = at.clone();
    (given["agent"], given["task"]) = (json!("talker/m:high"), json!("echo one"));
    let mut client = home.client();
    let started = std::thread::spawn(move || client.call("chat.start", given));
    eventually("asked after", || {
        (counted(home, "agent.check") > 0).then_some(())
    });
    (at, started)
}

/// openrpc.json, `chat.stop`: a chat stopped while it is still to be made is made and named, and
/// waits for the next line.
#[test]
fn req_daemon_032_a_chat_is_stopped_before_it_has_a_name() {
    let home = Home::new();
    let unsure = home.told("unsure");
    let (at, started) = starts_unsure(&home);
    assert_eq!(home.client().does("chat.stop", at.clone()), json!({}));
    std::fs::remove_file(unsure).unwrap();
    let said = started.join().unwrap();
    assert_ne!(said["result"]["chat"], json!(""), "{said}");
    let mut chat = Chat::follows(&home, &home.workspace(), "chat:0a");
    assert_eq!(chat.between(), "That turn was stopped.");
    assert_eq!(counted(&home, "session.open"), 0);
    assert_eq!(chat.answered("echo two"), "two");
    assert_eq!(home.prompts(), ["echo two"]);
}

/// openrpc.json, `chat.start`: it answers the name of the chat. One whose host is stopped before
/// the chat has a name began none: its start is refused, and leaves nothing.
#[test]
fn req_daemon_016_a_chat_that_ends_before_it_has_a_name_is_refused() {
    let home = Home::new();
    home.told("unsure");
    let (at, started) = starts_unsure(&home);
    home.client().does("hosts.stop", at);
    let said = started.join().unwrap();
    assert_eq!(refused(&said).0, 409, "{said}");
    let given = json!({"workspace": home.workspace()});
    let chats = home.client().does("chat.list", given);
    assert_eq!(chats["chats"], json!([]), "{chats}");
    eventually("gone", || {
        let said = home.client().does("hosts.list", json!({}));
        said["held"].as_array().unwrap().is_empty().then_some(())
    });
    assert_eq!(counted(&home, "session.open"), 0);
}

/// openrpc.json, `chat.start`, `chat.say`: one that is told to end before it has a name is
/// answered by it all the same, and ends after its first turn.
#[test]
fn req_daemon_016_a_chat_told_to_end_before_it_has_a_name_is_named() {
    let home = Home::new();
    let unsure = home.told("unsure");
    let (mut at, started) = starts_unsure(&home);
    at["text"] = json!("");
    home.client().does("chat.say", at);
    std::fs::remove_file(unsure).unwrap();
    let said = started.join().unwrap();
    let named = said["result"]["chat"].as_str().expect("its name");
    assert_eq!(home.stands(named, "resting")["id"], json!(named));
    assert_eq!(home.prompts(), ["echo one"]);
}

/// REQ-DAEMON-016 (A driver process dies): one that dies as it is asked for its commands after a
/// turn takes with it neither the answer nor the commands it had listed, which a line is still
/// read by.
#[test]
fn req_daemon_016_a_driver_that_dies_as_it_lists_takes_no_commands_with_it() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    let natives = |chat: &mut Chat| {
        let said = chat.calls("chat.commands", json!({}))["result"]["entries"].clone();
        let mut said = said.as_array().unwrap().clone();
        said.retain(|one| one["source"] == "native");
        said
    };
    let had = natives(&mut chat);
    assert!(!had.is_empty());
    let mute = home.told("mute");
    assert_eq!(chat.answered("leave"), "gone");
    left(&home);
    assert_eq!(natives(&mut chat), had);
    std::fs::remove_file(mute).unwrap();
    let (code, why) = refused(&chat.calls("chat.say", json!({"text": "/login"})));
    assert_eq!(code, 400, "{why}");
    chat.say("!echo printed");
    let shell = chat.until("the command", |one| one["type"] == "shell");
    assert_eq!(shell["out"], json!("printed\n"), "{shell}");
    chat.between();
    // Another process takes the next turn, with what was printed, in the same conversation.
    chat.answered("echo two");
    assert!(home.prompts().last().unwrap().contains("printed"));
    let said = chat.answered("recall");
    assert!(said.starts_with("echo one\nleave\n"), "{said}");
}

/// REQ-DAEMON-032: a turn that failed is over only once that is said, however long its harness
/// takes to list its commands after it: whoever waits for the turn leaves as it is over.
#[test]
fn req_daemon_032_a_turn_that_fails_is_over_once_that_is_said() {
    let fails = "fails HarnessUnrecoverable no tests here";
    let done = |one: &Value| one["type"] == "run" && one["turn"] == "done";
    for first in [true, false] {
        let home = Home::new();
        let mut chat = Chat::start(&home, if first { fails } else { "echo one" });
        if !first {
            chat.between();
            chat.say(fails);
        }
        eventually("the turn begun", || {
            home.prompts().iter().any(|one| one == fails).then_some(())
        });
        home.told("mute");
        chat.until("the turn under way", |one| one["turn"] == "running");
        chat.seen.clear();
        chat.say("go");
        let why = chat.until("why it failed", |one| {
            one["type"] == "ended" || one["kind"] == "failed"
        });
        assert!(why.to_string().contains("no tests here"), "{why}");
        assert!(!chat.seen.iter().any(done), "{:?}", chat.seen);
    }
}

/// REQ-DAEMON-032: a turn taken again, in a new conversation in place of one that cannot be
/// carried on, is under way while that one is being opened.
#[test]
fn req_daemon_032_a_turn_taken_again_is_under_way_meanwhile() {
    let home = Home::new();
    let chat = home.had(&["echo one"]);
    let line = "fails SessionError It is gone.";
    let mut again = Chat::resume(&home, &chat, line);
    eventually("the turn begun", || {
        home.prompts().iter().any(|one| one == line).then_some(())
    });
    let slow = home.told("slow");
    let opens = || {
        let heard = home.heard().into_iter();
        heard.filter(|one| one["method"] == "session.open").count()
    };
    let had = opens();
    again.say("go");
    eventually("another opened", || (opens() > had).then_some(()));
    let status = again.calls("hosts.status", json!({}));
    assert_eq!(status["result"]["turn"], json!("running"), "{status}");
    std::fs::remove_file(slow).unwrap();
    eventually("the turn taken again", || {
        let taken = home.prompts().into_iter().filter(|one| one == line);
        (taken.count() == 2).then_some(())
    });
    again.say("go");
    assert!(again.between().ends_with("could not be taken: It is gone."));
}

/// openrpc.json, `chat.stop`: a turn under way is stopped also while it is to be taken again, and
/// is not: the next that is said has the new conversation.
#[test]
fn req_daemon_032_a_turn_to_be_taken_again_is_stopped_before_it_is() {
    let home = Home::new();
    let chat = home.had(&["echo one"]);
    let line = "fails SessionError It is gone.";
    let mut again = Chat::resume(&home, &chat, line);
    eventually("the turn begun", || {
        home.prompts().iter().any(|one| one == line).then_some(())
    });
    let slow = home.told("slow");
    let opens = || {
        let heard = home.heard().into_iter();
        heard.filter(|one| one["method"] == "session.open").count()
    };
    let had = opens();
    again.say("go");
    eventually("another opened", || (opens() > had).then_some(()));
    let stopped = again.calls("chat.stop", json!({}));
    assert!(stopped.get("result").is_some(), "{stopped}");
    assert_eq!(again.between(), "That turn was stopped.");
    let status = again.calls("hosts.status", json!({}));
    assert_eq!(status["result"]["turn"], json!("done"), "{status}");
    let none = again.calls("chat.stop", json!({}));
    assert_eq!(none["error"]["code"], json!(409), "{none}");
    std::fs::remove_file(slow).unwrap();
    let sent = home.prompts().into_iter().filter(|one| one == line);
    assert_eq!(sent.count(), 1);
    assert_eq!(again.answered("echo two"), "two");
}

/// REQ-DAEMON-032: one stopped once that conversation is open, and lists its commands yet, leaves
/// none open that nobody goes on in.
#[test]
fn req_daemon_032_a_conversation_opened_for_a_turn_that_is_stopped_is_closed() {
    let home = Home::new();
    home.told("sole");
    let mut chat = Chat::start(&home, "leave");
    chat.between();
    left(&home);
    let mute = home.told("mute");
    let asked = |method: &str| -> Vec<Value> {
        let heard = home.heard().into_iter();
        let those = heard.filter(|one| one["method"] == method);
        those
            .map(|one| one["params"]["session_id"].clone())
            .collect()
    };
    let had = asked("session.natives").len();
    chat.say("echo two");
    let anew = eventually("its commands asked after", || {
        asked("session.natives").get(had).cloned()
    });
    assert_eq!(asked("session.open").last(), Some(&anew));
    chat.calls("chat.stop", json!({}));
    assert_eq!(chat.between(), "That turn was stopped.");
    eventually("it closed", || {
        asked("session.close").contains(&anew).then_some(())
    });
    std::fs::remove_file(mute).unwrap();
    chat.say("echo three");
    assert_eq!(chat.between(), format!("{NOT_KEPT}\n\nthree"));
}

/// REQ-DAEMON-032: a stop that finds no turn is refused, also where a conversation lost is opened
/// again at another model, and what was said is taken.
#[test]
fn req_daemon_032_nothing_is_stopped_while_a_chat_is_taken_to_its_model() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "leave");
    chat.between();
    left(&home);
    let given = json!({"chat": chat.chat, "agent": "talker/n:high"});
    home.client().does("chat.agent", given);
    // Lost only now: a harness that copies none at all is given no other model.
    home.told("sole");
    let slow = home.told("slow");
    chat.say("echo two");
    eventually("another opened", || {
        let heard = home.heard().into_iter();
        let opens = heard.filter(|one| one["method"] == "session.open");
        let anew = opens.filter(|one| one["params"]["carry_on"].is_null());
        (anew.count() == 2).then_some(())
    });
    let stopped = chat.calls("chat.stop", json!({}));
    assert_eq!(refused(&stopped).0, 409, "{stopped}");
    std::fs::remove_file(slow).unwrap();
    let said = chat.between();
    assert!(said.ends_with("\n\ntwo"), "{said}");
}

/// REQ-DAEMON-032: a `!` command is run in the new conversation as well.
#[test]
fn req_daemon_032_a_command_is_run_though_the_conversation_is_lost() {
    let home = Home::new();
    home.told("sole");
    let mut chat = Chat::start(&home, "leave");
    chat.between();
    left(&home);
    chat.say("!echo printed");
    let shell = chat.until("the command", |one| one["type"] == "shell");
    assert_eq!(
        (&shell["status"], &shell["out"]),
        (&json!(0), &json!("printed\n")),
        "{shell}"
    );
    chat.between();
    chat.say("echo two");
    let said = chat.between();
    assert!(said.starts_with(NOT_KEPT), "{said}");
    assert!(said.ends_with("echo two"), "{said}");
}

/// REQ-DAEMON-032: each line that waits is a turn of its own, whatever conversation it is said in.
#[test]
fn req_daemon_032_a_message_said_again_takes_no_other_with_it() {
    let home = Home::new();
    home.told("sole");
    // What is said while the first is answered would be a word of that turn otherwise.
    home.told("deaf");
    let busy = home.told("busy");
    let mut chat = Chat::start(&home, "leave");
    let pid = busy.with_file_name("pid");
    eventually("the turn that takes no word", || pid.exists().then_some(()));
    chat.say("echo first");
    chat.say("echo second");
    // Nothing is taken from the lines until its commands are asked after, which is not before the
    // process has gone.
    let mute = home.told("mute");
    std::fs::remove_file(busy).unwrap();
    left(&home);
    std::fs::remove_file(mute).unwrap();
    let mut shown = Vec::new();
    while shown.last().is_none_or(|one| one != "second") {
        shown.push(chat.between());
    }
    let prompts = home.prompts();
    assert_eq!(prompts, ["leave", "echo first", "echo second"], "{shown:?}");
    assert!(shown.contains(&format!("{NOT_KEPT}\n\nfirst")), "{shown:?}");
}

/// REQ-DAEMON-032, REQ-DAEMON-041: so is one had at a route its nous went on to.
#[test]
fn req_daemon_032_a_conversation_lost_at_another_route_is_a_new_one() {
    let home = Home::new();
    let mut client = home.client();
    client.does(
        "harnessdrivers.install",
        json!({"source": common::double("harness")}),
    );
    let package = home.env.data.join("hmz/harnessdrivers/double");
    std::fs::write(package.join("sole"), "").unwrap();
    let graph = json!(["talker/gone:high", "double/m:high"]);
    client.does("nous.set", json!({"name": "smart", "graph": graph}));
    let mut chat = Chat::with(&home, json!({"agent": "smart", "task": "echo one"}));
    assert_eq!(chat.between(), "one");
    chat.say("die");
    let said = chat.between();
    let lost = " is not at its place), so this is a new one.\n\nThat turn could not be taken: ";
    assert!(
        said.starts_with("This conversation could not be carried on ("),
        "{said}"
    );
    assert!(said.contains(lost), "{said}");
    chat.say("echo two");
    assert_eq!(chat.between(), "two");
}

/// REQ-DAEMON-032: one whose log is not where it is carried on from is lost as well.
#[test]
fn req_daemon_032_a_conversation_lost_with_its_log_is_a_new_one() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    let logs = home.record(&chat.chat).join("sessions/talker/logs");
    std::fs::remove_dir_all(logs).unwrap();
    chat.say("die");
    let said = chat.between();
    let lost = "This conversation could not be carried on (nothing of it is kept), so this is a \
                new one.\n\nThat turn could not be taken: ";
    assert!(said.starts_with(lost), "{said}");
    chat.say("echo two");
    assert_eq!(chat.between(), "two");
}

/// REQ-DAEMON-032: a turn that fails is no conversation lost, and nor is one that nothing can be
/// opened in place of.
#[test]
fn req_daemon_032_a_conversation_is_kept_until_another_can_be_had() {
    let home = Home::new();
    home.told("sole");
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    chat.say("fail SessionError It is odd.");
    assert_eq!(chat.between(), "That turn could not be taken: It is odd.");
    chat.say("recall");
    assert_eq!(chat.between(), "echo one");

    let shut = home.told("shut");
    chat.say("die");
    let said = chat.between();
    assert!(said.starts_with("That turn could not be taken: "), "{said}");
    // What went, and what keeps another from being had.
    assert!(said.ends_with("\nIt is shut."), "{said}");
    assert!(!said.contains("fork"), "{said}");
    chat.say("echo lost");
    let why = "That turn could not be taken: It is shut.";
    assert_eq!(chat.between(), why);
    std::fs::remove_file(shut).unwrap();
    chat.say("echo two");
    assert_eq!(chat.between(), format!("{NOT_KEPT}\n\ntwo"));
}

/// REQ-DAEMON-032: carried on with nothing said, a chat stands by with nothing of it opened or
/// written, and the host that holds it is the one whoever carries it on is answered.
#[test]
fn req_daemon_032_a_chat_stands_by_until_something_is_said() {
    let home = Home::new();
    let chat = home.had(&["echo one"]);
    let before = home.written(&chat);
    let mut stands = Chat::resume(&home, &chat, "");
    assert_eq!(stands.between(), "");
    assert_eq!(home.written(&chat), before);
    assert_eq!(home.stands(&chat, "going")["slot"], json!(stands.slot));

    let set = stands.calls("chat.set", json!({"prefer": "flow"}));
    assert_eq!(set["result"], json!({}), "{set}");
    assert_eq!(home.written(&chat).last().unwrap()["prefer"], json!("flow"));

    // Nobody starts another host for it.
    let given = |task: &str| json!({"workspace": home.workspace(), "resume": chat, "task": task});
    let same = home.client().does("chat.start", given(""));
    assert_eq!(same, json!({"slot": stands.slot, "chat": chat}));
    let same = home.client().does("chat.start", given("recall"));
    assert_eq!(same, json!({"slot": stands.slot, "chat": chat}));
    assert_eq!(stands.between(), "echo one");
    assert_eq!(count(&home.written(&chat), "reopened"), 1);

    let (code, why) = refused(&home.client().call("chat.start", given("echo again")));
    assert_eq!((code, why), (400, format!("{chat} is going on already")));
}

/// REQ-DAEMON-032: a chat standing by for one agent is carried on with another by a host of its
/// own, the one that held it ended.
#[test]
fn req_daemon_032_a_chat_standing_by_is_carried_on_by_another_agent() {
    let home = Home::new();
    let chat = home.had(&["echo one"]);
    let stands = Chat::resume(&home, &chat, "");
    let given = json!({"resume": chat, "task": "recall", "agent": "talker/other:low"});
    let mut again = Chat::with(&home, given);
    assert_ne!(again.slot, stands.slot);
    assert_eq!(again.between(), "echo one");
    assert_eq!(home.get(&chat)["agent"], json!("talker/other:low"));
}

/// REQ-DAEMON-032: one agent spelled in two ways is one, which the host standing by goes on with.
#[test]
fn req_daemon_032_an_agent_spelled_otherwise_is_the_same() {
    let home = Home::new();
    let chat = home.had(&["echo one"]);
    let given = json!({"agent": "talker/o", "chat": chat});
    home.client().does("chat.agent", given);
    let mut stands = Chat::resume(&home, &chat, "");
    let given = json!({"resume": chat, "task": "recall", "agent": "tlk/o:auto"});
    assert_eq!(Chat::with(&home, given).slot, stands.slot);
    assert_eq!(stands.between(), "");
    assert_eq!(stands.between(), "echo one");
}

/// REQ-DAEMON-032: a virtual nous is another agent than the one it starts at: neither goes on in the
/// host that stands by for the other.
#[test]
fn req_daemon_032_a_nous_is_another_agent_than_where_it_starts() {
    let home = Home::new();
    let graph = json!(["talker/gone:high", "talker/m:high"]);
    let set = json!({"name": "smart", "graph": graph});
    home.client().does("nous.set", set);
    let chat = home.had(&["echo one"]);
    let there = home.env.workspace.join("there");
    std::fs::create_dir(&there).unwrap();
    let start = "talker/gone:high";
    for (stands, goes, more) in [
        (start, "smart", json!({})),
        ("smart", start, json!({})),
        (
            start,
            "smart",
            json!({"env": format!("local{}", there.display())}),
        ),
    ] {
        let given = json!({"resume": chat, "task": "", "agent": stands});
        let mut stands = Chat::with(&home, given);
        assert_eq!(stands.between(), "");
        let mut given = json!({"resume": chat, "task": "echo two", "agent": goes});
        for (name, one) in more.as_object().unwrap() {
            given[name] = one.clone();
        }
        let mut again = Chat::with(&home, given);
        assert_ne!(again.slot, stands.slot, "{goes}");
        stands.until("end", |one| one["type"] == "ended");
        let answered = again.between();
        if goes == "smart" {
            // Taken where it walks to, its first refusing every turn.
            assert_eq!(answered, "two");
        } else {
            assert!(answered.contains("It was retired."), "{answered}");
        }
        again.ends();
    }
}

/// REQ-DAEMON-032: a chat that stands by for a nous goes on there for whoever names that nous.
#[test]
fn req_daemon_032_a_chat_that_stands_by_for_a_nous_goes_on_there() {
    let home = Home::new();
    let set = json!({"name": "smart", "graph": ["talker/gone:high", "talker/m:high"]});
    home.client().does("nous.set", set);
    let chat = home.had(&["echo one"]);
    let given = |task: &str| json!({"resume": chat, "task": task, "agent": "smart"});
    let mut stands = Chat::with(&home, given(""));
    stands.between();
    assert_eq!(Chat::with(&home, given("echo two")).slot, stands.slot);
    assert_eq!(stands.between(), "two");
}

/// REQ-DAEMON-032: from the line that carries a chat on, its turn is going, however long its
/// conversation takes to open.
#[test]
fn req_daemon_032_a_chat_that_is_being_carried_on_is_in_its_turn() {
    let home = Home::new();
    let chat = home.had(&["echo one"]);
    let mut stands = Chat::resume(&home, &chat, "");
    stands.between();
    let slow = home.told("slow");
    let opened = || {
        let heard = home.heard().into_iter();
        heard.filter(|one| one["method"] == "session.open").count()
    };
    let before = opened();
    stands.say("recall");
    eventually("being opened", || (opened() > before).then_some(()));
    let status = stands.calls("hosts.status", json!({}));
    assert_eq!(status["result"]["turn"], json!("running"), "{status}");
    for method in ["chat.fork", "chat.delete"] {
        let said = home.client().call(method, json!({ "chat": chat }));
        assert_eq!(refused(&said).0, 409, "{method}: {said}");
    }
    std::fs::remove_file(slow).unwrap();
    assert_eq!(stands.between(), "echo one");
}

/// REQ-DAEMON-016: a turn is over once it answers, and its answer is shown, though the harness
/// never says which commands it takes.
#[test]
fn req_daemon_016_an_answer_waits_on_no_list_of_commands() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    let mute = home.told("mute");
    chat.say("echo two");
    assert_eq!(chat.between(), "two");
    // A turn still open would be stopped by this.
    let stopped = home.client().call("chat.stop", chat.slot());
    let why = "no turn is open, so there is nothing to stop";
    assert_eq!(stopped["error"]["message"], why, "{stopped}");
    assert!(mute.exists());
    // Those it had stand.
    let listed = chat.calls("chat.commands", json!({}));
    assert!(listed.to_string().contains("It is to pass."), "{listed}");
}

/// REQ-DAEMON-032: the first turn of a chat that stood by is a turn going, as any other is.
#[test]
fn req_daemon_032_the_turn_that_carries_a_chat_on_is_going() {
    let home = Home::new();
    let chat = home.had(&["echo one"]);
    let mut stands = Chat::resume(&home, &chat, "");
    stands.between();
    stands.say("wait");
    stands.hears("text");
    let (code, why) = refused(&stands.calls("chat.move", json!({"env": "local/~"})));
    assert_eq!(code, 409, "{why}");
    assert!(why.contains("a turn is open"), "{why}");
    let going = home.client().does("hosts.running", json!({}))["running"].clone();
    let mut held = going.as_array().unwrap().iter();
    let held = held.find(|one| one["slot"] == stands.slot);
    assert_eq!(held.unwrap()["turn"], json!("running"), "{going}");
    stands.say("a word");
    assert_eq!(stands.between(), "heard a word");
}

/// REQ-DAEMON-032: a chat stopped as it is taken to another model takes no turn for what was
/// said, which said again it does.
#[test]
fn req_daemon_032_a_chat_is_stopped_as_its_model_is_changed() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    let given = json!({"chat": chat.chat, "agent": "talker/slow:high"});
    home.client().does("chat.agent", given);
    chat.say("echo two");
    chat.hears("text");
    assert_eq!(chat.calls("chat.stop", json!({}))["result"], json!({}));
    assert_eq!(chat.between(), "That turn was stopped.");
    assert_eq!(home.prompts().last().unwrap(), "/model slow");
    let given = json!({"chat": chat.chat, "agent": "talker/m:high"});
    home.client().does("chat.agent", given);
    assert_eq!(chat.answered("recall"), "echo one");
}

/// REQ-DAEMON-032: two who carry one chat on at once are answered the one host.
#[test]
fn req_daemon_032_two_who_carry_a_chat_on_are_answered_one_host() {
    let home = Home::new();
    let chat = home.had(&["echo one"]);
    let given = json!({"workspace": home.workspace(), "resume": chat, "task": ""});
    let slots: Vec<Value> = std::thread::scope(|scope| {
        let asking: Vec<_> = (0..4)
            .map(|_| {
                scope.spawn(|| home.client().does("chat.start", given.clone())["slot"].clone())
            })
            .collect();
        asking.into_iter().map(|one| one.join().unwrap()).collect()
    });
    assert!(slots.iter().all(|one| *one == slots[0]), "{slots:?}");
}

/// REQ-DAEMON-032: a chat ended after its host went away is refused what is said to its slot.
#[test]
fn req_daemon_032_a_chat_that_ended_takes_nothing_more() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    chat.ends();
    let says = |chat: &mut Chat| refused(&chat.calls("chat.say", json!({"text": "echo two"})));
    let ended = "this chat has ended; carry it on with chat.start";
    assert_eq!(says(&mut chat), (409, ended.to_owned()));
    let set = chat.calls("chat.set", json!({"prefer": "flow"}));
    assert_eq!(refused(&set), (409, ended.to_owned()));
    assert_eq!(events(&home.written(&chat.chat)).last(), Some(&"ended"));
    chat.leaves(&home);
    let folded = "this chat has folded away; carry it on with chat.start";
    assert_eq!(says(&mut chat), (409, folded.to_owned()));
}

/// REQ-DAEMON-016: what a chat cannot be started with is refused before anything is.
#[test]
fn req_daemon_016_a_start_that_cannot_be_is_refused_first() {
    let home = Home::new();
    let chat = home.had(&["echo one"]);
    let mut client = home.client();
    let mut asks = |more: Value| {
        let mut given = json!({"workspace": home.workspace(), "task": "echo no"});
        for (name, one) in more.as_object().unwrap() {
            given[name] = one.clone();
        }
        refused(&client.call("chat.start", given))
    };
    let named = |said: &str| said.to_owned();
    assert_eq!(
        asks(json!({})),
        (400, named("an agent for the chat is named"))
    );
    let nothing = json!({"task": "", "agent": "talker/m"});
    assert_eq!(
        asks(nothing),
        (400, named("a chat starts with something said"))
    );
    let (code, why) = asks(json!({"resume": "nothing"}));
    assert_eq!(
        (code, why.as_str()),
        (
            404,
            format!("nothing is not a chat of {}.", home.workspace()).as_str()
        )
    );
    let made = json!({"resume": chat, "worktree": true});
    assert_eq!(
        asks(made),
        (400, named("a chat carried on works where it worked"))
    );
    let loose = json!({"agent": "talker/loose", "permission": "read-only"});
    assert_eq!(asks(loose), (400, named("Nothing holds it to read-only.")));
    let elsewhere = json!({"agent": "talker/m", "env": "local/no/such/place"});
    assert_eq!(asks(elsewhere).0, 400);
    let listed = home.client().does("chat.list", json!({}));
    assert_eq!(listed["total"], json!(1), "{listed}");
}

/// REQ-DAEMON-001: chats are listed newest first, by what they are of and say, a page at a time.
#[test]
fn req_daemon_001_chats_are_listed_renamed_and_archived() {
    let home = Home::new();
    let one = home.had(&["echo one\nand more"]);
    let two = home.had(&["echo two"]);
    let list = |more: Value| -> (Vec<String>, i64) {
        let said = home.client().does("chat.list", more);
        let chats = said["chats"].as_array().unwrap().iter();
        let names = chats.map(|one| one["id"].as_str().unwrap().to_owned());
        (names.collect(), said["total"].as_i64().unwrap())
    };
    let (first, second) = (one.clone(), two.clone());
    assert_eq!(list(json!({})), (vec![second.clone(), first.clone()], 2));
    assert_eq!(list(json!({"limit": 1})), (vec![second.clone()], 2));
    assert_eq!(
        list(json!({"limit": 1, "offset": 1})),
        (vec![first.clone()], 2)
    );
    assert_eq!(list(json!({"q": "AND MORE"})), (vec![first.clone()], 1));
    assert_eq!(list(json!({"workspace": "/"})), (vec![], 0));
    assert_eq!(list(json!({"workspace": home.workspace()})).1, 2);

    let row = home.get(&one);
    assert_eq!(row["title"], json!("echo one"));
    assert_eq!(row["agent"], json!("talker/m:high"));
    assert_eq!(row["model"], json!("m"));
    let workspace = home.workspace();
    assert_eq!(row["workspace"], json!(workspace));
    assert_eq!(row["workdir"], json!(workspace));
    let env = format!("local/{}", workspace.trim_start_matches('/'));
    assert_eq!(row["env"], json!(env));
    assert_eq!(row["folderless"], json!(false));
    assert_eq!(row["permission"], json!("workspace-write"));
    assert_eq!(row["sessions"].as_array().unwrap().len(), 1);
    assert_eq!(row["sessions"][0]["backend"], json!("talker"));
    assert_eq!(row["agents"][0]["role"], json!("assistant"));
    assert_eq!(row["spent"]["output_tokens"], json!(3), "{row}");
    assert_eq!(row["spent"]["tokens"], json!("3"));

    let renamed = json!({"chat": one, "title": "  A  better\tname "});
    let row = home.client().does("chat.rename", renamed);
    assert_eq!(row["title"], json!("A better name"));
    let blank = json!({"chat": one, "title": "  "});
    let blank = refused(&home.client().call("chat.rename", blank));
    assert_eq!(blank, (400, "A chat's title says something.".to_owned()));

    let row = home.client().does("chat.archive", json!({"chat": one}));
    assert_eq!(row["archived"], json!(true));
    let written = home.written(&one).len();
    home.client().does("chat.archive", json!({"chat": one}));
    assert_eq!(home.written(&one).len(), written, "archived twice is once");
    assert_eq!(list(json!({})), (vec![second], 1));
    assert_eq!(list(json!({"archived": true})), (vec![first], 1));
    let row = home.client().does("chat.unarchive", json!({"chat": one}));
    assert_eq!(row["archived"], json!(false));

    for method in ["get", "archive", "unarchive", "fork", "delete", "backup"] {
        // The second is longer than any file may be named, so that none can be there unread.
        for name in ["none", &"x".repeat(300)] {
            let said = home
                .client()
                .call(&format!("chat.{method}"), json!({"chat": name}));
            let none = (404, format!("There is no chat {name}."));
            assert_eq!(refused(&said), none, "{method}");
        }
    }
}

/// Sends a call whose answer is read later.
fn sends(client: &mut RpcClient, method: &str, params: Value) {
    let sent = json!({"jsonrpc": "2.0", "id": 77, "method": method, "params": params});
    client.send_raw(&sent.to_string());
}

/// openrpc.json `chat.archive`, `chat.unarchive`, `chat.delete`: what is asked of a chat while an
/// earlier call still waits to write its record is done after it, and is not lost.
#[test]
fn what_is_asked_of_a_chat_is_done_in_the_order_asked() {
    let home = Home::new();
    let chat = home.had(&["echo one"]);
    let record = home.record(&chat);
    let (mut one, mut two) = (home.client(), home.client());
    let mut both = |first: (&str, Value), then: &str| {
        let held = std::fs::File::open(record.join("chat.jsonl")).unwrap();
        held.lock().unwrap();
        sends(&mut one, first.0, first.1);
        home.awaits_a_lock();
        sends(&mut two, then, json!({ "chat": chat }));
        // Long enough for it to be done ahead, were it not to wait.
        std::thread::sleep(std::time::Duration::from_millis(300));
        held.unlock().unwrap();
        [one.read_json(), two.read_json()]
    };
    let [archived, unarchived] = both(("chat.archive", json!({ "chat": chat })), "chat.unarchive");
    assert_eq!(archived["result"]["archived"], json!(true), "{archived}");
    assert_eq!(unarchived["result"]["archived"], json!(false));
    assert_eq!(home.get(&chat)["archived"], json!(false));

    let title = json!({"chat": chat, "title": "Another"});
    let [renamed, deleted] = both(("chat.rename", title), "chat.delete");
    assert_eq!(renamed["result"]["title"], json!("Another"), "{renamed}");
    assert_eq!(deleted["result"], json!({}), "{deleted}");
    assert!(!record.exists());
}

/// REQ-DAEMON-022: a chat asked to be deleted while an earlier call waits to write its record is
/// left as it is, where that is given up meanwhile.
#[test]
fn req_daemon_022_a_chat_whose_deletion_is_given_up_is_kept() {
    let home = Home::new();
    let chat = home.had(&["echo one"]);
    let record = home.record(&chat);
    let (mut one, mut two) = (home.client(), home.client());
    let held = std::fs::File::open(record.join("chat.jsonl")).unwrap();
    held.lock().unwrap();
    sends(&mut one, "chat.archive", json!({ "chat": chat }));
    home.awaits_a_lock();
    sends(&mut two, "chat.delete", json!({ "chat": chat }));
    std::thread::sleep(std::time::Duration::from_millis(300));
    let gives_up = json!({"jsonrpc": "2.0", "method": "session.cancel", "params": {"id": 77}});
    two.send_raw(&gives_up.to_string());
    assert_eq!(refused(&two.read_json()).0, -32800);
    held.unlock().unwrap();
    assert_eq!(one.read_json()["result"]["archived"], json!(true));
    assert!(record.exists());
}

/// openrpc.json `chat.rename`: whoever else writes a chat's record is waited for, which one that has
/// stopped does for long, and nobody else waits with it.
#[test]
fn a_chat_whose_record_another_holds_keeps_nobody_waiting() {
    let mut home = Home::new();
    let chat = home.had(&["echo one"]);
    home.serves_on_one_thread();
    let written = home.written(&chat).len();
    let mut client = home.client();
    let at = home.record(&chat).join("chat.jsonl");
    let held = std::fs::File::open(at).unwrap();
    held.lock().unwrap();
    let given = json!({"chat": chat, "title": "Another"});
    sends(&mut client, "chat.rename", given);
    home.awaits_a_lock();
    let (served, other) = home.is_served();
    let waited = home.written(&chat).len() == written;
    held.unlock().unwrap();
    other.join().unwrap();
    assert!(served, "nobody else is served");
    assert!(waited, "it did not wait");
    assert_eq!(client.read_json()["result"]["title"], json!("Another"));
    assert_eq!(home.get(&chat)["title"], json!("Another"));
}

/// REQ-DAEMON-037: a chat with no target to be backed up to is refused, and never said queued.
#[test]
fn req_daemon_037_a_chat_with_no_target_is_not_backed_up() {
    let home = Home::new();
    let chat = home.had(&["echo one"]);
    let to = json!({"chat": chat, "to": ["there", "nope", "there"]});
    let why = "There is no backup target: add one in Settings.";
    for asked in [json!({"chat": chat}), to.clone()] {
        let said = home.client().call("chat.backup", asked);
        assert_eq!(refused(&said), (409, why.to_owned()));
    }
    let other = "[[backup.targets]]\nname = \"other\"\nurl = \"/none\"\n";
    let settings = home.env.settings_toml();
    let kept = std::fs::read_to_string(&settings).unwrap();
    std::fs::write(settings, kept + other).unwrap();
    let said = home.client().call("chat.backup", to);
    let none = "No backup target is named there, nope.";
    assert_eq!(refused(&said), (400, none.to_owned()));
    let said = home
        .client()
        .call("chat.backup", json!({"chat": chat, "to": ["other", 1]}));
    let none = "chat.backup takes to as array of strings.";
    assert_eq!(refused(&said), (-32602, none.to_owned()));
}

/// REQ-DAEMON-037: a chat goes to the targets of the settings as each says, once more by hand, and
/// to those there are now as it is carried on.
#[test]
fn req_daemon_037_a_chat_is_backed_up_as_its_targets_say() {
    let home = Home::new();
    let target = |name: &str, policies: &str| {
        let at = home.env.tmp.path().join(format!("{name}.git"));
        std::fs::create_dir(&at).unwrap();
        git(&at, &["init", "-q", "--bare"]);
        format!(
            "[[backup.targets]]\nname = \"{name}\"\nurl = \"{}\"\npolicies = [{policies}]\n",
            at.display()
        )
    };
    let (own, other) = (target("own", "\"end\""), target("other", "\"session\""));
    let sets = |defaults: &str| {
        let said =
            format!("[chat]\ntitles = false\n[backup]\ndefaults = [{defaults}]\n{own}{other}");
        std::fs::write(home.env.settings_toml(), said).unwrap();
    };
    let backed = |chat: &str, many: usize| {
        let said = eventually("backed up", || {
            let mut said = home.written(chat);
            said.retain(|one| one["event"] == "backed");
            (said.len() >= many).then_some(said)
        });
        let of = |one: &Value, name: &str| one[name].as_str().unwrap().to_owned();
        let said = said.iter().map(|one| {
            assert_eq!(one["ok"], json!(true), "{one}");
            (of(one, "to"), of(one, "why"))
        });
        said.collect::<Vec<_>>()
    };
    let went = |to: &str, why: &str| (to.to_owned(), why.to_owned());
    let kept = |name: &str| home.env.tmp.path().join(format!("{name}.git"));
    let pushed = |name: &str| !git(&kept(name), &["branch", "--list"]).is_empty();
    let holds = |name: &str, chat: &str| {
        git(&kept(name), &["ls-tree", "-r", "--name-only", "main"]).contains(chat)
    };

    sets("\"own\"");
    let chat = home.had(&["echo one"]);
    assert_eq!(home.get(&chat)["backup"], json!(["own"]));
    assert_eq!(backed(&chat, 1), [went("own", "end")]);
    assert!(holds("own", &chat) && !pushed("other"));

    let queued = home.client().does("chat.backup", json!({"chat": chat}));
    assert_eq!(queued, json!({"queued": ["own"]}));
    assert_eq!(backed(&chat, 2)[1], went("own", "manual"));

    sets("\"other\"");
    let mut again = Chat::resume(&home, &chat, "echo two");
    again.between();
    again.ends();
    assert_eq!(backed(&chat, 3)[2], went("other", "session"));
    assert!(holds("other", &chat));
}

/// REQ-DAEMON-001: a record that cannot be read is said so, and is no chat that is not there.
#[test]
fn req_daemon_001_a_record_that_cannot_be_read_is_503() {
    let home = Home::new();
    let chat = home.had(&["echo one"]);
    let record = home.record(&chat).join("chat.jsonl");
    let said = std::fs::read_to_string(&record).unwrap();
    std::fs::write(&record, said.replacen("\"usage\"", "\"usage", 1)).unwrap();
    let said = home.client().call("chat.get", json!({"chat": chat}));
    assert_eq!(refused(&said).0, 503, "{said}");
    assert_eq!(said["error"]["data"]["unreadable"], json!(true));
    let given = json!({"workspace": home.workspace(), "resume": chat, "task": "echo two"});
    let said = home.client().call("chat.start", given);
    assert_eq!(refused(&said).0, 503, "{said}");
    assert_eq!(
        home.client().does("chat.list", json!({}))["total"],
        json!(0)
    );
}

/// REQ-DAEMON-001: a chat is given another model or effort of its own harness, going or not.
#[test]
fn req_daemon_001_a_chat_is_given_another_model() {
    let home = Home::new();
    let chat = home.had(&["echo one"]);
    let gives = |agent: &str| {
        let given = json!({"chat": chat, "agent": agent});
        home.client().call("chat.agent", given)
    };
    let row = gives("talker/n:low")["result"].clone();
    assert_eq!(
        (&row["agent"], &row["model"]),
        (&json!("talker/n:low"), &json!("n"))
    );
    let (code, _) = refused(&gives("nothing/n"));
    assert_eq!(code, 400);

    let mut again = Chat::resume(&home, &chat, "recall");
    assert_eq!(again.between(), "echo one");
    let last = home.last("session.open");
    assert_eq!(last["agent"]["model"], json!("n"));

    // While it is held: taken up ahead of its next turn, by the harness's own commands.
    let row = gives("talker/o:high")["result"].clone();
    assert_eq!(row["agent"], json!("talker/o:high"));
    assert_eq!(again.answered("echo two"), "two");
    let prompts = home.prompts();
    let last = &prompts[prompts.len() - 3..];
    assert_eq!(last, ["/model o", "/effort high", "echo two"]);

    // As a line of the chat says it, which its record and the next chat here go by.
    assert_eq!(again.answered("/model p"), "now p");
    assert_eq!(home.get(&chat)["agent"], json!("talker/p:high"));
    let settings = std::fs::read_to_string(home.env.settings_toml()).unwrap();
    assert!(settings.contains("talker/p:high"), "{settings}");
}

/// REQ-DAEMON-001: a chat whose harness refuses to be moved to a model goes on with its own.
#[test]
fn req_daemon_001_a_model_that_cannot_be_opened_is_not_kept() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    // `/effort` is not told no rung at all, so the conversation is opened again.
    let given = json!({"chat": chat.chat, "agent": "talker/none:auto"});
    home.client().does("chat.agent", given);
    let stays = "This chat goes on with m at high: There is no such model.\n\necho one";
    assert_eq!(chat.answered("recall"), stays);
    assert_eq!(home.get(&chat.chat)["agent"], json!("talker/m:high"));
}

/// REQ-DAEMON-016: a permission set is taken up from the next turn on, and one nothing can hold
/// leaves the chat with the one it had, saying so.
#[test]
fn req_daemon_016_a_permission_is_changed_between_turns() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    let set = chat.calls("chat.set", json!({"permission": "read-only"}));
    assert_eq!(set["result"], json!({}), "{set}");
    assert_eq!(chat.answered("recall"), "echo one");
    let last = home.last("session.open");
    assert_eq!(last["permission"]["preset"], json!("read-only"));
    assert!(last["carry_on"]["id"].is_string(), "{last}");
    assert_eq!(home.get(&chat.chat)["permission"], json!("read-only"));
    assert_eq!(refused(&chat.calls("chat.set", json!({}))).0, 400);
}

/// REQ-DAEMON-002: neither the preference nor the permission a chat is set may be null, which
/// `chat.set` states of neither: the call is refused whole, whatever else it sets.
#[test]
fn req_daemon_002_a_chat_is_set_nothing_beside_a_null() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    let was = chat.calls("chat.commands", json!({}))["result"].clone();
    for (set, why) in [
        (
            json!({"prefer": "flow", "permission": null}),
            "permission is ",
        ),
        (
            json!({"prefer": null, "permission": "read-only"}),
            "prefer is ",
        ),
        (json!({"permission": null}), "permission is "),
        (json!({"prefer": null}), "prefer is "),
    ] {
        let (code, said) = refused(&chat.calls("chat.set", set.clone()));
        assert_eq!(code, 400, "{set}");
        assert!(said.starts_with(why), "{set}: {said}");
    }
    assert_eq!(chat.calls("chat.commands", json!({}))["result"], was);
}

/// REQ-DAEMON-032: a chat carried on whose turn fails still goes on with the conversation it was
/// had in, under a permission it is set meanwhile.
#[test]
fn req_daemon_032_a_turn_that_fails_loses_no_conversation_carried_on() {
    let home = Home::new();
    let chat = home.had(&["echo one"]);
    let down = home.told("down");
    let mut again = Chat::resume(&home, &chat, "");
    again.between();
    let said = again.answered("recall");
    assert_eq!(said, "That turn could not be taken: It is down.");
    std::fs::remove_file(down).unwrap();
    let carried = home.last("session.open")["carry_on"]["id"].clone();
    again.calls("chat.set", json!({"permission": "read-only"}));
    assert_eq!(again.answered("recall"), "echo one");
    let last = home.last("session.open");
    assert_eq!(last["permission"]["preset"], json!("read-only"));
    assert_eq!(last["carry_on"]["id"], carried);
}

/// REQ-DAEMON-016, REQ-DAEMON-001: a chat given the model or the agent it has writes nothing of
/// it, and one given another keeps it to itself: neither is what a new chat of the workspace is
/// offered.
#[test]
fn req_daemon_016_what_a_chat_has_already_is_not_set() {
    let home = Home::new();
    let settings = || std::fs::read_to_string(home.env.settings_toml()).unwrap();
    let before = settings();
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    assert_eq!(chat.answered("/model m"), "now m");
    let gives = |agent: &str| {
        let given = json!({"chat": chat.chat, "agent": agent});
        home.client().does("chat.agent", given);
    };
    gives("tlk/m:high");
    assert_eq!(count(&home.written(&chat.chat), "set"), 0);
    assert_eq!(settings(), before);
    gives("talker/n:high");
    assert_eq!(count(&home.written(&chat.chat), "set"), 1);
    assert_eq!(home.get(&chat.chat)["agent"], json!("talker/n:high"));
    assert_eq!(settings(), before);
}

/// REQ-DAEMON-032: a chat standing by is not carried on under a permission nothing can hold it
/// to, and stands by as it was.
#[test]
fn req_daemon_032_what_nothing_could_hold_leaves_a_chat_standing_by() {
    let home = Home::new();
    let given = json!({"agent": "talker/loose", "task": "echo one"});
    let mut chat = Chat::with(&home, given);
    chat.between();
    chat.ends();
    let name = chat.chat.clone();
    let mut stands = Chat::resume(&home, &name, "");
    stands.between();
    stands.calls("chat.set", json!({"permission": "read-only"}));
    let (code, why) = refused(&stands.calls("chat.say", json!({"text": "recall"})));
    assert_eq!(
        (code, why.as_str()),
        (400, "Nothing holds it to read-only.")
    );
    assert_eq!(count(&home.written(&name), "reopened"), 0);
    let given = json!({
        "workspace": home.workspace(), "resume": name, "task": "recall",
        "permission": "workspace-write",
    });
    home.client().does("chat.start", given);
    assert_eq!(stands.between(), "echo one");
}

/// REQ-DAEMON-001: a fork goes on from a copy of the conversation, and leaves the first as it was.
#[test]
fn req_daemon_001_a_chat_is_forked_between_turns() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "wait");
    chat.hears("text");
    let named = json!({"chat": chat.chat});
    let (code, why) = refused(&home.client().call("chat.fork", named.clone()));
    let open = format!(
        "Chat {} has a turn open; fork it once it is done.",
        chat.chat
    );
    assert_eq!((code, why), (409, open));
    chat.say("a word");
    chat.between();

    let fork = home.client().does("chat.fork", named)["chat"].clone();
    let fork = fork.as_str().unwrap();
    let row = home.get(fork);
    assert_eq!(row["forked"], json!(chat.chat));
    assert_eq!(row["state"], json!("resting"));
    assert_eq!(row["spent"]["output_tokens"], json!(0));
    let mut again = Chat::resume(&home, fork, "recall");
    assert_eq!(again.between(), "wait");
    assert_eq!(again.answered("echo more"), "more");
    assert_eq!(chat.answered("recall"), "wait");
}

/// REQ-DAEMON-001: a chat between turns is ended and removed for good, and one with a turn open
/// is left.
#[test]
fn req_daemon_001_a_chat_is_deleted_between_turns() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "wait");
    chat.hears("text");
    let named = json!({"chat": chat.chat});
    let (code, why) = refused(&home.client().call("chat.delete", named.clone()));
    let open = format!(
        "Chat {} has a turn open; delete it once it is done.",
        chat.chat
    );
    assert_eq!((code, why), (409, open));
    chat.say("a word");
    chat.between();
    let record = home.record(&chat.chat);
    assert_eq!(home.client().does("chat.delete", named.clone()), json!({}));
    assert!(!record.exists());
    assert_eq!(refused(&home.client().call("chat.get", named)).0, 404);
}

/// REQ-DAEMON-001: the directory made for a folderless chat goes with the last of what is of it.
#[test]
fn req_daemon_001_a_folderless_workspace_goes_with_its_chat() {
    let home = Home::new();
    let mut client = home.client();
    let made = client.does("epic.attach", json!({"slot": "chat:", "scratch": true}));
    let workspace = made["workspace"].as_str().unwrap().to_owned();
    let mut chat = Chat::follows(&home, &workspace, made["slot"].as_str().unwrap());
    drop(client);
    let given = json!({
        "workspace": workspace, "slot": chat.slot, "agent": "talker/m", "task": "echo one",
    });
    let started = home.client().does("chat.start", given);
    let name = started["chat"].as_str().unwrap();
    chat.between();
    assert_eq!(home.get(name)["folderless"], json!(true));
    chat.ends();
    chat.leaves(&home);
    home.client().does("chat.delete", json!({"chat": name}));
    assert!(!std::path::Path::new(&workspace).exists());
}

/// REQ-DAEMON-001: a chat moved between turns works there from then on, and one that cannot be
/// moved stays where it was.
#[test]
fn req_daemon_001_a_chat_is_moved_between_turns() {
    let home = Home::new();
    let there = home.env.workspace.join("there");
    std::fs::create_dir(&there).unwrap();
    let there = there.to_string_lossy().into_owned();
    let env = format!("local/{}", there.trim_start_matches('/'));
    let mut chat = Chat::start(&home, "wait");
    chat.hears("text");
    let open = chat.calls("chat.move", json!({"env": env}));
    let why = "a turn is open; move the chat once it is done";
    assert_eq!(refused(&open), (409, why.to_owned()));
    chat.say("a word");
    chat.between();

    let nowhere = format!("{env}/nothing");
    let (code, _) = refused(&chat.calls("chat.move", json!({"env": nowhere})));
    assert_eq!(code, 409);
    assert_eq!(chat.answered("where"), home.workspace());

    let moved = chat.calls("chat.move", json!({"env": env}));
    assert_eq!(moved["result"], json!({"env": env}), "{moved}");
    assert_eq!(chat.answered("where"), there);
    assert_eq!(chat.answered("recall"), "wait\nwhere\nwhere");
    let row = home.get(&chat.chat);
    assert_eq!((&row["env"], &row["workdir"]), (&json!(env), &json!(there)));
    chat.ends();

    // Carried on where it was moved to, or where it is told.
    let mut again = Chat::resume(&home, &chat.chat, "where");
    assert_eq!(again.between(), there);
    again.ends();
    let mut again = Chat::resume(&home, &chat.chat, "");
    again.between();
    let back = format!("local/{}", home.workspace().trim_start_matches('/'));
    let given = json!({
        "workspace": home.workspace(), "resume": chat.chat, "task": "where", "env": back,
    });
    let said = home.client().does("chat.start", given);
    assert_eq!(said["slot"], json!(again.slot));
    assert_eq!(again.between(), home.workspace());
}

/// REQ-DAEMON-001: a chat that could be opened neither where it was moved nor where it was goes on
/// once it can be.
#[test]
fn req_daemon_001_a_move_that_fails_twice_does_not_end_a_chat() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    let there = home.env.workspace.join("there");
    std::fs::create_dir(&there).unwrap();
    let env = format!("local{}", there.display());
    let shut = home.told("shut");
    let (code, why) = refused(&chat.calls("chat.move", json!({"env": env})));
    assert_eq!(code, 409);
    assert!(why.starts_with("The chat stays where it was: "), "{why}");
    let why = chat.answered("recall");
    assert_eq!(why, "That turn could not be taken: It is shut.");
    std::fs::remove_file(shut).unwrap();
    assert_eq!(chat.answered("recall"), "echo one");
    assert_eq!(chat.answered("where"), home.workspace());
}

/// REQ-DAEMON-032: a start refused because the chat is going already does not move it.
#[test]
fn req_daemon_032_a_start_refused_moves_nothing() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    let there = home.env.workspace.join("there");
    std::fs::create_dir(&there).unwrap();
    let given = json!({
        "workspace": home.workspace(), "resume": chat.chat, "task": "echo two",
        "env": format!("local{}", there.display()),
    });
    let why = format!("{} is going on already", chat.chat);
    let said = home.client().call("chat.start", given);
    assert_eq!(refused(&said), (400, why));
    assert_eq!(chat.answered("where"), home.workspace());
}

/// REQ-DAEMON-001: a chat that has only run a command of the person's is between turns.
#[test]
fn req_daemon_001_a_chat_begun_with_a_command_is_moved() {
    let home = Home::new();
    let there = home.env.workspace.join("there");
    std::fs::create_dir(&there).unwrap();
    let env = format!("local{}", there.display());
    let mut chat = Chat::start(&home, "!pwd");
    chat.between();
    let moved = chat.calls("chat.move", json!({"env": env}));
    assert_eq!(moved["result"], json!({"env": env}), "{moved}");
    // The first turn is told what the command printed.
    chat.answered("where");
    assert_eq!(chat.answered("where"), there.to_string_lossy());
}

/// REQ-DAEMON-016: what a `!` command printed goes into the next turn of words, past a command of
/// the harness's own.
#[test]
fn req_daemon_016_what_a_command_printed_is_carried_into_the_next_turn() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "!pwd");
    chat.between();
    let shell = chat.seen.iter().find(|one| one["type"] == "shell");
    let shell = shell.unwrap();
    assert_eq!(shell["command"], json!("pwd"));
    assert_eq!(shell["status"], json!(0), "{shell}");
    assert!(home.prompts().is_empty());
    assert_eq!(chat.answered("/echo first"), "/echo first");
    chat.answered("echo second");
    chat.answered("echo third");
    let prompts = home.prompts();
    assert_eq!(prompts[0], "/echo first");
    let ran = format!(
        "<bash-input>pwd</bash-input>\n<bash-stdout>{}</bash-stdout><bash-stderr></bash-stderr>\n\
         echo second",
        home.workspace()
    );
    assert_eq!(prompts[1], ran);
    assert_eq!(prompts[2..], ["echo third"]);
}

/// REQ-DAEMON-016: a model and a permission given together, neither of which can be, leave the
/// chat with those it had, saying so of each.
#[test]
fn req_daemon_016_a_model_and_a_permission_that_cannot_be_leave_a_chat_as_it_was() {
    let home = Home::new();
    let given = json!({"agent": "talker/loose:high", "task": "echo one"});
    let mut chat = Chat::with(&home, given);
    chat.between();
    let given = json!({"chat": chat.chat, "agent": "talker/none:auto"});
    home.client().does("chat.agent", given);
    chat.calls("chat.set", json!({"permission": "read-only"}));
    let said = "This chat goes on with loose at high: There is no such model.\n\n\
                The permission stays workspace-write: Nothing holds it to read-only.\n\n\
                echo one";
    assert_eq!(chat.answered("recall"), said);
    let row = home.get(&chat.chat);
    assert_eq!(
        (&row["agent"], &row["permission"]),
        (&json!("talker/loose:high"), &json!("workspace-write"))
    );
}

/// REQ-DAEMON-016: a line of the chat is the harness's, a frontend's, or words, as its catalogue
/// says, and one it cannot take is refused.
#[test]
fn req_daemon_016_what_a_line_of_a_chat_is() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    assert_eq!(chat.answered("/echo hello"), "/echo hello");
    let last = home.last("turn.start");
    assert_eq!(last["native"], json!(true));
    let mut say = |text: &str| refused(&chat.calls("chat.say", json!({ "text": text })));
    let served = "/login cannot be said here: /login is served only by the harness's own \
                  interactive interface";
    assert_eq!(say("/login"), (400, served.to_owned()));
    let none = "/nope cannot be said here: no such command: /nope";
    assert_eq!(say("/nope"), (400, none.to_owned()));
    let hmz = "/clear is served by the frontend, not said to the chat";
    assert_eq!(say("/clear"), (400, hmz.to_owned()));
}

/// REQ-DAEMON-016: a new chat is titled by a conversation of its own beside it, which a title set
/// outranks.
#[test]
fn req_daemon_016_a_title_is_generated_beside_the_chat() {
    let home = Home::set("");
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    let row = eventually("titled", || {
        Some(home.get(&chat.chat)).filter(|one| one["title"] != "echo one")
    });
    assert_eq!(row["title"], json!("A Generated Title"));
    assert_eq!(row["sessions"].as_array().unwrap().len(), 1, "{row}");
    let asked = home.heard().into_iter();
    let asked: Vec<_> = asked
        .filter(|one| one["method"] == "session.open")
        .map(|one| one["params"].clone())
        .filter(|one| one["permission"]["preset"] == "read-only")
        .collect();
    assert_eq!(asked.len(), 1);
    assert_eq!(asked[0]["agent"]["effort"], json!("low"));
    assert_eq!(
        asked[0]["agent"]["name"],
        json!(format!("title-{}", chat.chat))
    );
    assert_eq!(asked[0]["sessions"], json!(null));
    // Its driver keeps nothing of it, a home its CLI had say, for as long as the chat goes on.
    eventually("its conversation closed", || {
        let heard = home.heard();
        let mut closed = heard.iter().filter(|one| one["method"] == "session.close");
        closed.next().map(|_| assert!(closed.next().is_none()))
    });
    chat.answered("echo two");
    let sum = chat.ends();
    assert_eq!(sum["how"], json!("stopped"));
    let row = home.stands(&chat.chat, "resting");
    assert_eq!(row["spent"]["output_tokens"], json!(6), "{row}");
}

/// REQ-DAEMON-001: the sessions a harness had of its own are listed where it is installed here, and
/// not of one whose program is gone.
#[test]
fn req_daemon_001_a_harness_that_is_not_here_has_no_sessions_to_go_on_with() {
    let home = Home::new();
    home.told("cli");
    // Asked anew of what it is, as a driver that was changed is.
    let driver = home.env.data.join("hmz/harnessdrivers/talker/hmz.toml");
    let said = std::fs::read_to_string(&driver).unwrap();
    std::fs::write(&driver, said + "\n").unwrap();
    let of = home.env.tmp.path();
    let logs = of.join(".talker/logs");
    std::fs::create_dir_all(&logs).unwrap();
    let first = json!({"cwd": home.workspace(), "title": "Of its own", "model": "m"});
    std::fs::write(logs.join("own-1.jsonl"), format!("{first}\n")).unwrap();
    let listed = || {
        let of = json!({"workspace": home.workspace()});
        home.client().does("chat.harness.list", of)["total"].clone()
    };
    assert_eq!(listed(), json!(0));

    let program = of.join(".local/bin/talker");
    std::fs::create_dir_all(program.parent().unwrap()).unwrap();
    std::fs::write(&program, "#!/bin/sh\n").unwrap();
    std::fs::set_permissions(&program, std::fs::Permissions::from_mode(0o755)).unwrap();
    assert_eq!(listed(), json!(1));
}

/// REQ-DAEMON-001: a session the harness had of its own is listed, and goes on in a chat made
/// from a copy of it.
#[test]
fn req_daemon_001_a_session_of_the_harness_is_made_a_chat() {
    let home = Home::new();
    let logs = home.env.tmp.path().join(".talker/logs");
    std::fs::create_dir_all(&logs).unwrap();
    let first = json!({"cwd": home.workspace(), "title": "Of its own", "model": "m"});
    let said = json!({"prompt": "echo before"});
    std::fs::write(logs.join("own-1.jsonl"), format!("{first}\n{said}\n")).unwrap();
    let elsewhere = json!({"cwd": "/elsewhere", "title": "Not here"});
    std::fs::write(logs.join("own-2.jsonl"), format!("{elsewhere}\n")).unwrap();

    let workspace = json!({"workspace": home.workspace()});
    let listed = home.client().does("chat.harness.list", workspace.clone());
    assert_eq!(listed["total"], json!(1), "{listed}");
    let row = &listed["sessions"][0];
    assert_eq!(
        (&row["id"], &row["harness"]),
        (&json!("own-1"), &json!("talker"))
    );
    assert_eq!(row["continuable"], json!(true));
    assert_eq!(row["began"], json!("1970-01-01T00:00:01.500000+00:00"));

    let of = |session: &str| json!({"workspace": home.workspace(), "harness": "talker", "session": session});
    let got = home.client().does("chat.harness.get", of("own-1"));
    assert_eq!(&got, row);
    let (code, why) = refused(&home.client().call("chat.harness.get", of("own-2")));
    let none = format!("There is no talker session own-2 of {}.", home.workspace());
    assert_eq!((code, why), (404, none));

    let chat = home.client().does("chat.harness.adopt", of("own-1"))["chat"].clone();
    let chat = chat.as_str().unwrap();
    let row = home.get(chat);
    assert_eq!(row["adopted"], json!("talker:own-1"));
    assert_eq!(row["title"], json!("Of its own"));
    assert_eq!(row["agent"], json!("talker/m:auto"));
    let mut again = Chat::resume(&home, chat, "recall");
    assert_eq!(again.between(), "echo before");
    // Of a chat now, and no longer the harness's own.
    let listed = home.client().does("chat.harness.list", workspace);
    assert_eq!(listed["total"], json!(0), "{listed}");
}

/// What a trace says was asked, by the session of each turn.
fn asked(trace: &Value) -> Vec<(&str, &str, Vec<&str>)> {
    let sessions = trace.as_array().unwrap().iter();
    let said = sessions.map(|one| {
        let actions = one["actions"].as_array().unwrap().iter();
        let prompts = actions.map(|one| one["args"]["prompt"].as_str().unwrap());
        let text = |name: &str| one[name].as_str().unwrap();
        (text("key"), text("agent"), prompts.collect())
    });
    said.collect()
}

/// REQ-DAEMON-001: `chat.get` says what was said in a chat where it is asked for the trace, as
/// `runs.trace` says it of an epic, and has no `trace` where it is not.
#[test]
fn req_daemon_001_a_chat_is_got_with_what_was_said_in_it() {
    let home = Home::new();
    let chat = home.had(&["echo one", "echo two"]);
    let before = home.written(&chat);
    let got = |named: Value| home.client().does("chat.get", named);
    let mut said = got(json!({"chat": chat, "trace": true}));
    let trace = said.as_object_mut().unwrap().remove("trace").unwrap();
    let sessions = asked(&trace);
    assert_eq!(sessions.len(), 1, "{trace}");
    assert!(sessions[0].0.starts_with("talker:conversation-"), "{trace}");
    assert!(sessions[0].1.ends_with(" · m · 1 session"), "{trace}");
    assert_eq!(sessions[0].2, ["echo one", "echo two"]);
    let first = json!({
        "category": "turn", "name": "turn 1", "at": "1970-01-01T00:00:01+00:00",
        "start": 1.0, "seconds": 0.5, "args": {"prompt": "echo one"},
    });
    assert_eq!(trace[0]["actions"][0], first);
    for untraced in [json!({"chat": chat}), json!({"chat": chat, "trace": false})] {
        assert_eq!(got(untraced), said);
    }
    assert_eq!(home.written(&chat), before);

    // Carried on, it is read again, both conversations of it.
    let mut again = Chat::resume(&home, &chat, "echo three");
    again.between();
    again.ends();
    let said = got(json!({"chat": chat, "trace": true}));
    let mut sessions = asked(&said["trace"]);
    assert_eq!(sessions.len(), 2);
    // The harness goes on in a conversation that begins with what was said in the last one, so
    // both begin at one moment: they come by their keys, which the harness makes up.
    assert!(sessions[0].0 < sessions[1].0, "{sessions:?}");
    sessions.sort_by_key(|one| one.2.len());
    assert_eq!(sessions[0].2, ["echo one", "echo two"]);
    assert_eq!(sessions[1].2, ["echo one", "echo two", "echo three"]);
    let none = home
        .client()
        .call("chat.get", json!({"chat": "none", "trace": true}));
    let why = "There is no chat none.".to_owned();
    assert_eq!(refused(&none), (404, why));
}

/// REQ-DAEMON-001: `chat.harness.get` says what was said in a session of the harness's own where
/// it is asked for the trace, and in that session alone.
#[test]
fn req_daemon_001_a_session_of_the_harness_is_got_with_what_was_said_in_it() {
    let home = Home::new();
    let logs = home.env.tmp.path().join(".talker/logs");
    std::fs::create_dir_all(&logs).unwrap();
    for (name, prompt) in [("own-1", "echo before"), ("own-2", "echo other")] {
        let first = json!({"cwd": home.workspace(), "title": name, "model": "m"});
        let said = json!({ "prompt": prompt });
        std::fs::write(
            logs.join(format!("{name}.jsonl")),
            format!("{first}\n{said}\n"),
        )
        .unwrap();
    }
    let of = json!({"workspace": home.workspace(), "harness": "talker", "session": "own-1"});
    let untraced = home.client().does("chat.harness.get", of.clone());
    assert!(untraced.get("trace").is_none(), "{untraced}");
    let mut named = of;
    named["trace"] = json!(true);
    let mut said = home.client().does("chat.harness.get", named.clone());
    let trace = said.as_object_mut().unwrap().remove("trace").unwrap();
    let expected = (
        "talker:own-1",
        "talker · m · 1 session",
        vec!["echo before"],
    );
    assert_eq!(asked(&trace), [expected]);
    assert_eq!(said, untraced);
    named["session"] = json!("own-3");
    let none = home.client().call("chat.harness.get", named);
    assert_eq!(refused(&none).0, 404);
}

/// Git in one directory, by nobody's settings.
fn git(at: &Path, said: &[&str]) -> String {
    let mut git = Command::new("git");
    git.args(["-c", "user.name=Ada", "-c", "user.email=a@example.com"]);
    git.args(["-c", "commit.gpgsign=false"]);
    git.env("GIT_CONFIG_GLOBAL", "/dev/null")
        .env("GIT_CONFIG_NOSYSTEM", "1");
    let ran = git.args(said).current_dir(at).output().unwrap();
    assert!(ran.status.success(), "{said:?}: {ran:?}");
    String::from_utf8(ran.stdout).unwrap().trim_end().to_owned()
}

/// REQ-DAEMON-001: a chat started in a worktree works in one of its own, goes on there once it is
/// carried on, and leaves it where it is once it is deleted.
#[test]
fn req_daemon_001_a_chat_in_a_worktree_works_there_and_returns_there() {
    let home = Home::new();
    let project = home.env.workspace.clone();
    git(&project, &["init", "-q", "-b", "main"]);
    std::fs::write(project.join("kept"), "kept\n").unwrap();
    git(&project, &["add", "-A"]);
    git(&project, &["commit", "-q", "-m", "one"]);

    let given = json!({"agent": "talker/m", "task": "where", "worktree": true});
    let mut chat = Chat::with(&home, given);
    let worktree = chat.between();
    let row = home.get(&chat.chat);
    assert_eq!(row["workdir"], json!(worktree));
    assert_eq!(row["workspace"], json!(home.workspace()));
    assert_ne!(worktree, home.workspace());
    let at = Path::new(&worktree);
    assert!(at.join("kept").is_file());
    let head = |at: &Path| git(at, &["rev-parse", "HEAD"]);
    assert_eq!(head(at), head(&project));
    assert_eq!(git(at, &["rev-parse", "--abbrev-ref", "HEAD"]), "HEAD");
    chat.ends();
    home.stands(&chat.chat, "resting");

    let mut again = Chat::resume(&home, &chat.chat, "where");
    assert_eq!(again.between(), worktree);
    again.ends();
    home.stands(&chat.chat, "resting");
    let record = home.record(&chat.chat);
    let gone = home
        .client()
        .does("chat.delete", json!({"chat": chat.chat}));
    assert_eq!(gone, json!({}));
    assert!(!record.exists());
    let listed = git(&project, &["worktree", "list", "--porcelain"]);
    assert_eq!(listed.matches("worktree ").count(), 2, "{listed}");
    assert!(at.join("kept").is_file());
}

/// REQ-DAEMON-001: a worktree of what is no repository is refused, with nothing begun.
#[test]
fn req_daemon_001_a_worktree_of_no_repository_is_refused() {
    let home = Home::new();
    let given = json!({
        "workspace": home.workspace(), "agent": "talker/m", "task": "echo", "worktree": true,
    });
    let (code, why) = refused(&home.client().call("chat.start", given));
    assert_eq!(code, 400);
    assert!(why.contains("git"), "{why}");
    assert_eq!(
        home.client().does("chat.list", json!({}))["total"],
        json!(0)
    );
    assert!(home.prompts().is_empty());
}

/// REQ-DAEMON-016: a `!` command opens no turn: while one runs there is none to stop, and the
/// chat is forked as between any two.
#[test]
fn req_daemon_016_a_command_that_runs_is_no_turn() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    chat.say("!touch began; while [ -d \"$PWD\" ] && [ ! -e landed ]; do sleep 0.05; done");
    let began = home.env.workspace.join("began");
    eventually("the command run", || began.exists().then_some(()));

    let status = chat.calls("hosts.status", json!({}));
    assert_eq!(status["result"]["turn"], json!("done"), "{status}");
    let why = "no turn is open, so there is nothing to stop";
    let stopped = chat.calls("chat.stop", json!({}));
    assert_eq!(refused(&stopped), (409, why.to_owned()));
    let moved = chat.calls("chat.move", json!({"env": "local/"}));
    assert_eq!(refused(&moved).0, 409);
    let forked = home.client().does("chat.fork", json!({"chat": chat.chat}));
    assert_ne!(forked["chat"], json!(chat.chat));

    std::fs::write(home.env.workspace.join("landed"), "").unwrap();
    chat.between();
    assert!(chat.answered("still here").ends_with("\nstill here"));
}

/// effects.yaml, `signal://SIGKILL` to a command given up: a `!` command goes with the host of its
/// chat, whether that is stopped or its runner is told to go.
#[test]
fn a_command_that_runs_goes_with_its_host() {
    for by_signal in [false, true] {
        let home = Home::new();
        let mut chat = Chat::start(&home, "echo one");
        chat.between();
        chat.say("!echo $$ > pid; while [ -d \"$PWD\" ]; do sleep 0.05; done");
        let said = home.env.workspace.join("pid");
        let command = eventually("the command run", || {
            let said = std::fs::read_to_string(&said).ok()?;
            said.strip_suffix('\n')?.parse::<i32>().ok()
        });
        if by_signal {
            let status = chat.calls("hosts.status", json!({}));
            let runner = status["result"]["pid"].as_i64().unwrap();
            // SAFETY: the runner is of this test's own daemon.
            unsafe { libc::kill(runner as i32, libc::SIGTERM) };
        } else {
            chat.calls("hosts.stop", json!({}));
        }
        eventually("the command to go", || {
            (!common::processes::runs(command)).then_some(())
        });
    }
}

/// REQ-DAEMON-016: a chat begun with a `!` command has done with what it was asked only once what
/// that printed is told, which whoever waits for it leaves after.
#[test]
fn req_daemon_016_a_chat_begun_with_a_command_is_done_once_it_is_told() {
    let home = Home::new();
    let line =
        "!touch began; while [ -d \"$PWD\" ] && [ ! -e landed ]; do sleep 0.05; done; echo printed";
    let mut chat = Chat::start(&home, line);
    let began = home.env.workspace.join("began");
    eventually("the command run", || began.exists().then_some(()));
    let status = chat.calls("hosts.status", json!({}));
    assert_eq!(status["result"]["turn"], json!("running"), "{status}");

    std::fs::write(home.env.workspace.join("landed"), "").unwrap();
    chat.between();
    let done = |one: &Value| one.to_string().contains("\"turn\":\"done\"");
    let (before, _) = chat.seen.split_at(
        chat.seen
            .iter()
            .position(|one| one["type"] == "shell")
            .unwrap(),
    );
    assert!(!before.iter().any(done), "{before:?}");
    let status = chat.calls("hosts.status", json!({}));
    assert_eq!(status["result"]["turn"], json!("done"), "{status}");
}

/// REQ-DAEMON-001: a move that cannot be says that the chat stays where it was.
#[test]
fn req_daemon_001_a_move_that_cannot_be_says_where_the_chat_is() {
    let home = Home::new();
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    for env in ["local/~nobody/x", "local/no/such/place"] {
        let moved = chat.calls("chat.move", json!({ "env": env }));
        let (code, why) = refused(&moved);
        assert_eq!(code, 409, "{why}");
        assert!(why.starts_with("The chat stays where it was: "), "{why}");
    }
}

/// REQ-DAEMON-016: an assistant is not put where the runtime says its machines cannot fence, held
/// there to anything: refused before that machine is brought up, and nothing is kept of the chat.
#[test]
fn req_daemon_016_a_machine_that_cannot_fence_holds_no_permission() {
    let home = Home::set("[chat]\ntitles = false\n[runtimes.double.a]\nunfenced = true\n");
    let from = common::double("env");
    let installed = json!({ "source": from });
    home.client().does("envdrivers.install", installed);
    let there = home.env.workspace.join("there");
    std::fs::create_dir(&there).unwrap();
    let env = format!("double@a{}", there.display());
    let why = "double@a: talker cannot be held to its permission there: that runtime says its \
               machines cannot fence";
    let given = |permission: &str| {
        json!({
            "workspace": home.workspace(), "agent": "talker/m:high", "task": "echo one",
            "env": env, "permission": permission,
        })
    };
    let heard = home.env.data.join("hmz/envdrivers/double/heard.jsonl");
    let opened = || {
        let heard = std::fs::read_to_string(&heard).unwrap();
        heard.contains("env.open")
    };
    for permission in ["read-only", "workspace-write"] {
        let said = home.client().call("chat.start", given(permission));
        assert_eq!(refused(&said), (400, why.to_owned()));
    }
    // A worktree made there is never `/`, where writing the workspace alone would hold nothing.
    let mut made = given("workspace-write");
    (made["env"], made["worktree"]) = (json!("double@a/"), json!(true));
    let said = home.client().call("chat.start", made);
    assert_eq!(refused(&said), (400, why.to_owned()));
    let mut chat = Chat::start(&home, "echo one");
    chat.between();
    let moved = chat.calls("chat.move", json!({ "env": env }));
    let stays = format!("The chat stays where it was: {why}");
    assert_eq!(refused(&moved), (409, stays));
    assert!(!opened());
    let kept = home.client().does("chat.list", json!({}));
    assert_eq!(kept["total"], json!(1), "{kept}");

    // Held to nothing, it needs nothing of that machine.
    let mut chat = Chat::with(&home, given("danger-full-access"));
    assert_eq!(chat.between(), "one");
    assert!(opened());

    // REQ-ENVDRV-007: the process that opened it was told that the runner of the chat owns it.
    let heard = std::fs::read_to_string(&heard).unwrap();
    let heard: Vec<Value> = heard
        .lines()
        .map(|one| serde_json::from_str(one).unwrap())
        .collect();
    let open = heard.iter().find(|one| one["method"] == "env.open");
    let driver = &open.unwrap()["pid"];
    let hello = |one: &&Value| one["method"] == "driver.hello" && one["pid"] == *driver;
    let owner = &heard.iter().find(hello).unwrap()["params"]["owner"];
    let held = home.client().does("hosts.list", json!({}));
    let held = held["held"].as_array().unwrap();
    let runner = held.iter().find(|one| one["pid"] == owner["pid"]);
    let runner = runner.unwrap_or_else(|| panic!("{owner} is no runner of {held:?}"));
    assert_eq!(runner["slot"], json!(chat.slot), "{owner}");
    assert_eq!(runner["started"], owner["started"], "{owner}");
}

/// REQ-DAEMON-012: a chat in `local/<directory>` works on a machine of whichever package is `local`,
/// as an epic does, and not in that directory here behind the back of another's.
#[test]
fn req_daemon_012_a_chat_is_opened_by_whichever_package_is_local() {
    let home = Home::new();
    let from = common::double("env");
    let at = home.env.data.join("hmz/envdrivers/local");
    std::fs::create_dir_all(&at).unwrap();
    for name in ["env_driver.py", "env_exec.py"] {
        std::fs::copy(from.join(name), at.join(name)).unwrap();
    }
    let manifest = std::fs::read_to_string(from.join("hmz.toml")).unwrap();
    let manifest = manifest.replace("id = \"double\"", "id = \"local\"");
    std::fs::write(at.join("hmz.toml"), manifest).unwrap();
    let there = home.env.workspace.join("there");
    std::fs::create_dir(&there).unwrap();
    let mut chat = Chat::with(
        &home,
        json!({
            "workspace": home.workspace(), "agent": "talker/m:high", "task": "echo one",
            "env": format!("local{}", there.display()), "permission": "danger-full-access",
        }),
    );
    assert_eq!(chat.between(), "one");
    let heard = std::fs::read_to_string(at.join("heard.jsonl")).unwrap_or_default();
    assert!(
        heard.contains("env.open"),
        "it was asked for no machine: {heard}"
    );
}

/// REQ-DAEMON-001: an account nobody saved is no account to carry a chat on as.
#[test]
fn req_daemon_001_an_account_nobody_saved_is_refused() {
    let home = Home::new();
    let chat = home.had(&["echo Straße sperren"]);
    let why = "the chat names no talker account called 'work'; make it on the accounts page of \
               /settings";
    let given = json!({"chat": chat, "agent": "talker@work/m"});
    let said = home.client().call("chat.agent", given);
    assert_eq!(refused(&said), (400, why.to_owned()));
    let given = json!({"workspace": home.workspace(), "agent": "talker@work/m", "task": "echo"});
    let said = home.client().call("chat.start", given);
    assert_eq!(refused(&said), (400, why.to_owned()));
    // Found whatever the cases of its letters.
    let found = home.client().does("chat.list", json!({"q": "STRASSE"}));
    assert_eq!(found["total"], json!(1), "{found}");
}

/// REQ-DAEMON-041: a chat is had at a virtual nous by its name: its turns walk it, and its record
/// says where it starts, which is what the workspace's next chat is offered: there still once the
/// nous is not.
#[test]
fn req_daemon_041_a_chat_is_had_at_a_virtual_nous() {
    let home = Home::new();
    let mut client = home.client();
    let graph = json!(["talker/gone:high", "talker/m:high"]);
    client.does("nous.set", json!({"name": "smart", "graph": graph}));
    let set = json!({"workspace": home.workspace(), "chat": "smart", "ai_chan": "smart"});
    client.does("settings.set", set);

    let mut chat = Chat::with(
        &home,
        json!({"agent": "smart", "task": "echo one", "remember": true}),
    );
    assert_eq!(chat.between(), "one");
    assert_eq!(home.get(&chat.chat)["agent"], json!("talker/gone:high"));
    let of = json!({"workspace": home.workspace()});
    let kept = client.does("settings.get", of);
    assert_eq!(kept["chat"], json!("talker/gone:high"), "{kept}");
    assert_eq!(kept["ai_chan"], json!("smart"), "{kept}");

    let given = json!({"workspace": home.workspace(), "agent": "nobody", "task": "echo"});
    let why = "-a 'assistant=nobody': 'nobody' is no nous written down";
    assert_eq!(
        refused(&client.call("chat.start", given)),
        (400, why.to_owned())
    );
}

/// What a chat's workspace is once `was` is committed there and `now` written over it.
fn committed(home: &Home) -> std::path::PathBuf {
    let work = &home.env.workspace;
    let git = |args: &[&str]| {
        let said = ["-c", "user.name=Ada", "-c", "user.email=ada@example.com"];
        let mut git = Command::new("git");
        let ran = git.args(said).args(args).current_dir(work).status();
        assert!(ran.unwrap().success(), "{args:?}");
    };
    git(&["init", "-q", "-b", "main"]);
    std::fs::write(work.join("file"), "was").unwrap();
    git(&["add", "file"]);
    git(&["commit", "-qm", "first"]);
    git(&["worktree", "add", "-q", "-b", "other", "../other"]);
    std::fs::write(work.join("file"), "now").unwrap();
    work.join("file")
}

/// Starts a chat, and asks there to rewind where it works to its last commit.
fn rewinds(home: &Home, more: Value) -> (Chat, Value) {
    rewinds_to(home, more, "HEAD")
}

fn rewinds_to(home: &Home, more: Value, to: &str) -> (Chat, Value) {
    let mut given = json!({"agent": "talker/m:high", "task": "echo one"});
    for (name, one) in more.as_object().unwrap() {
        given[name] = one.clone();
    }
    let mut chat = Chat::with(home, given);
    chat.between();
    let is_held = |one: &Value| one["envs"].as_array().is_some_and(|some| !some.is_empty());
    let envs = chat.seen.iter().rfind(|one| is_held(one)).cloned();
    let envs = envs.unwrap_or_else(|| chat.until("environment", is_held));
    let given = json!({"sub": chat.sub, "env": envs["envs"][0]["id"], "ref": to});
    let said = chat.client.call("env.git.rewind", given);
    (chat, said)
}

/// REQ-DAEMON-034: nothing is rewound under the open turn of an epic of the same workspace,
/// which another host holds.
#[test]
fn req_daemon_034_an_epic_is_working_where_a_chat_rewinds() {
    let home = Home::new();
    let file = committed(&home);
    let mut client = home.client();
    let at = json!({"workspace": home.workspace()});
    let sub = client.does("epic.attach", at)["sub"].clone();
    client.does(
        "epic.start",
        common::flows::tasked(&home.env, &sub, "works"),
    );
    loop {
        let said = common::flows::hears(&mut client, "event");
        if said["kind"] == "begins" {
            break;
        }
    }
    let why = "worker is working here; stop it first";
    let (_chat, said) = rewinds(&home, json!({}));
    assert_eq!(refused(&said), (409, why.to_owned()));
    assert_eq!(std::fs::read_to_string(&file).unwrap(), "now");

    client.does("epic.force", json!({ "sub": sub }));
    common::flows::hears(&mut client, "ended");
    let (mut chat, said) = rewinds(&home, json!({}));
    assert_eq!(said["result"], json!({}), "{said}");
    assert_eq!(std::fs::read_to_string(&file).unwrap(), "was");
    assert_eq!(chat.answered("echo two"), "two");
}

/// REQ-DAEMON-034: from a workspace below the top of its repository, what is ignored now is left
/// though it was not then, a worktree an agent works in too, and so is the workspace's `.hmz/`.
#[test]
fn req_daemon_034_a_chat_rewinds_nothing_ignored_nor_its_flows() {
    let home = Home::new();
    let file = committed(&home);
    let work = file.with_file_name("");
    std::fs::write(work.join(".gitignore"), "tree/\n.env\n").unwrap();
    git(&work, &["worktree", "add", "-q", "-b", "within", "tree"]);
    let held = [".env", "tree/new", "sub/.env", "sub/.hmz/flows/mine/f"];
    for name in held {
        let at = work.join(name);
        std::fs::create_dir_all(at.parent().unwrap()).unwrap();
        std::fs::write(at, "mine").unwrap();
    }
    std::fs::write(work.join("sub/new"), "new").unwrap();
    let mut working = Chat::with(
        &home,
        json!({"agent": "talker/m:high", "task": "echo one",
            "env": format!("local{}", work.join("tree").display())}),
    );
    working.between();
    working.say("wait");
    working.hears("text");
    let env = format!("local{}", work.join("sub").display());
    let (_chat, said) = rewinds(&home, json!({ "env": env }));
    assert_eq!(said["result"], json!({}), "{said}");
    assert_eq!(std::fs::read_to_string(&file).unwrap(), "was");
    for name in held {
        assert_eq!(std::fs::read_to_string(work.join(name)).unwrap(), "mine");
    }
    assert!(!work.join("sub/new").exists() && !work.join(".gitignore").exists());
}

/// REQ-DAEMON-065: rewound in one workspace of a repository to a snapshot taken there before the flows
/// of another were written, those are as they were, one that git tracks too.
#[test]
fn req_daemon_065_a_chat_rewinds_no_flow_of_another_workspace() {
    let home = Home::new();
    let file = committed(&home);
    let work = file.with_file_name("");
    let puts = |name: &str, said: &str| {
        let at = work.join(name);
        std::fs::create_dir_all(at.parent().unwrap()).unwrap();
        std::fs::write(at, said).unwrap();
    };
    for name in ["a/x", "b/x", "b/.hmz/flows/told/f"] {
        puts(name, "then");
    }
    // A commit whose parents are what was checked out, and one of the index.
    let says = |args: &[&str]| git(&work, args);
    let head = says(&["rev-parse", "HEAD"]);
    says(&["add", "-A"]);
    let tree = says(&["write-tree"]);
    let staged = says(&["commit-tree", "-p", &head, "-m", "index", &tree]);
    let kept = says(&[
        "commit-tree",
        "-p",
        &head,
        "-p",
        &staged,
        "-m",
        "kept",
        &tree,
    ]);
    let to = "refs/hmz/snapshots/kept";
    says(&["update-ref", to, &kept]);
    for name in ["a/x", "a/new", "b/x", "b/new"] {
        puts(name, "now");
    }
    let flows = [
        "b/.hmz/flows/told/f",
        "b/.hmz/flows/new/f",
        "b/.hmz/flows/new/g",
    ];
    for name in flows {
        puts(name, "mine");
    }

    let env = format!("local{}", work.join("a").display());
    let (_chat, said) = rewinds_to(&home, json!({ "env": env }), to);
    assert_eq!(said["result"], json!({}), "{said}");
    let reads = |name: &str| std::fs::read_to_string(work.join(name)).ok();
    for name in flows {
        assert_eq!(reads(name).as_deref(), Some("mine"), "{name}");
    }
    for name in ["a/x", "b/x"] {
        assert_eq!(reads(name).as_deref(), Some("then"), "{name}");
    }
    assert_eq!((reads("a/new"), reads("b/new")), (None, None));
    assert_eq!(says(&["write-tree"]), tree);
}

/// REQ-DAEMON-060: what a partial clone left out is not fetched for a rewind a client asks for, which
/// is refused by the names of the files, and nothing is changed.
#[test]
fn req_daemon_060_a_chat_rewinds_a_partial_clone_to_nothing_it_is_without() {
    let home = Home::new();
    let clone = Partial::new(
        &home.env.tmp.path().join("clone"),
        &home.env.tmp.path().join("beside"),
    );
    std::fs::write(clone.at.join("a"), "mine\n").unwrap();
    std::fs::write(clone.at.join("new"), "mine\n").unwrap();
    let stands = || {
        let asked = [
            &["status", "--porcelain"][..],
            &["ls-files", "-s"],
            &["rev-parse", "HEAD"],
        ];
        (asked.map(|one| clone.git(one)), clone.reads("a"))
    };
    let before = stands();
    let env = json!({"env": format!("local{}", clone.at.display())});
    let (_chat, said) = rewinds_to(&home, env.clone(), &clone.first);
    let (code, why) = refused(&said);
    assert_eq!(code, 409, "{why}");
    assert!(why.contains("is without what a, b were at"), "{why}");
    assert_eq!(stands(), before);
    assert_eq!((clone.left_out(), clone.is_asked()), (3, false));

    let (_chat, said) = rewinds_to(&home, env, "HEAD");
    assert_eq!(said["result"], json!({}), "{said}");
    assert_eq!(clone.reads("a").lines().count(), 102);
    assert!(!clone.is_asked());
}

/// REQ-DAEMON-034: a chat works in the worktree it was moved to, and no more in the one it left.
#[test]
fn req_daemon_034_a_chat_moved_works_where_it_is_now() {
    let home = Home::new();
    let file = committed(&home);
    let other = file.with_file_name("../other").canonicalize().unwrap();
    let env = format!("local{}", other.display());
    let mut moved = Chat::start(&home, "echo one");
    moved.between();
    let said = moved.calls("chat.move", json!({"env": env}));
    assert_eq!(said["result"], json!({"env": env}), "{said}");
    moved.say("wait");
    moved.hears("text");
    let (_chat, said) = rewinds(&home, json!({}));
    assert_eq!(said["result"], json!({}), "{said}");
    assert_eq!(std::fs::read_to_string(&file).unwrap(), "was");

    let (_chat, said) = rewinds(&home, json!({"env": env}));
    let why = "assistant is working here; stop it first";
    assert_eq!(refused(&said), (409, why.to_owned()));
}

/// REQ-DAEMON-032, REQ-HRNDRV-028: reopening the same local chat does not require a fork.
#[test]
fn req_daemon_032_a_chat_can_resume_without_copying_its_conversation() {
    let home = Home::new();
    home.installs("single", |text| text.replace(", \"fork\"", ""));
    resumes_twice(&home, "single");
}

/// REQ-DAEMON-032: a legacy Codex chat still keeps both sides of its fork.
#[test]
fn req_daemon_032_a_legacy_codex_chat_keeps_its_fork() {
    let home = Home::new();
    home.installs("codex", |text| text);
    let given = json!({"agent": "codex/m:high", "task": "echo one"});
    let mut first = Chat::with(&home, given);
    first.between();
    first.ends();
    let mut second = Chat::resume(&home, &first.chat, "recall");
    assert_eq!(second.between(), "echo one");
    second.ends();
    let events = home.written(&first.chat);
    let opened: Vec<_> = events.iter().filter(|e| e["event"] == "opened").collect();
    assert_eq!(opened.len(), 2);
    assert_eq!(opened[1]["parent"], opened[0]["session"]);
    assert_ne!(opened[1]["session"], opened[0]["session"]);
}

/// REQ-DAEMON-032, REQ-HRNDRV-028: Codex's paginated history needs its own thread.
#[test]
fn req_daemon_032_a_local_codex_chat_regains_its_thread() {
    let home = Home::new();
    home.installs("codex", |text| text);
    resumes_twice(&home, "codex");
}

fn resumes_twice(home: &Home, harness: &str) {
    let given = json!({"agent": format!("{harness}/m:high"), "task": "echo one"});
    let mut first = Chat::with(home, given);
    assert_eq!(first.between(), "one");
    first.ends();
    if harness == "codex" {
        let kept = home.record(&first.chat).join("sessions/codex");
        std::fs::write(kept.join("thread_history_1.sqlite"), []).unwrap();
    }

    let mut second = Chat::resume(home, &first.chat, "echo two");
    assert_eq!(second.between(), "two");
    second.ends();

    let mut third = Chat::resume(home, &first.chat, "recall");
    assert_eq!(third.between(), "echo one\necho two");
    third.ends();
    assert_eq!(count(&home.written(&first.chat), "opened"), 1);
}
