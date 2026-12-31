//! A flow or a chat a host drives, and whoever is outside it.

use std::collections::BTreeSet;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use crate::wire::harness::NativeCommand;
use async_trait::async_trait;
use serde_json::{Map, Value};
use tokio_util::sync::CancellationToken;

use super::agent::Watch;
use super::env::{EnvDriver, Placement};
use super::failure::Failure;
use super::money::Usage;
use super::reach::Parts;
use crate::desk::Working;

/// How a run came to an end of its own.
#[derive(Debug, Clone, PartialEq)]
pub enum Outcome {
    /// A flow returned: its value, as JSON.
    Done(Value),
    /// A chat was left, or a run stopped by whoever may.
    Stopped,
}

/// The turns others have open on a machine, none of theirs beginning there until this is dropped.
#[derive(Default)]
pub struct Others {
    pub working: Vec<Working>,
    /// What lets them begin as it is dropped.
    pub waits: Option<Box<dyn Send + Sync>>,
}

/// Whoever is told what a run does besides its agents' words.
#[async_trait]
pub trait Told: Watch {
    /// Its record is in place.
    fn began(&self, at: &std::path::Path);
    /// Something a person should know of the run itself.
    fn noticed(&self, text: &str);
    /// A flow printed a line.
    fn printed(&self, text: &str);
    /// The calls going, or the environments held, are not as they were.
    fn changed(&self);
    /// Has no turn of another epic or chat begin on the machine of an environment the run is to
    /// rewind, and answers those open there. Refused where that cannot be said of every one.
    async fn rewinds(&self, at: &Placement) -> Result<Others, Failure>;
}

/// The machine's monotonic clock in seconds, as every program on it reads it.
pub fn mono() -> f64 {
    let mut now = libc::timespec {
        tv_sec: 0,
        tv_nsec: 0,
    };
    // SAFETY: writes the one timespec it is handed.
    unsafe { libc::clock_gettime(libc::CLOCK_MONOTONIC, &mut now) };
    now.tv_sec as f64 + now.tv_nsec as f64 / 1e9
}

/// One flow call going, as a snapshot of a run lists it.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct LiveCall {
    /// Which call of its run it is.
    pub number: u64,
    /// What the run's journal knows it by, or 0 where the run keeps none.
    pub id: u64,
    /// The `number` of the call it was made in, or None for the run's own.
    pub parent: Option<u64>,
    /// The flow's canonical ref, and its name.
    pub canonical: String,
    pub name: String,
    pub depth: u32,
    /// When it began, as [`mono`] says.
    pub since: f64,
    pub done: Option<f64>,
    pub total: Option<f64>,
}

/// One environment a run holds.
#[derive(Clone)]
pub struct HeldEnv {
    pub id: String,
    /// The role it was given as, or "".
    pub role: String,
    pub driver: Arc<dyn EnvDriver>,
    pub derived: Derived,
}

/// How an environment a run holds came to be, as a frontend's panels label it.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Derived {
    /// What a journal knows it by: where its root is, then `#` and each derivation. "" for a
    /// root at the place its driver says.
    pub chain: String,
    /// The chain of the one it was derived from, or None for a root.
    pub parent: Option<String>,
    /// The environment mixins its role declares, by the names of `hmz.flows`.
    pub declared: BTreeSet<String>,
}

/// The first environment of each name.
pub fn named(
    all: impl IntoIterator<Item = (String, Arc<dyn EnvDriver>)>,
) -> Vec<(String, Arc<dyn EnvDriver>)> {
    let mut named: Vec<(String, Arc<dyn EnvDriver>)> = Vec::new();
    for one in all {
        if !named.iter().any(|had| had.0 == one.0) {
            named.push(one);
        }
    }
    named
}

/// The environments of a run at its root, by the role each was given as: what a run answers
/// [`Running::roots`] with where no two of its roles share one.
pub fn rooted(held: Vec<HeldEnv>) -> Vec<(String, Arc<dyn EnvDriver>)> {
    let roots = held.into_iter().filter(|one| one.derived.parent.is_none());
    named(roots.map(|one| (one.role, one.driver)))
}

/// One run: loaded, and driven once.
///
/// None of its methods has a body of its own: one that hands on what another answers would miss it
/// unseen.
#[async_trait]
pub trait Running: Send + Sync {
    /// `flow` or `chat`.
    fn kind(&self) -> &'static str;
    /// The flow as it was asked for, or "".
    fn flow(&self) -> &str;
    /// What its `started` says beside what a host knows: `ref`, `attempt`, `roles`, `names`,
    /// `outworlders`, `agents`, `envs`, `params`, `profile_flow`, `profile_environment`,
    /// `backup` and `resume`.
    fn about(&self) -> Map<String, Value>;
    /// What it may spend, as JSON, or None.
    fn budget(&self) -> Option<Value>;
    fn usage(&self) -> Usage;
    /// The directory of its record, once it is in place.
    fn at(&self) -> Option<PathBuf>;
    /// The environments it holds, the oldest first: two roles of one driver each of its own.
    /// It answers them as they last stood until `run` returns.
    fn envs(&self) -> Vec<HeldEnv>;
    /// The environments it holds at its root by the names they are asked for by, the first of
    /// each name: what a derived one is known by is none. Two roles may name one.
    fn roots(&self) -> Vec<(String, Arc<dyn EnvDriver>)>;
    /// The flow calls going, the oldest first.
    fn calls(&self) -> Vec<LiveCall>;
    /// The lines it and the person both write on, where it has any.
    fn board(&self) -> Option<Arc<crate::host::Board>>;

    /// Runs it to its end, telling `told` as it goes. Refused, it wrote nothing down.
    ///
    /// It is called of every run a host took on, stopped already or not: one stopped before it
    /// began runs nothing, lets go of what loading it opened and answers `Stopped`.
    async fn run(self: Arc<Self>, told: Arc<dyn Told>) -> Result<Outcome, Failure>;

    /// Has it end as soon as it can; `run` then answers `Stopped`.
    fn stop(&self);
    /// Has it end without waiting for the turns going to be closed out: a flow unwinds still, for
    /// 15 s at most from the first time it is forced, and no agent of it takes a turn any more.
    fn force(&self);
}

/// Carries a run out on a task of its own, which goes on to its end where whoever waits for it is
/// gone. One that panics is a panic of whoever waits for it too: told of once, by its hook.
pub async fn apart(
    run: impl Future<Output = Result<Outcome, Failure>> + Send + 'static,
) -> Result<Outcome, Failure> {
    let ran = tokio::spawn(run).await;
    ran.unwrap_or_else(|why| match why.try_into_panic() {
        Ok(panic) => std::panic::resume_unwind(panic),
        Err(why) => Err(Failure::new("InternalError", why.to_string())),
    })
}

/// How a chat is changed between its turns.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct ChatChange {
    pub permission: Option<String>,
    pub prefer: Option<String>,
    /// Another model or effort, as `-a` spells an agent.
    pub agent: Option<String>,
}

/// A chat, which is a run somebody talks to.
#[async_trait]
pub trait Chatting: Running {
    /// The assistant as it now is, as `-a` spells an agent.
    fn agent(&self) -> String;
    fn permission(&self) -> Option<String>;
    fn prefer(&self) -> Option<String>;
    /// Whether it is between turns.
    fn between(&self) -> bool;
    /// How many turns of it are over, by when it is between turns again or has ended.
    fn turns(&self) -> u64;
    /// Where the assistant works, as `-e` spells one, or "" for its workspace.
    fn env(&self) -> String;
    /// The lines its harness's own prompt takes, and whether the harness has said them yet.
    fn natives(&self) -> (Vec<NativeCommand>, bool);
    /// Refuses a permission nothing could hold the assistant to where it now works.
    async fn admits(&self, permission: &str) -> Result<(), Failure>;
    /// Changes it from its next turn on: refused, nothing is changed.
    async fn change(&self, change: ChatChange) -> Result<(), Failure>;
    /// Moves it to another environment between turns, and answers where it now is.
    async fn relocate(&self, env: &str, permission: Option<&str>) -> Result<String, Failure>;
    /// Stops the turn going, the conversation going on, and says whether one was.
    fn interrupt(&self) -> bool;
}

/// The person a chat is had with.
#[async_trait]
pub trait Person: Send + Sync {
    /// Shows an answer and waits for the next message; "" ends the chat.
    async fn next(&self, answered: &str) -> String;
    /// Puts a question the assistant asked mid-turn; None where nobody answers it.
    async fn ask(&self, question: &str, options: &[String]) -> Option<String>;
    /// Waits until none of what was said to the turn that has just ended is still being put into
    /// it: that is the next turn's where nothing of it went.
    async fn landed(&self) {}
    /// Has the message last answered with begin a turn once more, the one it began having come to
    /// nothing.
    fn again(&self) {}
    /// Shows a `!` command run for the chat, with what it printed.
    fn shell(&self, command: &str, out: &str, err: &str, status: i32);
}

/// One turn an outworlder is asked to take: the whole of what is asked, at once.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Ask {
    pub prompt: String,
    /// The JSON Schema of the answer, or None for text.
    pub schema: Option<Value>,
    /// What the person reads before answering: the contract's `Block`s.
    pub context: Vec<Value>,
    /// The hash of the face the session was opened with, or "".
    pub face: String,
    /// The outworlder session asking, as `<role>/<n>`.
    pub session: String,
    /// Why the last answer was refused, as `{path, message}`, or nothing on a first try.
    pub errors: Vec<Value>,
}

/// A page a flow has its questions answered in.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Face {
    pub html: String,
    pub title: String,
    pub hash: String,
}

/// What says of an answer whether it is one of the flow's own model.
#[async_trait]
pub trait Checks: Send + Sync {
    /// Every way a value does not fit, as `{path, message}`: none for one that does.
    async fn check(&self, value: &Value) -> Result<Vec<Value>, Failure>;
}

/// Whoever is outside a flow, taking turns as an agent of it.
#[async_trait]
pub trait Outworlder: Send + Sync {
    /// Whether nobody is there to answer as one role. It may change at any time.
    fn away_for(&self, role: &str) -> bool;
    /// Asks and waits for the answer: `OutworlderAway` where it goes away meanwhile.
    async fn run(&self, ask: Ask, role: &str) -> Result<Value, Failure>;
    /// Asks as `run` does, taking only an answer that `checks` finds nothing wrong with: any
    /// other is refused to whoever gave it, and the question goes on waiting.
    async fn checked(
        &self,
        ask: Ask,
        role: &str,
        checks: Arc<dyn Checks>,
    ) -> Result<Value, Failure>;
    /// Shows what nobody is asked to answer.
    fn show(&self, context: Vec<Value>, session: &str, role: &str);
    fn mount(&self, face: Face);
    /// Says a line its flow printed as it was loaded, before the epic started.
    fn printed(&self, line: &str);
}

/// What a chat is started with.
#[derive(Clone, Default)]
pub struct ChatSpec {
    pub workspace: PathBuf,
    /// The assistant, as `-a` spells an agent.
    pub agent: String,
    /// The first message, or "" for a chat carried on that waits for the person's.
    pub task: String,
    /// The chat carried on.
    pub resume: Option<PathBuf>,
    pub prefer: Option<String>,
    pub permission: Option<String>,
    /// Whether a new chat works in a new git worktree of the workspace.
    pub worktree: bool,
    /// The environment it works in, or "" for the workspace, or where it worked.
    pub env: String,
    /// The flows a `$` line of its first message may name instead of a skill.
    pub flows: Vec<String>,
    pub role: Option<Arc<ChatRole>>,
}

/// What the assistant of a chat is beyond its agent: Ai-chan, in her conversations.
pub struct ChatRole {
    pub workdir: PathBuf,
    pub permission: crate::wire::harness::Permission,
    /// What it is told ahead of the first message of each new conversation.
    pub briefing: String,
    pub tools: Vec<super::agent::Tool>,
    /// What puts its harness's fence up, `landlock` or `bwrap`, or "" for the settings' own.
    pub fence: String,
}

/// What an epic is started with, as `epic.start` names its members.
#[derive(Clone, Default)]
pub struct EpicSpec {
    pub workspace: PathBuf,
    pub said: Map<String, Value>,
    /// Whether it is started in a conversation of Ai-chan's.
    pub ai: bool,
    /// Cancelled once it is given up: it is not started then, unless it was admitted.
    pub left: CancellationToken,
}

/// What makes the runs a host drives.
#[async_trait]
pub trait Runs: Send + Sync {
    /// What opens an agent asked beside a run, or None where none can be.
    fn parts(&self) -> Option<Parts> {
        None
    }
    fn chat(&self, spec: ChatSpec, person: Arc<dyn Person>) -> Result<Arc<dyn Chatting>, Failure>;
    /// The flows a workspace offers by a bare name, each with what it is about. One that
    /// cannot be read is none to name.
    async fn flows(&self, _workspace: &Path) -> Vec<(String, String)> {
        Vec::new()
    }
    /// Loads a flow and checks all it is given, before anything of it runs.
    async fn epic(
        &self,
        spec: EpicSpec,
        outworlder: Arc<dyn Outworlder>,
    ) -> Result<Arc<dyn Running>, Failure>;
    /// Drives one it made to its end, as [`Running::run`] does.
    async fn drives(&self, run: Arc<dyn Running>, told: Arc<dyn Told>) -> Result<Outcome, Failure> {
        run.run(told).await
    }
}
