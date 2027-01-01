//! One coding agent -- harness, account, model, effort -- and the conversations opened of it.
//!
//! The engine, a chat, a side question and Ai-chan each drive one through [`AgentDriver`],
//! whichever process its harness driver runs in and whichever route of its nous a turn takes.
//! The kinds, permissions, hooks and commands are those of `protocol/harnessdriver`.

use std::collections::{BTreeSet, HashMap};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, PoisonError};
use std::time::Instant;

use crate::wire::flow::{Hook as HookKind, Moment, Verdict};
use crate::wire::harness::{AgentCheckResult, Kept, NativeCommand, Permission};
use async_trait::async_trait;
use serde_json::{Map, Value};

use super::env::Placement;
use super::failure::Failure;
use super::money::{Usage, UsageSink};
use super::reach::Route;

/// One skill a session is given: its name, and its directory on this machine.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Skill {
    pub name: String,
    pub at: PathBuf,
    /// The flow or the repository it was found in, as that led then: it is to lead nowhere else.
    pub root: PathBuf,
}

/// What remains for one turn to spend, every budget it runs under taken together.
///
/// A turn reaching a limit that is not graceful is cut off at once and fails with the leaf of
/// `BudgetExceeded` for it; one reaching a graceful limit runs to its end.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Limits {
    pub cost: Option<f64>,
    pub output_tokens: Option<u64>,
    pub deadline: Option<Instant>,
    pub cost_graceful: bool,
    pub output_tokens_graceful: bool,
    pub deadline_graceful: bool,
}

impl Default for Limits {
    fn default() -> Self {
        Self {
            cost: None,
            output_tokens: None,
            deadline: None,
            cost_graceful: true,
            output_tokens_graceful: true,
            deadline_graceful: true,
        }
    }
}

/// One turn, as a session is asked for it.
#[derive(Debug, Clone, Default)]
pub struct TurnRequest {
    pub prompt: String,
    /// The JSON Schema the answer is a value of, or None for text.
    pub output_schema: Option<Value>,
    pub limits: Limits,
    /// Whether the prompt is a line for the harness's own prompt: a command of it.
    pub native: bool,
    /// The effort of this turn alone, in the harness's own words.
    pub effort: Option<String>,
}

/// What a turn answered.
#[derive(Debug, Clone, PartialEq)]
pub enum Answer {
    Text(String),
    /// A value of the schema asked for, as the harness said it: checked by whoever asked.
    Value(Value),
}

impl Answer {
    pub fn text(self) -> String {
        match self {
            Self::Text(text) => text,
            Self::Value(value) => value.to_string(),
        }
    }
}

/// A tool a session is offered: a flow's reflective tool, or one of Ai-chan's.
#[derive(Clone)]
pub struct Tool {
    pub name: String,
    pub description: String,
    /// The JSON Schema of its arguments.
    pub parameters: Value,
    /// Offered as a program on the agent's PATH, rather than over MCP.
    pub cli: bool,
    pub call: Arc<dyn ToolCall>,
}

/// What carries a tool's call out.
#[async_trait]
pub trait ToolCall: Send + Sync {
    /// Answers a call: what the tool says and whether it failed. `asked` is the arguments of a
    /// call over MCP, or `{argv, stdin, cwd}` of a program's.
    async fn call(&self, asked: Map<String, Value>) -> Result<ToolAnswer, Failure>;
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct ToolAnswer {
    pub out: String,
    pub err: String,
    /// The exit status of a program; anything but 0 is a call that failed.
    pub status: i32,
}

/// What answers one moment of a session.
#[async_trait]
pub trait Hook: Send + Sync {
    /// A failure stops the turn the moment came in, which fails with it as it is; where that turn
    /// is over, it stops no other.
    async fn fire(
        &self,
        session: Arc<dyn AgentSession>,
        moment: Moment,
    ) -> Result<Verdict, Failure>;
}

/// The hooks hung on one agent. Shared: one hung while a session is open counts from then on.
#[derive(Default)]
pub struct HookTable(Mutex<HashMap<HookKind, Arc<dyn Hook>>>);

impl HookTable {
    /// Hangs a hook on a moment in place of the one there, or takes it down.
    pub fn set(&self, kind: HookKind, hook: Option<Arc<dyn Hook>>) {
        let mut hung = self.0.lock().unwrap_or_else(PoisonError::into_inner);
        match hook {
            Some(hook) => hung.insert(kind, hook),
            None => hung.remove(&kind),
        };
    }

    pub fn get(&self, kind: HookKind) -> Option<Arc<dyn Hook>> {
        let hung = self.0.lock().unwrap_or_else(PoisonError::into_inner);
        hung.get(&kind).cloned()
    }

    /// Every moment with a hook on it.
    pub fn kinds(&self) -> Vec<HookKind> {
        let hung = self.0.lock().unwrap_or_else(PoisonError::into_inner);
        hung.keys().copied().collect()
    }
}

/// What an agent said as it worked, `begins` to `ends`.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Said {
    /// `begins`, `ends` and `result`, which bracket a turn, or a kind of the contract's `Event`.
    /// `failed` is a chat's to say: a turn of a flow's may be got over.
    pub kind: String,
    pub text: String,
    /// The CLI's id of the subagent it is about, or "".
    pub whose: String,
    /// Of `result`: the tokens the turn spent, by the model that served them.
    pub tokens: Map<String, Value>,
    /// Of `result`: the same by kind.
    pub spent: Map<String, Value>,
    /// Of `result`: what they came to, and as a person reads it; None and "" where not known.
    pub cost: Option<f64>,
    pub money: String,
}

/// What a session is, to whoever follows the run it was opened in.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Opened {
    /// The role it was opened for.
    pub role: String,
    /// What the run calls the agent.
    pub agent: String,
    /// The harness, as an `-a` spells it.
    pub cli: String,
    pub model: String,
    pub provider: String,
    /// The kinds of token its harness counts, sorted.
    pub counts: Vec<String>,
    pub forks: bool,
    /// Where its conversations are kept, laid out as its CLI lays out its home, or "".
    pub kept: String,
    /// The directory of its run for the conversations of every CLI, whether its own keeps them
    /// there or not.
    pub sessions: PathBuf,
    /// Where it works, or None for one that works nowhere.
    pub placement: Option<Placement>,
    /// Where its harness ran, for work on another machine: `local`, `env` or a machine; or "".
    pub harness: String,
    /// What it may touch, where that is known.
    pub permission: Option<Permission>,
}

/// Whoever follows the sessions of a run as they work.
///
/// Told in the order things happen, from whichever task they happen on: only
/// [`Watch::may_begin`] may wait. No method has a body of its own, which one that hands them on would
/// miss unseen.
#[async_trait]
pub trait Watch: Send + Sync {
    /// A session was opened, before its first turn.
    fn opened(&self, session: &Arc<dyn AgentSession>, about: &Opened);

    /// A session said something.
    fn said(&self, session: &Arc<dyn AgentSession>, said: &Said);

    /// The CLI of a session wrote a line to its standard error, with no credential in it any more.
    fn wrote(&self, session: &Arc<dyn AgentSession>, line: &str);

    /// A session was closed: it says nothing more.
    fn closed(&self, session: &Arc<dyn AgentSession>);

    /// Answered once the turn about to start may: its `begins` is next. One waits while the files
    /// it is to work on are being put back.
    ///
    /// Where it `takes` any, with what people said meanwhile that it is to be told too: each goes
    /// after the prompt, a blank line between. What was not [`Watch::given`] as the turn `ends`
    /// waits for another again.
    async fn may_begin(&self, session: &Arc<dyn AgentSession>, takes: bool) -> Vec<String>;

    /// An agent has the prompt of the turn going, with what people said.
    fn given(&self, session: &Arc<dyn AgentSession>);
}

/// Nobody.
pub struct Unwatched;

#[async_trait]
impl Watch for Unwatched {
    fn opened(&self, _session: &Arc<dyn AgentSession>, _about: &Opened) {}
    fn said(&self, _session: &Arc<dyn AgentSession>, _said: &Said) {}
    fn wrote(&self, _session: &Arc<dyn AgentSession>, _line: &str) {}
    fn closed(&self, _session: &Arc<dyn AgentSession>) {}
    async fn may_begin(&self, _session: &Arc<dyn AgentSession>, _takes: bool) -> Vec<String> {
        Vec::new()
    }
    fn given(&self, _session: &Arc<dyn AgentSession>) {}
}

/// What confines a command that a person runs beside a session, on the machine of the work.
#[derive(Debug, Clone, PartialEq)]
pub enum Confined {
    /// This one: a fence as a turn of the coganchor controller's takes it.
    Here(Map<String, Value>),
    /// Another.
    There(ConfinedThere),
}

/// A fence that another machine puts up, which draws it on its own paths.
#[derive(Debug, Clone, PartialEq)]
pub struct ConfinedThere {
    /// The coganchor target the machine is reached at.
    pub target: String,
    /// What the directory it is held to is called here, and where that is there.
    pub named: String,
    pub real: String,
    /// A `TargetFence` of the controller's.
    pub fence: Value,
    /// What is to put it up, where that is not for the machine to choose.
    pub sandbox: Option<String>,
}

/// What one conversation is opened with.
#[derive(Clone)]
pub struct Opening {
    /// The role it is opened for, which its [`Opened`] says.
    pub role: String,
    pub placement: Placement,
    pub permission: Permission,
    pub skills: Vec<Skill>,
    pub hooks: Arc<HookTable>,
    pub tools: Vec<Tool>,
    /// The session of the same driver it is a fork of.
    pub fork_of: Option<Arc<dyn AgentSession>>,
    /// The kept conversation it goes on from.
    pub carry_on: Option<Kept>,
    /// The run's own directory, under which each CLI keeps its conversations; empty for one that
    /// is not to be kept.
    pub sessions: PathBuf,
    /// The agent's memory across the sessions of its role, or None for none.
    pub memory: Option<PathBuf>,
    pub watch: Arc<dyn Watch>,
    /// Where the session is written down as its CLI names it.
    pub record: Arc<dyn super::record::Record>,
}

/// One conversation with a coding agent.
///
/// A session takes one turn at a time; a second asked meanwhile waits its turn. No method has a
/// body of its own, as with [`Watch`].
#[async_trait]
pub trait AgentSession: Send + Sync {
    /// What its CLI calls the conversation, or None before it has said.
    fn id(&self) -> Option<String>;

    /// Everything its turns have spent, up to now.
    fn usage(&self) -> Usage;

    /// Takes one turn, walking the agent's nous. Dropped before it answers, it is interrupted.
    async fn turn(&self, request: TurnRequest, sink: Arc<dyn UsageSink>)
    -> Result<Answer, Failure>;

    /// Has the turn in flight go on with these words: `queued` once it can take them, else by
    /// cutting off what it is doing.
    async fn steer(&self, text: &str, queued: bool) -> Result<(), Failure>;

    /// Puts words into what the CLI is doing now, and nowhere else: refused with the contract's
    /// `refusal` where they did not go in, which leaves whoever said them to keep them.
    async fn interject(&self, text: &str) -> Result<(), Failure>;

    /// Copies the conversation as it stands under `sessions`, for another session to carry on.
    async fn keep(&self, sessions: &Path) -> Result<Kept, Failure>;

    /// Has the next turn work somewhere else, and says whether the conversation was given
    /// another id for it.
    async fn relocate(&self, placement: Placement) -> Result<bool, Failure>;

    /// Where the turn in flight works, or else the next; or None for one that works nowhere.
    fn placement(&self) -> Option<Placement>;

    /// The lines its harness's own prompt takes, or why it cannot say now.
    async fn natives(&self) -> Result<Vec<NativeCommand>, Failure>;

    /// The model and effort it now runs at, which a native command may have changed.
    fn runs_at(&self) -> (String, String);

    /// The model its agent is set to, wherever its last turn went.
    fn set_to(&self) -> String;

    /// Whether it can be forked as it stands now: the harness that answered it last copies a
    /// conversation.
    fn forks(&self) -> bool;

    /// Another agent like the one this is a session of, called `name`, at the model and rung it
    /// has got to there: one that may fork this session, closed or not.
    fn copies(&self, name: &str) -> Arc<dyn AgentDriver>;

    /// What confines a command that a person runs beside this session: its permission, and None
    /// where that holds nothing. A session that cannot say refuses, which is never no fence.
    async fn fence(&self) -> Result<Option<Confined>, Failure>;

    /// Stops the turn in flight, if any, which then fails.
    fn interrupt(&self);

    /// Stops the turn in flight, if any, by ending whatever its harness runs for the conversation.
    /// That can still be kept, or go on in another turn.
    async fn rests(&self);

    /// Ends the session, interrupting a turn in flight. Again, it does nothing.
    async fn close(&self);
}

/// What an agent is asked before a run of it starts.
#[derive(Debug, Clone)]
pub struct Admission {
    pub permission: Permission,
    /// The directories of this machine it may work in.
    pub dirs: Vec<PathBuf>,
    /// Whether it may work on another machine.
    pub elsewhere: bool,
    /// Whether every machine it may work on says it cannot fence.
    pub fenceless: bool,
    /// Whether to ask this machine what it can put up.
    pub probe: bool,
}

/// What one route an agent's turns may take says of an [`Admission`].
#[derive(Debug, Clone)]
pub struct Admitted {
    pub route: Route,
    /// The harness driver's answer to `agent.check`, or why the agent cannot be configured there.
    pub said: Result<AgentCheckResult, Failure>,
}

/// A turn at an effort of its own, as it is asked about before anything is opened for it.
#[derive(Clone)]
pub struct Rung {
    pub effort: String,
    pub prompt: String,
    pub permission: Permission,
    /// How the tools of its role are offered: `mcp`, `cli`, both or neither.
    pub modes: BTreeSet<String>,
    /// The session it is a turn of, or the one that one is yet to be forked from; None where
    /// neither is open.
    pub session: Option<Arc<dyn AgentSession>>,
    /// Whether that is the one to be forked.
    pub forking: bool,
}

/// One coding agent, which sessions are opened of.
#[async_trait]
pub trait AgentDriver: Send + Sync {
    /// What the run calls it.
    fn name(&self) -> &str;
    /// The harness, by its driver's id.
    fn harness(&self) -> &str;
    /// The name its CLI is known by: its harness's own, or the one it was added by hand under.
    fn cli(&self) -> &str {
        self.harness()
    }
    fn model(&self) -> &str;
    /// The effort in the harness's own words, or "" for its default.
    fn effort(&self) -> &str;
    /// The account its turns run as, or "" for whoever this machine's CLI is signed in as.
    fn provider(&self) -> &str;
    /// The agent mixins it serves, as `hmz.toml`'s `agent-mixins` spells them.
    fn capabilities(&self) -> BTreeSet<String>;
    /// How its harness takes a flow's own tools: `mcp`, `cli`, both or neither.
    fn reflective(&self) -> BTreeSet<String>;
    /// Whether its turns work in an environment at all.
    fn needs_environment(&self) -> bool {
        true
    }

    /// The efforts its harness takes, the hardest first; none where it takes none.
    async fn efforts(&self) -> Result<Vec<String>, Failure> {
        Ok(Vec::new())
    }

    /// Asks every route its turns may take, its own first, whether it admits the agent. Starts
    /// no session and spends nothing.
    async fn check(&self, _asked: &Admission) -> Result<Vec<Admitted>, Failure> {
        let why = format!("{} says nothing before it is started.", self.harness());
        Err(Failure::new("UnsupportedOperation", why))
    }

    /// Refuses an effort its harness has no word for, saying which it has.
    async fn words(&self, _effort: &str) -> Result<(), Failure> {
        Ok(())
    }

    /// Refuses a turn at an effort that no route of its nous could take it at. Starts no session
    /// and spends nothing.
    async fn reaches(&self, _asked: &Rung) -> Result<(), Failure> {
        Ok(())
    }

    /// The same of where its first turn is taken alone, which waits for no other harness.
    async fn starts(&self, asked: &Admission) -> Result<Admitted, Failure> {
        let first = self.check(asked).await?.into_iter().next();
        first.ok_or_else(|| Failure::new("InternalError", "An agent has a route of its own."))
    }

    /// Opens a conversation. The leaf of `HarnessError` says why one cannot be.
    async fn open(&self, opening: Opening) -> Result<Arc<dyn AgentSession>, Failure>;

    /// Closes every session still open. Again, it does nothing.
    async fn close(&self);
}
