//! One conversation with an agent, in the process of its harness driver.

use std::collections::{BTreeMap, HashMap};
use std::path::Path;
use std::sync::{Arc, Mutex, Weak};
use std::time::{Duration, Instant};

use async_trait::async_trait;
use hmz_wire::Fault;
use hmz_wire::flow::{self, Moment};
use hmz_wire::harness::{
    Charge, ErrorKind, Event, HookInvokeParams, HookKind, Kept, NativeCommand, Nothing, Refusal,
    SessionCloseParams, SessionFenceParams, SessionFenceResult, SessionKeepParams,
    SessionMoveParams, SessionMoveResult, SessionNativesParams, SessionNativesResult,
    SessionRecordParams, ToolCall, ToolInvokeParams, ToolInvokeResult, TurnResult, TurnStartParams,
    TurnSteerParams, Usage as Tokens, Verdict, method,
};
use serde_json::{Map, Value, json};
use tokio_util::sync::CancellationToken;

use super::process::{Driving, Route};
use crate::seam::Failure;
use crate::seam::agent::{AgentSession, Answer, HookTable, Said, Tool, TurnRequest, Watch};
use crate::seam::env::Placement;
use crate::seam::money::{Counting, Usage, UsageSink};
use crate::seam::reach::Prices;
use crate::seam::record::{Record, SessionLine};
use crate::session::lock;

/// How long a turn given up is waited for to stop, before its driver is taken for hung.
const STOPPING: Duration = Duration::from_secs(60);
/// How long closing a session may take.
const CLOSING: Duration = Duration::from_secs(30);

/// What a session is made with.
pub(super) struct Made {
    pub id: String,
    pub driving: Arc<Driving>,
    pub prices: Option<Arc<dyn Prices>>,
    pub hooks: Arc<HookTable>,
    pub tools: Vec<Tool>,
    pub watch: Arc<dyn Watch>,
    pub record: Arc<dyn Record>,
    /// The line its record says it by, but for what its CLI says.
    pub line: SessionLine,
    pub model: String,
    pub effort: String,
}

/// What one turn was charged, and whom it is charged to.
struct Attempt {
    sink: Arc<dyn UsageSink>,
    said: Usage,
    models: BTreeMap<String, Tokens>,
}

#[derive(Default)]
struct State {
    /// What the CLI calls the conversation, and what holds it.
    ident: Option<String>,
    holder: Option<Value>,
    model: String,
    effort: String,
    usage: Usage,
    /// The turn in flight, and what interrupts it.
    turn: Option<(String, CancellationToken)>,
    /// What interrupts the turn asked for that is not in flight yet.
    opening: Option<CancellationToken>,
    attempts: HashMap<String, Attempt>,
    turns: u64,
    closed: bool,
}

pub(super) struct Talk {
    me: Weak<Talk>,
    made: Made,
    /// Held by the turn going, for as long as its driver has not answered it.
    turning: Arc<tokio::sync::Mutex<()>>,
    state: Mutex<State>,
}

fn failed(kind: ErrorKind, why: impl Into<String>) -> Failure {
    Failure::new(kind.as_str(), why)
}

/// A count as Python writes one: a whole number as one.
fn count(one: f64) -> Value {
    if one.fract() == 0.0 && one.abs() < 9e15 {
        json!(one as i64)
    } else {
        json!(one)
    }
}

/// The same message of the other contract, which says it in the same words.
fn as_said<T: serde::de::DeserializeOwned>(one: &impl serde::Serialize) -> Result<T, Fault> {
    let said = serde_json::to_value(one).and_then(serde_json::from_value);
    said.map_err(|why| ErrorKind::InternalError.fault(why.to_string()))
}

/// What a moment no hook hangs at is answered with: it changes nothing.
fn unchanged(moment: &hmz_wire::harness::Moment) -> Verdict {
    use hmz_wire::harness::Moment as At;
    let reason = String::new();
    match moment {
        At::PreToolUse { .. } => Verdict::PreToolUse {
            block: false,
            reason,
        },
        At::PermissionRequest { .. } => Verdict::PermissionRequest {
            allow: true,
            reason,
        },
        At::Notification { .. } => Verdict::Notification {},
        At::SubagentStart { .. } => Verdict::SubagentStart { context: reason },
        At::SubagentStop { .. } => Verdict::SubagentStop {
            block: false,
            reason,
        },
        At::AskUser { .. } => Verdict::AskUser { answer: None },
    }
}

/// Which moments a harness driver is told are hung.
pub(super) fn hung(hooks: &HookTable) -> Vec<HookKind> {
    let all = [
        (flow::Hook::PreToolUse, HookKind::PreToolUse),
        (flow::Hook::PermissionRequest, HookKind::PermissionRequest),
        (flow::Hook::AskUser, HookKind::AskUser),
    ];
    let hung = hooks.kinds();
    let hung = all.into_iter().filter(|(one, _)| hung.contains(one));
    hung.map(|(_, one)| one).collect()
}

impl Talk {
    pub fn new(made: Made) -> Arc<Self> {
        let state = State {
            model: made.model.clone(),
            effort: made.effort.clone(),
            ..State::default()
        };
        Arc::new_cyclic(|me| Self {
            me: me.clone(),
            made,
            turning: Arc::default(),
            state: Mutex::new(state),
        })
    }

    pub fn id(&self) -> &str {
        &self.made.id
    }

    pub fn is_of(&self, driving: &Arc<Driving>) -> bool {
        Arc::ptr_eq(&self.made.driving, driving)
    }

    fn me(&self) -> Arc<Self> {
        self.me.upgrade().expect("called through what holds it")
    }

    fn says(&self, said: &Said) {
        let me: Arc<dyn AgentSession> = self.me();
        self.made.watch.said(&me, said);
    }

    fn call(&self) -> &Driving {
        &self.made.driving
    }

    fn is_closed(&self) -> bool {
        lock(&self.state).closed
    }

    fn open(&self) -> Result<(), Failure> {
        if self.is_closed() {
            return Err(failed(ErrorKind::SessionError, "This session is closed."));
        }
        Ok(())
    }

    /// What some tokens came to, and how well that is known.
    fn priced(&self, charge: &Charge) -> Usage {
        let mut spent = Usage {
            counting: match charge.counting {
                hmz_wire::harness::Counting::Exact => Counting::Exact,
                hmz_wire::harness::Counting::Accounted => Counting::Accounted,
                hmz_wire::harness::Counting::Unknown => Counting::Unknown,
            },
            ..Usage::default()
        };
        for (model, tokens) in &charge.models {
            let output = tokens.kinds.get("output").copied().unwrap_or(0.0);
            spent.output_tokens += output.max(0.0) as u64;
            let quote = self
                .made
                .prices
                .as_ref()
                .map(|one| one.quote(model, tokens));
            match quote {
                Some(Ok(quote)) => {
                    spent.cost += quote.dollars;
                    let known = if quote.complete {
                        quote.counting
                    } else {
                        Counting::Unknown
                    };
                    spent.counting = spent.counting.min(known);
                }
                _ => spent.counting = Counting::Unknown,
            }
        }
        if charge.billing == hmz_wire::harness::Billing::Subscribed {
            spent.api_equivalent = spent.cost;
        }
        spent
    }

    /// Takes one turn to its end, `interrupted` stopping it, on a task of its own.
    async fn takes(
        self: Arc<Self>,
        request: TurnRequest,
        sink: Arc<dyn UsageSink>,
        interrupted: CancellationToken,
    ) -> Result<Answer, Failure> {
        let _turning = self.turning.clone().lock_owned().await;
        self.open()?;
        let me: Arc<dyn AgentSession> = self.clone();
        let mut prompt = request.prompt.clone();
        // A native line is a command alone: what waits goes into the next turn of words.
        if !request.native {
            for one in self.made.watch.waiting(&me).await {
                prompt.push_str("\n\n");
                prompt.push_str(&one);
            }
        }
        let turn_id = {
            let mut state = lock(&self.state);
            state.turns += 1;
            let id = format!("{}-{}", self.made.id, state.turns);
            state.turn = Some((id.clone(), interrupted.clone()));
            state.opening = None;
            let attempt = Attempt {
                sink: sink.clone(),
                said: Usage::default(),
                models: BTreeMap::new(),
            };
            state.attempts.insert(id.clone(), attempt);
            id
        };
        self.says(&Said {
            kind: "begins".into(),
            text: prompt.clone(),
            ..Said::default()
        });
        let began = Instant::now();
        let answered = self
            .attempted(&request, &turn_id, prompt, &interrupted)
            .await;
        let lasted = began.elapsed().as_secs_f64();
        let said = {
            let mut state = lock(&self.state);
            state.turn = None;
            let lasted = Usage {
                duration: lasted,
                ..Usage::default()
            };
            state.usage.add(lasted);
            sink.add(lasted);
            if let Ok(landed) = &answered {
                state.model.clone_from(&landed.model);
                state.effort.clone_from(&landed.effort);
            }
            let attempt = state.attempts.get(&turn_id);
            let (kind, text) = match &answered {
                Ok(landed) => ("result", landed.text.clone()),
                Err(why) => ("failed", why.message.clone()),
            };
            closing(kind, text, attempt)
        };
        self.says(&said);
        self.says(&Said {
            kind: "ends".into(),
            ..Said::default()
        });
        let landed = answered?;
        let Some(_) = &request.output_schema else {
            return Ok(Answer::Text(landed.text));
        };
        // Whoever asked checks it against the schema: what is no JSON is its text, which fits none.
        let value = serde_json::from_str(&landed.text);
        Ok(value.map_or(Answer::Text(landed.text), Answer::Value))
    }

    async fn attempted(
        &self,
        request: &TurnRequest,
        turn_id: &str,
        prompt: String,
        interrupted: &CancellationToken,
    ) -> Result<TurnResult, Failure> {
        let strict = !request.limits.cost_graceful && request.limits.cost.is_some();
        let asked = TurnStartParams {
            session_id: self.made.id.clone(),
            turn_id: turn_id.to_owned(),
            prompt,
            native: Some(request.native),
            effort: request.effort.clone(),
            hooks: hung(&self.made.hooks),
            output_schema: match &request.output_schema {
                Some(Value::Object(schema)) => Some(schema.clone()),
                _ => None,
            },
            strictly_capped: Some(strict),
            ..TurnStartParams::default()
        };
        if interrupted.is_cancelled() {
            return Err(failed(ErrorKind::Cancelled, "The turn was interrupted."));
        }
        let mut asked = self.call().ask(method::TURN_START, &asked).await?;
        tokio::select! {
            answered = self.call().answer(&mut asked) => return answered,
            () = interrupted.cancelled() => asked.cancel(),
        }
        let answered = self.call().answer(&mut asked);
        if let Ok(answered) = tokio::time::timeout(STOPPING, answered).await {
            return answered;
        }
        // Nothing else of its process can be trusted to answer either.
        self.call().kill();
        Err(failed(
            ErrorKind::HarnessKilled,
            "The turn did not stop, and its driver was killed.",
        ))
    }
}

/// How a turn ends, as whoever watches it is told.
fn closing(kind: &str, text: String, attempt: Option<&Attempt>) -> Said {
    let mut said = Said {
        kind: kind.into(),
        text,
        ..Said::default()
    };
    let Some(attempt) = attempt else {
        return said;
    };
    let mut spent = BTreeMap::<&str, f64>::new();
    for (model, tokens) in &attempt.models {
        let all = count(tokens.kinds.values().sum());
        said.tokens.insert(model.clone(), all);
        for (kind, some) in &tokens.kinds {
            *spent.entry(kind).or_default() += some;
        }
    }
    let spent = spent
        .into_iter()
        .map(|(kind, some)| (kind.to_owned(), count(some)));
    said.spent = spent.collect::<Map<_, _>>();
    if attempt.said.counting > Counting::Unknown && !attempt.models.is_empty() {
        said.cost = Some(attempt.said.cost);
    }
    said
}

/// Interrupts a turn whoever asked for it no longer waits for.
struct Waits(CancellationToken);

impl Drop for Waits {
    fn drop(&mut self) {
        self.0.cancel();
    }
}

#[async_trait]
impl Route for Talk {
    fn said(&self, event: Event) {
        self.says(&Said {
            kind: event.kind.as_str().to_owned(),
            text: event.text,
            whose: event.whose.unwrap_or_default(),
            ..Said::default()
        });
    }

    fn charged(&self, charge: Charge) {
        let now = self.priced(&charge);
        let mut state = lock(&self.state);
        let Some(attempt) = state.attempts.get_mut(&charge.turn_id) else {
            return;
        };
        let before = std::mem::replace(&mut attempt.said, now);
        attempt.models = charge.models;
        // A charge takes the place of the one before it, and may be less: what is counted in
        // whole tokens goes no lower.
        let more = Usage {
            cost: now.cost - before.cost,
            api_equivalent: now.api_equivalent - before.api_equivalent,
            output_tokens: now.output_tokens.saturating_sub(before.output_tokens),
            duration: 0.0,
            counting: now.counting,
        };
        attempt.said.output_tokens = now.output_tokens.max(before.output_tokens);
        let sink = attempt.sink.clone();
        state.usage.add(more);
        drop(state);
        sink.add(more);
    }

    fn recorded(&self, record: SessionRecordParams) -> Result<(), Fault> {
        let holder = record.holder.as_ref().map(|one| json!(one));
        let known = {
            let state = lock(&self.state);
            if state.ident.as_ref() == Some(&record.conversation) {
                if state.holder == holder {
                    return Ok(());
                }
                true
            } else {
                false
            }
        };
        let line = SessionLine {
            ident: record.conversation.clone(),
            holder: holder.clone(),
            ..self.made.line.clone()
        };
        let written = if known {
            self.made.record.held(&line)
        } else {
            self.made.record.session(&line)
        };
        written.map_err(|why| ErrorKind::InternalError.fault(why.to_string()))?;
        let mut state = lock(&self.state);
        state.ident = Some(record.conversation);
        state.holder = holder;
        Ok(())
    }

    async fn hook(&self, asked: HookInvokeParams) -> Result<Verdict, Fault> {
        let moment: Moment = as_said(&asked.moment)?;
        let Some(hook) = self.made.hooks.get(moment.hook()) else {
            return Ok(unchanged(&asked.moment));
        };
        match hook.fire(self.me(), moment).await {
            Ok(verdict) => as_said(&verdict),
            Err(why) => Err(ErrorKind::InternalError.fault(why.message)),
        }
    }

    async fn tool(&self, asked: ToolInvokeParams) -> Result<ToolInvokeResult, Fault> {
        let (name, cli, given) = match asked.call {
            ToolCall::Mcp { tool, arguments } => (tool, false, arguments),
            ToolCall::Cli { tool, argv } => {
                let mut given = Map::new();
                given.insert("argv".into(), json!(argv));
                (tool, true, given)
            }
        };
        let mut tools = self.made.tools.iter();
        let Some(tool) = tools.find(|one| one.name == name && one.cli == cli) else {
            return Err(ErrorKind::NotFound.fault(format!("There is no tool {name}.")));
        };
        let answer = tool.call.call(given).await;
        let answer = answer.map_err(|why| ErrorKind::InternalError.fault(why.message))?;
        Ok(if cli {
            ToolInvokeResult::Cli {
                code: answer.status.into(),
                out: answer.out,
                err: answer.err,
            }
        } else {
            ToolInvokeResult::Mcp {
                text: answer.out,
                failed: answer.status != 0,
            }
        })
    }
}

#[async_trait]
impl AgentSession for Talk {
    fn id(&self) -> Option<String> {
        lock(&self.state).ident.clone()
    }

    fn usage(&self) -> Usage {
        lock(&self.state).usage
    }

    async fn turn(
        &self,
        request: TurnRequest,
        sink: Arc<dyn UsageSink>,
    ) -> Result<Answer, Failure> {
        let interrupted = CancellationToken::new();
        let _waits = Waits(interrupted.clone());
        {
            // The first of those asked for: one there already that is cancelled is over.
            let opening = &mut lock(&self.state).opening;
            if opening.as_ref().is_none_or(CancellationToken::is_cancelled) {
                *opening = Some(interrupted.clone());
            }
        }
        // Apart from whoever waits for it: one that stops waiting leaves it to be interrupted and
        // answered, before which the driver takes no other.
        let taken = tokio::spawn(self.me().takes(request, sink, interrupted));
        taken.await.unwrap_or_else(|why| {
            Err(failed(
                ErrorKind::InternalError,
                format!("The turn was lost: {why}"),
            ))
        })
    }

    async fn steer(&self, text: &str, _queued: bool) -> Result<(), Failure> {
        let turn = lock(&self.state).turn.as_ref().map(|one| one.0.clone());
        let Some(turn_id) = turn else {
            let why = failed(ErrorKind::SessionError, "No turn is open to put that into.");
            return Err(why.with("refusal", json!(Refusal::NoTurn)));
        };
        let asked = TurnSteerParams {
            session_id: self.made.id.clone(),
            turn_id,
            text: text.to_owned(),
        };
        let done = self
            .call()
            .call::<Nothing>(method::TURN_STEER, &asked)
            .await;
        done.map(drop)
    }

    async fn keep(&self, sessions: &Path) -> Result<Kept, Failure> {
        self.open()?;
        let asked = SessionKeepParams {
            session_id: self.made.id.clone(),
            sessions: sessions.to_string_lossy().into_owned(),
        };
        self.call().call(method::SESSION_KEEP, &asked).await
    }

    async fn relocate(&self, placement: Placement) -> Result<bool, Failure> {
        let _turning = self.turning.lock().await;
        self.open()?;
        let asked = SessionMoveParams {
            session_id: self.made.id.clone(),
            placement: placement.wire,
        };
        let moved: SessionMoveResult = self.call().call(method::SESSION_MOVE, &asked).await?;
        if moved.renamed {
            let mut state = lock(&self.state);
            state.ident = None;
            state.holder = None;
        }
        Ok(moved.renamed)
    }

    async fn natives(&self) -> Vec<NativeCommand> {
        let asked = SessionNativesParams {
            session_id: self.made.id.clone(),
        };
        let said = self.call().call(method::SESSION_NATIVES, &asked).await;
        said.map_or_else(|_| Vec::new(), |said: SessionNativesResult| said.commands)
    }

    fn runs_at(&self) -> (String, String) {
        let state = lock(&self.state);
        (state.model.clone(), state.effort.clone())
    }

    async fn fence(&self) -> Result<Option<Map<String, Value>>, Failure> {
        let asked = SessionFenceParams {
            session_id: self.made.id.clone(),
        };
        let said = self.call().call(method::SESSION_FENCE, &asked).await?;
        let said: SessionFenceResult = said;
        Ok(said.fence)
    }

    fn interrupt(&self) {
        let turn = {
            let state = lock(&self.state);
            let going = state.turn.as_ref().map(|one| &one.1);
            going.or(state.opening.as_ref()).cloned()
        };
        if let Some(turn) = turn {
            turn.cancel();
        }
    }

    async fn close(&self) {
        if std::mem::replace(&mut lock(&self.state).closed, true) {
            return;
        }
        self.interrupt();
        let asked = SessionCloseParams {
            session_id: self.made.id.clone(),
        };
        let closed = self.call().call::<Nothing>(method::SESSION_CLOSE, &asked);
        let _ = tokio::time::timeout(CLOSING, closed).await;
        // The turn in flight has been answered by now, and says it ends before the session does.
        let _ = tokio::time::timeout(CLOSING, self.turning.lock()).await;
        self.call().unroutes(&self.made.id);
        let me: Arc<dyn AgentSession> = self.me();
        self.made.watch.closed(&me);
    }
}
