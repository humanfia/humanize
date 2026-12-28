use std::collections::VecDeque;
use std::path::PathBuf;

use async_trait::async_trait;
use proptest::prelude::*;
use tokio::sync::Notify;

use super::*;
use crate::seam::env::EnvDriver;
use crate::seam::money::{Counting, Usage};
use crate::seam::run::{
    ChatSpec, Chatting, EpicSpec, HeldEnv, LiveCall, Outcome, Outworlder, Person, Running, Told,
    mono,
};

mod telling;

/// A flow that goes until it is told to end, however it is stopped.
pub(super) struct Flow {
    calls: Mutex<Vec<LiveCall>>,
    at: Mutex<Option<PathBuf>>,
    budget: Mutex<Value>,
    attempt: String,
    /// Whether stopping it ends it.
    heeds: bool,
    pub(super) ends: Notify,
    told: Mutex<Option<Arc<dyn Told>>>,
}

#[async_trait]
impl Running for Flow {
    fn kind(&self) -> &'static str {
        "flow"
    }
    fn flow(&self) -> &str {
        "a-flow"
    }
    fn about(&self) -> Map<String, Value> {
        members(json!({"attempt": self.attempt}))
    }
    fn budget(&self) -> Option<Value> {
        Some(lock(&self.budget).clone())
    }
    fn usage(&self) -> Usage {
        Usage {
            cost: 0.5,
            output_tokens: 7,
            counting: Counting::Exact,
            ..Usage::default()
        }
    }
    fn at(&self) -> Option<PathBuf> {
        lock(&self.at).clone()
    }
    fn envs(&self) -> Vec<HeldEnv> {
        Vec::new()
    }
    fn roots(&self) -> Vec<(String, Arc<dyn EnvDriver>)> {
        Vec::new()
    }
    fn calls(&self) -> Vec<LiveCall> {
        lock(&self.calls).clone()
    }
    fn board(&self) -> Option<Arc<Board>> {
        None
    }
    async fn run(self: Arc<Self>, told: Arc<dyn Told>) -> Result<Outcome, Failure> {
        *lock(&self.told) = Some(told);
        self.ends.notified().await;
        lock(&self.told).take();
        Ok(Outcome::Stopped)
    }
    fn stop(&self) {
        if self.heeds {
            self.ends.notify_one();
        }
    }
    fn force(&self) {
        self.stop();
    }
}

/// Gives each flow it holds in turn, once it is let.
struct Flows(Mutex<VecDeque<Arc<Flow>>>, Notify);

#[async_trait]
impl Runs for Flows {
    fn chat(&self, _: ChatSpec, _: Arc<dyn Person>) -> Result<Arc<dyn Chatting>, Failure> {
        unreachable!("no chat is started")
    }
    async fn epic(
        &self,
        _spec: EpicSpec,
        _outworlder: Arc<dyn Outworlder>,
    ) -> Result<Arc<dyn Running>, Failure> {
        self.1.notified().await;
        let next = lock(&self.0).pop_front();
        next.map(|one| one as Arc<dyn Running>)
            .ok_or_else(|| Failure::new("InternalError", "it does not load"))
    }
}

pub(super) fn flow(attempt: &str, heeds: bool) -> Arc<Flow> {
    Arc::new(Flow {
        calls: Mutex::default(),
        at: Mutex::default(),
        budget: Mutex::new(json!({"cost": 1.0})),
        attempt: attempt.to_owned(),
        heeds,
        ends: Notify::new(),
        told: Mutex::default(),
    })
}

pub(crate) struct Held {
    _root: tempfile::TempDir,
    pub(crate) host: Arc<Host>,
    flows: Arc<Flows>,
}

/// A host with nothing going in it.
pub(crate) fn idle() -> Held {
    held("", [])
}

/// A host that keeps the end of a run nobody was there to be told of.
pub(crate) async fn kept() -> Held {
    let one = flow("attempt-1", true);
    let held = held("", [one.clone()]);
    let (client, _) = held.attach(None);
    held.starts(&client, "attempt-1").await;
    held.host.loses_all();
    one.ends.notify_one();
    let ends = async {
        while held.host.status()["ended"].is_null() {
            tokio::time::sleep(TICK / 100).await;
        }
    };
    let ends = tokio::time::timeout(TICK * 100, ends).await;
    ends.expect("its run ends");
    assert!(!held.host.is_idle());
    held
}

pub(super) fn held(slot: &str, flows: impl IntoIterator<Item = Arc<Flow>>) -> Held {
    let root = tempfile::tempdir().unwrap();
    let flows = Flows(Mutex::new(flows.into_iter().collect()), Notify::new());
    let flows = Arc::new(flows);
    let host = Host::new(Places::under(root.path()), "/work", slot, flows.clone());
    Held {
        _root: root,
        host,
        flows,
    }
}

pub(super) type Told_ = Arc<Mutex<Vec<Value>>>;

impl Held {
    pub(super) fn attach(&self, since: Option<Since>) -> (String, Told_) {
        let told: Told_ = Arc::default();
        let hears = told.clone();
        let heard: Heard = Arc::new(move |message| lock(&hears).push(message));
        let client = self.host.attach("somebody", "cli", heard, true, since);
        (client.unwrap(), told)
    }

    async fn asks(&self, client: &str, said: Value) -> Done {
        self.host.asked(client, members(said)).await
    }

    pub(super) async fn starts(&self, client: &str, attempt: &str) -> u64 {
        self.flows.1.notify_one();
        let said = json!({"do": "start", "flow": "a-flow", "attempt": attempt});
        let run = self.asks(client, said).await.unwrap()["run"].clone();
        tokio::task::yield_now().await;
        run.as_u64().unwrap()
    }
}

fn why(done: Done) -> String {
    done.unwrap_err().why
}

fn of(told: &Told_, kind: &str) -> Vec<Value> {
    let told = lock(told);
    told.iter()
        .filter(|one| one["type"] == kind)
        .cloned()
        .collect()
}

/// REQ-DAEMON-039: when a question was asked is said to a daemon that asks for that, and is no part
/// of how the host stands.
#[tokio::test(start_paused = true)]
async fn req_daemon_039_when_a_question_was_asked_is_said_apart() {
    let held = held("", [flow("attempt-1", true)]);
    let (client, _) = held.attach(None);
    let run = held.starts(&client, "attempt-1").await;
    let (host, before) = (held.host.clone(), super::runs::wall());
    tokio::spawn(async move {
        let shaped = super::questions::Shaped::default();
        host.waits(run, "outworlder", "Which?", &[], Some(false), shaped)
            .await
    });
    tokio::task::yield_now().await;
    let mut pending = held.host.status()["pending"].clone();
    assert_eq!(pending[0]["text"], json!("Which?"));
    assert_eq!(pending[0].get("at"), None);
    held.host.when_asked(&mut pending);
    assert!(pending[0]["at"].as_f64().unwrap() >= before);
}

/// REQ-DAEMON-019: a start is among the host's starting from its taking until its run has put
/// its epic in place, or ended.
#[tokio::test(start_paused = true)]
async fn req_daemon_019_a_start_is_said_until_it_is_settled() {
    let (one, two) = (flow("attempt-1", true), flow("attempt-2", false));
    let held = held("", [one.clone(), two.clone()]);
    let (client, _) = held.attach(None);
    let starting = || held.host.status()["starting"].clone();
    let asked = {
        let (host, client) = (held.host.clone(), client.clone());
        tokio::spawn(async move {
            let said = json!({"do": "start", "flow": "a-flow", "attempt": "attempt-1"});
            host.asked(&client, members(said)).await
        })
    };
    tokio::task::yield_now().await;
    assert_eq!(starting(), json!(["attempt-1"]));
    let again = held
        .asks(&client, json!({"do": "start", "flow": "b"}))
        .await;
    assert_eq!(why(again), "a flow is already starting");
    held.flows.1.notify_one();
    assert_eq!(asked.await.unwrap().unwrap()["attempt"], json!("attempt-1"));
    assert_eq!(starting(), json!(["attempt-1"]));
    let again = held
        .asks(&client, json!({"do": "start", "flow": "b"}))
        .await;
    assert_eq!(why(again), "a flow is already running");

    // A run stopping prevents none, and each start is said in the order it was taken.
    held.asks(&client, json!({"do": "stop"})).await.unwrap();
    held.starts(&client, "attempt-2").await;
    *lock(&two.at) = Some("/epics/two".into());
    assert_eq!(starting(), json!([]));
    assert_eq!(held.host.status()["epic"], json!("two"));

    // One that does not load is settled as it is refused.
    held.asks(&client, json!({"do": "stop"})).await.unwrap();
    held.flows.1.notify_one();
    let said = json!({"do": "start", "flow": "a-flow", "attempt": "attempt-3"});
    assert_eq!(why(held.asks(&client, said).await), "it does not load");
    assert_eq!(starting(), json!([]));
}

/// REQ-DAEMON-019: how far a call is is said as its flow said it, as text where it is no finite
/// number: null is of one that has said nothing.
#[tokio::test(start_paused = true)]
async fn req_daemon_019_how_far_a_call_is_is_said_whatever_it_is() {
    let one = flow("attempt-1", false);
    let far = |done: Option<f64>, total: Option<f64>| LiveCall {
        done,
        total,
        ..LiveCall::default()
    };
    // A flow may count towards what it knows no end of, and may have said nothing.
    *lock(&one.calls) = vec![
        far(Some(1.0), Some(f64::INFINITY)),
        far(Some(f64::NEG_INFINITY), Some(f64::NAN)),
        far(Some(2.5), None),
        far(None, None),
    ];
    let held = held("", [one.clone()]);
    let (client, told) = held.attach(None);
    held.starts(&client, "attempt-1").await;
    tokio::time::sleep(TICK * 2).await;
    let snapped = of(&told, "calls").pop().unwrap();
    for calls in [&held.host.status()["calls"], &snapped["calls"]] {
        let calls = calls.as_array().unwrap().iter();
        let said: Vec<Value> = calls
            .map(|one| json!([one["done"], one["total"]]))
            .collect();
        assert_eq!(
            json!(said),
            json!([
                [1.0, "Infinity"],
                ["-Infinity", "NaN"],
                [2.5, null],
                [null, null]
            ])
        );
    }
}

/// REQ-DAEMON-019: the calls of every run still going are said, the oldest run's first, each
/// naming the one it is of by its place among them all, and how far it says it is.
#[tokio::test(start_paused = true)]
async fn req_daemon_019_every_call_going_is_said() {
    // Of a run that keeps no journal, every call is told as 0.
    let call = |number: u64, id: u64, parent: Option<u64>, since: f64| LiveCall {
        number,
        id,
        parent,
        canonical: format!("local/{number}"),
        name: number.to_string(),
        depth: u32::from(parent.is_some()),
        since,
        ..LiveCall::default()
    };
    let (one, two) = (flow("attempt-1", false), flow("attempt-2", false));
    let now = mono();
    let done = |done, total, one| LiveCall {
        done: Some(done),
        total,
        ..one
    };
    *lock(&one.calls) = vec![
        done(7.0, Some(f64::INFINITY), call(1, 0, None, now)),
        done(f64::NAN, None, call(2, 0, Some(1), now)),
    ];
    *lock(&two.calls) = vec![
        call(1, 4, None, now),
        call(2, 5, Some(1), now),
        call(3, 6, Some(2), now),
    ];
    let held = held("", [one.clone(), two.clone()]);
    let (client, told) = held.attach(None);
    held.starts(&client, "attempt-1").await;
    assert_eq!(
        why(held.asks(&client, json!({"do": "unknown"})).await),
        "no such request: 'unknown'"
    );
    held.asks(&client, json!({"do": "stop"})).await.unwrap();
    assert!(
        why(held.asks(&client, json!({"do": "stop"})).await)
            .starts_with("the flow is already stopping")
    );
    held.asks(&client, json!({"do": "force"})).await.unwrap();
    assert_eq!(held.host.status()["state"], json!("stopping"));
    held.starts(&client, "attempt-2").await;

    let status = held.host.status();
    let each = |name: &str| {
        let calls = status["calls"].as_array().unwrap().iter();
        calls.map(|one| one[name].clone()).collect::<Value>()
    };
    assert_eq!(each("parent"), json!([null, 0, null, 2, 3]));
    assert_eq!(each("id"), json!([0, 0, 4, 5, 6]));
    // A number JSON has none for is said by its name.
    assert_eq!(each("done"), json!([7.0, "NaN", null, null, null]));
    assert_eq!(each("total"), json!(["Infinity", null, null, null, null]));
    assert_eq!(
        status["flows"],
        json!(["local/1", "local/2", "local/1", "local/2", "local/3"])
    );
    tokio::time::sleep(TICK * 2).await;
    let calls = of(&told, "calls").pop().unwrap();
    assert_eq!(calls["calls"].as_array().unwrap().len(), 5);
    assert_eq!(calls["calls"][0]["since"], json!(now));

    one.ends.notify_one();
    tokio::time::sleep(TICK * 2).await;
    let calls = of(&told, "calls").pop().unwrap();
    assert_eq!(calls["calls"][1]["parent"], json!(0), "{calls}");
}

/// REQ-DAEMON-019: what a run spent is said once a second at most, and at once where what it is
/// held to changes; a snapshot that has not changed is not said again.
#[tokio::test(start_paused = true)]
async fn req_daemon_019_snapshots_are_said_as_they_change() {
    let one = flow("attempt-1", true);
    let held = held("", [one.clone()]);
    let (client, told) = held.attach(None);
    held.starts(&client, "attempt-1").await;
    tokio::time::sleep(Duration::from_secs(4)).await;
    let usage = of(&told, "usage");
    assert_eq!(
        usage.len(),
        3,
        "none, none of this run, and what it spent: {usage:#?}"
    );
    assert_eq!(usage[2]["usage"]["output_tokens"], json!(7));
    *lock(&one.budget) = json!({"cost": 2.0});
    tokio::time::sleep(TICK).await;
    assert_eq!(of(&told, "usage").len(), 4);
    assert_eq!(of(&told, "usage")[3]["budget"], json!({"cost": 2.0}));
    let runs = of(&told, "run").len();
    *lock(&one.at) = Some("/epics/one".into());
    tokio::time::sleep(TICK).await;
    assert_eq!(of(&told, "run").len(), runs + 1);
    assert_eq!(of(&told, "run").pop().unwrap()["epic"], json!("one"));
}

/// REQ-DAEMON-028: a run that is forced is stopping until it has ended, to whoever asks and to
/// every frontend: nobody takes it for over while its flow unwinds.
#[tokio::test(start_paused = true)]
async fn a_forced_run_is_stopping_until_it_has_ended() {
    let one = flow("attempt-1", false);
    let held = held("", [one.clone()]);
    let (client, told) = held.attach(None);
    let state = |told: &Told_| of(told, "run").pop().unwrap()["state"].clone();
    held.starts(&client, "attempt-1").await;
    for _ in 0..2 {
        let said = held.asks(&client, json!({"do": "force"})).await.unwrap();
        assert_eq!(said["closed"], json!(0));
        tokio::time::sleep(TICK * 2).await;
        assert_eq!(held.host.status()["state"], json!("stopping"));
        assert_eq!(state(&told), json!("stopping"));
        let (_, late) = held.attach(None);
        assert_eq!(state(&late), json!("stopping"));
        assert!(of(&told, "ended").is_empty());
        assert!(!held.host.is_idle());
    }
    let why = why(held.asks(&client, json!({"do": "stop"})).await);
    assert!(why.starts_with("the flow is already stopping"), "{why}");
    assert_eq!(of(&told, "stopping").len(), 1, "it is told once");
    one.ends.notify_one();
    tokio::time::sleep(TICK).await;
    assert_eq!(state(&told), json!("idle"));
    assert_eq!(held.host.status()["state"], json!("idle"));
    assert_eq!(of(&told, "ended").len(), 1);
}

/// REQ-DAEMON-026: closing waits for the runs once, however often it is asked, and tells every
/// frontend why it is let go of.
#[tokio::test(start_paused = true)]
async fn req_daemon_026_closing_waits_once() {
    let held = held("", [flow("attempt-1", false)]);
    let (client, told) = held.attach(None);
    held.starts(&client, "attempt-1").await;
    let began = Instant::now();
    held.asks(&client, json!({"do": "quit"})).await.unwrap();
    held.host.close().await;
    assert_eq!(began.elapsed().as_secs(), LETTING_GO.as_secs());
    let last = lock(&told).last().cloned().unwrap();
    assert_eq!(last, json!({"type": "gone", "why": "the host was closed"}));
    assert_eq!(
        why(held.asks(&client, json!({"do": "status"})).await),
        "this frontend is not attached"
    );
    let heard: Heard = Arc::new(|_| ());
    assert!(held.host.attach("late", "cli", heard, true, None).is_none());
}

/// REQ-DAEMON-019: a run that ended with nobody there is kept for whoever comes first.
#[tokio::test(start_paused = true)]
async fn req_daemon_019_an_end_nobody_saw_is_kept() {
    let one = flow("attempt-1", true);
    let held = held("", [one.clone()]);
    let (client, _) = held.attach(None);
    held.starts(&client, "attempt-1").await;
    held.host.detach(&client);
    one.ends.notify_one();
    tokio::time::sleep(TICK).await;
    assert!(!held.host.is_idle());
    let (client, told) = held.attach(None);
    assert_eq!(of(&told, "ended").len(), 1);
    held.host.detach(&client);
    assert!(held.host.is_idle());
}

/// REQ-DAEMON-019: records past what is kept go, the oldest first, and are counted; a place no
/// longer kept is answered with all there is.
#[tokio::test(start_paused = true)]
async fn req_daemon_019_the_oldest_records_go() {
    let held = held("", []);
    let text = "x".repeat(1 << 18);
    for _ in 0..140 {
        held.host.printed(&text);
    }
    let (client, told) = held.attach(None);
    let live = of(&told, "live").pop().unwrap();
    let kept = of(&told, "printed");
    let elided = live["elided"].as_u64().unwrap();
    assert!(elided > 0);
    assert_eq!(kept.len() as u64 + elided, 140);
    assert_eq!(kept[0]["seq"], json!(elided + 1));
    let epoch = of(&told, "welcome")[0]["epoch"]
        .as_str()
        .unwrap()
        .to_owned();
    let since = |seq| Some((epoch.clone(), seq));
    assert_eq!(of(&held.attach(since(1)).1, "printed").len(), kept.len());
    assert_eq!(
        of(&held.attach(since(elided)).1, "printed").len(),
        kept.len()
    );
    assert_eq!(of(&held.attach(since(138)).1, "printed").len(), 2);

    held.host.falls_behind(&client);
    let last = lock(&told).last().cloned().unwrap();
    assert_eq!(last["why"], json!("too far behind; attach again"));
}

#[derive(Debug, Clone)]
enum Step {
    Says,
    Claims(usize),
    Cuts(usize),
    Attaches(usize),
}

fn steps() -> impl Strategy<Value = Vec<Step>> {
    let step = prop_oneof![
        4 => Just(Step::Says),
        1 => (0_usize..3).prop_map(Step::Claims),
        2 => (0_usize..3).prop_map(Step::Cuts),
        2 => (0_usize..3).prop_map(Step::Attaches),
    ];
    proptest::collection::vec(step, 1..80)
}

/// One frontend across its cuts: what it is attached as, and all it was told.
#[derive(Default)]
struct Follows {
    client: Option<String>,
    told: Told_,
    records: Vec<u64>,
    since: Option<Since>,
    snapshots: HashMap<String, Value>,
}

impl Follows {
    /// Reads what it was told since, as one attached anew where `whole`.
    fn reads(&mut self, whole: bool) {
        let told = std::mem::take(&mut *lock(&self.told));
        let live = told.iter().position(|one| one["type"] == "live");
        if whole {
            assert_eq!(told[0]["type"], "welcome");
            let snaps = told[..live.unwrap()]
                .iter()
                .filter(|one| one.get("seq").is_none());
            assert_eq!(snaps.count(), 12, "a welcome and every snapshot, once");
            let epoch = told[0]["epoch"].as_str().unwrap().to_owned();
            self.since.get_or_insert((epoch, 0));
        } else {
            assert_eq!(live, None);
        }
        for one in told {
            match one["seq"].as_u64().filter(|_| one["type"] != "live") {
                Some(seq) => self.records.push(seq),
                None => {
                    let kind = one["type"].as_str().unwrap().to_owned();
                    self.snapshots.insert(kind, one);
                }
            }
        }
        if let (Some(since), Some(last)) = (&mut self.since, self.records.last()) {
            since.1 = *last;
        }
    }
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(128))]

    /// REQ-DAEMON-019: however often a frontend is cut off and attaches again from where it was,
    /// it is told every record once and in order, and ends with every snapshot as it stands.
    #[test]
    fn req_daemon_019_no_record_is_lost_or_told_twice(steps in steps()) {
        let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        runtime.block_on(async {
            let held = held("", []);
            let mut all: [Follows; 3] = Default::default();
            let mut said = 0;
            for step in steps {
                match step {
                    Step::Says => {
                        said += 1;
                        held.host.printed(&said.to_string());
                    }
                    Step::Claims(at) => {
                        if let Some(client) = &all[at].client {
                            let asked = json!({"do": "claim", "role": format!("r{at}")});
                            held.asks(client, asked).await.unwrap();
                        }
                    }
                    Step::Cuts(at) => {
                        if let Some(client) = all[at].client.take() {
                            all[at].reads(false);
                            held.host.detach(&client);
                            lock(&all[at].told).clear();
                        }
                    }
                    Step::Attaches(at) if all[at].client.is_none() => {
                        let (client, told) = held.attach(all[at].since.clone());
                        (all[at].client, all[at].told) = (Some(client), told);
                        all[at].reads(true);
                    }
                    Step::Attaches(_) => {}
                }
            }
            let (_, fresh) = held.attach(None);
            for one in all.iter_mut().filter(|one| one.client.is_some()) {
                one.reads(false);
                assert_eq!(one.records, (1..=said).collect::<Vec<u64>>());
                for kind in ["clients", "claims", "away", "run", "pending", "usage"] {
                    assert_eq!(one.snapshots[kind], of(&fresh, kind)[0], "{kind}");
                }
            }
        });
    }
}
