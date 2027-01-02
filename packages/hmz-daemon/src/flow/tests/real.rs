//! The engine with the worker Humanize brings, and not this test, at the other end of the wire:
//! that alone holds one to the other. Its agents and environments are doubles.

use std::path::Path;
use std::sync::Arc;
use std::time::Duration;

use serde_json::{Value, json};

use super::bench::Bench;
use super::ending::until;
use crate::epic::{Making, events, journal};
use crate::flow::Declaring;
use crate::run::ending::ending;
use crate::seam::Failure;
use crate::seam::fake::{FakeAgent, Takes};
use crate::seam::flow::Declares;
use crate::seam::money::Usage;
use crate::seam::reach::SystemClock;
use crate::seam::run::Outcome;
use crate::session::lock;

const FLOW: &str = r#"
import asyncio, datetime, os, time
import pydantic
from hmz.flows import *

async def look(): return {"rows": [1]}
class Coder(Agent, SteeringAgentMixin, ForkInPlaceAgentMixin):
    tools = (ReflectiveTool("look", "Looks.", look),)
class Agents(AgentCollection):
    coder: Coder
    user: Outworlder
class Box(Env, ShellEnvMixin, FilesEnvMixin, TemporaryClonedDirEnvMixin, ScratchDirEnvMixin): ...
class Envs(EnvCollection):
    box: Box
class Bench(Env, ShellEnvMixin): ...
class Pools(EnvPoolCollection):
    farm: EnvPool[Bench]
class Params(FlowParams):
    size: int = 3
class Plan(pydantic.BaseModel):
    steps: list[str]
class Subs(EnvCollection):
    box: Box
class Coders(AgentCollection):
    coder: Coder

@flow(resumable=True)
async def sub(task, *, agents: Coders, envs: Subs, params: FlowParams, ctx):
    ctx.state["n"] = ctx.state.get("n", 0) + 1
    agent = agents["coder"]
    said = await agent.run(task, session=await agent.spawn(), env=envs["box"])
    return [said, ctx.state["n"]]

@flow(resumable=True)
async def main(task, *, agents: Agents, envs: Envs, params: Params, pools: Pools, ctx):
    print("hello")
    coder, box = agents["coder"], envs["box"]
    out = {"task": task, "size": params.size, "was": str(ctx.state.get("was"))}
    ctx.state["was"] = float("inf")
    session = await coder.spawn()
    out["one"] = await coder.run("one", session=session)
    out["plan"] = (await coder.run("two", session=session, output_schema=Plan)).steps
    out["exec"] = (await box.exec(["/bin/sh", "-c", "echo hi; exit 2"])).returncode
    big = b"x" * 300_000
    await box.write("big", big)
    out["big"] = await box.read("big") == big
    async with box.derive_temp_clone("c") as clone:
        out["clone"] = (await clone.exec(["true"])).returncode
    async with pools["farm"].acquire() as one:
        out["farm"] = (await one.exec(["true"])).returncode
    out["sub"] = await sub("part", agents={"coder": coder}, envs={"box": box}, params={})
    user = agents["user"]
    asked = await user.run("which?", session=await user.spawn(), output_schema=Plan)
    out["asked"] = asked.steps
    try:
        await coder.steer("late", session=session)
    except SessionError as why:
        out["late"] = str(why)
    try:
        await coder.run("three", session=session)
    except HarnessThrottled as why:
        out["throttled"] = str(why)
    return out

class Lone(AgentCollection):
    coder: Coder

@flow
async def waits(task, *, agents: Lone, envs: EnvCollection, params: FlowParams, ctx):
    coder = agents["coder"]
    session = await coder.spawn()
    async def steers():
        while not os.path.exists(task): await asyncio.sleep(0.02)
        with open(task) as file: word = file.read()
        await coder.steer(word, session=session)
    steering = asyncio.create_task(steers())
    try:
        said = await coder.run("wait", session=session)
    except BaseException as why:
        print("saw", type(why).__name__, flush=True)
        raise
    print("answered", len(said), flush=True)
    await asyncio.sleep(60)

@flow
async def outer(task, *, agents: Lone, envs: EnvCollection, params: FlowParams, ctx):
    try:
        await waits(task, agents={"coder": agents["coder"]}, envs={}, params={}, budget=Budget(duration=datetime.timedelta(seconds=60)))
    except BaseException as why:
        return [type(why).__name__, str(why)]

@flow
async def catches(task, *, agents: Lone, envs: EnvCollection, params: FlowParams, ctx):
    coder = agents["coder"]
    own = None if task == "call" else Budget(duration=datetime.timedelta(seconds=30), graceful=task == "both")
    try:
        await coder.run("wait", session=await coder.spawn(), budget=own)
    except BudgetExceeded as why:
        if not why.own: await asyncio.sleep(60)
        print("its own", flush=True)
    return "went on"

@flow
async def hard(task, *, agents: Lone, envs: EnvCollection, params: FlowParams, ctx):
    over = Budget(duration=datetime.timedelta(seconds=60 if task != "own" else 600), graceful=False)
    try:
        return await catches(task, agents={"coder": agents["coder"]}, envs={}, params={}, budget=over)
    except BudgetExceeded as why:
        return [type(why).__name__, str(why)]

@flow
async def blocks(task, *, agents: AgentCollection, envs: EnvCollection, params: FlowParams, ctx):
    print("blocking", flush=True)
    time.sleep(300)

@flow
async def raises(task, *, agents: AgentCollection, envs: EnvCollection, params: FlowParams, ctx):
    raise ValueError("mine")

def failed():
    error = EnvCommandFailed("it did not work")
    error.returncode = 7
    return error

@flow
async def refuses(task, *, agents: AgentCollection, envs: EnvCollection, params: FlowParams, ctx):
    from hmz.sdk import Refused
    class Stop(Refused, CostExceeded): ...
    if task == "stops": raise Stop("declined")
    if task == "alone": raise Refused("declined")
    causes = {"over": CostExceeded("over"), "busy": HarnessThrottled("busy"), "command": failed()}
    raise Refused("declined") from causes[task]
"#;

const ENTRIES: [&str; 8] = [
    "main", "waits", "outer", "catches", "hard", "blocks", "raises", "refuses",
];

/// One case, given no longer than a minute: one that hangs fails, and holds up nobody.
pub async fn limited<T>(case: impl Future<Output = T>) -> T {
    let ran = tokio::time::timeout(Duration::from_secs(60), case).await;
    ran.expect("it ends within 60 s")
}

fn agent(turns: Vec<Takes>) -> Arc<FakeAgent> {
    FakeAgent::serving("Fake1", &["steering", "fork-in-place"], turns)
}

/// Makes the flow of a bench a package of a source, run by the worker Humanize brings on the
/// interpreter of this repository, with records made as the daemon makes them.
pub fn packs(bench: &mut Bench, source: &str, entries: &[&str], entry: &str) -> Declaring {
    let at = bench.launch.flow.at.clone();
    let mut manifest = "format = \"1\"\ntype = \"flow\"\nname = \"demo\"\n".to_owned();
    for one in entries {
        manifest += &format!("[entries.{one}]\nfunction = \"__init__:{one}\"\n");
    }
    std::fs::write(at.join("hmz.toml"), manifest).unwrap();
    std::fs::write(at.join("__init__.py"), source).unwrap();
    let python = concat!(env!("CARGO_MANIFEST_DIR"), "/../../.venv/bin/python");
    assert!(
        Path::new(python).exists(),
        "{python} is not there: `uv sync --all-extras` makes it"
    );
    let command = [python, "-Pm", "hmz.flows.worker"];
    bench.launch.flow.exec = Some(command.map(str::to_owned).into());
    entry.clone_into(&mut bench.launch.flow.entry);
    bench.records = Some(Arc::new(Making(bench.places())));
    Declaring {
        places: bench.places(),
        far: None,
        workspace: bench.launch.workspace.clone(),
        clock: Arc::new(SystemClock),
        workers: bench.workers.clone(),
    }
}

/// What the refs of the flow of a bench begin with: it is named by its path.
fn place(bench: &Bench) -> String {
    let at = bench.launch.flow.at.canonicalize().unwrap();
    at.to_string_lossy().into_owned()
}

/// An epic of one of the flows above, declared and its params written by the worker itself.
async fn bench(entry: &str, takes: Vec<Takes>) -> Bench {
    let mut bench = Bench::with(json!({}), agent(takes));
    let declaring = packs(&mut bench, FLOW, &ENTRIES, entry);
    bench.launch.spec = declaring.describe(&bench.launch.flow).await.unwrap();
    let given = match entry {
        "main" => json!({"size": 5}),
        _ => json!({}),
    };
    let given = given.as_object().unwrap().clone();
    let params = declaring.params(&bench.launch.flow, given.clone()).await;
    assert_eq!(params.unwrap(), given);
    bench.launch.params = given;
    if !["blocks", "raises", "refuses"].contains(&entry) {
        bench.launch.agents = vec![("coder".into(), vec!["fake/model".into()])];
    }
    bench
}

pub fn printed(bench: &Bench) -> Vec<String> {
    let all = bench.told.all().into_iter();
    all.filter(|one| one.0 == "printed")
        .map(|one| one.1)
        .collect()
}

/// How the record of an epic says it ended, and the class it names.
pub fn ended(at: &Path) -> [Value; 2] {
    let all = events(&journal(at));
    let last = all.into_iter().rfind(|one| one["event"] == "ended");
    let last = last.expect("it says how it ended");
    ["how", "error"].map(|one| last.get(one).cloned().unwrap_or_default())
}

/// A flow that does a little of
/// everything, and the epic that picks it up, with the state of the flow and of the one it calls.
#[tokio::test(flavor = "multi_thread")]
async fn a_whole_flow_runs_and_is_picked_up() {
    let turns = || {
        let answers = |said: &str| Takes::Answers(said.to_owned(), Usage::default());
        vec![
            answers("done"),
            answers("```json\n{\"steps\": [\"a\"]}\n```"),
            answers("part done"),
            Takes::Fails(Failure::new("HarnessThrottled", "slow down")),
        ]
    };
    let mut bench = limited(bench("main", turns())).await;
    bench.launch.envs = vec![
        ("box".into(), "same".into()),
        ("farm".into(), "farm".into()),
    ];
    for (was, nth) in [("None", 1), ("inf", 2)] {
        // The first is no answer of what was asked for.
        let answers = [json!({"steps": 3}), json!({"steps": ["b"]})];
        lock(&bench.person.answers).extend(answers);
        let running = bench.loads().await.unwrap();
        let ran = limited(running.clone().run(bench.told.clone())).await;
        let Outcome::Done(mut value) = ran.unwrap() else {
            panic!("it returned")
        };
        let late = value["late"].take();
        assert!(late.as_str().is_some_and(|one| !one.is_empty()), "{late}");
        assert_eq!(
            value,
            json!({
                "task": "do it", "size": 5, "was": was, "one": "done", "plan": ["a"], "exec": 2,
                "big": true, "clone": 0, "farm": 0, "sub": ["part done", nth], "asked": ["b"],
                "late": null, "throttled": "slow down",
            })
        );
        let at = running.at().unwrap();
        assert_eq!(ended(&at), [json!("done"), json!(null)]);
        bench.launch.resume = Some(at);
        bench.agent = agent(turns());
    }
    assert_eq!(printed(&bench), ["hello", "hello"]);
}

/// A turn steered to its end past the deadline of the call around it answers the
/// flow first, however long the answer is, and the call is ended then.
#[tokio::test(flavor = "multi_thread")]
async fn a_deadline_reaches_the_flow_after_the_answer() {
    for said in ["enough".to_owned(), "long ".repeat(40_000)] {
        limited(async {
            let mut bench = bench("outer", vec![Takes::Waits]).await;
            let word = bench.home.path().join("word");
            word.to_str().unwrap().clone_into(&mut bench.launch.task);
            let running = bench.loads().await.unwrap();
            let ran = tokio::spawn(running.run(bench.told.clone()));
            until("a turn is asked", || !bench.agent.asked().is_empty()).await;
            bench.runs_out(60).await;
            std::fs::write(word.with_extension("part"), &said).unwrap();
            std::fs::rename(word.with_extension("part"), &word).unwrap();
            let up = json!([
                "DurationExceeded",
                format!("{}:waits: its budget's duration is spent", place(&bench))
            ]);
            assert_eq!(ran.await.unwrap().unwrap(), Outcome::Done(up));
            assert_eq!(printed(&bench), [format!("answered {}", said.len())]);
        })
        .await;
    }
}

/// A flow catches the end of a budget of its own turn and goes on. That of its call
/// ends it, whether it is cut off in its turn or has caught what the turn failed with.
#[tokio::test(flavor = "multi_thread")]
async fn a_flow_goes_on_after_its_own_deadline_alone() {
    let own = || Takes::Fails(Failure::new("DurationExceeded", "coder: too long"));
    let up = |bench: &Bench| {
        json!([
            "DurationExceeded",
            format!("{}:catches: its budget's duration is spent", place(bench))
        ])
    };
    for (task, takes, says) in [
        ("own", own(), None),
        ("call", Takes::Waits, Some(up)),
        ("both", Takes::Waits, Some(up)),
    ] {
        limited(async {
            let mut bench = bench("hard", vec![takes]).await;
            let says = says.map_or_else(|| json!("went on"), |up| up(&bench));
            task.clone_into(&mut bench.launch.task);
            let running = bench.loads().await.unwrap();
            let ran = tokio::spawn(running.run(bench.told.clone()));
            until("a turn is asked", || !bench.agent.asked().is_empty()).await;
            // The turn that fails by itself leaves no deadline to wait for.
            if task != "own" {
                bench.runs_out(60).await;
            }
            assert_eq!(ran.await.unwrap().unwrap(), Outcome::Done(says), "{task}");
            let printed = printed(&bench);
            assert_eq!(printed.contains(&"its own".to_owned()), task == "own");
        })
        .await;
    }
}

/// A flow that raises, one told to stop, and one that hears nothing
/// of that and is killed.
#[tokio::test(flavor = "multi_thread")]
async fn a_flow_that_raises_is_stopped_or_blocks_ends_as_it_did() {
    let ran = async |bench: &Bench, begun: bool| {
        let running = bench.loads().await.unwrap();
        let ran = tokio::spawn(running.clone().run(bench.told.clone()));
        if begun {
            let goes = || !bench.agent.asked().is_empty() || !printed(bench).is_empty();
            until("it goes", goes).await;
            running.stop();
            if bench.launch.flow.entry == "blocks" {
                running.force();
            }
            // What is given a while to go by itself is ended after it.
            while !ran.is_finished() {
                bench.passes(5).await;
            }
        }
        (ran.await.unwrap(), ended(&running.at().unwrap()))
    };
    limited(async {
        let bench = bench("raises", Vec::new()).await;
        let (ran, ended) = ran(&bench, false).await;
        let why = ran.unwrap_err();
        assert_eq!(
            (why.kind.as_str(), why.message.as_str()),
            ("Raised", "mine")
        );
        assert_eq!(why.fields["type"], "ValueError");
        assert_eq!(ended, [json!("failed"), json!(null)]);
    })
    .await;
    for (entry, prints) in [("waits", "saw CancelledError"), ("blocks", "blocking")] {
        limited(async {
            let bench = bench(entry, vec![Takes::Waits]).await;
            let (ran, ended) = ran(&bench, true).await;
            assert_eq!(ran.unwrap(), Outcome::Stopped, "{entry}");
            assert_eq!(ended, [json!("stopped"), json!(null)]);
            assert_eq!(printed(&bench), [prints]);
        })
        .await;
    }
}

/// An epic whose flow refuses it ends as refused, whatever else its class is, and
/// names what of the flow API it was refused for.
#[tokio::test(flavor = "multi_thread")]
async fn a_flow_that_refuses_ends_its_epic_as_refused() {
    for (task, error, fields) in [
        ("stops", "", json!({})),
        ("alone", "", json!({})),
        ("over", "", json!({})),
        ("busy", "HarnessThrottled", json!({})),
        ("command", "EnvCommandFailed", json!({"returncode": 7})),
    ] {
        limited(async {
            let mut bench = bench("refuses", Vec::new()).await;
            bench.launch.task = task.into();
            let running = bench.loads().await.unwrap();
            let ran = running.clone().run(bench.told.clone()).await;
            let end = ending(ran);
            assert_eq!(
                (end.how, end.error.as_str(), end.why.as_str()),
                ("refused", error, "declined"),
                "{task}"
            );
            assert_eq!(json!(end.fields), fields, "{task}");
            assert_eq!(ended(&running.at().unwrap())[0], "failed", "{task}");
        })
        .await;
    }
}
