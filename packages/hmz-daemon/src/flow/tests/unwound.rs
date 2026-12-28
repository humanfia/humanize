//! How a flow unwinds that is forced to end, as the host of it closing does too: as one that is
//! stopped, but with no agent, and for a while alone.

use std::sync::Arc;
use std::time::Duration;

use serde_json::{Value, json};

use super::bench::{Bench, env};
use super::ending::until;
use super::real::{ended, limited, packs, printed};
use crate::flow::running::Flowing;
use crate::seam::fake::{FakeAgent, Takes};
use crate::seam::flow::Declares;
use crate::seam::run::{Outcome, Running};

/// Its task names a file that a flow waits for as it unwinds, so that what stands meanwhile can
/// be looked at.
const FLOW: &str = r#"
import asyncio, os, time
from hmz.flows import *

class Box(Env, ShellEnvMixin): ...
class Agents(AgentCollection):
    coder: Agent
class Envs(EnvCollection):
    box: Box

async def goes(task):
    while not os.path.exists(task): await asyncio.sleep(0.02)

@flow(resumable=True)
async def unwinds(task, *, agents: Agents, envs: Envs, params: FlowParams, ctx):
    coder = agents["coder"]
    session = await coder.spawn()
    try:
        await coder.run("wait", session=session)
    except BaseException as why:
        print("saw", type(why).__name__, flush=True)
        raise
    finally:
        await goes(task)
        for again in (session, None):
            try:
                await coder.run("more", session=again or await coder.spawn())
            except BaseException as why:
                print(type(why).__name__, why, flush=True)
        ran = await envs["box"].exec(["/bin/sh", "-c", "echo hi; exit 2"])
        ctx.state["left"] = ran.returncode
        ctx.state["session"] = session
        print("unwound", flush=True)

@flow
async def shields(task, *, agents: Agents, envs: Envs, params: FlowParams, ctx):
    turn = asyncio.create_task(agents["coder"].run("wait", session=await agents["coder"].spawn()))
    try:
        await asyncio.shield(turn)
    except asyncio.CancelledError:
        print("cancelled", flush=True)
    try:
        await turn
    except SessionError as why:
        return str(why)

@flow
async def fails(task, *, agents: Agents, envs: Envs, params: FlowParams, ctx):
    coder = agents["coder"]
    try:
        await coder.run("wait", session=await coder.spawn())
    except asyncio.CancelledError:
        await coder.run("more", session=await coder.spawn())

@flow
async def stays(task, *, agents: Agents, envs: Envs, params: FlowParams, ctx):
    coder = agents["coder"]
    try:
        await coder.run("wait", session=await coder.spawn())
    except asyncio.CancelledError:
        print("cancelled", flush=True)
    await goes(task)
    try:
        await coder.run("more", session=await coder.spawn())
    except SessionError as why:
        print(why, flush=True)
    await asyncio.sleep(600)

async def hears(session):
    print("heard", flush=True)

@flow
async def blocks(task, *, agents: Agents, envs: Envs, params: FlowParams, ctx):
    coder = agents["coder"]
    coder.on_session_end(hears)
    try:
        await coder.run("wait", session=await coder.spawn())
    except asyncio.CancelledError:
        print("cancelled", flush=True)
        time.sleep(600)

@flow
async def sleeps(task, *, agents: Agents, envs: Envs, params: FlowParams, ctx):
    coder = agents["coder"]
    coder.on_session_end(hears)
    try:
        await coder.run("wait", session=await coder.spawn())
    except asyncio.CancelledError:
        print("cancelled", flush=True)
        await asyncio.sleep(600)

@flow
async def hangs(task, *, agents: Agents, envs: Envs, params: FlowParams, ctx):
    async def leaves(session):
        print("heard", flush=True)
        await asyncio.sleep(600)
    coder = agents["coder"]
    coder.on_session_end(leaves)
    await coder.run("wait", session=await coder.spawn())
"#;

const ENTRIES: [&str; 7] = [
    "unwinds", "shields", "fails", "stays", "blocks", "sleeps", "hangs",
];

/// An epic of one of the flows above, with its first turn open.
async fn turning(entry: &str) -> (Bench, Arc<Flowing>, tokio::task::JoinHandle<Ran>) {
    let agent = FakeAgent::new("Fake1", [Takes::Waits]);
    let mut bench = Bench::with(json!({"envs": [env("box", &[], json!({}))]}), agent);
    let declaring = packs(&mut bench, FLOW, &ENTRIES, entry);
    bench.launch.spec = declaring.describe(&bench.launch.flow).await.unwrap();
    bench.launch.agents = vec![("coder".into(), vec!["fake/model".into()])];
    let goes = bench.home.path().join("goes");
    goes.to_str().unwrap().clone_into(&mut bench.launch.task);
    let running = bench.flowing().await.unwrap();
    let ran = tokio::spawn(running.clone().run(bench.told.clone()));
    until("a turn is asked", || !bench.agent.asked().is_empty()).await;
    (bench, running, ran)
}

type Ran = Result<Outcome, crate::seam::Failure>;

/// REQ-DAEMON-028: a flow that is forced unwinds as one that is stopped: what it does with its
/// environments and what it saves then is done and saved, a conversation too, and the epic has
/// ended after. What its agents run is ended at once, and it has no turn more, in one conversation
/// or in another.
#[tokio::test(flavor = "multi_thread")]
async fn a_forced_flow_unwinds_and_spends_no_more() {
    for how in ["force", "stop, force"] {
        limited(async {
            let (bench, running, ran) = turning("unwinds").await;
            if how != "force" {
                running.stop();
                until("it unwinds", || printed(&bench).len() == 1).await;
            }
            running.force();
            until("its harness is ended", || {
                bench.agent.rested() == ["Fake1-1"]
            })
            .await;
            assert!(!ran.is_finished(), "{how}: it unwinds still");
            bench.passes(1).await;
            std::fs::write(bench.home.path().join("goes"), "").unwrap();
            assert_eq!(ran.await.unwrap().unwrap(), Outcome::Stopped, "{how}");
            let refused = "SessionError Fake1 was stopped";
            assert_eq!(
                printed(&bench),
                ["saw CancelledError", refused, refused, "unwound"],
                "{how}"
            );
            assert_eq!(bench.agent.asked().len(), 1, "{how}: no turn more");
            assert_eq!(bench.agent.sessions().0, ["Fake1-1"], "{how}");
            let at = running.at().unwrap();
            assert_eq!(ended(&at), [json!("stopped"), json!(null)]);
            let kept = std::fs::read_to_string(at.join("resume.jsonl")).unwrap();
            let set: Vec<Value> = kept
                .lines()
                .map(|one| serde_json::from_str::<Value>(one).unwrap())
                .filter(|one| one["t"] == "set")
                .collect();
            let keys: Vec<&Value> = set.iter().map(|one| &one["key"]).collect();
            assert_eq!(keys, ["left", "session"], "{how}: {set:?}");
            assert_eq!(set[0]["value"], 2);
            assert!(set[1]["value"].to_string().contains("Fake1-1"), "{set:?}");
        })
        .await;
    }
}

/// REQ-DAEMON-028: a turn a flow goes on waiting for as it unwinds fails for it, and one that
/// catches its being forced and returns is done.
#[tokio::test(flavor = "multi_thread")]
async fn a_turn_still_waited_for_fails_as_its_flow_is_forced() {
    limited(async {
        let (bench, running, ran) = turning("shields").await;
        running.force();
        until("it goes on", || printed(&bench) == ["cancelled"]).await;
        bench.runs_out(1).await;
        let said = Outcome::Done(json!("Fake1 was stopped"));
        assert_eq!(ran.await.unwrap().unwrap(), said);
        assert_eq!(ended(&running.at().unwrap()), [json!("done"), json!(null)]);
    })
    .await;
}

/// REQ-DAEMON-028: what a flow raises as it unwinds is what its epic failed with, forced or not.
#[tokio::test(flavor = "multi_thread")]
async fn a_forced_flow_that_raises_has_failed() {
    limited(async {
        let (bench, running, ran) = turning("fails").await;
        running.force();
        bench.runs_out(1).await;
        let why = ran.await.unwrap().unwrap_err();
        let said = (why.kind.as_str(), why.message.as_str());
        assert_eq!(said, ("SessionError", "Fake1 was stopped"));
        let how = ended(&running.at().unwrap());
        assert_eq!(how, [json!("failed"), json!("SessionError")]);
    })
    .await;
}

/// REQ-DAEMON-028: a flow that does not unwind is ended 15 s after it was first forced, however
/// often it is, and no agent of its works meanwhile.
#[tokio::test(flavor = "multi_thread")]
async fn a_forced_flow_that_does_not_unwind_is_ended() {
    limited(async {
        let (bench, running, ran) = turning("stays").await;
        running.stop();
        until("it is told", || printed(&bench) == ["cancelled"]).await;
        bench.passes(60).await;
        assert!(!ran.is_finished(), "only a forced one is held to a time");
        running.force();
        bench.is_waited(15).await;
        std::fs::write(bench.home.path().join("goes"), "").unwrap();
        bench.passes(1).await;
        let refused = ["cancelled", "Fake1 was stopped"];
        until("it has no turn more", || printed(&bench) == refused).await;
        bench.passes(9).await;
        running.force();
        bench.passes(4).await;
        tokio::time::sleep(Duration::from_millis(200)).await;
        let there = running.at().unwrap();
        let over = || std::fs::read_to_string(there.join("epic.jsonl")).unwrap();
        assert!(!over().contains(r#""event": "ended""#), "it has its 15 s");
        bench.passes(1).await;
        assert_eq!(ran.await.unwrap().unwrap(), Outcome::Stopped);
        assert_eq!(ended(&there), [json!("stopped"), json!(null)]);
        assert_eq!(bench.agent.sessions().0, ["Fake1-1"], "it opened no other");
        assert_eq!(bench.agent.asked().len(), 1);
    })
    .await;
}

/// REQ-DAEMON-028: 15 s after it was forced an epic has ended, though its flow keeps its worker
/// from hearing anything, or what it hung on the end of a conversation does not return. Nothing
/// more of it is run then.
#[tokio::test(flavor = "multi_thread")]
async fn nothing_a_forced_flow_holds_up_is_waited_for_longer() {
    let cases = [
        ("blocks", "cancelled"),
        ("sleeps", "cancelled"),
        ("hangs", "heard"),
    ];
    for (entry, says) in cases {
        limited(async {
            let (bench, running, ran) = turning(entry).await;
            bench.agent.tells_its_end();
            running.force();
            until("it is told", || printed(&bench) == [says]).await;
            bench.is_waited(15).await;
            bench.passes(14).await;
            tokio::time::sleep(Duration::from_millis(200)).await;
            assert!(!ran.is_finished(), "{entry}: it has its 15 s");
            bench.passes(1).await;
            let ran = tokio::time::timeout(Duration::from_secs(10), ran).await;
            let ran = ran.unwrap_or_else(|_| panic!("{entry}: it is waited for still"));
            assert_eq!(ran.unwrap().unwrap(), Outcome::Stopped, "{entry}");
            let how = ended(&running.at().unwrap());
            assert_eq!(how, [json!("stopped"), json!(null)], "{entry}");
            assert_eq!(printed(&bench), [says], "{entry}");
        })
        .await;
    }
}
