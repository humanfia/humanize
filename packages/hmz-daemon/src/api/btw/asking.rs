//! One aside: the session it asks, and the side conversation opened of it.

use std::sync::Mutex;

use async_trait::async_trait;

use super::prompts::{self, Snapshot};
use crate::rpc::RpcError;
use crate::session::lock;

/// What opens side conversations of the session an aside asks, on the host that holds them.
#[async_trait]
pub trait Sides: Send + Sync {
    /// Whether the session is one a side conversation can be opened about.
    fn known(&self) -> bool;
    /// Opens one, and answers its name and whether it has the session's history.
    async fn opens(&self, fork: bool) -> Result<(String, bool), RpcError>;
    /// Takes one turn of one, and answers what it said.
    async fn turn(&self, side: &str, prompt: &str) -> Result<String, RpcError>;
    /// Closes one: one already gone is closed.
    async fn closes(&self, side: &str);
}

#[derive(Default)]
struct State {
    /// The side conversation open, as its host names it.
    side: Option<String>,
    closed: bool,
}

/// What asks one session's side copy, one question at a time.
pub struct Asking {
    target: String,
    state: Mutex<State>,
}

fn left() -> RpcError {
    RpcError::conflict("A new epic started, which closed what was asked.")
}

impl Asking {
    pub fn new(target: &str) -> Self {
        Self {
            target: target.to_owned(),
            state: Mutex::default(),
        }
    }

    /// Answers a question, opening the side conversation the first time: a fork of the
    /// session, and where that cannot be had or says nothing, a new session told of `run`.
    /// "" where nothing was answered, and 409 where it was closed meanwhile.
    pub async fn ask(
        &self,
        sides: &dyn Sides,
        question: &str,
        run: &Snapshot,
    ) -> Result<String, RpcError> {
        let key = &self.target;
        let side = {
            let state = lock(&self.state);
            if state.closed {
                return Err(left());
            }
            state.side.clone()
        };
        if let Some(side) = side {
            return sides.turn(&side, &prompts::turn(question)).await;
        }
        if !sides.known() {
            return Ok(format!("(session {key} not found)"));
        }
        let (mut side, forked) = sides.opens(true).await?;
        self.keeps(sides, &side).await?;
        if forked {
            let said = sides.turn(&side, &prompts::forked(key, question)).await;
            if let Ok(answer) = said
                && !answer.is_empty()
            {
                return Ok(answer);
            }
            {
                let mut state = lock(&self.state);
                if state.closed {
                    return Err(left());
                }
                state.side.take_if(|one| *one == side);
            }
            sides.closes(&side).await;
            side = sides.opens(false).await?.0;
            self.keeps(sides, &side).await?;
        }
        let agent = key.rsplit_once('/').map_or(&**key, |one| one.0);
        let mut run = run.clone();
        run.observations
            .retain(|one| one.agent.is_empty() || one.agent == agent);
        sides
            .turn(&side, &prompts::seeded(&run, question, key))
            .await
    }

    /// Holds a side conversation, or closes it where the aside was closed as it opened.
    async fn keeps(&self, sides: &dyn Sides, side: &str) -> Result<(), RpcError> {
        {
            let mut state = lock(&self.state);
            if !state.closed {
                state.side = Some(side.to_owned());
                return Ok(());
            }
        }
        sides.closes(side).await;
        Err(left())
    }

    /// Closes the aside, and answers the side conversation that is to be closed with it.
    pub fn close(&self) -> Option<String> {
        let mut state = lock(&self.state);
        state.closed = true;
        state.side.take()
    }

    /// Lets go of a side conversation its host closed: the next question opens another.
    pub fn forget(&self) {
        lock(&self.state).side = None;
    }
}
