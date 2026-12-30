//! The rounds of a turn: what its hooks and people put before the agent, and what it said.

use crate::wire::flow::{Moment, Verdict};
use crate::wire::harness::ErrorKind;
use serde_json::Value;

use super::plan::Who;
use super::seat::session_error;
use super::session::Talk;
use super::turn::{Flight, SPENT};
use super::walk::Ask;
use crate::seam::Failure;
use crate::seam::agent::TurnRequest;

/// What a prompt for the harness's own goal command begins with.
const GOAL: &str = "/goal ";

/// What a prompt has the goal command of an agent's harness achieve, where it is one for it. One
/// that answers beside the work has none, and is told such a prompt as it is.
pub(super) fn objective<'a>(who: &Who, prompt: &'a str) -> Option<&'a str> {
    let goals = !who.how.beside && who.own.capabilities().contains("goal-command");
    prompt.strip_prefix(GOAL).filter(|_| goals)
}

impl Talk {
    /// Whether the turn in flight goes no further.
    fn stops(&self, flight: &Flight) -> bool {
        flight.is_stopped() || self.meter.is_over()
    }

    /// Has a turn's rounds, each going on for as long as a hook or a word sends the agent on.
    pub async fn rounds(&self, flight: &Flight, request: &TurnRequest) -> Result<String, Failure> {
        let objective = objective(&self.who, &request.prompt);
        let limits = &request.limits;
        let mut ask = Ask {
            prompt: objective.unwrap_or(&request.prompt).to_owned(),
            goal: objective.is_some(),
            native: request.native && objective.is_none(),
            effort: request.effort.clone(),
            output_schema: match &request.output_schema {
                Some(Value::Object(schema)) => Some(schema.clone()),
                _ => None,
            },
            capped: limits.cost.is_some_and(f64::is_finite),
        };
        if self.starts() {
            let started = self.fires(flight, Moment::SessionStart {}).await?;
            if let Some(Verdict::SessionStart { context }) = started
                && !context.is_empty()
            {
                ask.prompt = format!("{context}\n\n{}", ask.prompt);
            }
        }
        let submitted = Moment::UserPromptSubmit {
            prompt: request.prompt.clone(),
        };
        if let Some(Verdict::UserPromptSubmit {
            block,
            reason,
            context,
        }) = self.fires(flight, submitted).await?
        {
            if block {
                let refused = "a hook refused the prompt";
                let reason = Some(reason).filter(|one| !one.is_empty());
                return Err(session_error(reason.unwrap_or_else(|| refused.into())));
            }
            if !context.is_empty() {
                ask.prompt = format!("{}\n\n{context}", ask.prompt);
            }
        }
        let mut again = 0;
        loop {
            let Some(waiting) = flight.round().filter(|_| !self.meter.is_over()) else {
                return Ok(String::new());
            };
            for one in waiting {
                ask.prompt = format!("{}\n\n{one}", ask.prompt);
            }
            let said = self.round(flight, &mut ask).await?;
            // Cut off before any agent had it, the prompt is still to be given.
            let given = flight.is_given();
            ask.goal &= !given;
            if self.stops(flight) {
                return Ok(said);
            }
            if !flight.is_steered() {
                let stop = Moment::Stop {
                    said: said.clone(),
                    again,
                };
                if let Some(Verdict::Stop {
                    block: true,
                    reason,
                }) = self.fires(flight, stop).await?
                    && !reason.is_empty()
                {
                    ask.prompt = reason;
                    again += 1;
                    continue;
                }
            }
            match flight.finishes() {
                Some(mut steered) => {
                    if !given {
                        steered.insert(0, std::mem::take(&mut ask.prompt));
                    }
                    ask.prompt = steered.join("\n\n");
                }
                None => return Ok(said),
            }
        }
    }

    /// Has one round, from `begins` to `ends`: what the agent said, up to where it was cut off
    /// if it was.
    async fn round(&self, flight: &Flight, ask: &mut Ask) -> Result<String, Failure> {
        self.unsays();
        let (cut, me) = (flight.cut(), self.me());
        // A command of the harness is only its own line.
        let takes = !ask.native;
        // Cut off while it waits, it goes on without: no agent is given it, nor any line.
        let words = tokio::select! {
            biased;
            () = cut.cancelled() => Vec::new(),
            words = self.opening.watch.may_begin(&me, takes) => words,
        };
        let own = ask.prompt.len();
        for one in words {
            ask.prompt = format!("{}\n\n{one}", ask.prompt);
        }
        self.tells("begins", ask.prompt.clone());
        let landed = self.walked(flight, ask).await;
        // What no agent was given waits again as it ends, for whichever turn is next.
        ask.prompt.truncate(own);
        let cut = flight.why();
        let ended = match landed {
            Ok((landed, turn_id)) => {
                let own = landed.cut.filter(|one| !one.is_empty());
                if let Some(why) = cut.map(str::to_owned).or(own) {
                    self.cut_off(&why);
                }
                self.says(&self.meter.result(landed.text.clone(), Some(&turn_id)));
                Ok(landed.text)
            }
            Err(why) if cut.is_some() => {
                self.cut_off(cut.unwrap_or_default());
                let said = self.sofar();
                // Past a limit, what it spent by then is what it was held to. Cut off for another
                // reason, it is told where its agent had said all it spent: what was counted of one
                // that had not is no figure of it. One no agent was asked for spent nothing.
                let whole = why.kind == ErrorKind::Cancelled.as_str()
                    && self.meter.is_known(&flight.last());
                let told = flight.is_given() && (cut == Some(SPENT) || whole);
                let spent = told.then(|| flight.last());
                self.says(&self.meter.result(said.clone(), spent.as_deref()));
                Ok(said)
            }
            // Whoever asked for the turn is answered why, and says so where it is not got over.
            Err(why) => Err(why),
        };
        self.tells("ends", "");
        // It is recorded as it was said, and goes on without the space around it.
        let blank = |one: char| one.is_whitespace() || ('\x1c'..='\x1f').contains(&one);
        ended.map(|said| said.trim_matches(blank).to_owned())
    }
}
