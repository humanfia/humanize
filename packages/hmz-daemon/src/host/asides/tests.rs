use std::path::PathBuf;
use std::sync::{Arc, Mutex};

use crate::wire::harness::Access;
use crate::wire::harness::{Grant, Kept, Permission, Preset};
use async_trait::async_trait;
use serde_json::{Value, json};

use crate::envs::Environments;
use crate::host::lines::doubles::{Client, Flows, Held, settles};
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::agent::{AgentDriver, AgentSession, Opened, Opening};
use crate::seam::fake::{FakeAgent, FakeClock, FakeRecords, Takes, placed};
use crate::seam::reach::{Agents, Driving, Parts};
use crate::session::lock;

/// Agents of one harness, remembering how each was made and what each was opened with.
#[derive(Default)]
struct Making {
    /// What the turns of each agent come to, by the order they are made in.
    turns: Mutex<Vec<Vec<Takes>>>,
    made: Mutex<Vec<(String, String, Arc<FakeAgent>)>>,
    opened: Mutex<Vec<Opening>>,
    /// Why nothing is carried on, and why nothing is opened.
    unforked: Option<Failure>,
    unopened: Option<Failure>,
    /// How long an agent named takes to start, and each to close.
    starting: std::time::Duration,
    closing: std::time::Duration,
}

struct Made(Arc<Making>, Arc<FakeAgent>);

#[async_trait]
impl Agents for Opens {
    async fn open(&self, spec: &str, driving: Driving) -> Result<Arc<dyn AgentDriver>, Failure> {
        if !spec.starts_with("fake") {
            return Err(Failure::refused(400, format!("{spec} is no agent.")));
        }
        tokio::time::sleep(self.0.starting).await;
        Ok(self.0.makes(spec, &driving.name))
    }
}

struct Opens(Arc<Making>);

#[async_trait]
impl AgentDriver for Made {
    fn name(&self) -> &str {
        self.1.name()
    }
    fn harness(&self) -> &str {
        self.1.harness()
    }
    fn model(&self) -> &str {
        self.1.model()
    }
    fn effort(&self) -> &str {
        ""
    }
    fn provider(&self) -> &str {
        ""
    }
    fn capabilities(&self) -> std::collections::BTreeSet<String> {
        self.1.capabilities()
    }
    fn reflective(&self) -> std::collections::BTreeSet<String> {
        self.1.reflective()
    }
    async fn open(&self, opening: Opening) -> Result<Arc<dyn AgentSession>, Failure> {
        lock(&self.0.opened).push(opening.clone());
        let carries = opening.fork_of.is_some() || opening.carry_on.is_some();
        match (&self.0.unopened, &self.0.unforked) {
            (Some(why), _) => Err(why.clone()),
            (_, Some(why)) if carries => Err(why.clone()),
            _ => self.1.open(opening).await,
        }
    }
    async fn close(&self) {
        tokio::time::sleep(self.0.closing).await;
        self.1.close().await;
    }
}

impl Making {
    fn makes(self: &Arc<Self>, of: &str, name: &str) -> Arc<dyn AgentDriver> {
        let mut turns = lock(&self.turns);
        let turns = if turns.is_empty() {
            Vec::new()
        } else {
            turns.remove(0)
        };
        let agent = FakeAgent::serving(name, &["fork"], turns);
        lock(&self.made).push((of.to_owned(), name.to_owned(), agent.clone()));
        Arc::new(Made(self.clone(), agent))
    }

    fn held(self) -> (Arc<Self>, Held) {
        let making = Arc::new(self);
        let root = tempfile::tempdir().unwrap();
        let owner = crate::wire::env::Owner {
            pid: std::process::id().into(),
            started: String::new(),
            run: None,
        };
        let envs = Environments::new(Places::under(root.path()), owner, None);
        let held = Held::new(Flows {
            parts: Some(Parts {
                agents: Arc::new(Opens(making.clone())),
                envs: Arc::new(envs),
                records: Arc::new(FakeRecords::default()),
                clock: FakeClock::new(false),
            }),
            copies: Some({
                let making = making.clone();
                Arc::new(move |of, name| making.makes(&of.ident, name))
            }),
            ..Flows::default()
        });
        (making, held)
    }

    fn takes(turns: Vec<Takes>) -> Self {
        Self {
            turns: Mutex::new(vec![turns]),
            ..Self::default()
        }
    }

    fn agent(&self, at: usize) -> Arc<FakeAgent> {
        lock(&self.made)[at].2.clone()
    }

    fn openings(&self) -> Vec<Opening> {
        lock(&self.opened).clone()
    }
}

fn no(why: &str) -> Value {
    json!({"ok": false, "why": why})
}

/// The directories side conversations have here.
fn scratches(held: &Held) -> Vec<PathBuf> {
    let found = std::fs::read_dir(held.host.places.state.join("asides"));
    let found = found.into_iter().flatten();
    found.map(|one| one.unwrap().path()).collect()
}

fn worked() -> Opened {
    Opened {
        forks: true,
        kept: "/home/of/fake".into(),
        sessions: "/run/sessions".into(),
        permission: Some(Permission {
            preset: Preset::WorkspaceWrite,
            network: false,
            granular: Some(vec![
                Grant {
                    path: "/work/out".into(),
                    access: Access::Write,
                },
                Grant {
                    path: "/work/keys".into(),
                    access: Access::None,
                },
            ]),
        }),
        ..Opened::default()
    }
}

async fn open(by: &Client, said: Value, forked: bool) -> String {
    let said = by.asks("aside", said).await;
    let side = said["side"]
        .as_str()
        .expect("a side conversation")
        .to_owned();
    assert_eq!(said, json!({"ok": true, "side": side, "forked": forked}));
    side
}

/// `epic.aside`: asked of a session that forks, a side conversation goes on from it, writes
/// nothing, takes one turn at a time, and nobody else is told of it.
#[tokio::test(start_paused = true)]
async fn a_side_conversation_is_a_fork_that_writes_nothing() {
    let turns = vec![Takes::Answers("  it is\n".into(), Default::default())];
    let (making, held) = Making::takes(turns).held();
    let (alice, bob) = (held.client("alice"), held.client("bob"));
    let flow = held.started(&alice).await;
    let seat = flow.opened("NeiKos496", worked()).await;
    let heard = lock(&bob.heard).len();

    let about = json!({"key": "NeiKos496/1", "fork": true});
    let side = open(&alice, about, true).await;
    assert_eq!(side, "s1");
    let opening = &making.openings()[0];
    let of = opening.fork_of.clone().expect("a fork");
    assert_eq!(of.id(), seat.id());
    assert_eq!(opening.sessions, PathBuf::from("/run/sessions"));
    assert_eq!(opening.placement.spot.workdir, "/work");
    assert!(opening.skills.is_empty() && opening.tools.is_empty());
    assert!(opening.hooks.kinds().is_empty() && opening.memory.is_none());
    let granted = |path: &str, access| Grant {
        path: path.into(),
        access,
    };
    let reads = Permission {
        preset: Preset::ReadOnly,
        network: false,
        granular: Some(vec![
            granted("/work/out", Access::Read),
            granted("/work/keys", Access::None),
        ]),
    };
    assert_eq!(opening.permission, reads);
    let made = lock(&making.made)[0].clone();
    assert_eq!((&*made.0, &*made.1), ("NeiKos496-ident", "btw-NeiKos496/1"));

    let asked = json!({"side": side, "prompt": "is it?"});
    let said = alice.asks("aside", asked.clone()).await;
    assert_eq!(said, json!({"ok": true, "answer": "it is"}));
    // It is this frontend's alone, and no epic sees it.
    let refused = no("no aside s1 is open");
    assert_eq!(bob.asks("aside", asked.clone()).await, refused);
    assert_eq!(bob.asks("unaside", json!({"side": side})).await, refused);
    assert_eq!(lock(&bob.heard).len(), heard);

    let closed = alice.asks("unaside", json!({"side": side})).await;
    assert_eq!(closed, json!({"ok": true}));
    assert_eq!(making.agent(0).sessions().1.len(), 1);
    assert_eq!(scratches(&held), Vec::<PathBuf>::new());
    assert_eq!(alice.asks("aside", asked).await, refused);
}

/// `epic.aside`: a session its flow moved is asked where it works now, open or closed.
#[tokio::test(start_paused = true)]
async fn a_side_conversation_works_where_its_session_was_moved_to() {
    let (making, held) = Making::default().held();
    let alice = held.client("alice");
    let flow = held.started(&alice).await;
    let seat = flow.opened("NeiKos496", worked()).await;
    seat.relocate(placed("/moved")).await.unwrap();
    let about = json!({"key": "NeiKos496/1", "fork": true});
    open(&alice, about.clone(), true).await;
    flow.closes(&seat).await;
    open(&alice, about, true).await;
    let at = |one: &Opening| one.placement.spot.workdir.clone();
    let opened: Vec<_> = making.openings().iter().map(at).collect();
    assert_eq!(opened, ["/moved", "/moved"]);
}

/// `epic.aside`: where the harness cannot fork, a fork is refused, or none is asked for, a new
/// session of the same agent is opened, kept apart from the run's own.
#[tokio::test(start_paused = true)]
async fn a_side_conversation_that_is_no_fork_is_kept_apart() {
    let unforked = || Failure::new("SessionError", "it has landed no turn");
    for (fork, forks, refused) in [
        (false, true, None),
        (true, false, None),
        (true, true, Some(unforked())),
    ] {
        let tries = 1 + usize::from(refused.is_some());
        let (making, held) = Making {
            unforked: refused,
            ..Making::default()
        }
        .held();
        let alice = held.client("alice");
        let flow = held.started(&alice).await;
        flow.opened("NeiKos496", Opened { forks, ..worked() }).await;

        let about = json!({"key": "NeiKos496/1", "fork": fork});
        let side = open(&alice, about, false).await;
        let opened = making.openings();
        assert_eq!(opened.len(), tries);
        let last = opened.last().unwrap();
        assert!(last.fork_of.is_none() && last.carry_on.is_none());
        assert_eq!(scratches(&held), std::slice::from_ref(&last.sessions));
        assert_eq!(last.permission.preset, Preset::ReadOnly);

        alice.asks("unaside", json!({"side": side})).await;
        assert_eq!(scratches(&held), Vec::<PathBuf>::new());
    }
}

/// `epic.aside`: a session of the last epic can be asked once it has closed, and what is kept
/// of the side conversation is apart from what was kept of it.
#[tokio::test(start_paused = true)]
async fn a_closed_session_is_asked_from_what_was_kept() {
    let (making, held) = Making::default().held();
    let alice = held.client("alice");
    let flow = held.started(&alice).await;
    let seat = flow.opened("NeiKos496", worked()).await;
    flow.closes(&seat).await;
    flow.ends();
    settles().await;

    open(&alice, json!({"key": "NeiKos496/1", "fork": true}), true).await;
    let opening = &making.openings()[0];
    let seat: Arc<dyn AgentSession> = seat;
    let of = opening.fork_of.as_ref().expect("a fork");
    assert!(Arc::ptr_eq(of, &seat) && opening.carry_on.is_none());
    assert_eq!(lock(&making.made)[0].0, "NeiKos496-ident");
    assert_eq!(scratches(&held), std::slice::from_ref(&opening.sessions));
}

/// `epic.aside` with `runs`: a session an earlier epic kept is gone on from in a copy, and
/// where it cannot be, a new session of the agent is opened, in the directory given.
#[tokio::test(start_paused = true)]
async fn an_earlier_epics_session_is_carried_on_apart() {
    for (fork, refused, forked) in [
        (true, None, true),
        (
            true,
            Some(Failure::new("SessionError", "it is not there")),
            false,
        ),
        (false, None, false),
    ] {
        let (making, held) = Making {
            unforked: refused,
            ..Making::default()
        }
        .held();
        let alice = held.client("alice");
        let cwd = held.root.path().to_str().unwrap();
        let about = json!({
            "runs": "fake/model:high", "recall": "c0ffee4242", "kept": "/k", "cwd": cwd,
            "fork": fork,
        });
        let side = open(&alice, about, forked).await;
        assert_eq!(lock(&making.made)[0].1, "btw-c0ffee42");
        let opened = making.openings();
        let kept = Kept {
            harness: "fake".into(),
            id: "c0ffee4242".into(),
            at: "/k".into(),
        };
        assert_eq!(opened[0].carry_on, fork.then_some(kept));
        let last = opened.last().unwrap();
        assert_eq!(last.carry_on.is_some(), forked);
        assert_eq!(last.placement.spot.workdir, cwd);
        assert_eq!(last.permission.preset, Preset::ReadOnly);
        assert_eq!(scratches(&held), std::slice::from_ref(&last.sessions));
        alice.asks("unaside", json!({"side": side})).await;
        assert_eq!(scratches(&held), Vec::<PathBuf>::new());
    }
}

/// `epic.aside`, `epic.unaside`: what is refused, and that it leaves nothing behind.
#[tokio::test(start_paused = true)]
async fn a_side_conversation_about_nothing_is_refused() {
    let (_, held) = Making::default().held();
    let alice = held.client("alice");
    for (said, why) in [
        (
            json!({}),
            "an aside is about a conversation, or asks an agent",
        ),
        (
            json!({"key": "NeiKos496/9"}),
            "NeiKos496/9 has no conversation to ask",
        ),
        (json!({"side": "s9", "prompt": "hi"}), "no aside s9 is open"),
        (
            json!({"runs": "nonsense"}),
            "nonsense is not an agent that can be made here",
        ),
    ] {
        assert_eq!(alice.asks("aside", said).await, no(why));
    }
    let closed = alice.asks("unaside", json!({"side": "s1"})).await;
    assert_eq!(closed, no("no aside s1 is open"));

    let (making, held) = Making {
        unopened: Some(Failure::new("HarnessNotFound", "no fake here")),
        ..Making::default()
    }
    .held();
    let alice = held.client("alice");
    let cwd = held.root.path().canonicalize().unwrap();
    let gone = cwd.join("gone");
    let nowhere = format!("there is no directory {} on this machine", gone.display());
    for (at, (cwd, why)) in [(&cwd, "no fake here"), (&gone, &*nowhere)]
        .into_iter()
        .enumerate()
    {
        let said = alice.asks("aside", json!({"runs": "fake/model:high", "cwd": cwd}));
        assert_eq!(said.await, no(why));
        assert_eq!(scratches(&held), Vec::<PathBuf>::new());
        assert!(
            making.agent(at).is_closed(),
            "the agent is left open: {why}"
        );
    }

    // A process with nothing to open an agent with says that it cannot.
    let held = Held::new(Flows::default());
    let said = held
        .client("alice")
        .asks("aside", json!({"runs": "fake/model:high"}))
        .await;
    assert_eq!(said["code"], json!(-32603));
}

/// `epic.aside`: one question at a time, and a turn that fails says why and leaves the
/// conversation open.
#[tokio::test(start_paused = true)]
async fn one_question_is_answered_at_a_time() {
    let fails = Takes::Fails(Failure::new("HarnessError", "the model is gone"));
    let (making, held) = Making::takes(vec![fails, Takes::Waits]).held();
    let alice = held.client("alice");
    held.started(&alice).await.opened("A", worked()).await;
    let side = open(&alice, json!({"key": "A/1"}), false).await;
    let asks = |prompt: &str| alice.asks("aside", json!({"side": side, "prompt": prompt}));

    assert_eq!(asks("one").await, no("the model is gone"));
    let closes = async {
        settles().await;
        let busy = no("the aside is still answering the last question");
        assert_eq!(asks("three").await, busy);
        let closed = alice.asks("unaside", json!({"side": side})).await;
        assert_eq!(closed, json!({"ok": true}));
    };
    let (cut, ()) = tokio::join!(asks("two"), closes);
    assert_eq!(cut, no("The turn was interrupted."));
    assert_eq!(making.agent(0).asked().len(), 2);
}

/// REQ-DAEMON-034: a question being answered is a turn open where it works, and one asked while
/// files are put back is asked of its agent once they are.
#[tokio::test(start_paused = true)]
async fn req_daemon_034_a_side_question_is_a_turn_open_there() {
    let (making, held) = Making::takes(vec![Takes::Waits]).held();
    let alice = held.client("alice");
    held.started(&alice).await.opened("A", worked()).await;
    let side = open(&alice, json!({"key": "A/1"}), false).await;
    let host = held.host.clone();
    let working = || {
        let working = host.holds("two", None);
        host.unholds("two");
        working
    };
    assert!(working().is_empty());
    assert!(host.holds("one", None).is_empty());
    let answered = alice.asks("aside", json!({"side": side, "prompt": "one"}));
    let looks = async {
        settles().await;
        assert!(making.agent(0).asked().is_empty());
        assert!(working().is_empty());
        host.unholds("one");
        settles().await;
        assert_eq!(making.agent(0).asked().len(), 1);
        assert_eq!(
            json!(working()),
            json!([{"of": "an epic of ralph", "role": "btw", "workdir": "/work"}])
        );
        alice.asks("unaside", json!({"side": side})).await
    };
    tokio::join!(answered, looks);
    assert!(working().is_empty());
}

/// `epic.aside`: a side conversation closes with its client leaving, a new epic starting and
/// the host closing.
#[tokio::test(start_paused = true)]
async fn a_side_conversation_closes_with_what_it_was_opened_for() {
    let (making, held) = Making::default().held();
    let (alice, bob) = (held.client("alice"), held.client("bob"));
    let flow = held.started(&bob).await;
    flow.opened("A", worked()).await;
    let closed = |at: usize| making.agent(at).sessions().1.len();
    let about = json!({"key": "A/1"});
    open(&alice, about.clone(), false).await;
    let bobs = open(&bob, about.clone(), false).await;
    held.host.detach(&alice.id);
    settles().await;
    assert_eq!((closed(0), closed(1)), (1, 0));
    assert_eq!(scratches(&held).len(), 1);

    flow.ends();
    settles().await;
    let still = json!({"side": bobs, "prompt": "and now?"});
    assert_eq!(bob.asks("aside", still.clone()).await["ok"], json!(true));
    held.started(&bob).await;
    settles().await;
    assert_eq!(closed(1), 1);
    assert_eq!(bob.asks("aside", still).await, no("no aside s2 is open"));
    let gone = no("A/1 has no conversation to ask");
    assert_eq!(bob.asks("aside", about).await, gone);

    open(&bob, json!({"runs": "fake/model:high", "cwd": "/"}), false).await;
    held.host.close().await;
    assert_eq!(closed(2), 1);
    assert_eq!(scratches(&held), Vec::<PathBuf>::new());
}

/// `epic.unaside`: one slow to close holds up nothing else its frontend asks for long, and the
/// host is not done until it has.
#[tokio::test(start_paused = true)]
async fn a_side_conversation_slow_to_close_goes_on_closing_by_itself() {
    let making = Making {
        closing: std::time::Duration::from_secs(4),
        ..Making::default()
    };
    let (_, held) = making.held();
    let alice = held.client("alice");
    let side = open(
        &alice,
        json!({"runs": "fake/model:high", "cwd": "/"}),
        false,
    )
    .await;
    let began = tokio::time::Instant::now();
    let closed = alice.asks("unaside", json!({"side": side})).await;
    assert_eq!(closed, json!({"ok": true}));
    assert!(began.elapsed() < std::time::Duration::from_secs(3));
    assert_eq!(scratches(&held).len(), 1);
    held.host.close().await;
    assert_eq!(scratches(&held), Vec::<PathBuf>::new());
}

/// `epic.aside`: one still being opened as the host closes is given up, and nothing of it is
/// started, nor left, once the host is done.
#[tokio::test(start_paused = true)]
async fn a_side_conversation_being_opened_is_given_up_as_the_host_closes() {
    let making = Making {
        starting: std::time::Duration::from_secs(4),
        ..Making::default()
    };
    let (making, held) = making.held();
    let alice = held.client("alice");
    let asked = alice.asks("aside", json!({"runs": "fake/model:high", "cwd": "/"}));
    let closes = async {
        settles().await;
        assert_eq!(scratches(&held).len(), 1);
        held.host.close().await;
        assert_eq!(scratches(&held), Vec::<PathBuf>::new());
    };
    let (asked, ()) = tokio::join!(asked, closes);
    assert_eq!(asked, no("the host was closed"));
    tokio::time::sleep(std::time::Duration::from_secs(10)).await;
    assert_eq!(lock(&making.made).len(), 0);
}
