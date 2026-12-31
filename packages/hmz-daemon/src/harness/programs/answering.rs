//! What a program of a session calls back, answered as a call of the turn in flight there: the
//! tools of its role over MCP, its command lines, its hook table and what a preload saw it do.
//!
//! There is one of these for each program, and it answers for the session that was started for
//! alone: a handle of the controller's own ([`crate::seam::reach::ControllerSession::answers`]),
//! which goes with the program. What comes once that session is closed, or the program has ended,
//! has its connection closed and reaches no flow. What still waits as its turn is given up is
//! answered with a refusal, for no CLI to wait on what nobody will say.

use std::sync::Arc;

use async_trait::async_trait;
use serde_json::{Map, Value, json};
use tokio::sync::watch;
use tokio_util::sync::CancellationToken;

use super::mcp;
use crate::epic::json::object;
use crate::harness::hooks::CUT;
use crate::harness::process::{Route, Routes, Turning};
use crate::seam::Failure;
use crate::seam::reach::{Answers, Asked, ControllerSession};
use crate::wire::harness::{
    ErrorKind, HookInvokeParams, Moment, ToolCall, ToolInvokeParams, ToolInvokeResult, Verdict,
};
use crate::wire::line::{longest, size};

/// The moment of a CLI's own hook table that its tools wait at.
const GATED: &str = "PreToolUse";
/// Why a call is refused that comes between two turns.
const NONE: &str = "no turn is in flight";
/// What a line of the controller's holds beside the line it carries, at most.
const AROUND: usize = 1024;

/// The callbacks of one program.
pub(super) struct Answering {
    session: String,
    routes: Arc<Routes>,
    /// How many wait to be answered.
    waiting: watch::Sender<usize>,
    /// Set once the program has ended.
    over: CancellationToken,
    /// Held for each call of the CLI's own hook table: a CLI that reaches for several tools at once still puts them to the
    /// flow's one at a time.
    hooks: tokio::sync::Mutex<()>,
}

/// The same, for as long as the program runs: its handle is closed with this.
pub(super) struct Answered {
    answering: Arc<Answering>,
    controller: Arc<dyn ControllerSession>,
    handle: String,
}

/// One that waits.
struct Waits<'a>(&'a watch::Sender<usize>);

impl Drop for Waits<'_> {
    fn drop(&mut self) {
        self.0.send_modify(|count| *count -= 1);
    }
}

impl Answered {
    /// Has what a program of a session calls back answered.
    pub async fn of(
        session: String,
        routes: Arc<Routes>,
        controller: &Arc<dyn ControllerSession>,
    ) -> Result<Self, Failure> {
        let answering = Arc::new(Answering {
            session,
            routes,
            waiting: watch::Sender::new(0),
            over: CancellationToken::new(),
            hooks: tokio::sync::Mutex::default(),
        });
        let handle = controller.answers(answering.clone()).await?;
        Ok(Self {
            answering,
            controller: controller.clone(),
            handle,
        })
    }

    /// What a program is started with for its callbacks to come here.
    pub fn handle(&self) -> &str {
        &self.handle
    }

    pub fn waiting(&self) -> usize {
        *self.answering.waiting.borrow()
    }

    /// Answers nothing more: the program has ended, and what it left behind is of no turn.
    pub fn ends(&self) {
        self.answering.over.cancel();
    }
}

impl Drop for Answered {
    fn drop(&mut self) {
        self.ends();
        let params = json!({ "callbacks": self.handle });
        let controller = self.controller.clone();
        if let Ok(runtime) = tokio::runtime::Handle::try_current() {
            runtime.spawn(async move { controller.call("callbacks.close", params).await });
        }
    }
}

/// What closes the connection a line came on.
fn closes() -> Failure {
    let why = "the session these callbacks were for is closed";
    Failure::new(ErrorKind::NotFound.as_str(), why)
}

#[async_trait]
impl Answers for Answering {
    async fn answer(&self, asked: Asked) -> Result<Option<String>, Failure> {
        self.waiting.send_modify(|count| *count += 1);
        let _waits = Waits(&self.waiting);
        tokio::select! {
            biased;
            () = self.over.cancelled() => Err(closes()),
            // Nobody waits for it any more.
            () = asked.cancelled.cancelled() => Err(closes()),
            said = self.answers(&asked.kind, &asked.line) => said,
        }
    }
}

/// What came of a call that waited for the flow: what it said, or that its turn was over first.
async fn unless_over<T>(turning: &Turning, does: impl Future<Output = T>) -> Option<T> {
    tokio::select! {
        biased;
        () = turning.over.cancelled() => None,
        said = does => Some(said),
    }
}

impl Answering {
    fn route(&self) -> Result<Arc<dyn Route>, Failure> {
        self.routes.finds(&self.session).ok_or_else(closes)
    }

    async fn answers(&self, kind: &str, line: &str) -> Result<Option<String>, Failure> {
        let route = self.route()?;
        match kind {
            "tools" => Ok(self.serves(&*route, line).await),
            "cli" => self.runs(&*route, line).await.map(Some),
            "hook" => Ok(Some(self.gates(&*route, line).await)),
            "said" => {
                self.hears(&*route, line).await;
                Ok(None)
            }
            _ => Err(Failure::refused(
                404,
                format!("There are no callbacks of kind {kind}."),
            )),
        }
    }

    /// A line of the tools' MCP server, whose client is the CLI.
    async fn serves(&self, route: &dyn Route, line: &str) -> Option<String> {
        let (id, name, arguments) = match mcp::read(line, &route.offers().tools) {
            mcp::Read::Nothing => return None,
            mcp::Read::Answered(said) => return Some(said.to_string()),
            mcp::Read::Calls(id, name, arguments) => (id, name, arguments),
        };
        let call = ToolCall::Mcp {
            tool: name.clone(),
            arguments,
        };
        let (text, failed) = match self.calls(route, call).await {
            Ok(ToolInvokeResult::Mcp { text, failed }) => (text, failed),
            Ok(ToolInvokeResult::Cli { .. }) => unreachable!("it answers as it was called"),
            Err(why) => (why, true),
        };
        let said = mcp::called(&id, &text, failed);
        Some(fitting(said, |why| {
            mcp::called(&id, &format!("{name}: {why}"), true)
        }))
    }

    /// One run of a command line: `{"name", "argv"}`, answered `{"code", "out", "err"}`.
    async fn runs(&self, route: &dyn Route, line: &str) -> Result<String, Failure> {
        let wrong = || Failure::refused(400, "That is no run of a command line.");
        let mut asked = object(line.as_bytes()).ok_or_else(wrong)?;
        let (Some(Value::String(name)), Some(Value::Array(argv))) =
            (asked.remove("name"), asked.remove("argv"))
        else {
            return Err(wrong());
        };
        let argv = argv.into_iter().map(|one| match one {
            Value::String(one) => Ok(one),
            _ => Err(wrong()),
        });
        let ends = |code: i64, out: &str, err: &str| json!({"code": code, "out": out, "err": err});
        let fails = |why: &str| ends(1, "", &format!("{name}: {why}\n"));
        let call = ToolCall::Cli {
            tool: name.clone(),
            argv: argv.collect::<Result<_, _>>()?,
        };
        let said = match self.calls(route, call).await {
            Ok(ToolInvokeResult::Cli { code, out, err }) => ends(code, &out, &err),
            Ok(ToolInvokeResult::Mcp { .. }) => unreachable!("it answers as it was called"),
            Err(why) => fails(&why),
        };
        Ok(fitting(said, fails))
    }

    /// Has the flow carry a call out, or says why it does not.
    async fn calls(&self, route: &dyn Route, call: ToolCall) -> Result<ToolInvokeResult, String> {
        let turning = route.turning(&self.session).ok_or(NONE)?;
        let asked = ToolInvokeParams {
            session_id: self.session.clone(),
            turn_id: turning.turn_id.clone(),
            call,
        };
        let said = unless_over(&turning, route.tool(asked)).await;
        said.ok_or(CUT)?.map_err(|why| why.message)
    }

    /// A call of the CLI's own hook table, whose tool waits for it. One the flow has not let
    /// through is refused, whatever kept it from that.
    async fn gates(&self, route: &dyn Route, line: &str) -> String {
        let asked = object(line.as_bytes());
        let of = asked
            .as_ref()
            .and_then(|asked| asked.get("hook_event_name")?.as_str());
        if of.is_some_and(|moment| moment != GATED) {
            return "{}".to_owned();
        }
        // One that names no tool may well be such a call, and there is none to ask the hook about.
        let read = asked.and_then(|mut asked| {
            let Some(Value::String(tool)) = asked.remove("tool_name") else {
                return None;
            };
            let input = match asked.remove("tool_input") {
                Some(Value::Object(input)) => input,
                None | Some(Value::Null) => Map::new(),
                // A tool may take a line, say, which is told as one that is heard of is.
                Some(input) => Map::from_iter([("about".to_owned(), input)]),
            };
            Some((tool, input))
        });
        let refused = match read {
            Some((tool, input)) => self.asks(route, tool, input, true).await,
            None if !route.offers().gated => None,
            None => Some("the call of the hook could not be read".to_owned()),
        };
        let Some(reason) = refused else {
            return "{}".to_owned();
        };
        let denies = |reason: &str| {
            json!({ "hookSpecificOutput": {
                "hookEventName": GATED,
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }})
        };
        fitting(denies(&reason), denies)
    }

    /// Puts a tool to the flow's hook, and answers why it is refused where it is. One that the CLI
    /// waits with is put to it `in_turn`, after those before it.
    async fn asks(
        &self,
        route: &dyn Route,
        tool: String,
        input: Map<String, Value>,
        in_turn: bool,
    ) -> Option<String> {
        let Some(turning) = route.turning(&self.session) else {
            return route.offers().gated.then(|| NONE.to_owned());
        };
        let asks = async {
            let _one = match in_turn {
                true => Some(self.hooks.lock().await),
                false => None,
            };
            route
                .hook(HookInvokeParams {
                    session_id: self.session.clone(),
                    turn_id: turning.turn_id.clone(),
                    moment: Moment::PreToolUse { tool, input },
                })
                .await
        };
        match unless_over(&turning, asks).await {
            None => Some(CUT.to_owned()),
            Some(Ok(Verdict::PreToolUse { block, reason })) => block.then_some(reason),
            Some(Ok(_)) => Some("the hook answered another moment".to_owned()),
            Some(Err(why)) => Some(why.message),
        }
    }

    /// What a preload says its runtime has done: `{"did", "what"}`. It is told to the hook tools
    /// wait at, whose word comes too late to change it.
    async fn hears(&self, route: &dyn Route, line: &str) {
        let Some(mut said) = object(line.as_bytes()) else {
            return;
        };
        let Some(Value::String(did)) = said.remove("did") else {
            return;
        };
        // `quiet` is of one that has said all it is going to.
        if did.is_empty() || did == "quiet" || !route.offers().gated {
            return;
        }
        let what = said.remove("what").filter(|one| one.is_string());
        let about = Map::from_iter([("about".to_owned(), what.unwrap_or_else(|| "".into()))]);
        let _ = self.asks(route, did, about, false).await;
    }
}

/// An answer as a line that the controller takes, or in its place one that says why it is none.
fn fitting(said: Value, instead: impl FnOnce(&str) -> Value) -> String {
    let line = said.to_string();
    // It goes in a message of the controller's, as text.
    if size(&Value::from(line.as_str())) + AROUND <= longest::SESSION {
        return line;
    }
    instead("its answer is too large").to_string()
}
