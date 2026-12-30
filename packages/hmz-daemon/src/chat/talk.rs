//! The chat itself, as the host that holds it runs it: how it begins or is carried on, and how it
//! ends.

use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, Weak};
use std::time::Duration;

use crate::wire::harness::{NativeCommand, Permission};
use async_trait::async_trait;
use serde_json::{Map, Value, json};
use tokio_util::sync::CancellationToken;

use super::keeping::{recorded, unwritten};
use super::shelf::unreadable;
use super::turns::Conversation;
use super::{ASSISTANT, PERMISSION, Place, assigned, migrated, preset};
use crate::api::workspace::resolved;
use crate::backup::{Backups, Keeping};
use crate::epic::{Agent, Had, Liveness, historical, liveness, read_chat};
use crate::flow_names::given::place;
use crate::host::Board;
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::agent::{AgentDriver, AgentSession};
use crate::seam::env::EnvDriver;
use crate::seam::money::{Usage, UsageSink};
use crate::seam::reach::{Controller, Driving, Parts};
use crate::seam::record::{Ending, Record};
use crate::seam::run::{
    ChatSpec, Chatting, Derived, HeldEnv, LiveCall, Outcome, Person, Running, Told, rooted,
};
use crate::session::lock;

/// How many times over a chat's lock is tried for again, held by somebody only looking at it.
const LOOKED_AT: u32 = 10;

/// What a chat has spent, added up as its turns spend it.
#[derive(Default)]
pub(super) struct Spending(Mutex<Usage>);

impl UsageSink for Spending {
    fn add(&self, more: Usage) {
        lock(&self.0).add(more);
    }
}

/// How a chat stands.
pub(super) struct State {
    pub prefer: Option<String>,
    pub permission: String,
    /// The assistant as it is to be from the next turn on, and as the conversation open runs.
    pub agent: Agent,
    pub runs: Agent,
    /// Its record, from when the chat is written down or carried on in it.
    pub record: Option<Arc<dyn Record>>,
    /// What backs it up while it is had.
    pub keeping: Option<Keeping>,
    /// Whether it is carried on with nothing said yet, its record not open.
    pub standing: bool,
    pub ended: bool,
    /// What it was set to and its record does not say, as it could not be written.
    pub unsaid: HashSet<String>,
    pub told: Option<Arc<dyn Told>>,
    pub driver: Option<Arc<dyn AgentDriver>>,
    pub local: Option<Arc<dyn EnvDriver>>,
    /// Every environment opened for it, let go of as it ends.
    pub owned: Vec<Arc<dyn EnvDriver>>,
    /// Where it works, as `-e` spells one, or "" for where its record says.
    pub env: String,
    pub session: Option<Arc<dyn AgentSession>>,
    /// The permission the conversation open was opened under.
    pub held_to: String,
    pub natives: Vec<NativeCommand>,
    /// Whether a turn has been taken, by when the harness has listed all it takes.
    pub taken: bool,
    /// What stops the turn going, where one is.
    pub turning: Option<CancellationToken>,
    pub between: bool,
    /// Whether a turn was taken since it was last between turns: a line that starts none, as a `!`
    /// command, is not one.
    pub took: bool,
    /// How many turns are over.
    pub turns: u64,
    /// Whether the person stopped the turn going.
    pub interrupted: bool,
    /// The conversation a move opened, taken up ahead of the next turn.
    pub moved: Option<Conversation>,
}

impl State {
    /// Has the turn of a message be open from now on, for the person to stop, though there is no
    /// conversation yet to take it in.
    pub(super) fn begins(&mut self) {
        (self.between, self.interrupted) = (false, false);
        self.turning = Some(CancellationToken::new());
    }
}

pub struct Chat {
    pub(super) me: Weak<Self>,
    pub(super) places: Places,
    pub(super) parts: Parts,
    pub(super) backups: Arc<Backups>,
    /// What holds a command of the person's to the assistant's fence.
    pub(super) controller: Option<Arc<dyn Controller>>,
    pub(super) spec: ChatSpec,
    pub(super) person: Arc<dyn Person>,
    pub(super) spending: Arc<Spending>,
    pub(super) ends: CancellationToken,
    /// Held from each message to the answer shown for it, and while the chat is moved: no turn
    /// opens under a move, and nothing moves under a turn.
    pub(super) busy: tokio::sync::Mutex<()>,
    pub(super) state: Mutex<State>,
}

/// A failure before anything is written down, which the start is refused with. What went wrong
/// here turned nothing down, and is given no code: the chat crashed.
fn refused(mut why: Failure) -> Failure {
    if why.kind != "InternalError" {
        why.code.get_or_insert(400);
    }
    why
}

/// Where an environment is, as `-e` spells it.
pub(super) fn spelt(local: &Arc<dyn EnvDriver>) -> String {
    place(local.driver(), local.provider(), local.workdir())
}

impl Chat {
    /// Sets a chat up; nothing is started until it is run.
    pub fn new(
        places: Places,
        parts: Parts,
        backups: Arc<Backups>,
        controller: Option<Arc<dyn Controller>>,
        spec: ChatSpec,
        person: Arc<dyn Person>,
    ) -> Result<Arc<Self>, Failure> {
        let bad = |why: String| Failure::refused(400, why);
        let agent = assigned(&places, &spec.agent).map_err(bad)?;
        let agent = agent.recorded(ASSISTANT, "");
        let permission = spec.permission.as_deref().unwrap_or(PERMISSION);
        let state = State {
            prefer: spec.prefer.clone(),
            permission: permission.to_owned(),
            runs: agent.clone(),
            agent,
            record: None,
            keeping: None,
            standing: false,
            ended: false,
            told: None,
            driver: None,
            local: None,
            owned: Vec::new(),
            env: String::new(),
            session: None,
            held_to: String::new(),
            natives: Vec::new(),
            taken: false,
            turning: (!spec.task.is_empty()).then(CancellationToken::new),
            between: spec.task.is_empty(),
            took: false,
            turns: 0,
            interrupted: false,
            moved: None,
            unsaid: HashSet::new(),
        };
        Ok(Arc::new_cyclic(|me| Self {
            me: me.clone(),
            places,
            parts,
            backups,
            controller,
            spec,
            person,
            spending: Arc::default(),
            ends: CancellationToken::new(),
            busy: tokio::sync::Mutex::default(),
            state: Mutex::new(state),
        }))
    }

    /// What the assistant may touch now.
    pub(super) fn granted(&self) -> Permission {
        self.grants(&lock(&self.state).permission)
    }

    /// What it may touch under a permission: its role's, whatever that is.
    pub(super) fn grants(&self, permission: &str) -> Permission {
        match &self.spec.role {
            Some(role) => role.permission.clone(),
            None => under(permission),
        }
    }

    /// Opens the assistant by the words the chat was given: at a virtual nous, its turns walk that
    /// one, and not only the agent it starts at.
    async fn drives_first(&self, agent: &Agent) -> Result<Arc<dyn AgentDriver>, Failure> {
        self.drives_at(agent, &self.spec.agent).await
    }

    pub(super) async fn drives(&self, agent: &Agent) -> Result<Arc<dyn AgentDriver>, Failure> {
        self.drives_at(agent, &agent.spec()).await
    }

    /// Drives the agent the chat was given meanwhile, where no conversation of the one it had is
    /// open.
    pub(super) async fn drives_wanted(&self) -> Result<(), Failure> {
        if !self.lags() {
            return Ok(());
        }
        let wanted = lock(&self.state).agent.clone();
        let driver = self.drives(&wanted).await?;
        // The one it had is there until then: this may be given up meanwhile.
        let had = {
            let mut state = lock(&self.state);
            state.runs = wanted;
            state.driver.replace(driver)
        };
        if let Some(had) = had {
            had.close().await;
        }
        Ok(())
    }

    async fn drives_at(&self, agent: &Agent, at: &str) -> Result<Arc<dyn AgentDriver>, Failure> {
        let role = self.spec.role.as_ref();
        let how = Driving {
            name: agent.name.clone(),
            role: ASSISTANT.to_owned(),
            fence: role.map_or(String::new(), |one| one.fence.clone()),
            ..Driving::default()
        };
        self.parts.agents.open(at, how).await
    }

    /// The chat carried on, as its record says it now: refused where it cannot be here.
    fn carried(&self) -> Result<Option<Had>, Failure> {
        let Some(at) = &self.spec.resume else {
            return Ok(None);
        };
        let name = at.file_name().unwrap_or_default().to_string_lossy();
        let story = read_chat(at).map_err(|why| unreadable(&name, &why))?;
        let bad = |why: String| Err(Failure::refused(400, why));
        let Some(story) = story else {
            return bad(format!(
                "{name} is not a chat, so there is no chat to carry on"
            ));
        };
        if historical(at) {
            return bad(migrated(&name));
        }
        if resolved(Path::new(&story.workspace)) != resolved(&self.spec.workspace) {
            let of = &story.workspace;
            return bad(format!(
                "{name}: the chat cannot be continued here: it is of {of}"
            ));
        }
        if liveness(at) == Liveness::Running {
            let why = format!("{name} goes on in another process already");
            return Err(Failure::refused(409, why));
        }
        Ok(Some(story))
    }

    /// Opens where it works: its role's directory, the environment said now or as its record
    /// last gave it, or a directory of this machine, in a new worktree of it where asked.
    async fn placed(&self, env: String, here: &Path) -> Result<String, Failure> {
        let envs = &self.parts.envs;
        let owns = |local: Arc<dyn EnvDriver>| {
            let mut state = lock(&self.state);
            state.owned.push(local.clone());
            state.local = Some(local.clone());
            local
        };
        let mut local = owns(if env.is_empty() {
            envs.local(here).await?
        } else {
            let bad = |why| Failure::refused(400, why);
            let place = Place::read(&self.places, &env).map_err(bad)?;
            place.open(envs.as_ref()).await?
        });
        let mut workdir = String::new();
        if self.spec.worktree && self.spec.resume.is_none() {
            // Last, once nothing else refuses the chat: a worktree made is never removed.
            local = owns(local.worktree(None, None).await?);
            local.workdir().clone_into(&mut workdir);
        }
        if !env.is_empty() {
            lock(&self.state).env = spelt(&local);
            workdir.clear();
        }
        Ok(workdir)
    }

    /// Has the whole chat, from what it is given to the empty message that ends it.
    async fn had(&self, told: &Arc<dyn Told>) -> Result<(), Failure> {
        let mut before = self.carried()?;
        let role = self.spec.role.clone();
        let agent = {
            let mut state = lock(&self.state);
            state.told = Some(told.clone());
            if let Some(before) = &before {
                // The one assistant still: its sessions go on being written down under its name.
                let named = before.agents.last().map(|one| one.name.clone());
                state.agent.name = named.unwrap_or_default();
                if self.spec.permission.is_none() {
                    recorded(before).clone_into(&mut state.permission);
                }
            }
            state.agent.clone()
        };
        let driver = self.drives_first(&agent).await.map_err(refused)?;
        {
            let mut state = lock(&self.state);
            state.agent.name = driver.name().to_owned();
            state.driver = Some(driver.clone());
            state.runs = state.agent.clone();
        }
        let worked = before
            .as_ref()
            .map(|one| (one.workdir.clone(), one.env.clone()));
        let (workdir, env) = worked.unwrap_or_default();
        let env = match &role {
            Some(_) => String::new(),
            None if self.spec.env.is_empty() => env,
            None => self.spec.env.clone(),
        };
        let here = match &role {
            Some(role) => role.workdir.clone(),
            None if workdir.is_empty() => self.spec.workspace.clone(),
            None => workdir.into(),
        };
        let mut task = self.spec.task.clone();
        let stands = before.is_some() && task.is_empty() && role.is_none();
        if !stands {
            // Before anything is opened for it, where that is known by now.
            let made = self.spec.worktree && before.is_none();
            let granted = self.granted();
            let held = self.held(&driver, &granted, &env, &here, made);
            held.await.map_err(refused)?;
        }
        let workdir = self.placed(env, &here).await.map_err(refused)?;
        if stands {
            // Nothing of it is opened or written down, but what it is set to, until something is
            // said, which carries it on: with what it has by then, and where it then is.
            lock(&self.state).standing = true;
            told.began(self.spec.resume.as_deref().unwrap_or(Path::new("")));
            task = self.person.next("").await;
            if task.is_empty() {
                return Ok(());
            }
            lock(&self.state).begins();
        }
        // From here to the answer to it, so that nothing moves the chat as its turn opens.
        let busy = self.busy.lock().await;
        if stands {
            let permission = lock(&self.state).permission.clone();
            self.admits(&permission).await.map_err(refused)?;
            // It may have been written in, or carried on elsewhere, since.
            before = self.carried()?;
            self.drives_wanted().await.map_err(refused)?;
        }
        let mut tries = LOOKED_AT;
        let record = loop {
            match self.written(&task, workdir.clone(), before.as_ref()) {
                // Whoever looks at whether it goes on holds its lock for that moment.
                Err(why) if why.code == Some(409) && tries > 0 => tries -= 1,
                written => break written.map_err(refused)?,
            }
            tokio::time::sleep(Duration::from_millis(20)).await;
        };
        told.began(record.path());
        self.talks(task, before, busy).await
    }

    /// Lets go of everything it runs, whatever it was in the middle of.
    async fn lets_go(&self) {
        // A move going gives up, and none begins after it.
        self.ends.cancel();
        let _busy = self.busy.lock().await;
        let (session, driver, owned) = {
            let mut state = lock(&self.state);
            state.moved = None;
            let owned = std::mem::take(&mut state.owned);
            (state.session.take(), state.driver.clone(), owned)
        };
        if let Some(session) = session {
            self.closes(&session).await;
        }
        if let Some(driver) = driver {
            driver.close().await;
        }
        for local in owned {
            local.close().await;
        }
    }
}

/// A preset and the web, which is all a chat's assistant is ever given.
pub(super) fn under(permission: &str) -> Permission {
    Permission {
        preset: preset(&json!(permission)).expect("checked as it was set"),
        network: true,
        granular: None,
    }
}

#[async_trait]
impl Running for Chat {
    fn kind(&self) -> &'static str {
        "chat"
    }

    fn flow(&self) -> &str {
        ""
    }

    fn about(&self) -> Map<String, Value> {
        Map::new()
    }

    fn budget(&self) -> Option<Value> {
        None
    }

    fn usage(&self) -> Usage {
        *lock(&self.spending.0)
    }

    fn at(&self) -> Option<PathBuf> {
        let state = lock(&self.state);
        let record = state.record.as_ref().map(|one| one.path().to_owned());
        record.or_else(|| self.spec.resume.clone().filter(|_| state.standing))
    }

    fn envs(&self) -> Vec<HeldEnv> {
        let state = lock(&self.state);
        let going = !state.ended && (state.standing || state.record.is_some());
        let local = state.local.iter().filter(|_| going);
        let held = local.map(|driver| HeldEnv {
            id: "workspace".to_owned(),
            role: "workspace".to_owned(),
            driver: driver.clone(),
            derived: Derived::default(),
        });
        held.collect()
    }

    fn roots(&self) -> Vec<(String, Arc<dyn EnvDriver>)> {
        rooted(self.envs())
    }

    fn calls(&self) -> Vec<LiveCall> {
        Vec::new()
    }

    fn board(&self) -> Option<Arc<Board>> {
        None
    }

    async fn run(self: Arc<Self>, told: Arc<dyn Told>) -> Result<Outcome, Failure> {
        let ended = tokio::select! {
            // The stop first, so that one stopped before it began opens and writes nothing.
            biased;
            () = self.ends.cancelled() => Ok(()),
            had = self.had(&told) => had,
        };
        // What it runs is let go of before its record says it is over.
        self.lets_go().await;
        let record = lock(&self.state).record.clone();
        if let Some(record) = &record {
            self.spent(record);
        }
        {
            let mut state = lock(&self.state);
            // It may have ended in a turn, or as its first was being made ready.
            state.turns += u64::from(state.took || !state.between);
            state.ended = true;
        }
        let how = match &ended {
            Ok(()) => Ending::Stopped,
            Err(_) => Ending::Failed(String::new()),
        };
        if let Some(Err(why)) = record.map(|one| one.end(how)) {
            unwritten(&why);
        }
        // Once its record says so, which is what goes.
        if let Some(keeping) = lock(&self.state).keeping.take() {
            keeping.ended();
        }
        ended.map(|()| Outcome::Stopped)
    }

    fn stop(&self) {
        self.ends.cancel();
    }

    fn force(&self) {
        self.stop();
    }
}
