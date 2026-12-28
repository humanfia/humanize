//! What is left once a call, an epic or its runner has gone: nothing that runs, nothing half
//! written, and no more kept than what may still be asked for.

use std::os::unix::process::CommandExt;
use std::process::{Command, Stdio};
use std::sync::Arc;
use std::time::Duration;

use serde_json::{Value, json};

use super::bench::{Bench, Wire, agent, env, runs};
use super::calls::begins;
use super::ending::until;
use crate::seam::fake::FakeAgent;
use crate::seam::record::Ending;
use crate::seam::run::Outcome;
use crate::session::lock;

/// What makes a directory for temporary files that of the flow of
/// [`a_runner_that_is_to_be_killed`].
const RUNNER: &str = "to-be-killed";

/// A worker that never looks at its socket again, and a program it started.
const BLOCKS: &str = "
printf %s \"$HMZ_FLOW_CALLBACK\" > said; mv said cb
sleep 600 & echo $! > child; echo $$ > pid; mv pid up
wait
";

/// A program run in a session of its own under the number it was started with, as `setsid` runs
/// one, and one waited for by the leader of a group of its own, as `timeout` does: a Mac has
/// neither.
const IN_A_SESSION: &str = "import os, sys
os.setsid()
os.execvp(sys.argv[1], sys.argv[1:])";
const IN_A_GROUP: &str = "import os, subprocess, sys
os.setpgid(0, 0)
sys.exit(subprocess.call(sys.argv[1:]))";

/// A program that says its number in `away` once it is in a session of its own.
const LEAVES: &str = "import os
os.setsid()
with open('leaves', 'w') as said:
    print(os.getpid(), file=said)
os.rename('leaves', 'away')
os.execvp('sleep', ['sleep', '600'])";

fn numbered(at: &std::path::Path) -> i32 {
    std::fs::read_to_string(at).unwrap().trim().parse().unwrap()
}

/// No test of its own: what the next one runs in a process it kills.
#[tokio::test(flavor = "multi_thread")]
async fn a_runner_that_is_to_be_killed() {
    let at = std::env::temp_dir();
    if !at.join(RUNNER).exists() {
        return;
    }
    let mut bench = Bench::new(json!({}));
    bench.launch.flow.exec = Some(["/bin/sh", "-c", BLOCKS].map(str::to_owned).into());
    bench.launch.flow.at = at;
    let _ = bench.loads().await.unwrap().run(bench.told.clone()).await;
}

/// REQ-DAEMON-026: what settles a runner that died kills its process group, the flow worker and
/// all it started among them, whether or not the worker sees that its socket closed.
#[tokio::test]
async fn a_worker_goes_with_the_process_group_of_its_runner() {
    let home = tempfile::Builder::new().prefix("hr").tempdir().unwrap();
    std::fs::write(home.path().join(RUNNER), "").unwrap();
    let mut runner = Command::new(std::env::current_exe().unwrap())
        .args([
            "--exact",
            "flow::tests::leaving::a_runner_that_is_to_be_killed",
        ])
        .env("TMPDIR", home.path())
        .stdout(Stdio::null())
        .process_group(0)
        .spawn()
        .unwrap();
    until("the worker is up", || home.path().join("up").exists()).await;
    let worker = numbered(&home.path().join("up"));
    let child = numbered(&home.path().join("child"));
    let group = i32::try_from(runner.id()).unwrap();
    runner.kill().unwrap();
    runner.wait().unwrap();
    assert!(
        runs(worker) && runs(child),
        "nothing tells them that it died"
    );
    // SAFETY: a plain system call on the group of a process started here.
    unsafe { libc::killpg(group, libc::SIGKILL) };
    let gone = async {
        while runs(worker) || runs(child) {
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
    };
    let gone = tokio::time::timeout(Duration::from_secs(5), gone).await;
    if gone.is_err() {
        for one in [worker, child] {
            // SAFETY: a plain system call on what was started here.
            unsafe { libc::kill(one, libc::SIGKILL) };
        }
        panic!("the worker outlived its runner's group");
    }
}

/// REQ-DAEMON-014: the end of a worker that does not go is the end of what it started, and of
/// nothing else of this process's group.
#[tokio::test(flavor = "multi_thread")]
async fn a_worker_that_is_killed_takes_what_it_started_with_it() {
    let mut bench = Bench::new(json!({}));
    let blocks = format!("python3 -c \"{LEAVES}\" & {BLOCKS}");
    bench.launch.flow.exec = Some(vec!["/bin/sh".into(), "-c".into(), blocks]);
    let at = bench.launch.flow.at.clone();
    let mut other = Command::new("/bin/sleep").arg("600").spawn().unwrap();
    let running = bench.loads().await.unwrap();
    let ran = tokio::spawn(running.clone().run(bench.told.clone()));
    until("the worker is up", || at.join("up").exists()).await;
    until("what is to leave has left", || at.join("away").exists()).await;
    let (worker, child) = (numbered(&at.join("up")), numbered(&at.join("child")));
    let away = numbered(&at.join("away"));
    running.stop();
    bench.runs_out(20).await;
    let ran = tokio::time::timeout(Duration::from_secs(20), ran).await;
    assert_eq!(ran.unwrap().unwrap().unwrap(), Outcome::Stopped);
    until("both are gone", || !runs(worker) && !runs(child)).await;
    assert_eq!(
        other.try_wait().unwrap(),
        None,
        "it is none of the worker's"
    );
    assert!(runs(away), "what left the group is on its own");
    other.kill().unwrap();
    other.wait().unwrap();
    // SAFETY: a plain system call on what was started here.
    unsafe { libc::kill(away, libc::SIGKILL) };
}

/// REQ-DAEMON-014: a worker that left the process group of its runner is killed too, and what it
/// started in a group of its own.
#[tokio::test(flavor = "multi_thread")]
async fn a_worker_in_a_group_of_its_own_is_killed() {
    for leaves in [IN_A_SESSION, IN_A_GROUP] {
        let mut bench = Bench::new(json!({}));
        // `python3` by itself is the daemon's own.
        let runs_it = ["/usr/bin/env", "python3", "-c", leaves];
        let exec = runs_it.into_iter().chain(["/bin/sh", "-c", BLOCKS]);
        bench.launch.flow.exec = Some(exec.map(str::to_owned).collect());
        let at = bench.launch.flow.at.clone();
        let running = bench.loads().await.unwrap();
        let ran = tokio::spawn(running.clone().run(bench.told.clone()));
        until("the worker is up", || at.join("up").exists()).await;
        let (worker, child) = (numbered(&at.join("up")), numbered(&at.join("child")));
        running.stop();
        running.force();
        bench.runs_out(20).await;
        let ran = tokio::time::timeout(Duration::from_secs(5), ran).await;
        let left: Vec<i32> = [worker, child]
            .into_iter()
            .filter(|one| runs(*one))
            .collect();
        for one in &left {
            // SAFETY: a plain system call on what was started here.
            unsafe { libc::kill(*one, libc::SIGKILL) };
        }
        assert!(ran.is_ok(), "{leaves:?}: the run ends");
        assert_eq!(ran.unwrap().unwrap().unwrap(), Outcome::Stopped);
        assert!(left.is_empty(), "{leaves:?}: {left:?} are left");
    }
}

/// REQ-DAEMON-014: an environment made from another that does not close holds up neither the end
/// of the run nor what is written of it.
#[tokio::test(flavor = "multi_thread")]
async fn a_derived_environment_that_does_not_close_keeps_no_run_from_its_end() {
    let bench = Bench::new(json!({
        "envs": [env("one", &["SubdirEnvMixin"], json!({}))],
    }));
    let spec = bench.launch.spec.clone();
    let mut ran = Box::pin(bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        for path in ["fine", "stuck", "last"] {
            let how = json!({"kind": "subdir", "subdir": path});
            let derive = json!({"env": call["envs"]["one"]["env"], "how": how});
            wire.call("env.derive", derive).await?;
        }
        wire.ends(&call, true).await?;
        Ok(json!({"value": 1}))
    }));
    let ended = async {
        loop {
            tokio::select! {
                ran = &mut ran => return ran,
                () = bench.passes(31) => {}
            }
        }
    };
    let ran = tokio::time::timeout(Duration::from_secs(20), ended).await;
    assert_eq!(ran.expect("it ended").unwrap(), Outcome::Done(json!(1)));
    assert_eq!(bench.record().ended(), Some(Ending::Done));
    assert_eq!(bench.record().lines().pop().unwrap().0, "usage");
    // The one that hangs keeps no other open.
    until("the others are closed", || {
        let log = bench.envs.log();
        ["fine", "last", "one-0", "work"]
            .iter()
            .all(|one| log.contains(&format!("closed {one}")))
    })
    .await;
}

/// A call that is over is not kept whole: what it was handed still answers as it did, and its
/// record is let go of.
#[tokio::test(flavor = "multi_thread")]
async fn a_call_that_is_over_leaves_little_behind() {
    let bench = Bench::with(
        json!({
            "agents": [agent("worker", json!(null))],
            "envs": [env("one", &["ShellEnvMixin"], json!({}))],
        }),
        FakeAgent::new("Fake1", []),
    );
    let spec = bench.launch.spec.clone();
    let flow = json!({
        "agents": [agent("a", json!(null))], "envs": [env("e", &["ShellEnvMixin"], json!({}))],
    });
    let held = &bench;
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let given = |of: &Value, agent: &str, env: &str| {
            json!({
                "agents": {"a": of["agents"][agent]["agent"]},
                "envs": {"e": of["envs"][env]["env"]},
            })
        };
        let mut last = Value::Null;
        for _ in 0..20 {
            let said = begins(&top, flow.clone(), given(&top, "worker", "one"));
            let sub = wire.call("call.begin", said).await?;
            let agent = &sub["agents"]["a"]["agent"];
            let session = wire.opens(agent).await?;
            wire.turns(&sub, (agent, &session), json!(null)).await?;
            wire.ends(&sub, true).await?;
            last = json!({"sub": sub, "session": session});
        }
        lock(&held.openings).clear();
        for one in held.record().calls() {
            // The double's own, and the one looked at here.
            assert_eq!(Arc::strong_count(&one), 2);
        }
        let (sub, session) = (&last["sub"], &last["session"]);
        let status = wire
            .call("call.status", json!({"call": sub["call"]}))
            .await?;
        assert!(status["usage"].is_object());
        let status = json!({"session": session});
        assert!(wire.call("session.status", status).await?["usage"].is_object());
        let agent = &sub["agents"]["a"]["agent"];
        let why = wire.turns(sub, (agent, session), json!(null)).await;
        let why = why.unwrap_err();
        assert_eq!(why.kind(), "SessionError", "{why:?}");
        let why = wire.opens(agent).await.unwrap_err();
        assert_eq!(why.kind(), "FlowCancelled");
        assert_eq!(why.message, "local/top:FLOW: local/top:FLOW has ended");
        assert_eq!(wire.ends(sub, true).await.unwrap_err().kind(), "Conflict");
        // It may have answered with what it was handed, which then fills another's roles.
        let next = begins(&top, flow.clone(), given(sub, "a", "e"));
        let next = wire.call("call.begin", next).await?;
        let env = &next["envs"]["e"]["env"];
        let echo = json!({"env": env, "argv": ["echo", "x"]});
        let echo = wire.call("env.exec", echo).await;
        assert!(echo.is_ok(), "{echo:?}");
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// REQ-DAEMON-014: what goes wrong here is told as that, and not as a refusal: it has no code.
#[tokio::test(flavor = "multi_thread")]
async fn what_went_wrong_here_is_no_refusal() {
    let mut bench = Bench::new(json!({"envs": [env("one", &[], json!({}))]}));
    bench.launch.task = "unwritable".into();
    let ran = bench.runs(|_| async { panic!("never run") });
    let why = ran.await.unwrap_err();
    assert_eq!((why.kind.as_str(), why.code), ("InternalError", None));

    let mut bench = Bench::new(json!({"envs": [env("one", &[], json!({}))]}));
    bench.launch.envs[0].1 = "broken".into();
    let why = bench.loads().await.unwrap().run(bench.told.clone()).await;
    let why = why.unwrap_err();
    assert_eq!((why.kind.as_str(), why.code), ("InternalError", None));
}

/// A worker signalled after a stop, or one that ends without a word, is no failure of its flow.
#[tokio::test(flavor = "multi_thread")]
async fn a_worker_lost_once_it_was_told_to_stop_ends_the_run_as_stopped() {
    for stopped in [true, false] {
        let bench = Bench::new(json!({}));
        let running = bench.loads().await.unwrap();
        let stops = running.clone();
        let worker = &bench;
        let ran = bench.drives(running, Wire::default(), |wire: Wire| async move {
            if stopped {
                stops.stop();
                wire.takes("rpc.cancel").await;
            }
            // SAFETY: a plain system call on a process this test started.
            unsafe { libc::kill(worker.worker(), libc::SIGTERM) };
            std::future::pending().await
        });
        let ran = ran.await;
        assert_eq!(ran.is_ok(), stopped, "{ran:?}");
        let ended = bench.record().ended();
        let lost = Ending::Failed("FlowRuntimeError".into());
        assert_eq!(ended, Some(if stopped { Ending::Stopped } else { lost }));
    }
}
