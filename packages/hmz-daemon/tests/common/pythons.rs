//! Stand-ins for a Python environment with Humanize in it, and for a daemon installed in one.

use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::Command;

use serde_json::{Value, json};

use super::{IsolatedEnv, daemon_bin};

/// Puts a program at a place, which a shell runs.
pub fn script(at: &Path, text: &str) {
    std::fs::create_dir_all(at.parent().unwrap()).unwrap();
    let (from, text) = (at.with_extension("text"), format!("#!/bin/sh\n{text}\n"));
    std::fs::write(&from, text).unwrap();
    std::fs::set_permissions(&from, std::fs::Permissions::from_mode(0o755)).unwrap();
    copied(&from, at);
    std::fs::remove_file(from).unwrap();
}

/// Copies a program that is run at once. Another process does: what a test beside this one starts
/// holds all that this process has open until it is its own program, and none is run that somebody
/// may write to.
pub fn copied(from: &Path, to: &Path) {
    let cp = Command::new("cp").arg("-p").args([from, to]).status();
    assert!(cp.unwrap().success(), "{} is not copied", to.display());
}

/// What a script does to become a program as this test finds it, whatever `PATH` it is run with.
pub fn as_this_one(runs: &str) -> String {
    format!("PATH='{}' exec {runs}", std::env::var("PATH").unwrap())
}

/// What a script of an environment does to be the worker of a flow: writes there what it was
/// started with, and does as the worker double does, on the Python this test has: that of macOS
/// itself is too old for it.
pub fn works(bin: &Path) -> String {
    let does = as_this_one("python3 flow_worker.py");
    format!("echo \"$*\" > '{}'\n{does}", bin.join("ran").display())
}

/// What the [`works`] of an environment was started with, or None where it was not.
pub fn ran(bin: &Path) -> Option<String> {
    let said = std::fs::read_to_string(bin.join("ran")).ok()?;
    Some(said.trim_end().to_owned())
}

/// Has the directory of an environment hold an interpreter that says it has Humanize's packages, and that
/// is a worker where it is told to be. Where its packages are nobody finds.
pub fn python(bin: &Path) {
    interpreter(bin, "/x", &[]);
}

/// Puts a `uv` in a directory that makes one environment, whose Python is a worker where it is told
/// to be, as [`ran`] of `made` says, and is the one of this test for all else.
pub fn makes(on_path: &Path, made: &Path) {
    std::fs::create_dir_all(made).unwrap();
    let inner = made.join("inner");
    let (works, real) = (works(made), as_this_one("python3 \"$@\""));
    let worker = "[ \"$1 $2\" = \"-Pm hmz.flows.worker\" ]";
    script(&inner, &format!("if {worker}; then\n{works}\nfi\n{real}"));
    let copies = format!("cp -p '{}' \"$4/bin/python\"", inner.display());
    script(
        &on_path.join("uv"),
        &format!("[ \"$1\" = venv ] || exit 0\nmkdir -p \"$4/bin\"\n{copies}"),
    );
}

/// The same with its packages in a directory, which it says it looks in for them. Answers the
/// module its workers run.
pub fn python_with(bin: &Path, site: &Path) -> PathBuf {
    let flows = site.join("hmz/flows");
    std::fs::create_dir_all(&flows).unwrap();
    let module = flows.join("worker.py");
    std::fs::write(&module, "# The worker.\n").unwrap();
    interpreter(bin, flows.to_str().unwrap(), &[site]);
    module
}

/// What a Python that a build of a checkout takes as it is says of itself, and this beside it: one
/// that has all that the hosts of drivers need.
pub fn answer(more: &Value) -> Value {
    let mut said = json!({
        "version": "3.13.7", "implementation": "cpython", "platform": "linux-x86_64",
        "home": "/x", "path": [], "met": true,
    });
    let more = more.as_object().unwrap().clone();
    said.as_object_mut().unwrap().extend(more);
    said
}

/// Makes a checkout with none of Humanize's own drivers, which nobody but its user can write in
/// whatever the umask is: a daemon runs none that another user may have put there.
pub fn keeps(checkout: &Path) {
    let kit = checkout.join("packages/hmz-drivers/_kit");
    std::fs::create_dir_all(&kit).unwrap();
    for one in kit.ancestors().take(4) {
        std::fs::set_permissions(one, std::fs::Permissions::from_mode(0o755)).unwrap();
    }
}

/// The same command of a daemon that was built in a checkout whose drivers of Humanize's own are
/// those that are put there: none yet, but what hosts one. Answers where they go too.
pub fn checked_out(checkout: &Path, command: &Command) -> (Command, PathBuf) {
    let own = checkout.join("packages/hmz-drivers");
    keeps(checkout);
    std::fs::write(own.join("_kit/requirements.lock"), "").unwrap();
    (installed(&checkout.join("target/debug"), command), own)
}

/// The same with a home's own command, whose drivers are hosted on a Python that has all they need.
pub fn hosting(env: &IsolatedEnv, python: &Path) -> Command {
    let (mut command, _) = checked_out(&env.tmp.path().join("checkout"), &env.cmd());
    command.env("HMZ_PYTHON", python);
    command
}

fn interpreter(bin: &Path, flows: &str, path: &[&Path]) {
    let answer = answer(&json!({ "hmz.flows": flows, "path": path }));
    let text = format!(
        "if [ \"$1 $2\" = \"-Pm hmz.flows.worker\" ]; then\n{}\nfi\necho '{answer}'",
        works(bin)
    );
    script(&bin.join("python3"), &text);
}

/// The same command of a daemon that is installed in a directory, with the `coganchor` it is built
/// beside.
pub fn installed(bin: &Path, command: &Command) -> Command {
    let coganchor = Path::new(daemon_bin()).with_file_name("coganchor");
    let command = installed_alone(bin, command);
    puts(&coganchor, bin);
    command
}

/// The same with no `coganchor` beside it.
pub fn installed_alone(bin: &Path, command: &Command) -> Command {
    std::fs::create_dir_all(bin).unwrap();
    puts(Path::new(daemon_bin()), bin);
    started_as(&bin.join("hmz-daemon"), command)
}

/// Puts a program that was built, if it was, in a directory.
fn puts(built: &Path, bin: &Path) {
    let at = bin.join(built.file_name().unwrap());
    // It was put there for an earlier command of the same test, or was not built.
    if at.exists() || !built.exists() {
        return;
    }
    // Not a symbolic link, which is followed to tell where a daemon is.
    if std::fs::hard_link(built, &at).is_err() {
        copied(built, &at);
    }
}

/// The same command by another path of its program.
pub fn started_as(at: &Path, command: &Command) -> Command {
    let mut same = Command::new(at);
    for (name, value) in command.get_envs() {
        match value {
            Some(value) => same.env(name, value),
            None => same.env_remove(name),
        };
    }
    same
}
