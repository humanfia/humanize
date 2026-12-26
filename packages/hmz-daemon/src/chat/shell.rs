//! A `!` command of a chat, run where its assistant works and held to what it is held to.

use std::sync::Arc;
use std::time::Duration;

use serde_json::{Map, Value};

use crate::coganchor::running::Stream;
use crate::coganchor::turns::{Taking, Turn};
use crate::seam::Failure;
use crate::seam::agent::AgentSession;
use crate::seam::env::{Command, EnvDriver, Ran};
use crate::seam::reach::Controller;

/// How long a command may take.
const LASTING: Duration = Duration::from_secs(600);
/// The driver of the environments that are this machine.
const LOCAL: &str = "local";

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
    controller: Option<&Arc<dyn Controller>>,
) -> Ran {
    match session.fence().await {
        Err(why) => said(command, Err(why), true),
        Ok(None) => {
            let script = Command::Script(command.to_owned());
            said(command, local.exec(script, Some(LASTING), &[]).await, false)
        }
        Ok(Some(fence)) => {
            let ran = match controller {
                Some(_) if local.driver() != LOCAL => {
                    Err("it works on another machine, where nothing here can hold it")
                }
                Some(controller) => Ok(controller),
                None => Err("this process has no controller to hold it with"),
            };
            let ran = match ran {
                Ok(controller) => fenced(command, fence, local.workdir(), controller).await,
                Err(why) => Err(Failure::new("EnvError", why)),
            };
            said(command, ran, true)
        }
    }
}

/// Runs a command in a directory of this machine inside the fence its agent works in, as a turn of
/// the controller's: given up, it is killed with all it started.
async fn fenced(
    command: &str,
    fence: Map<String, Value>,
    workdir: &str,
    controller: &Arc<dyn Controller>,
) -> Result<Ran, Failure> {
    let session = controller.open().await?;
    let vars = std::env::vars_os();
    let vars = vars
        .filter_map(|(name, value)| Some((name.into_string().ok()?, value.into_string().ok()?)));
    let taking = Taking {
        argv: ["bash", "-c", command].map(str::to_owned).into(),
        cwd: Some(workdir.to_owned()),
        env: Some(vars.collect()),
        fence: Some(fence.into()),
        ..Taking::default()
    };
    let turn = Turn::start(&session, taking).await?;
    // Nothing is typed at it. One that ended already has no input to end.
    let _ = turn.running.finish().await;
    let (mut out, mut err) = (Vec::new(), Vec::new());
    let ends = async {
        while let Some((stream, wrote)) = turn.running.read().await {
            match stream {
                Stream::Out => out.extend(wrote),
                Stream::Err => err.extend(wrote),
            }
        }
        turn.running.wait().await.code()
    };
    let ended = tokio::time::timeout(LASTING, ends).await;
    if ended.is_err() {
        let _ = turn.running.kill().await;
    }
    session.close();
    let text = |wrote: Vec<u8>| String::from_utf8_lossy(&wrote).into_owned();
    Ok(match ended {
        Ok(status) => Ran {
            status,
            stdout: text(out),
            stderr: text(err),
        },
        Err(_) => Ran {
            status: 124,
            stdout: text(out),
            stderr: format!("{command}: it ran past {}s", LASTING.as_secs()),
        },
    })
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
    use serde_json::json;

    use super::*;
    use crate::coganchor::fake::{Does, FakeController};

    /// REQ-DAEMON-016: a command of an assistant held to something runs inside its fence, where it
    /// works, and says how it ended; and one that cannot be is not run.
    #[tokio::test]
    async fn a_command_is_run_inside_the_fence_of_its_assistant() {
        let far = FakeController::new(|run| match run.argv[2].as_str() {
            "ls" => Does::Ends(3, b"a\n".into(), b"b\n".into()),
            "cat" => Does::Echoes,
            _ => Does::Fails(libc::EACCES),
        });
        let controller: Arc<dyn Controller> = far.clone();
        let fence = json!({"policy": {"rules": []}, "sandbox": "bwrap"});
        let held = || fence.as_object().unwrap().clone();
        let ran = fenced("ls", held(), "/work", &controller).await.unwrap();
        assert_eq!((ran.status, &*ran.stdout, &*ran.stderr), (3, "a\n", "b\n"));
        let (_, asked) = far
            .calls()
            .into_iter()
            .find(|one| one.0 == "turns.start")
            .unwrap();
        assert_eq!(asked["argv"], json!(["bash", "-c", "ls"]));
        assert_eq!((&asked["cwd"], &asked["fence"]), (&json!("/work"), &fence));
        // One that reads what it is typed is told at once that there is nothing.
        let ran = fenced("cat", held(), "/work", &controller).await.unwrap();
        assert_eq!((ran.status, &*ran.stdout), (0, ""));
        let no = fenced("no", held(), "/work", &controller).await;
        assert_eq!(said("no", no, true).status, 126);
    }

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
