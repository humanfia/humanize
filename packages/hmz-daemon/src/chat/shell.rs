//! A `!` command of a chat, run where its assistant works and held to what the permission of that
//! says.

use std::collections::BTreeMap;
use std::ffi::OsString;
use std::sync::Arc;
use std::time::Duration;

use serde_json::{Map, Value};

use crate::coganchor::running::Stream;
use crate::coganchor::turns::{Taking, Turn};
use crate::harness::OURS;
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

/// Whether an environment is a directory of this machine: its driver's name alone does not say, as
/// another package may be `local`.
fn is_here(local: &Arc<dyn EnvDriver>) -> bool {
    local.driver() == LOCAL && local.placement().wire.anchor.is_none()
}

/// What a command that nothing would hold is said as.
pub fn unheld(command: &str, why: Failure) -> Ran {
    said(command, Err(why), true)
}

/// Runs a command, never held to less than the permission of its assistant: one that cannot be
/// confined, or whose confinement cannot be said, is not run. It fails only where the conversation
/// that would say is lost.
pub async fn runs(
    command: &str,
    session: &Arc<dyn AgentSession>,
    local: &Arc<dyn EnvDriver>,
    controller: Option<&Arc<dyn Controller>>,
) -> Result<Ran, Failure> {
    Ok(match session.fence().await {
        Err(why) if why.lost.is_some() => return Err(why),
        Err(why) => unheld(command, why),
        Ok(None) => {
            let script = Command::Script(command.to_owned());
            said(command, local.exec(script, Some(LASTING), &[]).await, false)
        }
        Ok(Some(fence)) => {
            let ran = match controller {
                Some(_) if !is_here(local) => {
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
    })
}

/// What a command is handed of the surroundings of this process: all but what those say to it alone.
fn handed(vars: impl Iterator<Item = (OsString, OsString)>) -> BTreeMap<String, String> {
    let said = vars
        .filter_map(|(name, value)| Some((name.into_string().ok()?, value.into_string().ok()?)));
    said.filter(|(name, _)| !OURS.contains(&name.as_str()))
        .collect()
}

/// Runs a command in a directory of this machine inside a fence of its own, as a turn of the
/// controller's: given up, it is killed with all it started.
async fn fenced(
    command: &str,
    fence: Map<String, Value>,
    workdir: &str,
    controller: &Arc<dyn Controller>,
) -> Result<Ran, Failure> {
    let session = controller.open().await?;
    let taking = Taking {
        argv: ["bash", "-c", command].map(str::to_owned).into(),
        cwd: Some(workdir.to_owned()),
        env: Some(handed(std::env::vars_os())),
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
    use crate::chat::doubles::{Fenced, Here};
    use crate::coganchor::fake::{Does, FakeController};

    /// A fence as an assistant's session says one.
    fn fence() -> Map<String, Value> {
        let fence = json!({"policy": {"rules": []}, "sandbox": "bwrap"});
        fence.as_object().unwrap().clone()
    }

    /// What a command came to for an assistant held to `fence` in an environment of `driver`,
    /// what the environment itself ran, and what the controller was asked to.
    async fn taken(
        fence: Result<Option<Map<String, Value>>, Failure>,
        driver: &'static str,
        is_controlled: bool,
    ) -> (Ran, Vec<String>, Vec<Value>) {
        let session: Arc<dyn AgentSession> = Arc::new(Fenced(fence));
        let here = Here::new(driver);
        let local: Arc<dyn EnvDriver> = here.clone();
        let far = FakeController::new(|_| Does::ends(3, "held\n"));
        let controller: Arc<dyn Controller> = far.clone();
        let controller = is_controlled.then_some(&controller);
        let ran = runs("ls", &session, &local, controller).await;
        let asked = far.calls().into_iter();
        let asked = asked.filter(|one| one.0 != "session.open");
        (ran.unwrap(), here.ran(), asked.map(|one| one.1).collect())
    }

    /// What an assistant held to something is typed goes to the controller with
    /// its fence, and never to its environment, which would run it held to nothing.
    #[tokio::test]
    async fn a_command_of_a_fenced_assistant_is_the_controllers_alone() {
        let (ran, here, asked) = taken(Ok(Some(fence())), LOCAL, true).await;
        assert_eq!((ran.status, &*ran.stdout), (3, "held\n"));
        assert!(here.is_empty(), "{here:?}");
        let held = json!(fence());
        assert!(asked.iter().any(|one| one["fence"] == held), "{asked:?}");
    }

    /// A command that cannot be held as its assistant is runs nowhere, and says
    /// so as one that failed.
    #[tokio::test]
    async fn a_command_nothing_can_hold_is_not_run() {
        let unsaid = Failure::new("UnsupportedOperation", "what holds it cannot be said");
        for (fence, driver, is_controlled, why) in [
            (Err(unsaid), LOCAL, true, "what holds it cannot be said"),
            (Ok(Some(fence())), LOCAL, false, "no controller"),
            (Ok(Some(fence())), "ssh@far", true, "on another machine"),
            (Ok(Some(fence())), "local@far", true, "on another machine"),
        ] {
            let (ran, here, asked) = taken(fence, driver, is_controlled).await;
            assert_eq!((ran.status, &*ran.stdout), (126, ""), "{why}");
            let begins = "ls: it could not be confined: ";
            assert!(ran.stderr.starts_with(begins), "{}", ran.stderr);
            assert!(ran.stderr.contains(why), "{}", ran.stderr);
            assert!(here.is_empty() && asked.is_empty(), "{here:?} {asked:?}");
        }
    }

    /// Only for an assistant whose session says it is held to nothing does the
    /// environment itself run it, wherever that is.
    #[tokio::test]
    async fn a_command_of_an_assistant_held_to_nothing_is_run_where_it_works() {
        for driver in [LOCAL, "ssh@far", "local@far"] {
            let (ran, here, asked) = taken(Ok(None), driver, true).await;
            assert_eq!((ran.status, &*ran.stdout), (0, "here\n"));
            assert_eq!(here, ["ls"]);
            assert!(asked.is_empty(), "{asked:?}");
        }
    }

    /// A command of an assistant held to something runs inside its fence, where it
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

    /// What this process was itself told to reach whoever started it by is not for a command.
    #[test]
    fn a_command_is_handed_nothing_that_is_said_to_this_process_alone() {
        let vars = [
            "HOME",
            "HMZ_CALLBACK",
            "HMZ_FLOW_CALLBACK",
            "HMZ_PYTHON_FOUND",
            "PATH",
        ];
        let vars = vars.map(|name| (OsString::from(name), OsString::from("x")));
        let given = handed(vars.into_iter());
        let names: Vec<&str> = given.keys().map(String::as_str).collect();
        assert_eq!(names, ["HOME", "PATH"]);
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
