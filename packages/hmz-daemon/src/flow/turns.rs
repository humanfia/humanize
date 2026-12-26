//! One turn of an agent, held to every budget over it.

use std::sync::Arc;
use std::time::Instant;

use hmz_wire::flow::{AgentRunParams, AgentSteerParams, ErrorKind};
use serde_json::{Value, json};

use super::budget::{self, Cap, Held};
use super::epic::{Agent, Epic};
use super::failing::{failure, is_spent};
use super::held::machine;
use super::mixins;
use super::sessions::Session;
use super::talk::Speaker;
use super::tree::Call;
use crate::seam::Failure;
use crate::seam::agent::{Limits, TurnRequest};
use crate::seam::money::{Budget, Counting, Usage, UsageSink};
use crate::session::lock;

/// Where one turn's spending goes: onto its call and every one around it, at once.
struct Sink {
    epic: Arc<Epic>,
    call: Arc<Call>,
    cap: Option<Arc<Cap>>,
}

impl UsageSink for Sink {
    fn add(&self, more: Usage) {
        let stopped = {
            let capped = lock(&self.epic.capped);
            let worst = self.call.spends(more);
            let cap = self.cap.as_ref().filter(|_| worst < self.epic.strict);
            cap.map(|cap| capped.fires(cap))
        };
        if let Some((why, stopping)) = stopped {
            self.epic.uncountable(why);
            for one in stopping {
                one.interrupt();
            }
        }
    }
}

/// A session taken for a turn.
struct Busy(Arc<Session>);

impl Drop for Busy {
    fn drop(&mut self) {
        lock(&self.0.state).busy = false;
    }
}

/// A turn under way, whose end is seen to however it ends.
struct UnderWay {
    epic: Arc<Epic>,
    cap: Option<Arc<Cap>>,
}

impl Drop for UnderWay {
    fn drop(&mut self) {
        if let Some(cap) = &self.cap {
            lock(&self.epic.capped).drops(cap);
        }
        if !self.epic.turn_ends() {
            self.epic.loses_count();
        }
    }
}

/// Whether a prompt is one of the harness's own commands, as `/goal` or `/loop`.
fn is_command(prompt: &str, word: &str) -> bool {
    let rest = prompt.strip_prefix(word);
    rest.is_some_and(|rest| rest.chars().next().is_none_or(char::is_whitespace))
}

fn unsupported(why: String) -> Failure {
    failure(ErrorKind::UnsupportedOperation, why)
}

/// The effort of one turn as it is asked for, None for the agent's own.
fn effort(agent: &Agent, said: Option<String>) -> Result<Option<String>, Failure> {
    let said = said.filter(|one| !one.is_empty());
    if agent.driver.harness() != "acp" || said.as_deref().is_none_or(|one| one == "auto") {
        return Ok(said.filter(|_| agent.driver.harness() != "acp"));
    }
    let why = format!("{}: no per-turn reasoning effort", agent.role);
    Err(unsupported(why))
}

/// Refuses what a harness that works nowhere cannot be given.
fn takes_nowhere(agent: &Agent, said: &AgentRunParams) -> Result<(), Failure> {
    use hmz_wire::flow::Mode;
    let (role, harness) = (&agent.role, agent.driver.harness());
    let direct = format!("{role}: {harness} is a model called directly, with");
    if said.harness_env.is_some() {
        return Err(unsupported(format!(
            "{direct} no harness to run anywhere; run it with harness_env=None"
        )));
    }
    if said.env.is_some() {
        return Err(unsupported(format!(
            "{direct} no shell and no filesystem, so its turns work in no environment; run it \
             with env=None"
        )));
    }
    let takes = agent.driver.reflective();
    let has = |mode| agent.grant.tools.iter().any(|one| one.mode == mode);
    if has(Mode::Cli) && !takes.contains("cli") {
        return Err(unsupported(format!(
            "{direct} no shell, so it takes none of the role's command lines"
        )));
    }
    if has(Mode::Mcp) && !takes.contains("mcp") {
        return Err(unsupported(format!(
            "{role}: {harness} takes none of the role's mcp-mode tools"
        )));
    }
    Ok(())
}

/// Which budget a turn ran out of: one over it, which every later turn would run into too, or
/// its own.
fn whose(call: &Call, why: Failure, budget: Option<&Budget>, now: Instant) -> Failure {
    if budget.is_none() {
        return why;
    }
    match call.limits(None, now, Counting::Unknown) {
        Err(over) if is_spent(&over) => over,
        _ => why.with("own", json!(true)),
    }
}

impl Epic {
    /// What a turn of a call may spend now: a cost that could not count what was spent is kept
    /// for the end of the epic to say.
    pub fn limits(&self, call: &Call, budget: Option<&Budget>) -> Result<Held, Failure> {
        let held = call.limits(budget, self.parts.clock.now(), self.strict);
        held.map_err(|why| {
            if is_spent(&why) {
                call.runs_out();
            }
            if why.kind == ErrorKind::CostUnknown.as_str() {
                return self.uncountable(why);
            }
            why
        })
    }

    fn takes(&self, agent: &Agent, session: &Arc<Session>) -> Result<Busy, Failure> {
        let role = &agent.role;
        let mut state = lock(&session.state);
        let refused = |why| Err(failure(ErrorKind::SessionError, format!("{role}: {why}")));
        if state.busy {
            return refused("a turn of this session is under way");
        }
        if state.closed {
            return refused("the session is over");
        }
        state.busy = true;
        // What a hook failed with in a turn that was given up is none of this one's.
        state.failed.clear();
        Ok(Busy(session.clone()))
    }

    /// Takes one turn, and answers the agent's last message. It counts as under way until the
    /// worker has the answer: a deadline that waits for it is not told before.
    pub async fn runs(
        &self,
        mut said: AgentRunParams,
        speaker: &Speaker,
    ) -> Result<String, Failure> {
        let agent = self.agent(&said.agent)?;
        let session = self.session_of(&agent, &said.session)?;
        let effort = effort(&agent, said.effort.take())?;
        let command = said.prompt.trim_start();
        for (word, mixin) in [("/goal", mixins::GOAL), ("/loop", mixins::LOOP)] {
            if is_command(command, word) {
                agent.needs(mixin, word)?;
            }
        }
        let budget = said.budget.as_ref().map(budget::read).transpose()?;
        let budget = budget.as_ref();
        let call = &agent.call;
        let busy = self.takes(&agent, &session)?;
        self.accounted(call.canonical())?;
        call.asks_more();
        let asked = self.limits(call, budget)?;
        let env = said.env.as_deref().map(|id| self.env(id)).transpose()?;
        let harness_env = said.harness_env.as_deref();
        let harness_env = harness_env.map(|id| self.env(id)).transpose()?;
        let env = if agent.driver.needs_environment() {
            Some(env.map_or_else(|| self.env(&said.default_env), Ok)?)
        } else {
            takes_nowhere(&agent, &said)?;
            None
        };
        let at = (env.as_ref(), harness_env.as_ref());
        let placement = self.placement(&agent, &session, at)?;
        let harness = harness_env.map(|one| machine(&one.view.place.driver.placement()));
        let inner = self.placed(&agent, &session, placement, harness).await?;

        // Again, now it is placed: what turns that ended meanwhile spent is spent. Each deadline
        // stands as it was when the turn was asked for.
        self.accounted(call.canonical())?;
        let limits = Limits {
            deadline: asked.limits.deadline,
            deadline_graceful: asked.limits.deadline_graceful,
            ..self.limits(call, budget)?.limits
        };
        lock(&session.state).turns += 1;
        let cap = (self.strict > Counting::Unknown && limits.cost.is_some())
            .then(|| {
                let inner = inner.clone();
                let interrupts = Box::new(move || inner.interrupt());
                Cap::of(call, budget, &agent.role, interrupts)
            })
            .flatten();
        speaker.holds(call.turns());
        let told = self.turn_begins();
        let under_way = UnderWay {
            epic: self.own(),
            cap: cap.clone(),
        };
        if !told {
            self.loses_count();
            self.accounted(call.canonical())?;
        }
        if let Some(cap) = &cap {
            lock(&self.capped).holds(call, cap, self.strict);
            if cap.fired() {
                return Err(self.uncountable(cap.failure()));
            }
        }
        let request = TurnRequest {
            prompt: said.prompt,
            output_schema: said.output_schema.map(Value::Object),
            limits,
            native: false,
            effort,
        };
        let sink = Arc::new(Sink {
            epic: self.own(),
            call: call.clone(),
            cap: cap.clone(),
        });
        let turn = inner.turn(request, sink);
        tokio::pin!(turn);
        let left = asked
            .cut
            .map(|cut| cut.saturating_duration_since(self.parts.clock.now()));
        let answered = tokio::select! {
            biased;
            answered = &mut turn => Some(answered),
            () = self.parts.clock.sleep(left.unwrap_or_default()), if left.is_some() => None,
        };
        let cut = answered.is_none();
        let answered = if let Some(answered) = answered {
            answered
        } else {
            inner.interrupt();
            turn.await
        };
        // One of a turn before it is no answer of this one.
        let failed = std::mem::take(&mut lock(&session.state).failed);
        let failed = answered.as_ref().err().filter(|why| failed.contains(why));
        let failed = failed.cloned();
        let capped = cap.filter(|one| one.fired());
        let now = self.parts.clock.now();
        let text = match answered {
            Err(why) if capped.is_some() && why.kind == "CostUnknown" => Err(why),
            _ if let Some(cap) = &capped => Err(self.uncountable(cap.failure())),
            _ if let Some(failed) = failed => Err(failed),
            Err(why) if cut && (why.is_cancelled() || why.kind == "SessionError") => {
                let why = format!("{}: the turn ran to a hard deadline over it", agent.role);
                let why = failure(ErrorKind::DurationExceeded, why);
                Err(whose(call, why, budget, now))
            }
            Err(why) if is_spent(&why) => Err(whose(call, why, budget, now)),
            Err(why) if why.is_cancelled() => {
                call.goes_on()?;
                let why = format!("{}: the turn was interrupted", agent.role);
                Err(failure(ErrorKind::SessionError, why))
            }
            Err(why) => Err(why),
            // One that lands once the call is over reaches no code of the flow's.
            Ok(answer) => call.goes_on().map(|()| answer.text()),
        };
        if text.as_ref().is_err_and(is_spent) {
            call.runs_out();
        }
        drop(under_way);
        drop(busy);
        text
    }

    /// Puts a prompt into the turn under way.
    pub async fn steers(&self, said: &AgentSteerParams) -> Result<(), Failure> {
        let agent = self.agent(&said.agent)?;
        agent.needs(mixins::STEERING, "steer")?;
        let session = self.session_of(&agent, &said.session)?;
        agent.call.goes_on()?;
        let inner = {
            let state = lock(&session.state);
            let why = if state.closed {
                "the session is over"
            } else {
                "no turn is in flight to steer"
            };
            let refused = || failure(ErrorKind::SessionError, format!("{}: {why}", agent.role));
            let going = state.inner.clone().filter(|_| state.busy && !state.closed);
            going.ok_or_else(refused)?
        };
        inner.steer(&said.prompt, said.queued).await
    }
}
