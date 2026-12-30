//! How a chat is changed between its turns: what it is set to, and where it works.

use std::path::Path;
use std::sync::Arc;

use crate::wire::harness::NativeCommand;
use async_trait::async_trait;
use serde_json::{Map, json};
use tokio_util::sync::CancellationToken;

use super::talk::{Chat, spelt, under};
use super::{Place, carried_as, runs, uncopied};
use crate::seam::Failure;
use crate::seam::run::{ChatChange, Chatting};
use crate::session::lock;

pub(super) const KEPT_NOUS: &str = "Ai-chan's nous does not change while the conversation lasts; \
                                    to change it, make another conversation.";
const KEPT_PLACE: &str = "an Ai-chan conversation works where it was made";
const TURN_OPEN: &str = "a turn is open; move the chat once it is done";
const NONE: &str = "no chat is going here";

impl Chat {
    /// Moves it to another environment, or leaves it where it was, as it was. Only a refusal of
    /// the chat's own has a code: the rest say what kept it from the environment.
    async fn moves(
        self: Arc<Self>,
        env: String,
        permission: Option<String>,
        given_up: CancellationToken,
    ) -> Result<String, Failure> {
        let no = |why: &str| Failure::new("Refused", why);
        let Ok(_busy) = self.busy.try_lock() else {
            return Err(Failure::refused(409, TURN_OPEN));
        };
        let (driver, was) = {
            let state = lock(&self.state);
            let going = !state.ended && !self.ends.is_cancelled();
            let going = going.then(|| (state.driver.clone(), state.local.clone()));
            let Some((Some(driver), Some(local))) = going else {
                return Err(no(NONE));
            };
            (driver, (local, state.env.clone()))
        };
        let grant = permission.map_or_else(|| self.granted(), |one| under(&one));
        let given_up = async {
            tokio::select! {
                () = given_up.cancelled() => {}
                () = self.ends.cancelled() => {}
            }
        };
        tokio::pin!(given_up);
        let stopped = || no("it was given up");
        let opening = async {
            // Before it is opened: one where nothing could hold the assistant changes nothing.
            let here = &self.spec.workspace;
            let held = self.held(&driver, &grant, &env, here, false).await;
            held.map_err(|why| no(&why.message))?;
            let place = Place::read(&self.places, &env).map_err(|why| no(&why))?;
            let opened = place.open(self.parts.envs.as_ref()).await;
            opened.map_err(|why| no(&why.message))
        };
        let local = tokio::select! {
            local = opening => local?,
            () = &mut given_up => return Err(stopped()),
        };
        let said = spelt(&local);
        let (session, record) = {
            let mut state = lock(&self.state);
            state.owned.push(local.clone());
            state.local = Some(local.clone());
            state.env.clone_from(&said);
            (state.session.take(), state.record.clone())
        };
        let Some(record) = record else {
            // Nothing is written of a chat standing by: its record says so once something is.
            return Ok(said);
        };
        if let Some(session) = session {
            self.closes(&session).await;
        }
        let opened = tokio::select! {
            opened = self.goes_on(&record, "") => opened,
            () = &mut given_up => Err(stopped()),
        };
        let why = match opened {
            Ok(opened) => {
                let mut state = lock(&self.state);
                state.moved = Some(opened);
                let mut set = Map::new();
                set.insert("env".into(), json!(said));
                self.sets(state, set);
                return Ok(said);
            }
            Err(why) => why,
        };
        {
            let mut state = lock(&self.state);
            state.local = Some(was.0);
            state.env = was.1;
            state.owned.retain(|one| !Arc::ptr_eq(one, &local));
        }
        if !self.ends.is_cancelled() {
            // Where it was, as it was: what refuses that too is said by its next turn.
            let back = self.goes_on(&record, "").await.ok();
            lock(&self.state).moved = back;
        }
        local.close().await;
        Err(no(&why.message))
    }
}

#[async_trait]
impl Chatting for Chat {
    fn agent(&self) -> String {
        lock(&self.state).agent.spec()
    }

    fn permission(&self) -> Option<String> {
        let own = self.spec.role.is_none();
        own.then(|| lock(&self.state).permission.clone())
    }

    fn prefer(&self) -> Option<String> {
        lock(&self.state).prefer.clone()
    }

    fn between(&self) -> bool {
        lock(&self.state).between
    }

    fn turns(&self) -> u64 {
        lock(&self.state).turns
    }

    fn env(&self) -> String {
        lock(&self.state).env.clone()
    }

    fn natives(&self) -> (Vec<NativeCommand>, bool) {
        let state = lock(&self.state);
        (state.natives.clone(), state.taken)
    }

    async fn admits(&self, permission: &str) -> Result<(), Failure> {
        let (driver, local, env) = {
            let state = lock(&self.state);
            (state.driver.clone(), state.local.clone(), state.env.clone())
        };
        let (Some(driver), Some(local), None) = (driver, local, &self.spec.role) else {
            return Ok(());
        };
        let grant = under(permission);
        let here = Path::new(local.workdir());
        self.held(&driver, &grant, &env, here, false).await?;
        Self::held_on(&driver, &grant, &local.placement())
    }

    async fn change(&self, change: ChatChange) -> Result<(), Failure> {
        if change.agent.is_some() && self.spec.role.is_some() {
            return Err(Failure::refused(409, KEPT_NOUS));
        }
        let mut state = lock(&self.state);
        let mut said = Map::new();
        if let Some(agent) = change.agent {
            let going = state.standing || state.record.is_some();
            if state.ended || !going {
                return Err(Failure::refused(409, NONE));
            }
            let wanted = carried_as(&self.places, &state.agent, &agent)?;
            let changes = runs(&wanted) != runs(&state.agent);
            if changes && state.session.as_ref().is_some_and(|one| !one.forks()) {
                return Err(uncopied(&state.agent.backend));
            }
            if changes || state.unsaid.contains("agents") {
                said.insert("agents".into(), json!([wanted.to_json()]));
                state.agent = wanted;
            }
        }
        let unsaid = state.unsaid.contains("permission");
        let permission = change.permission;
        if let Some(permission) = permission.filter(|one| unsaid || *one != state.permission) {
            said.insert("permission".into(), json!(permission));
            state.permission = permission;
        }
        let refused = |why| Failure::refused(409, why);
        self.says(&mut state, said).map_err(refused)?;
        // On a line of its own, and only once it is held to the permission asked for with it.
        let Some(prefer) = change.prefer else {
            return Ok(());
        };
        let said = Map::from_iter([("prefer".to_owned(), json!(prefer))]);
        state.prefer = Some(prefer);
        self.says(&mut state, said).map_err(refused)
    }

    async fn relocate(&self, env: &str, permission: Option<&str>) -> Result<String, Failure> {
        if self.spec.role.is_some() {
            return Err(Failure::refused(409, KEPT_PLACE));
        }
        let me = self
            .me
            .upgrade()
            .ok_or_else(|| Failure::new("Refused", NONE))?;
        // On a task of its own, which puts the chat back where whoever asked stops waiting.
        let given_up = CancellationToken::new();
        let _asks = given_up.clone().drop_guard();
        let moving = me.moves(env.to_owned(), permission.map(str::to_owned), given_up);
        let moved = tokio::spawn(moving).await;
        moved.unwrap_or_else(|why| Err(Failure::new("InternalError", why.to_string())))
    }

    fn interrupt(&self) -> bool {
        let mut state = lock(&self.state);
        let Some(stops) = state.turning.clone() else {
            return false;
        };
        state.interrupted = true;
        stops.cancel();
        true
    }
}
