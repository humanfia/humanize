//! A `!` command of a chat, run where its assistant works and held to what the permission of that
//! says.

use std::borrow::Cow;
use std::collections::BTreeMap;
use std::ffi::OsString;
use std::sync::Arc;
use std::time::Duration;

use serde_json::{Map, Value};

use crate::coganchor::anchor::{Anchor, Start};
use crate::coganchor::running::{Running, Status, Stream};
use crate::coganchor::turns::{Taking, Turn};
use crate::harness::OURS;
use crate::seam::Failure;
use crate::seam::agent::{AgentSession, Confined, ConfinedThere};
use crate::seam::env::{Command, EnvDriver, Ran};
use crate::seam::reach::Controller;
use crate::wire::harness::How;

/// How long a command may take.
const LASTING: Duration = Duration::from_secs(600);
/// The most of each stream of a command that the next prompt carries: its end.
const CARRIED: usize = 50_000;
/// The driver of the environments that are this machine.
const LOCAL: &str = "local";

/// Whether a command listed so is the chat's open turn for as long as it runs, which the person may
/// stop: one that its harness would run is, whoever runs it.
pub fn is_turn(how: How) -> bool {
    how != How::Emulate
}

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
/// confined, or whose confinement cannot be said, is not run. It is None where nothing holds the
/// assistant and `is_its`, whose harness runs them itself. It fails only where the conversation that
/// would say is lost.
pub async fn runs(
    (command, is_its): (&str, bool),
    session: &Arc<dyn AgentSession>,
    local: &Arc<dyn EnvDriver>,
    controller: Option<&Arc<dyn Controller>>,
) -> Result<Option<Ran>, Failure> {
    let held = match session.fence().await {
        Err(why) if why.lost.is_some() => return Err(why),
        Err(why) => return Ok(Some(unheld(command, why))),
        Ok(None) if is_its => return Ok(None),
        Ok(None) => {
            let script = Command::Script(command.to_owned());
            let ran = local.exec(script, Some(LASTING), &[]).await;
            return Ok(Some(said(command, ran, false)));
        }
        Ok(Some(held)) => held,
    };
    let none = |why| Err(Failure::new("EnvError", why));
    let ran = match (controller, held) {
        (None, _) => none("this process has no controller to hold it with"),
        (Some(_), Confined::Here(_)) if !is_here(local) => {
            none("it works on another machine, which the controller does not reach")
        }
        (Some(controller), Confined::Here(fence)) => {
            fenced(command, fence, local.workdir(), controller).await
        }
        (Some(controller), Confined::There(held)) => fenced_there(command, held, controller).await,
    };
    Ok(Some(said(command, ran, true)))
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
    let ran = ended(command, &turn.running).await;
    session.close();
    Ok(ran)
}

/// The same in a directory of another machine, which puts the fence up: where it cannot, nothing
/// runs.
async fn fenced_there(
    command: &str,
    held: ConfinedThere,
    controller: &Arc<dyn Controller>,
) -> Result<Ran, Failure> {
    let session = controller.open().await?;
    let exports = [(held.named.as_str(), held.real.as_str())];
    let anchor = Anchor::open(&session, &held.target, &exports, None).await?;
    let start = Start {
        fence: Some(held.fence),
        sandbox: held.sandbox,
        ..Start::new(["bash", "-c", command], &held.named)
    };
    let running = anchor.start(start).await?;
    let ran = ended(command, &running).await;
    anchor.close().await;
    session.close();
    Ok(ran)
}

/// What a command came to, which is killed once it ran as long as one may.
async fn ended(command: &str, running: &Running) -> Ran {
    // Nothing is typed at it. One that ended already has no input to end.
    let _ = running.finish().await;
    let (mut out, mut err) = (Vec::new(), Vec::new());
    let ends = async {
        while let Some((stream, wrote)) = running.read().await {
            match stream {
                Stream::Out => out.extend(wrote),
                Stream::Err => err.extend(wrote),
            }
        }
        running.wait().await
    };
    let ended = tokio::time::timeout(LASTING, ends).await;
    if ended.is_err() {
        let _ = running.kill().await;
    }
    let text = |wrote: Vec<u8>| String::from_utf8_lossy(&wrote).into_owned();
    let (status, stderr) = match ended {
        Ok(status @ Status::Lost) => {
            let lost = "what ran it was lost, so how it ended is not known";
            (status.code(), format!("{}{command}: {lost}", text(err)))
        }
        Ok(status) => (status.code(), text(err)),
        Err(_) => (
            124,
            format!("{command}: it ran past {}s", LASTING.as_secs()),
        ),
    };
    Ran {
        status,
        stdout: text(out),
        stderr,
    }
}

/// The end of what a command printed, and that there was more where there was.
fn carried(printed: &str) -> Cow<'_, str> {
    let printed = printed.trim_end();
    let Some(over) = printed.len().checked_sub(CARRIED + 1) else {
        return printed.into();
    };
    let cut = (over + 1..).find(|at| printed.is_char_boundary(*at));
    let (gone, kept) = printed.split_at(cut.unwrap_or(printed.len()));
    format!("[{} bytes left out]\n{kept}", gone.len()).into()
}

/// A command and what it printed, as the harness's own prompt carries them on.
pub fn block(command: &str, ran: &Ran) -> String {
    let (out, err) = (carried(&ran.stdout), carried(&ran.stderr));
    format!(
        "<bash-input>{command}</bash-input>\n<bash-stdout>{out}</bash-stdout><bash-stderr>{err}\
         </bash-stderr>"
    )
}

#[cfg(test)]
mod tests {
    use serde_json::json;
    use tokio_util::sync::CancellationToken;

    use super::*;
    use crate::chat::doubles::{Fenced, Here};
    use crate::coganchor::fake::{Does, FakeController};

    /// A fence as an assistant's session says one.
    fn fence() -> Map<String, Value> {
        let fence = json!({"policy": {"rules": []}, "sandbox": "bwrap"});
        fence.as_object().unwrap().clone()
    }

    fn here() -> Option<Confined> {
        Some(Confined::Here(fence()))
    }

    /// The same of one that works on another machine.
    fn there() -> Option<Confined> {
        Some(Confined::There(ConfinedThere {
            target: "ssh://far".into(),
            named: "/work/in".into(),
            real: "~/work/in".into(),
            fence: json!({"rules": [["/", "read"]], "online": true, "hosts": []}),
            sandbox: Some("bwrap".into()),
        }))
    }

    type Taken = (Option<Ran>, Vec<String>, Vec<(String, Value)>);

    /// What a command came to for an assistant held to `held` in an environment of `driver`, whose
    /// harness runs them itself where `is_its`; what the environment itself ran; and what the
    /// controller was asked to.
    async fn taken(
        held: Result<Option<Confined>, Failure>,
        (driver, is_its): (&'static str, bool),
        far: Option<&Arc<FakeController>>,
    ) -> Taken {
        let session: Arc<dyn AgentSession> = Arc::new(Fenced(held));
        let here = Here::new(driver);
        let local: Arc<dyn EnvDriver> = here.clone();
        let controller = far.cloned().map(|far| far as Arc<dyn Controller>);
        let ran = runs(("ls", is_its), &session, &local, controller.as_ref()).await;
        let asked = far.iter().flat_map(|far| far.calls());
        let asked = asked.filter(|one| one.0 != "session.hello");
        (ran.unwrap(), here.ran(), asked.collect())
    }

    fn far() -> Arc<FakeController> {
        FakeController::new(|_| Does::ends(3, "held\n"))
    }

    /// What an assistant held to something is typed goes to the controller with its fence, whoever
    /// would run it otherwise, and never to its environment, which would run it held to nothing.
    #[tokio::test]
    async fn a_command_of_a_fenced_assistant_is_the_controllers_alone() {
        for is_its in [false, true] {
            let (ran, here, asked) = taken(Ok(here()), (LOCAL, is_its), Some(&far())).await;
            let ran = ran.unwrap();
            assert_eq!((ran.status, &*ran.stdout), (3, "held\n"));
            assert!(here.is_empty(), "{here:?}");
            let held = json!(fence());
            assert!(asked.iter().any(|one| one.1["fence"] == held), "{asked:?}");
        }
    }

    /// One that works on another machine has it run there, where its work itself is, in a fence
    /// that machine puts up, and is told nothing of what this process was.
    #[tokio::test]
    async fn a_command_of_an_assistant_held_elsewhere_is_run_there() {
        for (driver, is_its) in [("ssh@far", false), ("ssh@far", true), ("local@far", false)] {
            let (ran, here, asked) = taken(Ok(there()), (driver, is_its), Some(&far())).await;
            let ran = ran.unwrap();
            assert_eq!((ran.status, &*ran.stdout), (3, "held\n"));
            assert!(here.is_empty(), "{here:?}");
            let of = |method: &str| {
                let mut all = asked.iter().filter(|one| one.0 == method);
                let one = all.next().unwrap().1.clone();
                assert!(all.next().is_none(), "{method}");
                one
            };
            let opened = of("anchors.open");
            assert_eq!(opened["target"], "ssh://far");
            let exports = json!([{"virtual": "/work/in", "real": "~/work/in"}]);
            assert_eq!(opened["exports"], exports);
            let start = of("exec.start");
            assert_eq!(start["argv"], json!(["bash", "-c", "ls"]));
            assert_eq!(
                (&start["cwd"], &start["env"]),
                (&json!("/work/in"), &json!({}))
            );
            let fence = json!({"rules": [["/", "read"]], "online": true, "hosts": []});
            assert_eq!(
                (&start["fence"], &start["sandbox"]),
                (&fence, &json!("bwrap"))
            );
            of("anchors.close");
        }
    }

    /// A command that cannot be held as its assistant is runs nowhere, and says so as one that
    /// failed, whoever would run it otherwise.
    #[tokio::test]
    async fn a_command_nothing_can_hold_is_not_run() {
        let unsaid = Failure::new("UnsupportedOperation", "what holds it cannot be said");
        let unable = || FakeController::new(|_| Does::Fails(libc::EPERM));
        let lost = || {
            let far = far();
            far.fails(
                "anchors.open",
                Failure::new("EnvError", "it is not reached"),
            );
            far
        };
        let some = |far: fn() -> Arc<FakeController>| Some(far);
        let elsewhere = "which the controller does not reach";
        for (held, driver, far, why) in [
            (
                Err(unsaid),
                LOCAL,
                some(far),
                "what holds it cannot be said",
            ),
            (Ok(here()), LOCAL, None, "no controller"),
            (Ok(there()), "ssh@far", None, "no controller"),
            (Ok(here()), "ssh", some(far), elsewhere),
            (Ok(here()), "local@far", some(far), elsewhere),
            (Ok(there()), "ssh@far", some(unable), ""),
            (Ok(there()), "ssh@far", some(lost), "it is not reached"),
        ] {
            for is_its in [false, true] {
                let far = far.map(|far| far());
                let (ran, here, asked) = taken(held.clone(), (driver, is_its), far.as_ref()).await;
                let ran = ran.unwrap();
                assert_eq!((ran.status, &*ran.stdout), (126, ""), "{why}");
                let begins = "ls: it could not be confined: ";
                assert!(ran.stderr.starts_with(begins), "{}", ran.stderr);
                assert!(ran.stderr.contains(why), "{}", ran.stderr);
                assert!(here.is_empty(), "{here:?}");
                let mut started = asked.iter().filter(|one| one.0.ends_with(".start"));
                assert!(started.all(|one| !one.1["fence"].is_null()), "{asked:?}");
            }
        }
    }

    /// Only for an assistant whose session says it is held to nothing does the environment itself
    /// run it, wherever that is, or its harness, where that runs them.
    #[tokio::test]
    async fn a_command_of_an_assistant_held_to_nothing_is_run_where_it_works() {
        for driver in [LOCAL, "ssh@far", "local@far"] {
            let (ran, here, asked) = taken(Ok(None), (driver, false), Some(&far())).await;
            let ran = ran.unwrap();
            assert_eq!((ran.status, &*ran.stdout), (0, "here\n"));
            assert_eq!(here, ["ls"]);
            assert!(asked.is_empty(), "{asked:?}");
            let (ran, here, asked) = taken(Ok(None), (driver, true), Some(&far())).await;
            assert_eq!(ran, None);
            assert!(here.is_empty() && asked.is_empty(), "{here:?} {asked:?}");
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

    /// One whose machine is gone as it runs is said so, with what it had printed.
    #[tokio::test]
    async fn a_command_lost_amid_it_is_no_plain_failure() {
        let far = FakeController::new(|_| Does::Late(CancellationToken::new(), 0, Vec::new()));
        let cuts = async {
            while far.called("exec.start") == 0 {
                tokio::task::yield_now().await;
            }
            far.cuts();
        };
        let ((ran, ..), ()) =
            tokio::join!(taken(Ok(there()), ("ssh@far", false), Some(&far)), cuts);
        let ran = ran.unwrap();
        assert_eq!(ran.status, 255);
        assert!(ran.stderr.contains("how it ended is not known"), "{ran:?}");
    }

    /// The next prompt has the end of what was printed, however much that is.
    #[test]
    fn a_long_output_is_carried_by_its_end() {
        let short = "a".repeat(CARRIED);
        assert_eq!(carried(&format!("{short}\n")), short);
        let long = format!("{}é{}", "b".repeat(9), "a".repeat(CARRIED - 1));
        let said = format!("[11 bytes left out]\n{}", "a".repeat(CARRIED - 1));
        assert_eq!(carried(&long), said);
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
