//! Whoever is outside the run, asked as a role of a flow.

use hmz_wire::flow::{
    AnswerCheckParams, AnswerCheckResult, Block, ErrorKind, OutworlderOpenParams,
    OutworlderRunParams, OutworlderRunResult, OutworlderShowParams, RequestId, True, WorkerCall,
};
use serde_json::Value;

use super::budget;
use super::epic::{Asking, Epic, Outside};
use super::failing::{answered, failure};
use super::tree::Call;
use crate::seam::Failure;
use crate::seam::run::{Ask, Face};
use crate::session::lock;

/// How much what one ask or one show has a person read may come to.
const CONTEXT: usize = 16 << 20;

/// The blocks a person is shown, as they are handed on.
fn blocks(said: &[Block]) -> Result<Vec<Value>, Failure> {
    let said: Result<Vec<Value>, _> = said.iter().map(serde_json::to_value).collect();
    let said = said.map_err(|why| failure(ErrorKind::ValueError, why.to_string()))?;
    let size: usize = said.iter().map(hmz_wire::line::size).sum();
    if size > CONTEXT {
        let why = format!("the context comes to {size} bytes, past 16 MiB");
        return Err(failure(ErrorKind::ValueError, why));
    }
    Ok(said)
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
            asked_as: role.clone(),
            name: format!("{role}/{number}"),
            face: hash,
        }))
    }

    fn asking_of(&self, outside: &Outside, id: &str) -> Result<std::sync::Arc<Asking>, Failure> {
        let other = match self.asking(id) {
            Ok(asking) if asking.asked_as == outside.asked_as => return Ok(asking),
            Ok(asking) => asking.role.clone(),
            Err(_) => self.session(id)?.role().to_owned(),
        };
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

    /// Asks a person, again for as long as the flow's own model refuses what they answer.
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
        let mut ask = Ask {
            prompt: said.prompt,
            schema: said.output_schema.map(Value::Object),
            context,
            face: asking.face.clone(),
            session: asking.name.clone(),
            errors: Vec::new(),
        };
        loop {
            let answer = self.person.run(ask.clone(), role).await;
            outside.call.goes_on()?;
            let answer = match answer {
                Err(why) if why.kind == ErrorKind::OutworlderAway.as_str() => return away,
                answer => answer?,
            };
            if ask.schema.is_none() {
                let Value::String(text) = answer else {
                    let why = format!("{} did not answer text", outside.role);
                    return Err(failure(ErrorKind::OutputSchemaError, why));
                };
                return Ok(OutworlderRunResult::Text { text });
            }
            let checked = self.talk.asks(WorkerCall::AnswerCheck(AnswerCheckParams {
                ask: id.clone(),
                value: answer.clone(),
            }));
            let checked = checked.await.map_err(answered)?;
            let checked: AnswerCheckResult = serde_json::from_value(checked)
                .map_err(|why| failure(ErrorKind::FlowRuntimeError, why.to_string()))?;
            outside.call.goes_on()?;
            if checked.errors.is_empty() {
                return Ok(OutworlderRunResult::Value { value: answer });
            }
            let errors = checked.errors.iter().map(serde_json::to_value);
            ask.errors = errors.filter_map(Result::ok).collect();
        }
    }

    /// Refuses a turn where a limit over its call, or its own budget, is spent.
    pub fn checks(
        &self,
        call: &Call,
        budget: Option<&hmz_wire::flow::Budget>,
    ) -> Result<(), Failure> {
        let budget = budget.map(budget::read).transpose()?;
        self.limits(call, budget.as_ref()).map(drop)
    }
}
