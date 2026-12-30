//! A flow stopped, forced or killed at each moment of a call, and the epic that picks it up; and
//! one steered at each.

use std::path::Path;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

use crate::wire::flow::FlowSpec;
use futures_util::stream::{self, StreamExt};
use serde_json::{Value, json};

use super::bench::{Bench, Wire, agent, runs};
use super::crowd::usage;
use super::ending::{none_is_left, until};
use super::real::{ended, limited, packs, printed};
use super::steps::{Moment, Said, Stepped, Steps, Then};
use crate::epic::{outlay, picks_up};
use crate::flow::journal::RESUME;
use crate::seam::Failure;
use crate::seam::flow::Declares;
use crate::seam::money::Usage;
use crate::seam::record::{Ending, Records};
use crate::seam::run::{Outcome, Running};

const FLOW: &str = r#"
import asyncio, os
from hmz.flows import *

class Coder(Agent, SteeringAgentMixin): ...
class Lone(AgentCollection):
    coder: Coder

@flow(resumable=True)
async def part(task, *, agents: Lone, envs: EnvCollection, params: FlowParams, ctx):
    if "said" not in ctx.state:
        coder = agents["coder"]
        ctx.state["said"] = await coder.run(task, session=await coder.spawn())
    return ctx.state["said"]

@flow(resumable=True)
async def steps(task, *, agents: Lone, envs: EnvCollection, params: FlowParams, ctx):
    with open("pid", "w") as file: file.write(str(os.getpid()))
    coder = agents["coder"]
    for n in range(5):
        if n < len(ctx.state.get("done", [])): continue
        if n == 2:
            said = await part(str(n), agents={"coder": coder}, envs={}, params={})
        else:
            said = await coder.run(str(n), session=await coder.spawn())
        ctx.state["done"] = [*ctx.state.get("done", []), said]
    return ctx.state["done"]

@flow
async def steered(task, *, agents: Lone, envs: EnvCollection, params: FlowParams, ctx):
    coder, out = agents["coder"], []
    session = await coder.spawn()
    async def steers(n):
        while not os.path.exists(f"steer-{n}"): await asyncio.sleep(0.002)
        try:
            await coder.steer(f"word {n}", session=session)
        except SessionError as why:
            print(n, "refused", flush=True)
        else:
            print(n, "taken", flush=True)
    for n in range(5):
        steering = asyncio.create_task(steers(n))
        out.append(await coder.run(str(n), session=session))
        await steering
    return out
"#;

const ENTRIES: [&str; 3] = ["steps", "part", "steered"];

/// What ends a run before its flow does.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Cut {
    Stop,
    Force,
    /// Its worker is killed.
    Kill,
}

impl Cut {
    pub const ALL: [Self; 3] = [Self::Stop, Self::Force, Self::Kill];

    /// Does it to a run whose flow is at a directory, where it wrote its worker's number.
    pub fn does(self, running: &dyn Running, at: &Path) {
        match self {
            Self::Stop => running.stop(),
            Self::Force => running.force(),
            Self::Kill => {
                let pid = std::fs::read_to_string(at.join("pid")).unwrap();
                let pid: i32 = pid.parse().unwrap();
                // SAFETY: a plain system call on the worker this test started.
                assert_eq!(unsafe { libc::kill(pid, libc::SIGKILL) }, 0);
            }
        }
    }

    pub fn came_to(self, ran: &Result<Outcome, Failure>) {
        match (self, ran) {
            (Self::Stop | Self::Force, Ok(Outcome::Stopped)) => {}
            (Self::Kill, Err(why)) if why.kind == "FlowRuntimeError" => {}
            _ => panic!("{self:?}: {ran:?}"),
        }
    }

    /// How the record says it ended.
    pub fn recorded(self) -> [Value; 2] {
        match self {
            Self::Stop | Self::Force => [json!("stopped"), json!(null)],
            Self::Kill => [json!("failed"), json!("FlowRuntimeError")],
        }
    }
}

/// The turns `steps` takes.
const TURNS: u8 = 5;
/// The ones a cut lands in: two of the flow's own, before and after it called another, and the one
/// of that call. None is the last: a flow that is over before it hears of a stop is done.
const TARGETS: [&str; 3] = ["1", "2", "3"];
/// The one that has a call around it.
const CALLED: &str = "2";

/// Every moment there is, those of a call first and last, and whether the turn gets any further by itself.
const MOMENTS: [(Moment, Then); 11] = [
    (Moment::Begun, Then::GoesOn),
    (Moment::Opening, Then::GoesOn),
    (Moment::Opening, Then::Holds),
    (Moment::Asked, Then::GoesOn),
    (Moment::Asked, Then::Holds),
    (Moment::UnderWay, Then::GoesOn),
    (Moment::UnderWay, Then::Holds),
    (Moment::Answered, Then::GoesOn),
    (Moment::Answered, Then::Holds),
    (Moment::Counted, Then::GoesOn),
    (Moment::Over, Then::GoesOn),
];

/// An epic of one of the flows above, which declares what it did before, where that is known.
async fn bench(entry: &str, declared: Option<FlowSpec>) -> Bench {
    let mut bench = Bench::new(json!({}));
    let declaring = packs(&mut bench, FLOW, &ENTRIES, entry);
    let at = bench.launch.flow.at.to_string_lossy().into_owned();
    bench.launch.spec = match declared {
        Some(declared) => FlowSpec { at, ..declared },
        None => declaring.describe(&bench.launch.flow).await.unwrap(),
    };
    bench.launch.agents = vec![("coder".into(), vec!["fake/model".into()])];
    bench
}

/// Has the turns and the records of a bench say their moments.
fn steps(bench: &mut Bench, records: &Arc<dyn Records>) -> Arc<Steps> {
    let steps = Steps::new(|_| 0.125);
    bench.agents = Some(Arc::new(Stepped(steps.clone())));
    bench.records = Some(Arc::new(Said(records.clone(), steps.clone())));
    steps
}

/// Which steps the journal of an epic holds the answers of.
fn kept(epic: &Path) -> Vec<String> {
    let lines = std::fs::read_to_string(epic.join(RESUME)).unwrap();
    let lines = lines.lines().map(|one| serde_json::from_str(one).unwrap());
    let set: Vec<Value> = lines.filter(|one: &Value| one["t"] == "set").collect();
    let last = |key: &str| set.iter().rfind(|one| one["key"] == *key);
    let done = last("done").map_or(0, |one| one["value"].as_array().unwrap().len());
    let part = last("said").is_some();
    let all = (0..TURNS.into()).filter(|one| *one < done || (*one == 2 && part));
    all.map(|one| one.to_string()).collect()
}

/// REQ-FLOW-017, REQ-FLOW-023, REQ-DAEMON-044: cut at any moment, a run says all it spent and
/// leaves nothing open, and the epic that picks it up does what was not kept, and that alone.
async fn is_cut(mut bench: Bench, cut: Cut, target: &'static str, (at, then): (Moment, Then)) {
    let case = format!("{cut:?} at {at:?} of {target}, {then:?}");
    let making = bench.records.clone().unwrap();
    let steps_of = steps(&mut bench, &making);
    // One given up is still leaving while the rest of the run ends.
    steps_of.lags(Duration::from_millis(100));
    let running = bench.loads().await.unwrap();
    let (home, cuts) = (bench.launch.flow.at.clone(), running.clone());
    let done = AtomicBool::new(false);
    let landed = Arc::new(AtomicBool::new(false));
    let lands = landed.clone();
    steps_of.at(move |moment, of| {
        if moment != at || of != target || done.swap(true, Ordering::SeqCst) {
            // None after it gets anywhere, however long the flow takes to hear that it is cut.
            let is_after = moment == Moment::Asked && lands.load(Ordering::SeqCst);
            return if is_after && of != target {
                Then::Holds
            } else {
                Then::GoesOn
            };
        }
        cut.does(&*cuts, &home);
        lands.store(true, Ordering::SeqCst);
        then
    });
    let ran = running.clone().run(bench.told.clone()).await;
    assert!(landed.load(Ordering::SeqCst), "{case}: it came to that");
    cut.came_to(&ran);
    let first = running.at().unwrap();
    assert_eq!(ended(&first), cut.recorded(), "{case}");
    let spent = steps_of.spent();
    let said = |spent: Usage| json!({"cost": spent.cost, "output_tokens": spent.output_tokens, "seconds": 0.0});
    assert_eq!(usage(&*running), said(spent), "{case}");
    assert!(steps_of.is_closed(), "{case}: a session is open");
    assert!(!runs(bench.worker()), "{case}: the worker is there");
    none_is_left(&bench);
    // Its worker is told nothing went wrong, and prints nothing.
    assert_eq!(printed(&bench), [""; 0], "{case}");
    assert!(picks_up(&bench.places(), &first), "{case}");

    let kept = kept(&first);
    let left: Vec<String> = (0..TURNS)
        .map(|one| one.to_string())
        .filter(|one| !kept.contains(one))
        .collect();
    // What the flow had gone on from is kept, whatever came after.
    let mut before = steps_of.asked();
    let last = before.pop();
    if at == Moment::Over {
        before.extend(last);
    }
    let is_kept = before.iter().all(|one| kept.contains(one));
    let least = target.parse::<usize>().unwrap();
    assert!(
        kept.len() >= least && is_kept,
        "{case}: {kept:?} of {before:?}"
    );
    let again = steps(&mut bench, &making);
    bench.launch.resume = Some(first.clone());
    let running = bench.loads().await.unwrap();
    let ran = running.clone().run(bench.told.clone()).await;
    let all: Vec<String> = (0..TURNS).map(|one| format!("did {one}")).collect();
    assert_eq!(ran.unwrap(), Outcome::Done(json!(all)), "{case}");
    assert_eq!(again.asked(), left, "{case}");
    assert_eq!(usage(&*running), said(again.spent()), "{case}");
    // Along the line each turn is counted, and each once.
    let whole = outlay(&running.at().unwrap()).expect("it is known");
    let both = spent.cost + again.spent().cost;
    assert!((whole.cost - both).abs() < 1e-9, "{case}: {whole:?}");
}

async fn all_are_cut(cut: Cut) {
    let declared: FlowSpec = bench("steps", None).await.launch.spec;
    let all = TARGETS
        .iter()
        .flat_map(|target| MOMENTS.map(|moment| (*target, moment)));
    let there = |(target, (at, _)): &(&str, (Moment, Then))| {
        *target == CALLED || !matches!(at, Moment::Begun | Moment::Over)
    };
    let cases = all.filter(there).map(|(target, moment)| {
        let declared = declared.clone();
        async move {
            let bench = bench("steps", Some(declared)).await;
            limited(is_cut(bench, cut, target, moment)).await;
        }
    });
    stream::iter(cases)
        .buffer_unordered(4)
        .collect::<Vec<()>>()
        .await;
}

#[tokio::test(flavor = "multi_thread")]
async fn a_run_stopped_at_any_moment_goes_on_where_it_was() {
    all_are_cut(Cut::Stop).await;
}

#[tokio::test(flavor = "multi_thread")]
async fn a_run_forced_at_any_moment_goes_on_where_it_was() {
    all_are_cut(Cut::Force).await;
}

#[tokio::test(flavor = "multi_thread")]
async fn a_run_whose_worker_is_killed_at_any_moment_goes_on_where_it_was() {
    all_are_cut(Cut::Kill).await;
}

/// REQ-FLOW-015: a word goes into the turn that is under way, or whoever says it is told that
/// none is. It is never lost, and never changes another turn.
#[tokio::test(flavor = "multi_thread")]
async fn a_word_said_at_any_moment_is_taken_or_refused() {
    let at = [
        Moment::Opening,
        Moment::Asked,
        Moment::UnderWay,
        Moment::Answered,
        Moment::Counted,
    ];
    limited(async {
        let mut bench = bench("steered", None).await;
        let making = bench.records.clone().unwrap();
        let steps = steps(&mut bench, &making);
        let (home, told) = (bench.launch.flow.at.clone(), bench.told.clone());
        steps.at(move |moment, of| {
            // What is about to be written down is of no one turn.
            if moment == Moment::Keeping || at[of.parse::<usize>().unwrap()] != moment {
                return Then::GoesOn;
            }
            std::fs::write(home.join(format!("steer-{of}")), "").unwrap();
            // The turn gets no further until the flow has said its word and was answered.
            let said = [format!("{of} taken"), format!("{of} refused")];
            let began = Instant::now();
            tokio::task::block_in_place(|| {
                while !told.all().iter().any(|one| said.contains(&one.1)) {
                    assert!(began.elapsed().as_secs() < 20, "{moment:?}: it is answered");
                    std::thread::sleep(Duration::from_millis(2));
                }
            });
            Then::GoesOn
        });
        let ran = bench.loads().await.unwrap().run(bench.told.clone()).await;
        let answers = json!(["did 0", "did 1", "word 2", "did 3", "did 4"]);
        assert_eq!(ran.unwrap(), Outcome::Done(answers));
        let printed = printed(&bench);
        let said = [
            "0 refused",
            "1 refused",
            "2 taken",
            "3 refused",
            "4 refused",
        ];
        assert_eq!(printed, said);
    })
    .await;
}

/// REQ-DAEMON-028: a run that is forced was stopped, though no turn of its goes on or begins from
/// then on: its flow is told to stop before it is told that, whatever thread is busy.
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn a_flow_that_is_forced_hears_that_it_is_to_stop_first() {
    let flow = json!({"agents": [agent("coder", json!(null))]});
    let mut bench = Bench::new(flow);
    let steps = Steps::new(|_| 0.0);
    bench.agents = Some(Arc::new(Stepped(steps.clone())));
    let running = bench.loads().await.unwrap();
    let [forced, asked] = [(); 2].map(|()| Arc::new(AtomicBool::new(false)));
    let (forces, sees, asks) = (running.clone(), forced.clone(), asked.clone());
    steps.at(move |moment, _| {
        if moment != Moment::Asked {
            return Then::GoesOn;
        }
        if sees.load(Ordering::SeqCst) {
            asks.store(true, Ordering::SeqCst);
        } else {
            let (forces, sees, asks) = (forces.clone(), sees.clone(), asks.clone());
            let runtime = tokio::runtime::Handle::current();
            let nudges = runtime.clone();
            // By a task of its own, whatever thread the turn is on, and one that no other task of
            // the runtime began. What runs the flow is woken by it, and is then the next on the
            // thread of this task: no other thread takes it while this one is busy.
            let forces = async move {
                forces.force();
                sees.store(true, Ordering::SeqCst);
                // Another thread is to look for what comes in, where this one did last.
                std::thread::spawn(move || drop(nudges.spawn(async {})));
                let began = Instant::now();
                // Another turn is asked for before it looks, too.
                while !asks.load(Ordering::SeqCst) && began.elapsed() < Duration::from_secs(10) {
                    std::thread::sleep(Duration::from_millis(1));
                }
            };
            std::thread::spawn(move || drop(runtime.spawn(forces)));
        }
        Then::Holds
    });
    let spec = bench.launch.spec.clone();
    let ran = bench.drives(running, Wire::default(), |wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let coder = &top["agents"]["coder"]["agent"];
        let session = wire.opens(coder).await?;
        let first = wire.turns(&top, (coder, &session), json!(null));
        let second = async {
            until("it is forced", || forced.load(Ordering::SeqCst)).await;
            let other = wire.opens(coder).await?;
            wire.turns(&top, (coder, &other), json!(null)).await
        };
        // It fails by whichever it is told first to have failed.
        tokio::select! {
            said = first => said,
            said = second => said,
        }
    });
    assert_eq!(ran.await.unwrap(), Outcome::Stopped);
    assert!(asked.load(Ordering::SeqCst));
    assert_eq!(bench.record().ended(), Some(Ending::Stopped));
}
