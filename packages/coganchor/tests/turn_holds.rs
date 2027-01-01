//! Turns held and ended whole, and flows stopped, as `protocol/coganchor/` states them. Each
//! drives a controller as a client does.

use std::path::Path;
use std::time::{Duration, Instant};

use serde_json::{Value, json};

#[path = "common/alone.rs"]
mod alone;
#[path = "common/session.rs"]
mod session;

use session::{Client, Machine, b64, output, pid_in, runs, waits};

/// 8 MiB: more than any pipe holds.
const LOTS: usize = 8_388_608;

/// A shell command that writes its pid to `at` and goes on in a session of its own, deaf to
/// `SIGTERM`, with its standard streams closed unless `holds`.
fn apart(at: &Path, holds: bool) -> String {
    let closed = if holds {
        ""
    } else {
        "</dev/null >/dev/null 2>&1"
    };
    format!(
        "python3 -c 'import os, signal, time; os.setsid(); \
         signal.signal(signal.SIGTERM, signal.SIG_IGN); \
         open(\"{0}.t\", \"w\").write(str(os.getpid())); os.rename(\"{0}.t\", \"{0}\"); \
         time.sleep(60)' {closed} &",
        at.display()
    )
}

/// The same in a process group of its own, in the session it is started in.
fn beside(at: &Path) -> String {
    apart(at, false).replace("os.setsid()", "os.setpgid(0, 0)")
}

fn outputs(heard: &[Value], sub: &Value) -> usize {
    let of = |one: &&Value| one["params"]["sub"] == *sub && one["method"] == "turns.output";
    heard.iter().filter(of).count()
}

/// A held turn says nothing more, another of its cog does; held twice is held
/// once.
#[test]
fn a_held_turn_says_nothing() {
    let machine = Machine::new();
    let mut client = machine.client();
    // Again and again, but no faster than an unoptimized build tells it.
    let script = format!("while :; do {} sleep .001; done", "echo y; ".repeat(8));
    let turn = client.turn(&machine, &script, json!({}));
    client.wrote(&turn["sub"], "y\n");
    let hold = |held: bool| json!({"turn": turn["turn"], "held": held});
    for _ in 0..20 {
        assert_eq!(client.ok("turns.hold", hold(true)), json!({}));
        let before = outputs(&client.heard, &turn["sub"]);
        client.hears(Duration::from_millis(30), |_| false);
        assert_eq!(outputs(&client.heard, &turn["sub"]), before);
        client.ok("turns.hold", hold(false));
        client.hears(Duration::from_secs(20), |heard| {
            outputs(heard, &turn["sub"]) > before
        });
        assert!(outputs(&client.heard, &turn["sub"]) > before);
        client.heard.clear();
    }
    client.ok("turns.hold", hold(true));
    client.ok("turns.hold", hold(true));
    client.heard.clear();
    assert_eq!(
        client.ran(&machine, "echo other", json!({})).text(),
        "other\n"
    );
    assert_eq!(outputs(&client.heard, &turn["sub"]), 0);
    client.ok("turns.hold", hold(false));
    client.wrote(&turn["sub"], "y\n");
    let refused = client.refused("turns.hold", json!({"turn": "turn-none", "held": true}));
    assert_eq!(refused, (404, "There is no turn turn-none.".into()));
    for wrong in [
        json!({"turn": turn["turn"]}),
        json!({"turn": turn["turn"], "held": "yes"}),
        json!({"held": true}),
        json!({"turn": turn["turn"], "held": true, "more": 1}),
    ] {
        assert_eq!(client.refused("turns.hold", wrong).0, -32602);
    }
    client.ok("turns.signal", json!({"turn": turn["turn"], "sig": 9}));
    client.ended(&turn["sub"]);
    // Answered whether or not the program still runs.
    assert_eq!(client.ok("turns.hold", hold(true)), json!({}));
}

/// A held turn's program waits once its pipe is full, is
/// still written to, and nothing it wrote is lost.
#[test]
fn a_held_turns_program_waits_and_loses_nothing() {
    let machine = Machine::new();
    let mut client = machine.client();
    let done = machine.root.join("done");
    let script = format!(
        "read x; echo \"$x\" > '{0}.read'; python3 -c 'import sys; \
         sys.stdout.buffer.write(bytes(range(256)) * {1})'; touch '{0}'",
        done.display(),
        LOTS / 256
    );
    let turn = client.turn(&machine, &script, json!({}));
    client.ok("turns.hold", json!({"turn": turn["turn"], "held": true}));
    client.ok(
        "turns.stdin",
        json!({"turn": turn["turn"], "data": b64("said\n")}),
    );
    let read = machine.root.join("done.read");
    assert!(waits(Duration::from_secs(20), || {
        std::fs::read_to_string(&read).is_ok_and(|said| said == "said\n")
    }));
    client.hears(Duration::from_secs(2), |_| false);
    assert!(!done.exists());
    assert_eq!(outputs(&client.heard, &turn["sub"]), 0);
    client.ok("turns.hold", json!({"turn": turn["turn"], "held": false}));
    let said = client.ended(&turn["sub"]);
    assert_eq!(said.code(), 0);
    assert_eq!(said.out.len(), LOTS);
    assert!(
        said.out
            .chunks(256)
            .all(|one| one.iter().copied().eq(0..=255))
    );
    assert!(done.exists());
}

/// The same on a terminal.
#[test]
fn a_turn_on_a_terminal_is_held_too() {
    let machine = Machine::new();
    let mut client = machine.client();
    let done = machine.root.join("done");
    let script = format!("read x; seq 1 20000; touch '{}'", done.display());
    let turn = client.turn(&machine, &script, json!({"tty": true}));
    client.ok("turns.hold", json!({"turn": turn["turn"], "held": true}));
    client.ok(
        "turns.stdin",
        json!({"turn": turn["turn"], "data": b64("\n")}),
    );
    client.hears(Duration::from_secs(2), |_| false);
    assert!(!done.exists());
    client.ok("turns.hold", json!({"turn": turn["turn"], "held": false}));
    let said = client.ended(&turn["sub"]).text().replace('\r', "");
    let numbers: Vec<&str> = said.lines().filter(|one| !one.is_empty()).collect();
    assert_eq!(numbers.len(), 20000);
    assert_eq!(numbers.last(), Some(&"20000"));
}

/// The end of a held turn waits, however long, for it to be let go.
#[test]
fn the_end_of_a_held_turn_waits() {
    let machine = Machine::new();
    let mut client = machine.client();
    let go = machine.root.join("go");
    let script = format!(
        "while ! test -e '{}'; do sleep .05; done; echo last; exit 3",
        go.display()
    );
    let turn = client.turn(&machine, &script, json!({}));
    client.ok("turns.hold", json!({"turn": turn["turn"], "held": true}));
    std::fs::write(&go, "").unwrap();
    // Past the 5 seconds the output of a program that ended is waited for.
    let of = |heard: &[Value]| heard.iter().any(|one| one["params"]["sub"] == turn["sub"]);
    assert!(
        !client.hears(Duration::from_secs(7), of),
        "{:?}",
        client.heard
    );
    client.ok("turns.hold", json!({"turn": turn["turn"], "held": false}));
    let said = client.ended(&turn["sub"]);
    assert_eq!((said.text().as_str(), said.code()), ("last\n", 3));
}

/// A client that is slow to read is not one that does not: what its turns write meanwhile waits in
/// them, more in all than may wait for a client, and none of it is lost, nor its session closed.
#[test]
fn turns_that_write_faster_than_their_client_reads_wait() {
    let machine = Machine::new();
    let mut client = machine.client();
    let quiet = client.turn(&machine, "read x; echo \"$x\"", json!({}));
    let wrote = |nth: usize| machine.root.join(format!("wrote{nth}"));
    // More than half of what may wait for a client each, as the lines of a session.
    let turns = [0, 1, 2].map(|nth| {
        let script = format!(
            "head -c {} /dev/zero | tr '\\0' {nth}; touch '{}'; exit {nth}",
            LOTS * 4,
            wrote(nth).display()
        );
        client.turn(&machine, &script, json!({}))
    });
    std::thread::sleep(Duration::from_secs(4));
    assert!((0..3).all(|nth| !wrote(nth).exists()));
    client.ok(
        "turns.stdin",
        json!({"turn": quiet["turn"], "data": b64("said\n")}),
    );
    for (nth, turn) in turns.iter().enumerate() {
        let said = client.ended(&turn["sub"]);
        assert_eq!((said.code(), said.out.len()), (nth as i64, LOTS * 4));
        assert!(said.out.iter().all(|one| *one == b'0' + nth as u8));
    }
    assert_eq!(client.ended(&quiet["sub"]).text(), "said\n");
}

/// The end of a turn is told though what its program left behind writes on, and however often the
/// turn is held and let go meanwhile.
#[test]
fn what_a_program_leaves_writing_does_not_keep_its_end() {
    let machine = Machine::new();
    let mut client = machine.client();
    let left = machine.root.join("left");
    let writes = "[(print(\"y\", flush=True), time.sleep(.01)) for _ in range(6000)]";
    let script = format!(
        "{} while ! test -e '{}'; do sleep .02; done; exit 3",
        apart(&left, true).replace("time.sleep(60)", writes),
        left.display()
    );
    let turn = client.turn(&machine, &script, json!({}));
    let pid = nix::unistd::Pid::from_raw(pid_in(&left));
    let ended = |heard: &[Value]| heard.iter().any(|one| one["method"] == "turns.exited");
    let began = Instant::now();
    while !ended(&client.heard) && began.elapsed() < Duration::from_secs(30) {
        for held in [true, false] {
            client.ok("turns.hold", json!({"turn": turn["turn"], "held": held}));
            client.hears(Duration::from_millis(200), ended);
        }
    }
    let _ = nix::sys::signal::kill(pid, nix::sys::signal::SIGKILL);
    assert!(ended(&client.heard), "its end was never told");
    assert_eq!(client.ended(&turn["sub"]).code(), 3);
}

/// A held turn ends with its session as any does, and with
/// it every process of it, whatever signals it heeds.
#[test]
fn a_session_that_closes_ends_every_process_of_its_turns() {
    let machine = Machine::new();
    for held in [false, true] {
        let mut client = machine.client();
        let [root, child] =
            ["root", "child"].map(|name| machine.root.join(format!("{name}{held}")));
        let script = format!(
            "trap '' TERM; echo $$ > '{}'; {} while :; do echo y; done",
            root.display(),
            apart(&child, false)
        );
        let turn = client.turn(&machine, &script, json!({}));
        client.wrote(&turn["sub"], "y");
        let pids = [pid_in(&root), pid_in(&child)];
        if held {
            client.ok("turns.hold", json!({"turn": turn["turn"], "held": true}));
        }
        assert!(pids.into_iter().all(runs));
        drop(client);
        let gone = || pids.iter().all(|pid| !runs(*pid));
        assert!(waits(Duration::from_secs(5), gone), "{held}: {pids:?}");
    }
}

/// `tree` reaches a child in a session of its own; without it, none does.
#[test]
fn a_signal_to_the_tree_reaches_another_session() {
    let machine = Machine::new();
    let mut client = machine.client();
    let [child, heard] = ["child", "heard"].map(|name| machine.root.join(name));
    let script =
        format!("{} trap 'echo usr1' USR1; echo up; while :; do sleep .05; done",
        apart(&child, false).replace(
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)",
            &format!(
                "signal.signal(signal.SIGUSR1, lambda *_: open(\"{}\", \"a\").write(\"x\"))",
                heard.display()
            ),
        ).replace("time.sleep(60)", "[time.sleep(.05) for _ in range(1200)]"));
    let turn = client.turn(&machine, &script, json!({}));
    client.wrote(&turn["sub"], "up");
    let pid = pid_in(&child);
    let usr1 = nix::libc::SIGUSR1;
    client.ok("turns.signal", json!({"turn": turn["turn"], "sig": usr1}));
    client.wrote(&turn["sub"], "usr1");
    assert!(!heard.exists());
    client.ok(
        "turns.signal",
        json!({"turn": turn["turn"], "sig": usr1, "tree": true}),
    );
    assert!(waits(Duration::from_secs(10), || heard.exists()));
    assert!(client.hears(Duration::from_secs(10), |all| {
        output(all, &turn["sub"]).matches("usr1").count() == 2
    }));
    client.ok(
        "turns.signal",
        json!({"turn": turn["turn"], "sig": 9, "tree": true}),
    );
    assert_eq!(client.ended(&turn["sub"]).exited["signal"], 9);
    assert!(waits(Duration::from_secs(5), || !runs(pid)));
    assert_eq!(std::fs::read_to_string(&heard).unwrap(), "x");
}

/// A process whose parent is gone is still the turn's by its `HMZ_CALLBACK`.
#[test]
fn an_orphan_is_told_by_its_callback() {
    let machine = Machine::new();
    let mut client = machine.client();
    let handle = client.ok("callbacks.open", json!({}))["callbacks"].clone();
    let child = machine.root.join("child");
    let mut other = machine.client();
    let theirs = machine.root.join("theirs");
    // Another turn's, which is not this one's to signal.
    let kept = other.turn(
        &machine,
        &format!("{} echo up; read x", apart(&theirs, false)),
        json!({}),
    );
    other.wrote(&kept["sub"], "up");
    let script = format!("( {} ); echo up; read x", apart(&child, false));
    let turn = client.turn(&machine, &script, json!({"callbacks": handle}));
    client.wrote(&turn["sub"], "up");
    let pid = pid_in(&child);
    client.ok(
        "turns.signal",
        json!({"turn": turn["turn"], "sig": 9, "tree": true}),
    );
    client.ended(&turn["sub"]);
    assert!(waits(Duration::from_secs(5), || !runs(pid)));
    assert!(runs(pid_in(&theirs)));
}

/// A callback that fits a line of the machine its turn runs on, and no line to the client, is
/// refused to the program that made it: its connection closes, and the session goes on.
#[test]
fn a_callback_too_long_for_the_client_is_refused() {
    let machine = Machine::new();
    let mut client = machine.client();
    let handle = client.ok("callbacks.open", json!({}))["callbacks"].clone();
    let script = "exec python3 -u -c '
from subprocess import PIPE, Popen
tools = Popen([\"coganchor\", \"internal\", \"tools\"], stdin=PIPE, stdout=PIPE)
tools.stdin.write(b\"how long\\n\")
tools.stdin.flush()
long = int(tools.stdout.readline())
tools.stdin.write(b\"x\" * long + b\"\\n\")
tools.stdin.flush()
print(tools.stdout.read(), tools.wait())
'";
    let turn = client.turn(&machine, script, json!({"callbacks": handle}));
    let called = |one: &Value| one["method"] == "callbacks.call";
    assert!(client.hears(Duration::from_secs(60), |heard| heard.iter().any(called)));
    let at = client.heard.iter().position(called).unwrap();
    let asked = client.heard.remove(at);
    assert_eq!(asked["params"]["line"], "how long");
    // As much as makes this same call a little longer than a line.
    let beside = asked.to_string().len() - "how long".len();
    let long = coganchor::controller::server::MAX_LINE - beside + 2;
    client.answers(&asked["id"], json!({"line": long.to_string()}));
    let ended = |one: &Value| one["method"] == "turns.exited";
    client.hears(Duration::from_secs(60), |heard| {
        heard.iter().any(|one| called(one) || ended(one))
    });
    assert!(!client.heard.iter().any(called), "it was called for");
    let said = client.ended(&turn["sub"]);
    assert_eq!((said.text().as_str(), said.code()), ("b'' 0\n", 0));
    client.ok("callbacks.close", json!({"callbacks": handle}));
}

/// What a turn's program starts that serves every program of the user is no
/// process of the turn.
#[test]
fn a_shared_controller_is_no_turns() {
    let machine = Machine::new();
    let mut client = machine.client();
    let handle = client.ok("callbacks.open", json!({}))["callbacks"].clone();
    let at = machine.root.join("other");
    let script = format!(
        "[ -n \"$HMZ_CALLBACK\" ] || echo none; mkdir -m 700 '{at}'; \
         '{program}' controller --idle 10 --socket '{at}/c.sock' --record '{at}/c.json' \
         </dev/null; echo up; read x",
        at = at.display(),
        program = env!("CARGO_BIN_EXE_coganchor"),
    );
    let turn = client.turn(&machine, &script, json!({"callbacks": handle}));
    client.wrote(&turn["sub"], "up");
    let record: Value = serde_json::from_slice(&std::fs::read(at.join("c.json")).unwrap()).unwrap();
    let pid = i32::try_from(record["pid"].as_i64().unwrap()).unwrap();
    client.ok(
        "turns.signal",
        json!({"turn": turn["turn"], "sig": 9, "tree": true}),
    );
    let said = client.ended(&turn["sub"]);
    assert_eq!(said.text(), format!("listening {pid}\nup\n"));
    assert!(runs(pid));
    // It ends by itself, for nobody uses it.
    assert!(waits(Duration::from_secs(30), || !runs(pid)));
}

// ---------------------------------------------------------------------------
// Flows
// ---------------------------------------------------------------------------

/// Starts a flow worker here that runs `script`, held to no fence.
fn flow(client: &mut Client, machine: &Machine, script: &str) -> Value {
    let handle = client.ok("callbacks.open", json!({}))["callbacks"].clone();
    client.ok(
        "flows.start",
        json!({
            "target": "local", "argv": ["/bin/sh", "-c", script], "cwd": machine.root,
            "env": machine.env(), "fence": {}, "callbacks": handle,
        }),
    )
}

/// Everything said of `sub`, by its method, and the answer to `id`, in the order heard.
fn order(client: &mut Client, sub: &Value, id: u64) -> Vec<String> {
    let answered = |heard: &[Value]| heard.iter().any(|one| one["id"] == id);
    assert!(client.hears(Duration::from_secs(20), answered));
    client.hears(Duration::from_millis(300), |_| false);
    let mine = |one: &&Value| one["id"] == id || one["params"]["sub"] == *sub;
    let said = |one: &Value| one["method"].as_str().unwrap_or("answer").to_owned();
    client.heard.iter().filter(mine).map(said).collect()
}

/// A worker on this machine, with exactly the environment it is given.
#[test]
fn a_flow_worker_runs_here_with_the_environment_it_is_given() {
    let machine = Machine::new();
    let mut client = machine.client();
    let script = "tr '\\0' '\\n' < /proc/self/environ 2>/dev/null || env";
    let started = flow(&mut client, &machine, script);
    let said = client.ended(&started["sub"]).text();
    let mut names: Vec<&str> = said
        .lines()
        .filter_map(|one| one.split_once('='))
        .map(|(name, _)| name)
        .collect();
    names.retain(|name| !["_", "PWD", "SHLVL", "OLDPWD"].contains(name));
    names.sort_unstable();
    // Names alone, never values, in what a failure says.
    assert_eq!(names, ["HMZ_FLOW_CALLBACK", "HOME", "PATH", "TMPDIR"]);
}

/// A stopped flow's worker and what it started in its
/// session are gone, and all of its output and its end told, as the call is answered.
#[test]
fn a_stopped_flow_is_over_as_the_call_is_answered() {
    let machine = Machine::new();
    let mut client = machine.client();
    let [root, group, session] = ["root", "group", "session"].map(|name| machine.root.join(name));
    let script = format!(
        "trap '' TERM; echo $$ > '{}'; {} {} while ! test -e '{}'; do sleep .02; done; \
         echo up; echo last; while :; do sleep 60; done",
        root.display(),
        beside(&group),
        apart(&session, false),
        session.display(),
    );
    let started = flow(&mut client, &machine, &script);
    client.wrote(&started["sub"], "last");
    let [root, group, session] = [&root, &group, &session].map(|at| pid_in(at));
    assert!([root, group, session].into_iter().all(runs));
    let id = client.ask("flows.stop", json!({"flow": started["flow"]}));
    let order = order(&mut client, &started["sub"], id);
    assert!(!runs(root) && !runs(group));
    assert!(
        runs(session),
        "a program in a session of its own was killed"
    );
    let _ = nix::sys::signal::kill(
        nix::unistd::Pid::from_raw(session),
        nix::sys::signal::SIGKILL,
    );
    assert_eq!(
        &order[order.len() - 2..],
        ["flows.exited", "answer"],
        "{order:?}"
    );
    assert_eq!(order.iter().filter(|one| *one == "flows.exited").count(), 1);
    assert_eq!(client.answer(id)["result"], json!({}));
    // Stopped once it was over.
    let refused = client.refused("flows.stop", json!({"flow": started["flow"]}));
    assert_eq!(refused.0, 404);
}

/// What a worker wrote as it is stopped is all told, before its end.
#[test]
fn a_last_line_comes_before_the_end() {
    let machine = Machine::new();
    let mut client = machine.client();
    for _ in 0..10 {
        let mark = machine.root.join("mark");
        let _ = std::fs::remove_file(&mark);
        let script = format!("echo last; touch '{}'; exec sleep 60", mark.display());
        let started = flow(&mut client, &machine, &script);
        assert!(waits(Duration::from_secs(20), || mark.exists()));
        let id = client.ask("flows.stop", json!({"flow": started["flow"]}));
        let methods = order(&mut client, &started["sub"], id);
        let told: Vec<&str> = methods
            .iter()
            .map(String::as_str)
            .filter(|one| *one != "flows.fenced")
            .collect();
        assert_eq!(told, ["flows.output", "flows.exited", "answer"]);
        assert_eq!(client.ended(&started["sub"]).text(), "last\n");
        client.heard.clear();
    }
    // One that had ended by itself is no flow any more.
    let started = flow(&mut client, &machine, "exit 4");
    assert_eq!(client.ended(&started["sub"]).code(), 4);
    assert_eq!(
        client
            .refused("flows.stop", json!({"flow": started["flow"]}))
            .0,
        404
    );
}

/// A worker that does not go is told of 5 seconds after it was killed. No
/// signal ends one that waits for its tracer as it exits.
#[cfg(target_os = "linux")]
#[test]
fn a_worker_that_does_not_go_is_told_of() {
    use nix::sys::ptrace;
    use nix::unistd::Pid;

    let machine = Machine::new();
    let mut client = machine.client();
    let up = machine.root.join("up");
    // PR_SET_PTRACER, PR_SET_PTRACER_ANY: this test is no process above it.
    let script = format!(
        "exec python3 -c 'import ctypes, os, time; \
         ctypes.CDLL(None).prctl(0x59616d61, ctypes.c_ulong(-1), 0, 0, 0); \
         open(\"{0}.t\", \"w\").write(str(os.getpid())); os.rename(\"{0}.t\", \"{0}\"); time.sleep(60)'",
        up.display()
    );
    let started = flow(&mut client, &machine, &script);
    let worker = Pid::from_raw(pid_in(&up));
    let tracing = ptrace::seize(worker, ptrace::Options::PTRACE_O_TRACEEXIT);
    if let Err(why) = tracing {
        eprintln!("skipped: nothing here may be traced: {why}");
        return;
    }
    let began = Instant::now();
    let said = client.call("flows.stop", json!({"flow": started["flow"]}));
    let took = began.elapsed();
    assert_eq!(said["result"], json!({"left": 1}), "{said}");
    assert!(
        (Duration::from_secs(4)..Duration::from_secs(6)).contains(&took),
        "{took:?}"
    );
    let exited = |one: &Value| one["method"] == "flows.exited";
    assert!(client.heard.iter().any(exited), "{:?}", client.heard);
    let _ = ptrace::cont(worker, None);
}

/// A worker that ends is told of at once, whatever holds its output open.
#[test]
fn what_a_worker_leaves_does_not_keep_its_end() {
    let machine = Machine::new();
    let mut client = machine.client();
    let left = machine.root.join("left");
    let script = format!(
        "{} while ! test -e '{}'; do sleep .02; done; seq 1 5000; echo last; date > ended",
        apart(&left, true),
        left.display()
    );
    let started = flow(&mut client, &machine, &script);
    let ended = machine.root.join("ended");
    assert!(waits(Duration::from_secs(20), || ended.exists()));
    let began = Instant::now();
    let said = client.ended(&started["sub"]);
    assert!(
        began.elapsed() < Duration::from_secs(2),
        "{:?}",
        began.elapsed()
    );
    assert_eq!(said.code(), 0);
    assert!(said.text().ends_with("5000\nlast\n"), "{said:?}");
    assert_eq!(said.text().lines().count(), 5001);
    let left = nix::unistd::Pid::from_raw(pid_in(&left));
    let _ = nix::sys::signal::kill(left, nix::sys::signal::SIGKILL);
}

/// REQ-COGANCHOR-033: a session that goes takes its flows with it.
#[test]
fn req_coganchor_033_a_flow_goes_with_its_session() {
    let machine = Machine::new();
    let mut client = machine.client();
    let [root, group] = ["root", "group"].map(|name| machine.root.join(name));
    let script = format!(
        "trap '' TERM; echo $$ > '{}'; {} while :; do sleep 60; done",
        root.display(),
        beside(&group)
    );
    flow(&mut client, &machine, &script);
    let pids = [pid_in(&root), pid_in(&group)];
    assert!(pids.into_iter().all(runs));
    // As a client that is killed: its end of the socket closes, and it says nothing.
    drop(client);
    let gone = || pids.iter().all(|pid| !runs(*pid));
    assert!(waits(Duration::from_secs(6), gone), "{pids:?}");
}

/// What Humanize keeps where the controller's own environment names it is out of reach of a turn
/// that is fenced, whatever that turn's environment names: of one with a cog to itself, and of one
/// of the shared cog.
#[test]
fn a_fence_keeps_out_the_stores_of_the_controller_whatever_the_turn_says() {
    let machine = Machine::new();
    let mut client = machine.client();
    let kept = [
        ".local/share/hmz/secrets.json",
        ".config/hmz/settings.toml",
        ".cache/hmz/kept",
    ];
    for one in kept {
        let at = machine.user.join(one);
        std::fs::create_dir_all(at.parent().unwrap()).unwrap();
        std::fs::write(at, "kept").unwrap();
    }
    let elsewhere = machine.root.join("elsewhere");
    std::fs::create_dir(&elsewhere).unwrap();
    std::fs::write(machine.user.join("free"), "free\n").unwrap();
    let all = kept.map(|one| format!("'{}/{one}'", machine.user.display()));
    let script = format!(
        "cat {} 2>/dev/null; cat '{}/free'",
        all.join(" "),
        machine.user.display()
    );
    for name in [
        "",
        "HOME",
        "XDG_DATA_HOME",
        "XDG_CONFIG_HOME",
        "XDG_CACHE_HOME",
    ] {
        let mut env = machine.env();
        env[name] = json!(elsewhere);
        env.as_object_mut().unwrap().remove("");
        for home in [Value::Null, session::home(json!({}))] {
            let more = json!({"env": env, "fence": machine.fence(&[], &[]), "home": home});
            let said = client.ran(&machine, &script, more);
            assert_eq!(said.text(), "free\n", "{name}: {said:?}");
        }
    }
}
