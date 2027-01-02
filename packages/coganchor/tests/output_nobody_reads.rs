//! What becomes of a command a cog's agent runs on the target once nobody here reads its output
//! any more: it hears so as it would have here, through `ExecIn.unread` of
//! `protocol/coganchor/node.proto`, and a process writing there gets SIGPIPE, or EPIPE where it
//! ignores that.
#![cfg(target_os = "linux")]

use std::path::PathBuf;
use std::time::Duration;

use serde_json::json;

#[path = "common/alone.rs"]
mod alone;
#[path = "common/session.rs"]
mod session;

use session::{Client, Machine, Said, waits};

/// How long a command whose reader went is given to be gone.
const SOON: Duration = Duration::from_secs(10);

/// The directory the target's workspace is in.
fn there(machine: &Machine) -> PathBuf {
    let there = machine.root.join("there");
    std::fs::create_dir_all(&there).unwrap();
    there
}

/// A turn of a shell beside a cog that runs `script`, whose commands run on the target, to its
/// end.
fn beside(client: &mut Client, machine: &Machine, script: &str) -> Said {
    let there = there(machine);
    let cog = json!({"target": format!("local:{}", there.display()), "workspace": there});
    client.ran(machine, script, json!({"cog": cog}))
}

/// The processes of the target's node named `name`: the commands it runs.
fn running(machine: &Machine, name: &str) -> Vec<i32> {
    let Some(node) = machine.node("work.json") else {
        return Vec::new();
    };
    let mut found = Vec::new();
    for entry in std::fs::read_dir("/proc").unwrap().flatten() {
        let Ok(pid) = entry.file_name().to_string_lossy().parse::<i32>() else {
            continue;
        };
        let Ok(stat) = std::fs::read_to_string(entry.path().join("stat")) else {
            continue;
        };
        let Some((head, rest)) = stat.rsplit_once(") ") else {
            continue;
        };
        let comm = head.split_once(" (").map_or("", |(_, comm)| comm);
        let mut fields = rest.split(' ');
        let state = fields.next().unwrap_or_default();
        let parent: i32 = fields.next().and_then(|p| p.parse().ok()).unwrap_or(0);
        if comm == name && parent == node && state != "Z" {
            found.push(pid);
        }
    }
    found
}

fn err(said: &Said) -> String {
    String::from_utf8_lossy(&said.err).into_owned()
}

/// A command that writes without end ends once what reads it has read enough.
#[test]
fn a_command_that_writes_without_end_ends() {
    let machine = Machine::new();
    let mut client = machine.client();
    let said = beside(&mut client, &machine, "yes | head -c 10; echo over");
    assert_eq!(said.text(), "y\ny\ny\ny\ny\nover\n", "{}", err(&said));
    assert_eq!(said.code(), 0, "{:?}", said.exited);
    assert!(
        waits(SOON, || running(&machine, "yes").is_empty()),
        "a yes is left on the target"
    );
}

/// A command that wrote once and works on, writing nothing more, is not ended by it.
#[test]
fn a_command_that_wrote_once_and_works_on_makes_its_file() {
    let machine = Machine::new();
    let mut client = machine.client();
    let made = there(&machine).join("made.txt");
    let script = format!(
        "sh -c 'echo one; sleep 3; echo m > \"$0\"' '{}' | head -n 1; echo over",
        made.display()
    );
    let said = beside(&mut client, &machine, &script);
    assert_eq!(said.text(), "one\nover\n", "{}", err(&said));
    assert_eq!(said.code(), 0, "{:?}", said.exited);
    assert_eq!(std::fs::read_to_string(&made).unwrap(), "m\n");
}

/// Standard error is still read once nobody reads standard output any more.
#[test]
fn when_standard_output_goes_standard_error_is_still_read() {
    let machine = Machine::new();
    let mut client = machine.client();
    let script = "sh -c 'echo one; sleep 1; echo late >&2; exec yes' | head -n 1; echo over";
    let said = beside(&mut client, &machine, script);
    assert_eq!(said.text(), "one\nover\n", "{}", err(&said));
    assert_eq!(err(&said), "late\n");
    assert_eq!(said.code(), 0, "{:?}", said.exited);
}

/// A command that ignores SIGPIPE gets EPIPE on its next write, and runs on.
#[test]
fn a_command_that_ignores_sigpipe_gets_epipe() {
    let machine = Machine::new();
    let mut client = machine.client();
    let script = "bash -c 'trap \"\" PIPE; echo one; sleep 2; echo two; echo \"on $?\" >&2' \
                  | head -n 1; echo over";
    let said = beside(&mut client, &machine, script);
    assert_eq!(said.text(), "one\nover\n", "{}", err(&said));
    let err = err(&said);
    assert!(err.contains("Broken pipe"), "{err}");
    assert!(err.ends_with("on 1\n"), "{err}");
    assert_eq!(said.code(), 0, "{:?}", said.exited);
}
