//! The program `config.json` names for Local, in place of what the app finds or puts there: an
//! `hmz`, or an `hmz-connector`; on Windows a path in WSL.

use std::path::Path;
use std::process::Command;

use crate::shell_env::Env;

/// What runs `program` in the login shell's environment, from home.
#[cfg(unix)]
pub fn command(program: &Path, env: &Env) -> Command {
    let mut command = Command::new(program);
    command
        .env_clear()
        .envs(env)
        .current_dir(crate::shell_env::home(env));
    command
}

/// What runs `program` in WSL, in the login shell's environment there, once it said its pid.
#[cfg(windows)]
pub fn command(program: &Path, env: &Env) -> Command {
    let mut command = crate::wsl::command("/bin/sh", Some(env));
    command
        .args(["-c", crate::wsl::SAYS_ITS_PID, "sh"])
        .arg(program);
    command
}
