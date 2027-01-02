//! The records that a machine's `coganchor` processes leave for whoever looks for them.

use std::fs;
use std::io::Read as _;
use std::os::unix::fs::{FileTypeExt as _, MetadataExt as _};
use std::path::Path;
use std::process::{Child, Stdio};
use std::time::{SystemTime, UNIX_EPOCH};

use controlled::{BIN, Machine, comes, runs};
use serde_json::Value;

#[path = "common/alone.rs"]
mod alone;
mod common;
#[path = "common/controlled.rs"]
mod controlled;

/// What was started, ended with the test however it ends.
struct Started(Child);

impl Drop for Started {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

fn now() -> f64 {
    let since = SystemTime::now().duration_since(UNIX_EPOCH);
    since.unwrap().as_secs_f64()
}

/// What `args` starts writes the record `name` of its machine directory, or in
/// `R` where `args` name it, as the schema of `kind` states, and what it says there is so.
fn is_as_its_schema_states(kind: &str, args: &[&str]) {
    let at = concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/../../protocol/coganchor/schemas"
    );
    // The nodes, each by its capability, share the one schema.
    let schema = if kind == "controller" { kind } else { "node" };
    let schema = Path::new(at).join(format!("{schema}-record.schema.json"));
    let schema: Value = serde_json::from_slice(&fs::read(schema).unwrap()).unwrap();
    let schema = jsonschema::draft202012::new(&schema).unwrap();
    let machine = Machine::new();
    let own = machine.dir.join("r.json");
    let shared = machine.machine().join(format!("{kind}.json"));
    let began = now();
    let place = machine.dir.to_str().unwrap();
    let mut command = machine.command(BIN);
    command.args(args.iter().map(|one| one.replace('R', place)));
    // It is held open for all but the controller, which reads its secrets to the end of it.
    let held = if kind == "controller" {
        Stdio::null()
    } else {
        Stdio::piped()
    };
    let started = command
        .stdin(held)
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .unwrap();
    let started = Started(started);

    let record = if kind == "controller" { &own } else { &shared };
    assert!(comes(|| record.exists()), "no {kind} record was written");
    let mut raw = String::new();
    let mut file = fs::File::open(record).unwrap();
    file.read_to_string(&mut raw).unwrap();
    let said: Value = serde_json::from_str(&raw).unwrap();

    let pid = said["pid"].as_i64().unwrap() as i32;
    let ends = Ended(pid);
    let wrong: Vec<String> = schema
        .iter_errors(&said)
        .map(|one| one.to_string())
        .collect();
    assert!(wrong.is_empty(), "{said}: {wrong:?}");
    assert_eq!(file.metadata().unwrap().mode() & 0o777, 0o600);
    // What it says is so: a process that runs, started just now, behind that socket.
    assert!(runs(pid), "{said}");
    let at = said["started"].as_f64().unwrap();
    assert!(began - 5.0 < at && at < now() + 5.0, "{said}");
    let socket = Path::new(said["socket"].as_str().unwrap());
    assert!(socket.is_absolute(), "{said}");
    let bound = || fs::metadata(socket).is_ok_and(|one| one.file_type().is_socket());
    assert!(comes(bound), "its socket was never bound: {said}");
    drop((ends, started));
}

/// What a record names, told to end.
struct Ended(i32);

impl Drop for Ended {
    fn drop(&mut self) {
        let _ = nix::sys::signal::kill(
            nix::unistd::Pid::from_raw(self.0),
            nix::sys::signal::Signal::SIGTERM,
        );
    }
}

#[test]
fn a_controllers_record_is_as_its_schema_states() {
    let args = ["controller", "--socket", "R/c.sock", "--record", "R/r.json"];
    is_as_its_schema_states("controller", &args);
}

#[test]
fn a_cogs_record_is_as_its_schema_states() {
    is_as_its_schema_states("harness", &["attach", "node", "--cap", "harness"]);
}

#[test]
fn an_anchors_record_is_as_its_schema_states() {
    is_as_its_schema_states("work", &["attach", "node", "--cap", "work"]);
}

#[test]
fn a_flow_nodes_record_is_as_its_schema_states() {
    is_as_its_schema_states("flow", &["attach", "node", "--cap", "flow"]);
}
