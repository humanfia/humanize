//! What becomes of a command a cog's agent runs, which runs on the target, once the process that
//! stands in for it here is killed: it is killed there, as it would have been here.
//! `protocol/coganchor/node.proto` has the command killed through `ExecIn.signal`.
#![cfg(target_os = "linux")]

use std::path::PathBuf;
use std::time::{Duration, Instant};

use serde_json::{Value, json};

#[path = "common/alone.rs"]
mod alone;
#[path = "common/session.rs"]
mod session;

use session::{Client, Machine, b64, pid_in, runs, waits};

/// How long a command that was killed, or its turn, is given to go. No turn that waits for its
/// command's output instead ends within it, nor does a command left running (a minute).
const SOON: Duration = Duration::from_secs(4);

/// A command for the target: it says its own pid in the file it is given, and stays for a minute.
const STAYS: &str = "sh -c 'echo $$ > \"$0.t\"; mv \"$0.t\" \"$0\"; exec sleep 60'";

/// A turn of a shell beside a cog that runs `script`, given where [`STAYS`] says its pid.
fn beside(client: &mut Client, machine: &Machine, script: &str) -> (Value, PathBuf) {
    let there = machine.root.join("there");
    std::fs::create_dir_all(&there).unwrap();
    let said = there.join("pid");
    let _ = std::fs::remove_file(&said);
    let cog = json!({"target": format!("local:{}", there.display()), "workspace": there});
    let script = script.replace("STAYS", &format!("{STAYS} '{}'", said.display()));
    let turn = client.turn(machine, &script, json!({"cog": cog}));
    (turn, said)
}

/// A turn that is killed while its command runs on the target ends at once, and so does the
/// command.
#[test]
fn a_killed_turn_takes_its_command_along() {
    let machine = Machine::new();
    let mut client = machine.client();
    for script in ["exec STAYS", "STAYS; echo no"] {
        for tree in [false, true] {
            let (turn, said) = beside(&mut client, &machine, script);
            let command = pid_in(&said);
            assert!(runs(command), "{script}");
            let killed = Instant::now();
            let signal = json!({"turn": turn["turn"], "sig": 9, "tree": tree});
            client.ok("turns.signal", signal);
            let ended = client.ended(&turn["sub"]);
            let took = killed.elapsed();
            assert!(took < SOON, "{script} {tree}: {took:?}");
            assert_eq!(ended.text(), "", "{script} {tree}");
            assert!(waits(SOON, || !runs(command)), "{script} {tree}");
        }
    }
}

/// So does a command its agent kills, whose turn goes on.
#[test]
fn a_command_its_agent_kills_is_killed_there() {
    let machine = Machine::new();
    let mut client = machine.client();
    let script = "STAYS & read go; kill -9 $!; wait $!; echo \"ended $?\"; read go; echo over";
    let (turn, said) = beside(&mut client, &machine, script);
    let command = pid_in(&said);
    assert!(runs(command));
    let types = |client: &mut Client| {
        let line = json!({"turn": turn["turn"], "data": b64("go\n")});
        client.ok("turns.stdin", line);
    };
    types(&mut client);
    client.wrote(&turn["sub"], "ended 137\n");
    assert!(waits(SOON, || !runs(command)));
    types(&mut client);
    let ended = client.ended(&turn["sub"]);
    assert_eq!(ended.text(), "ended 137\nover\n");
    assert_eq!(ended.code(), 0);
}
