//! A `!` command of a chat, run where its assistant works and held to what it is held to.

use std::sync::Arc;
use std::time::Duration;

use crate::seam::Failure;
use crate::seam::agent::AgentSession;
use crate::seam::env::{Command, EnvDriver, Ran};

/// How long a command may take.
const LASTING: Duration = Duration::from_secs(600);

/// How one that could not be run, or was killed, is said: as one that failed.
fn said(command: &str, ran: Result<Ran, Failure>, held: bool) -> Ran {
    let failed = |status, stderr| Ran {
        status,
        stdout: String::new(),
        stderr,
    };
    match ran {
        Ok(ran) => ran,
        Err(why) if why.kind == "EnvCommandTimeout" => failed(124, why.message),
        Err(why) if held => failed(126, format!("{command}: it could not be confined: {why}")),
        Err(why) => failed(126, why.message),
    }
}

/// Runs a command, never held to less than the assistant's own: one that cannot be confined, or
/// whose confinement cannot be said, is not run.
pub async fn runs(
    command: &str,
    session: &Arc<dyn AgentSession>,
    local: &Arc<dyn EnvDriver>,
) -> Ran {
    match session.fence().await {
        Err(why) => said(command, Err(why), true),
        Ok(None) => {
            let script = Command::Script(command.to_owned());
            said(command, local.exec(script, Some(LASTING), &[]).await, false)
        }
        Ok(Some(fence)) => said(command, local.fenced(command, &fence, LASTING).await, true),
    }
}

/// A command and what it printed, as the harness's own prompt carries them on.
pub fn block(command: &str, ran: &Ran) -> String {
    let (out, err) = (ran.stdout.trim_end(), ran.stderr.trim_end());
    format!(
        "<bash-input>{command}</bash-input>\n<bash-stdout>{out}</bash-stdout><bash-stderr>{err}\
         </bash-stderr>"
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_command_that_did_not_run_is_said_as_one_that_failed() {
        let late = || Failure::new("EnvCommandTimeout", "it ran past 600s");
        let why = || Failure::new("EnvError", "no");
        let read = |ran, held| {
            let ran = said("ls", ran, held);
            (ran.status, ran.stdout, ran.stderr)
        };
        let none = String::new;
        assert_eq!(
            read(Err(late()), true),
            (124, none(), "it ran past 600s".into())
        );
        assert_eq!(read(Err(why()), false), (126, none(), "no".into()));
        let unheld = "ls: it could not be confined: no".to_owned();
        assert_eq!(read(Err(why()), true), (126, none(), unheld));
        let ran = Ran {
            status: 3,
            stdout: "a\n".into(),
            stderr: "b \n".into(),
        };
        assert_eq!(said("ls", Ok(ran.clone()), true), ran);
        assert_eq!(
            block("ls", &ran),
            "<bash-input>ls</bash-input>\n<bash-stdout>a</bash-stdout><bash-stderr>b</bash-stderr>"
        );
    }
}
