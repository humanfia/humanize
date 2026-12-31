//! Where a pipe's `hmz-connector` runs: this machine, WSL, or the host of an ssh route.

use std::process::Command;

use super::route::Ssh;
use crate::programs::script;
#[cfg(unix)]
use crate::shell_env::Env;

/// A machine that a command is run on.
#[derive(Clone, Debug)]
pub enum Place {
    /// This Mac, in the environment its login shell gives.
    #[cfg(unix)]
    Here(Env),
    /// WSL, in the distribution named, or the default one.
    #[cfg(windows)]
    Wsl(Option<String>),
    Ssh(Ssh),
}

impl Place {
    /// `argv`, run there, with its standard streams.
    pub fn command(&self, argv: &[String]) -> Command {
        match self {
            #[cfg(unix)]
            Place::Here(env) => {
                let mut command = Command::new(&argv[0]);
                command
                    .args(&argv[1..])
                    .env_clear()
                    .envs(env)
                    .current_dir(crate::shell_env::home(env));
                command
            }
            #[cfg(windows)]
            Place::Wsl(distro) => {
                let mut command = crate::wsl::command_in(distro.as_deref(), "/bin/sh", None);
                command.args(["-c", crate::wsl::SAYS_ITS_PID, "sh"]);
                command.args(argv);
                command
            }
            Place::Ssh(route) => ssh(route, &script::told(argv)),
        }
    }

    /// Whether what it says first on its standard error, `said`, is its pid in WSL, which is
    /// kept then, to have it stopped there: `id` is the pid of its `wsl.exe`.
    pub fn is_its_pid(&self, id: u32, said: &str) -> bool {
        match self {
            #[cfg(windows)]
            Place::Wsl(distro) => crate::child::inside(id, distro.as_deref(), said),
            _ => {
                let _ = (id, said);
                false
            }
        }
    }
}

/// `ssh` reaching the route's host, asking nothing of anybody, handing `told` to the login shell
/// there. On Windows it is WSL's `ssh`, run through `wsl.exe`: the hosts the page offers and
/// the identity files it imports are those of Local's ssh config, which is WSL's, and Windows' own
/// `ssh` reads another.
/// Killing that `wsl.exe` hangs up the `ssh` it runs, which ends on it.
fn ssh(route: &Ssh, told: &str) -> Command {
    #[cfg(not(windows))]
    let mut command = Command::new("ssh");
    #[cfg(windows)]
    let mut command = crate::wsl::command("ssh", None);
    // First, so that no option given after takes it back: ssh keeps the first of each.
    command.args(["-T", "-o", "BatchMode=yes"]);
    if let Some(port) = route.port {
        command.arg("-p").arg(port.to_string());
    }
    if let Some(identity) = &route.identity {
        command.arg("-i").arg(identity);
    }
    if let Some(jump) = &route.jump {
        command.arg("-J").arg(jump);
    }
    for option in &route.options {
        command.arg("-o").arg(option);
    }
    command.args(["-o", "ConnectTimeout=20", "--"]);
    command.arg(match &route.user {
        Some(user) => format!("{user}@{}", route.host),
        None => route.host.clone(),
    });
    command.arg(told);
    command
}
