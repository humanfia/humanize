//! On Windows Humanize lives in WSL: every program of its own, the login shell, and the `ssh`
//! of an `ssh` route, is started through `wsl.exe`, in the default distribution, from its
//! user's home.

use std::collections::HashMap;
use std::ffi::{OsStr, OsString};
#[cfg(windows)]
use std::os::windows::process::CommandExt;
use std::process::Command;

/// No console window for `wsl.exe`.
#[cfg(windows)]
pub const CREATE_NO_WINDOW: u32 = 0x0800_0000;

/// What `/bin/sh -c` runs in WSL: says its pid on its standard error, and becomes its arguments.
pub const SAYS_ITS_PID: &str = r#"echo $$ >&2; exec "$@""#;

/// `program`, a path or a name in WSL, run there; with `env`, in that environment alone.
pub fn command(program: impl AsRef<OsStr>, env: Option<&HashMap<OsString, OsString>>) -> Command {
    command_in(None, program, env)
}

/// As [`command`], in the distribution `distro` names, or the default one.
pub fn command_in(
    distro: Option<&str>,
    program: impl AsRef<OsStr>,
    env: Option<&HashMap<OsString, OsString>>,
) -> Command {
    let mut command = Command::new("wsl.exe");
    if let Some(distro) = distro {
        command.args(["-d", distro]);
    }
    command.args(["--cd", "~", "--exec"]);
    #[cfg(windows)]
    command.creation_flags(CREATE_NO_WINDOW);
    if let Some(env) = env {
        command.args(["/usr/bin/env", "-i"]);
        for (key, value) in env {
            let mut pair = key.clone();
            pair.push("=");
            pair.push(value);
            command.arg(pair);
        }
    }
    command.arg(program);
    command
}
