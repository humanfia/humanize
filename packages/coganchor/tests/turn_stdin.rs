//! `turns.stdin`, as `protocol/coganchor/openrpc.json` states it: answered `{}` once the program's
//! pipe took all of `data`, or the program has ended, with nothing else waiting for it. Each drives
//! a controller as a client does.

use std::path::{Path, PathBuf};
use std::time::Duration;

use coganchor::fence::Fence;
use serde_json::{Value, json};

#[path = "common/alone.rs"]
mod alone;
#[path = "common/session.rs"]
mod session;

use session::{Client, Machine, b64, fences, pid_in, runs, waits};

/// 2 MiB: more than any pipe holds.
const LOTS: usize = 2_097_152;

/// How long an answer that is not to come yet is looked out for.
const A_WHILE: Duration = Duration::from_millis(700);

/// How long one that is to come is given.
const SOON: Duration = Duration::from_secs(20);

/// Asks for `data`, and the end of the input with `eof`, to be handed to `turn`.
fn types(client: &mut Client, turn: &Value, data: &str, eof: bool) -> u64 {
    let params = json!({"turn": turn["turn"], "data": b64(data), "eof": eof});
    client.ask("turns.stdin", params)
}

/// Whether the call `id` is answered within `long`: with `{}` where it is.
fn answers(client: &mut Client, id: u64, long: Duration) -> bool {
    let is = |one: &Value| one.get("method").is_none() && one["id"] == id;
    let answered = client.hears(long, |heard| heard.iter().any(is));
    if let Some(said) = client.heard.iter().find(|one| is(one)) {
        assert_eq!(said["result"], json!({}), "{said}");
    }
    answered
}

/// A shell command that waits until there is a file at `at`, with what it runs meanwhile given
/// none of the shell's input: a cog has it read that for its command on the target.
fn until(at: &Path) -> String {
    format!(
        "while [ ! -e '{}' ]; do sleep .02 < /dev/null; done",
        at.display()
    )
}

/// Where the programs of `machine` write: a fence keeps them from the rest of its files.
fn work(machine: &Machine) -> PathBuf {
    let work = machine.root.join("work");
    std::fs::create_dir_all(&work).unwrap();
    work
}

/// Whether bubblewrap puts up a fence here: it does where `HMZ_BUBBLEWRAP_REQUIRED` is set.
fn bubblewrapped() -> bool {
    let said = std::process::Command::new(env!("CARGO_BIN_EXE_coganchor"))
        .args(["internal", "able", "--sandbox=bwrap"])
        .output();
    let said: Value = serde_json::from_slice(&said.unwrap().stdout).unwrap();
    let holds = cfg!(target_os = "linux") && said["fs"] == true;
    if !holds {
        assert!(
            std::env::var_os("HMZ_BUBBLEWRAP_REQUIRED").is_none(),
            "{said}"
        );
        eprintln!("skipped: bubblewrap puts up no fence here");
    }
    holds
}

/// `way`, with the program run on a target.
fn native(machine: &Machine, mut way: Value) -> Value {
    let there = machine.root.join("target");
    std::fs::create_dir_all(&there).unwrap();
    way["cog"] = json!({
        "target": format!("local:{}", there.display()), "workspace": there, "native": true,
    });
    way
}

/// The ways a program is run in -- on this machine, and, `native`, on a target, where the anchor
/// says what its pipe took (`ExecOut.taken`) -- each as the params of `turns.start` beside it.
fn ways(machine: &Machine) -> Vec<(&'static str, Value)> {
    let answered = machine.has("answered", "");
    let there = machine.root.join("there");
    std::fs::create_dir_all(&there).unwrap();
    let target = format!("local:{}", there.display());
    let mut ways = vec![
        ("plain", json!({})),
        (
            "supervised",
            json!({"cred": {"keep": [[answered, machine.root.join("answers")]]}}),
        ),
        (
            "beside a cog",
            json!({"cog": {"target": target, "workspace": there}}),
        ),
        ("native", native(machine, json!({}))),
    ];
    if fences() {
        // A device is one inside bubblewrap only where the fence grants it, as each drawn one does.
        let written = [&work(machine), Path::new("/dev/null")];
        let mut fence = json!({"fence": machine.fence(&written, &[])});
        ways.push(("fenced", fence.clone()));
        // One on a target is drawn there again, from its rules.
        let at = work(machine).to_str().unwrap().to_owned();
        let rules =
            [("/", "read"), (&at, "write")].map(|(at, how)| (at.to_owned(), how.to_owned()));
        let ruled = Fence::of(&rules, true, &at, &at, "", &[], &[], &[]).unwrap();
        let policy: Value = serde_json::from_str(&ruled.dumps()).unwrap();
        let drawn = json!({"fence": {"policy": policy}});
        ways.push(("native, fenced", native(machine, drawn)));
        // A turn on a target is not to name its backend.
        if bubblewrapped() {
            fence["fence"]["sandbox"] = json!("bwrap");
            ways.push(("bubblewrapped", fence));
        }
    }
    ways
}

/// Answered only once the program read it, all of it in order and its end after it, and what else
/// is asked meanwhile, of this turn or of another, is answered.
#[test]
fn what_a_program_does_not_read_is_not_answered_until_it_does() {
    let machine = Machine::new();
    let mut client = machine.client();
    for (which, way) in ways(&machine) {
        let [read, got] =
            ["read", "got"].map(|name| work(&machine).join(format!("{name} {which}")));
        let script = format!("echo up; {}; cat > '{}'", until(&read), got.display());
        let turn = client.turn(&machine, &script, way);
        client.wrote(&turn["sub"], "up\n");
        let pieces = ["a", "b", "c"].map(|one| one.repeat(LOTS));
        let first = types(&mut client, &turn, &pieces[0], false);
        assert!(!answers(&mut client, first, A_WHILE), "{which}");
        let second = types(&mut client, &turn, &pieces[1], false);
        let last = types(&mut client, &turn, &pieces[2], true);
        let other = client.ran(&machine, "echo other", json!({}));
        assert_eq!(other.text(), "other\n", "{which}");
        client.ok("turns.signal", json!({"turn": turn["turn"], "sig": 18}));
        client.ok("turns.hold", json!({"turn": turn["turn"], "held": true}));
        client.ok("turns.hold", json!({"turn": turn["turn"], "held": false}));
        for id in [first, second, last] {
            assert!(!answers(&mut client, id, Duration::ZERO), "{which}");
        }
        std::fs::write(&read, "").unwrap();
        for id in [first, second, last] {
            assert!(answers(&mut client, id, SOON), "{which}");
        }
        let said = client.ended(&turn["sub"]);
        assert_eq!(said.code(), 0, "{which}: {said:?}");
        assert!(
            std::fs::read_to_string(&got).unwrap() == pieces.concat(),
            "{which}"
        );
        // Ended, it takes nothing, and is not waited for.
        client.ok(
            "turns.stdin",
            json!({"turn": turn["turn"], "data": b64(&pieces[0])}),
        );
    }
}

/// What no pipe takes is never answered to a program that reads nothing, before it ends: of a
/// program here, and of a command on an edge, whose anchor says what its pipe took.
#[test]
fn what_a_program_never_reads_is_unanswered_until_it_ends() {
    let machine = Machine::new();
    let mut client = machine.client();
    for (which, way) in [
        ("plain", json!({})),
        ("native", native(&machine, json!({}))),
    ] {
        let turn = client.turn(&machine, "echo up; exec sleep 60", way);
        client.wrote(&turn["sub"], "up\n");
        let all = types(&mut client, &turn, &"x".repeat(4 * LOTS), false);
        assert!(
            !answers(&mut client, all, Duration::from_secs(3)),
            "{which}"
        );
        client.ok("turns.signal", json!({"turn": turn["turn"], "sig": 15}));
        assert!(answers(&mut client, all, SOON), "{which}");
        client.ended(&turn["sub"]);
    }
}

/// What a pipe holds is answered though the program never reads it, and so is an end alone.
#[test]
fn what_the_pipe_takes_is_answered_at_once() {
    let machine = Machine::new();
    let mut client = machine.client();
    for (which, way) in [
        ("plain", json!({})),
        ("native", native(&machine, json!({}))),
    ] {
        let turn = client.turn(&machine, "exec sleep 60", way);
        for (data, eof) in [("a few words\n", false), ("", false), ("", true)] {
            let id = types(&mut client, &turn, data, eof);
            assert!(answers(&mut client, id, SOON), "{which} {data:?} {eof}");
        }
        client.ok("turns.signal", json!({"turn": turn["turn"], "sig": 9}));
        client.ended(&turn["sub"]);
    }
}

/// So is it of a program whose output waits, nobody taking it.
#[test]
fn what_the_pipe_takes_is_answered_while_its_output_is_held() {
    let machine = Machine::new();
    let mut client = machine.client();
    for (which, way) in ways(&machine) {
        let [go, full] = ["go", "full"].map(|name| work(&machine).join(format!("{name} {which}")));
        let script = format!(
            "echo up; {}; printf '%0{LOTS}d\\n' 0; : > '{}'; wc -c",
            until(&go),
            full.display()
        );
        let turn = client.turn(&machine, &script, way);
        client.wrote(&turn["sub"], "up\n");
        client.ok("turns.hold", json!({"turn": turn["turn"], "held": true}));
        std::fs::write(&go, "").unwrap();
        // One on a target writes on: what it wrote waits on its way here.
        if which.starts_with("native") {
            assert!(waits(SOON, || full.exists()), "{which}");
        } else {
            assert!(!waits(A_WHILE, || full.exists()), "{which}");
        }
        let id = types(&mut client, &turn, "a few words\n", true);
        assert!(answers(&mut client, id, SOON), "{which}");
        client.ok("turns.hold", json!({"turn": turn["turn"], "held": false}));
        let said = client.ended(&turn["sub"]).text();
        assert!(said.trim_end().ends_with("12"), "{which}");
    }
}

/// The same of a terminal, which holds less than a pipe does.
#[test]
fn what_a_terminal_does_not_take_is_not_answered_until_it_does() {
    let machine = Machine::new();
    let mut client = machine.client();
    let [read, got] = ["read", "got"].map(|name| machine.root.join(name));
    let script = format!(
        "stty raw -echo; echo up; {}; head -c {LOTS} > '{}'; echo done",
        until(&read),
        got.display()
    );
    let turn = client.turn(&machine, &script, json!({"tty": true}));
    client.wrote(&turn["sub"], "up");
    let text = "0123456789abcde\n".repeat(LOTS / 16);
    let id = types(&mut client, &turn, &text, false);
    assert!(!answers(&mut client, id, A_WHILE));
    client.ok(
        "turns.resize",
        json!({"turn": turn["turn"], "rows": 30, "cols": 90}),
    );
    std::fs::write(&read, "").unwrap();
    assert!(answers(&mut client, id, SOON * 3));
    client.wrote(&turn["sub"], "done");
    client.ended(&turn["sub"]);
    assert!(std::fs::read_to_string(&got).unwrap() == text);
}

/// A program that closed its input and goes on is waited for no longer, in a bubblewrap fence
/// either, whose own processes hold none of that input (`internal fence --relay --input`).
#[test]
fn input_a_program_closed_is_answered() {
    let machine = Machine::new();
    let mut client = machine.client();
    for (which, way) in ways(&machine) {
        let read = machine.root.join(format!("close {which}"));
        let script = format!(
            "echo up; {}; exec </dev/null; echo closed; exec sleep 60",
            until(&read)
        );
        let turn = client.turn(&machine, &script, way);
        if which == "bubblewrapped" {
            assert_eq!(turn["backend"], "bwrap", "{turn}");
        }
        client.wrote(&turn["sub"], "up\n");
        let waiting = types(&mut client, &turn, &"x".repeat(LOTS), false);
        assert!(!answers(&mut client, waiting, A_WHILE), "{which}");
        std::fs::write(&read, "").unwrap();
        client.wrote(&turn["sub"], "closed\n");
        assert!(answers(&mut client, waiting, SOON), "{which}");
        let after = types(&mut client, &turn, &"x".repeat(LOTS), true);
        assert!(answers(&mut client, after, SOON), "{which}");
        client.ok("turns.signal", json!({"turn": turn["turn"], "sig": 9}));
        let ended = client.ended(&turn["sub"]);
        assert!(ended.text().ends_with("closed\n"), "{which}: {ended:?}");
    }
}

/// A program that ends without reading its input is waited for no longer, though what it started
/// holds that input still; nor is one that `turns.signal` ends.
#[test]
fn input_of_a_program_that_ended_is_answered() {
    let machine = Machine::new();
    let mut client = machine.client();
    for signalled in [false, true] {
        let [end, pid] =
            ["end", "pid"].map(|name| machine.root.join(format!("{name} {signalled}")));
        // Deaf, and in a session of its own: a turn's end does not end it.
        let script = format!(
            "exec 3<&0; python3 -c 'import os, signal, time; os.setsid(); \
             open(\"{0}.t\", \"w\").write(str(os.getpid())); os.rename(\"{0}.t\", \"{0}\"); \
             time.sleep(60)' <&3 >/dev/null 2>&1 & exec 3<&-; echo up; {1}",
            pid.display(),
            until(&end)
        );
        let turn = client.turn(&machine, &script, json!({}));
        client.wrote(&turn["sub"], "up\n");
        let left = pid_in(&pid);
        let waiting = types(&mut client, &turn, &"x".repeat(LOTS), false);
        let another = types(&mut client, &turn, "", true);
        assert!(!answers(&mut client, waiting, A_WHILE));
        assert!(!answers(&mut client, another, Duration::ZERO));
        if signalled {
            client.ok("turns.signal", json!({"turn": turn["turn"], "sig": 15}));
        } else {
            std::fs::write(&end, "").unwrap();
        }
        assert!(answers(&mut client, waiting, SOON), "{signalled}");
        assert!(answers(&mut client, another, SOON), "{signalled}");
        client.ended(&turn["sub"]);
        assert!(runs(left), "{signalled}");
        let _ = nix::sys::signal::kill(
            nix::unistd::Pid::from_raw(left),
            nix::sys::signal::Signal::SIGKILL,
        );
    }
}

/// Nor is one on a target.
#[test]
fn input_of_a_native_program_that_ended_is_answered() {
    let machine = Machine::new();
    let mut client = machine.client();
    for signalled in [false, true] {
        let end = machine.root.join(format!("end {signalled}"));
        let script = format!("echo up; {}", until(&end));
        let turn = client.turn(&machine, &script, native(&machine, json!({})));
        client.wrote(&turn["sub"], "up\n");
        let waiting = types(&mut client, &turn, &"x".repeat(LOTS), false);
        let another = types(&mut client, &turn, "", true);
        assert!(!answers(&mut client, waiting, A_WHILE));
        assert!(!answers(&mut client, another, Duration::ZERO));
        if signalled {
            client.ok("turns.signal", json!({"turn": turn["turn"], "sig": 15}));
        } else {
            std::fs::write(&end, "").unwrap();
        }
        assert!(answers(&mut client, waiting, SOON), "{signalled}");
        assert!(answers(&mut client, another, SOON), "{signalled}");
        client.ended(&turn["sub"]);
    }
}

/// Nor is one there that ended while what it started holds its input and its output still, so that
/// the turn goes on.
#[test]
fn input_of_a_native_program_that_ended_is_answered_though_its_turn_goes_on() {
    let machine = Machine::new();
    let mut client = machine.client();
    let end = machine.root.join("end");
    let script = format!(
        "exec 3<&0; sleep 60 <&3 & exec 3<&-; echo up; {}",
        until(&end)
    );
    let turn = client.turn(&machine, &script, native(&machine, json!({})));
    client.wrote(&turn["sub"], "up\n");
    let waiting = types(&mut client, &turn, &"x".repeat(LOTS), false);
    let another = types(&mut client, &turn, &"x".repeat(LOTS), true);
    assert!(!answers(&mut client, waiting, A_WHILE));
    std::fs::write(&end, "").unwrap();
    assert!(answers(&mut client, waiting, SOON));
    assert!(answers(&mut client, another, SOON));
    client.ok("turns.signal", json!({"turn": turn["turn"], "sig": 9}));
    client.ended(&turn["sub"]);
}

/// A turn that is held takes its input, and one that waits for its input is held.
#[test]
fn a_held_turn_takes_its_input() {
    let machine = Machine::new();
    let mut client = machine.client();
    let read = machine.root.join("read");
    let script = format!("echo up; {}; wc -c", until(&read));
    let turn = client.turn(&machine, &script, json!({}));
    client.wrote(&turn["sub"], "up\n");
    let id = types(&mut client, &turn, &"x".repeat(LOTS), true);
    assert!(!answers(&mut client, id, A_WHILE));
    client.ok("turns.hold", json!({"turn": turn["turn"], "held": true}));
    std::fs::write(&read, "").unwrap();
    assert!(answers(&mut client, id, SOON));
    client.ok("turns.hold", json!({"turn": turn["turn"], "held": false}));
    let said = client.ended(&turn["sub"]).text();
    assert_eq!(said.split_whitespace().last(), Some("2097152"), "{said:?}");
}

/// A session that ends while its turn does not read its input ends the turn, and leaves the turns
/// of others as they were.
#[test]
fn a_session_that_ends_leaves_no_input_waiting() {
    let machine = Machine::new();
    let mut other = machine.client();
    let beside = other.turn(&machine, "echo up; cat", json!({}));
    other.wrote(&beside["sub"], "up\n");
    let mut client = machine.client();
    let pid: PathBuf = machine.root.join("pid");
    let script = format!("echo $$ > '{}'; echo up; exec sleep 60", pid.display());
    let turn = client.turn(&machine, &script, json!({}));
    client.wrote(&turn["sub"], "up\n");
    let program = pid_in(&pid);
    let id = types(&mut client, &turn, &"x".repeat(LOTS), false);
    assert!(!answers(&mut client, id, A_WHILE));
    drop(client);
    assert!(waits(SOON, || !runs(program)));
    let id = types(&mut other, &beside, "on\n", true);
    assert!(answers(&mut other, id, SOON));
    assert_eq!(other.ended(&beside["sub"]).text(), "up\non\n");
}
