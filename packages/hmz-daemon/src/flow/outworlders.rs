//! Whoever is outside the run, asked as a role of a flow.

use std::sync::Arc;

use crate::wire::flow::{
    AnswerCheckParams, AnswerCheckResult, Block, ErrorKind, OutworlderOpenParams,
    OutworlderRunParams, OutworlderRunResult, OutworlderShowParams, RequestId, True, WorkerCall,
};
use async_trait::async_trait;
use serde_json::Value;

use super::budget;
use super::epic::{Asking, Epic, Outside};
use super::failing::{answered, failure};
use super::talk::Talk;
use super::tree::Call;
use crate::seam::Failure;
use crate::seam::run::{Ask, Checks, Face};
use crate::session::lock;

/// How much what one ask or one show has a person read may come to.
const CONTEXT: usize = 16 << 20;

/// A block as the daemon tells of it, by its `kind` alone: the worker says it as the `type` too.
fn shown(block: &Block) -> serde_json::Result<Value> {
    match block.rest.get("kind") {
        Some(Value::String(kind)) if *kind == block.r#type => serde_json::to_value(&block.rest),
        _ => serde_json::to_value(block),
    }
}

/// The blocks a person is shown, as they are handed on.
fn blocks(said: &[Block]) -> Result<Vec<Value>, Failure> {
    let said: Result<Vec<Value>, _> = said.iter().map(shown).collect();
    let said = said.map_err(|why| failure(ErrorKind::ValueError, why.to_string()))?;
    let size: usize = said.iter().map(crate::wire::line::size).sum();
    if size > CONTEXT {
        let why = format!("the context comes to {size} bytes, past 16 MiB");
        return Err(failure(ErrorKind::ValueError, why));
    }
    Ok(said)
}

/// The flow's own model of an answer, which its worker holds one to.
struct Model {
    talk: Arc<Talk>,
    call: Arc<Call>,
    ask: RequestId,
}

#[async_trait]
impl Checks for Model {
    async fn check(&self, value: &Value) -> Result<Vec<Value>, Failure> {
        self.call.goes_on()?;
        let asked = self.talk.asks(WorkerCall::AnswerCheck(AnswerCheckParams {
            ask: self.ask.clone(),
            value: value.clone(),
        }));
        let said = asked.await.map_err(answered)?;
        let broken = |why: serde_json::Error| failure(ErrorKind::FlowRuntimeError, why.to_string());
        let said: AnswerCheckResult = serde_json::from_value(said).map_err(broken)?;
        let errors = said.errors.iter().map(serde_json::to_value);
        errors.collect::<Result<_, _>>().map_err(broken)
    }
}

impl Epic {
    pub fn seats(&self, said: OutworlderOpenParams) -> Result<String, Failure> {
        let outside = self.outside(&said.outworlder)?;
        outside.call.goes_on()?;
        let mut hash = String::new();
        if let Some(face) = said.face {
            hash.clone_from(&face.hash);
            // Before any question names it by its hash.
            self.person.mount(Face {
                html: face.html,
                title: face.title,
                hash: face.hash,
            });
        }
        let role = &outside.asked_as;
        let number = {
            let mut asked = lock(&self.asked);
            let count = asked.entry(role.clone()).or_default();
            *count += 1;
            *count
        };
        Ok(self.hands_asking(Asking {
            role: outside.role.clone(),
            name: format!("{role}/{number}"),
            face: hash,
        }))
    }

    /// The session, of whichever outworlder role: one person fills them all.
    fn asking_of(&self, outside: &Outside, id: &str) -> Result<Arc<Asking>, Failure> {
        if let Ok(asking) = self.asking(id) {
            return Ok(asking);
        }
        let session = self.session(id)?;
        let other = session.role();
        let why = format!(
            "{}: <session of {other}> is not one of this outworlder's",
            outside.role
        );
        Err(failure(ErrorKind::SessionError, why))
    }

    pub fn shows_person(&self, said: &OutworlderShowParams) -> Result<(), Failure> {
        let outside = self.outside(&said.outworlder)?;
        let context = blocks(&said.context)?;
        let asking = self.asking_of(&outside, &said.session)?;
        outside.call.goes_on()?;
        if !context.is_empty() && !self.person.away_for(&outside.asked_as) {
            self.person.show(context, &asking.name, &outside.asked_as);
        }
        Ok(())
    }

    /// Asks a person, who may answer with nothing that the flow's own model refuses.
    pub async fn asks(
        &self,
        id: &RequestId,
        said: OutworlderRunParams,
    ) -> Result<OutworlderRunResult, Failure> {
        let away = Ok(OutworlderRunResult::Away { away: True });
        let outside = self.outside(&said.outworlder)?;
        let context = blocks(&said.context)?;
        let asking = self.asking_of(&outside, &said.session)?;
        self.checks(&outside.call, said.budget.as_ref())?;
        let role = &outside.asked_as;
        if self.person.away_for(role) {
            return away;
        }
        let ask = Ask {
            prompt: said.prompt,
            schema: said.output_schema.map(Value::Object),
            context,
            face: asking.face.clone(),
            session: asking.name.clone(),
            errors: Vec::new(),
        };
        let shaped = ask.schema.is_some();
        let answer = if shaped {
            let model = Model {
                talk: self.talk().clone(),
                call: outside.call.clone(),
                ask: id.clone(),
            };
            self.person.checked(ask, role, Arc::new(model)).await
        } else {
            self.person.run(ask, role).await
        };
        outside.call.goes_on()?;
        match answer {
            // Whoever it asked was let go of as it was stopped, and may be there still.
            Err(_) if self.stopping.is_cancelled() => {
                Err(failure(ErrorKind::Cancelled, "The run was stopped."))
            }
            Err(why) if why.kind == ErrorKind::OutworlderAway.as_str() => away,
            Err(why) => Err(why),
            Ok(value) if shaped => Ok(OutworlderRunResult::Value { value }),
            Ok(Value::String(text)) => Ok(OutworlderRunResult::Text { text }),
            Ok(_) => {
                let why = format!("{} did not answer text", outside.role);
                Err(failure(ErrorKind::OutputSchemaError, why))
            }
        }
    }

    /// Refuses a turn where a limit over its call, or its own budget, is spent.
    pub fn checks(
        &self,
        call: &Call,
        budget: Option<&crate::wire::flow::Budget>,
    ) -> Result<(), Failure> {
        let budget = budget.map(budget::read).transpose()?;
        call.asks_more();
        self.limits(call, budget.as_ref()).map(drop)
    }
}
