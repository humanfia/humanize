//! What a CLI calls back, answered by whoever started it: over sessions of the test's own, and a
//! double of the controller that says what the CLI's programs do.

use std::sync::OnceLock;

use serde_json::Value;
use tokio_util::sync::CancellationToken;

use super::composed::{World, elsewhere, free};
use super::programs::{Pair, Takes};
use super::*;
use crate::coganchor::fake::{Asks, Does};
use crate::harness::composing::Place;
use crate::harness::composing::session::Composer;
use crate::harness::process::{Afar, Offers, Route, Turning};
use crate::harness::programs::HeldBy;
use crate::seam::spot::Spot;
use crate::wire::Fault;
use crate::wire::harness::{
    Charge, Event, HookInvokeParams, Launcher, Moment as Asked, Printed, Runs, SessionRecordParams,
    ToolCall, ToolInvokeParams, ToolInvokeResult, ToolOffer, Verdict as Said, Whither,
};

/// A session of a flow's: what its CLI may call, and what that comes to.
#[derive(Default)]
pub(in crate::harness) struct Side {
    pub turning: Mutex<Option<Turning>>,
    pub afar: Mutex<Option<Afar>>,
    /// Why nothing is to be started for it.
    refuses: Mutex<Option<Failure>>,
    /// Whether nothing it is asked is ever answered.
    silent: bool,
    /// Whether its hook answers with a fault alone.
    fails: bool,
    gated: bool,
    /// What it was told that its fence takes away.
    pub warned: Mutex<Vec<String>>,
    /// What the flow was asked, each as its session, its turn and what it is.
    asked: Mutex<Vec<(String, String, Value)>>,
    pub(super) composer: OnceLock<(World, Arc<Composer>)>,
    /// The same of a world that is the test's own.
    pub composed: OnceLock<Arc<Composer>>,
}

impl Side {
    pub fn in_turn() -> Self {
        let side = Self {
            gated: true,
            ..Self::default()
        };
        side.turns("t-1");
        side
    }

    /// Has a turn be in flight, and answers what gives it up.
    pub fn turns(&self, id: &str) -> CancellationToken {
        let over = CancellationToken::new();
        *lock(&self.turning) = Some(Turning {
            turn_id: id.to_owned(),
            over: over.clone(),
        });
        over
    }

    async fn is_asked(&self, session: &str, turn: &str, what: Value) {
        lock(&self.asked).push((session.to_owned(), turn.to_owned(), what));
        if self.silent {
            std::future::pending::<()>().await;
        }
    }

    fn asked(&self) -> Vec<Value> {
        lock(&self.asked).iter().map(|one| one.2.clone()).collect()
    }
}

#[async_trait]
impl Route for Side {
    fn said(&self, _: Event) {}
    fn charged(&self, _: Charge) {}
    fn printed(&self, _: Printed) {}
    fn recorded(&self, record: SessionRecordParams) -> Result<(), Fault> {
        if let Some(afar) = &mut *lock(&self.afar) {
            afar.conversation = Some(record.conversation);
        }
        Ok(())
    }

    async fn hook(&self, asked: HookInvokeParams) -> Result<Said, Fault> {
        let Asked::PreToolUse { tool, input } = asked.moment else {
            panic!("no CLI's table asks that");
        };
        let what = json!([tool, input]);
        self.is_asked(&asked.session_id, &asked.turn_id, what).await;
        if self.fails {
            return Err(ErrorKind::HarnessUnrecoverable.fault("the hook broke"));
        }
        Ok(Said::PreToolUse {
            block: tool == "Bash",
            reason: "no shell here".to_owned(),
        })
    }

    async fn tool(&self, asked: ToolInvokeParams) -> Result<ToolInvokeResult, Fault> {
        let what = json!(asked.call);
        self.is_asked(&asked.session_id, &asked.turn_id, what).await;
        Ok(match asked.call {
            ToolCall::Mcp { arguments, .. } => ToolInvokeResult::Mcp {
                text: format!("{} noted {}", asked.session_id, arguments["text"]),
                failed: false,
            },
            ToolCall::Cli { argv, .. } => ToolInvokeResult::Cli {
                code: 3,
                out: argv.join("+"),
                err: "e".to_owned(),
            },
        })
    }

    fn offers(&self) -> Offers {
        let takes = json!({"type": "object"}).as_object().unwrap().clone();
        let note = ToolOffer {
            name: "note".to_owned(),
            about: "Notes it.".to_owned(),
            takes,
        };
        Offers {
            tools: vec![note],
            clis: vec!["ask".to_owned()],
            gated: self.gated,
        }
    }

    fn turning(&self, _: &str) -> Option<Turning> {
        lock(&self.turning).clone()
    }

    fn afar(&self) -> Option<Afar> {
        lock(&self.afar).clone()
    }

    async fn crosses(&self) -> Result<(), Failure> {
        lock(&self.refuses).clone().map_or(Ok(()), Err)
    }

    fn composes(&self) -> Option<Arc<Composer>> {
        let of_world = || self.composer.get().map(|one| one.1.clone());
        self.composed.get().cloned().or_else(of_world)
    }

    fn holds(&self, _: HeldBy) {}

    fn warns(&self, said: Vec<String>) {
        lock(&self.warned).extend(said);
    }
}

/// A driver whose programs may be of sessions, and the sessions it has.
pub(super) fn pair(
    also: Value,
    sides: &[(&str, &Arc<Side>)],
    script: impl Fn(&Asks) -> Does + Send + Sync + 'static,
) -> Pair {
    let pair = Pair::of(also.clone(), Some(true), Takes::AtOnce, script);
    for (id, side) in sides {
        let lacks = side.composed.get().is_none();
        lacks.then(|| {
            side.composer.get_or_init(|| {
                let world = World::new(also.clone());
                let target = lock(&side.afar).as_ref().map(|one| one.target.clone());
                let composer = world.composes(free(), |opened| {
                    if let Some(target) = &target {
                        elsewhere(opened, target, Place::There);
                    }
                });
                (world, composer)
            })
        });
        let side: Arc<dyn Route> = (*side).clone();
        pair.owning.routes.holds(id, Arc::downgrade(&side));
    }
    pair
}

/// A program started for a session, by its id, with what it calls back by.
pub(super) async fn started(pair: &Pair, session: &str) -> (Value, String) {
    let asked = json!({"session_id": session, "argv": ["sh"]});
    let said = pair.asks("process.start", asked).await.unwrap();
    let calls = pair.far.calls().into_iter().rev();
    let turn = calls.filter(|one| one.0 == "turns.start").map(|one| one.1);
    let handle = turn.map(|one| one["callbacks"].as_str().unwrap_or_default().to_owned());
    (said["process"].clone(), handle.into_iter().next().unwrap())
}

fn echoes(_: &Asks) -> Does {
    Does::Echoes
}

pub(super) fn calls_note(id: u32) -> String {
    let params = json!({"name": "note", "arguments": {"text": "x"}});
    json!({"jsonrpc": "2.0", "id": id, "method": "tools/call", "params": params}).to_string()
}

pub(super) fn reaches_for(tool: &str) -> String {
    let asked = json!({
        "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {"command": "ls"},
    });
    asked.to_string()
}

async fn says(pair: &Pair, to: &str, kind: &str, line: &str) -> Result<Value, Failure> {
    let said = pair.far.asks(to, "turn-1", kind, line);
    let said = tokio::time::timeout(Duration::from_secs(20), said).await;
    let said = said.expect("it hangs")?;
    Ok(said.map_or(Value::Null, |one| serde_json::from_str(&one).unwrap()))
}

/// Why a CLI's tool is refused, None where it is let through.
pub(super) fn denied(said: &Value) -> Option<&str> {
    let said = &said["hookSpecificOutput"];
    (said["permissionDecision"] == "deny").then(|| said["permissionDecisionReason"].as_str())?
}

/// REQ-HRNDRV-059: a tool of one of two sessions of a driver is called once, for
/// the session whose CLI called it, and its answer reaches that one.
#[tokio::test]
async fn a_tool_is_called_for_the_session_of_its_cli_alone() {
    let (one, two) = (Arc::new(Side::in_turn()), Arc::new(Side::in_turn()));
    two.turns("t-2");
    let pair = pair(json!({}), &[("one", &one), ("two", &two)], echoes);
    let (_, first) = started(&pair, "one").await;
    let (_, second) = started(&pair, "two").await;
    assert_ne!(first, second);

    let said = says(&pair, &first, "tools", &calls_note(7)).await.unwrap();
    assert_eq!(said["id"], 7);
    assert_eq!(said["result"]["isError"], false);
    let text = &said["result"]["content"][0]["text"];
    assert_eq!(text, "one noted \"x\"");
    let of = |side: &Side| {
        let asked = lock(&side.asked);
        asked
            .iter()
            .map(|one| (one.0.clone(), one.1.clone()))
            .collect::<Vec<_>>()
    };
    assert_eq!(of(&one), [("one".to_owned(), "t-1".to_owned())]);
    assert_eq!(of(&two), []);
    says(&pair, &second, "tools", &calls_note(7)).await.unwrap();
    assert_eq!(of(&one).len(), 1);
    assert_eq!(of(&two), [("two".to_owned(), "t-2".to_owned())]);
}

/// REQ-HRNDRV-059: `runs.tools` is an MCP server of what the role offers.
#[tokio::test]
async fn req_hrndrv_059_the_tools_are_served_over_mcp() {
    let side = Arc::new(Side::in_turn());
    let pair = pair(json!({}), &[("one", &side)], echoes);
    let (_, to) = started(&pair, "one").await;
    let asks = async |method: &str, params: Value| {
        let line = json!({"jsonrpc": "2.0", "id": "a", "method": method, "params": params});
        says(&pair, &to, "tools", &line.to_string()).await.unwrap()
    };
    let hello = asks("initialize", json!({"protocolVersion": "2025-06-18"})).await;
    assert_eq!(hello["result"]["protocolVersion"], "2025-06-18");
    assert_eq!(
        hello["result"]["capabilities"]["tools"],
        json!({"listChanged": false})
    );
    let offered = asks("tools/list", json!({})).await;
    let note =
        json!({"name": "note", "description": "Notes it.", "inputSchema": {"type": "object"}});
    assert_eq!(offered["result"]["tools"], json!([note]));
    assert_eq!(asks("ping", json!({})).await["result"], json!({}));
    let other = asks("tools/call", json!({"name": "rm", "arguments": {}})).await;
    assert_eq!(other["error"]["code"], -32602);
    assert_eq!(asks("nothing", json!({})).await["error"]["code"], -32601);
    for (line, code) in [
        (
            json!({"method": "notifications/initialized"}).to_string(),
            None,
        ),
        (String::new(), None),
        ("{".to_owned(), Some(-32700)),
    ] {
        let said = says(&pair, &to, "tools", &line).await.unwrap();
        assert_eq!(said["error"]["code"].as_i64(), code, "{line}");
    }
    assert_eq!(side.asked(), Vec::<Value>::new());
}

/// REQ-HRNDRV-059: a program of `clis`, a hook of the CLI's own table and a preload are calls of
/// the turn in flight.
#[tokio::test]
async fn req_hrndrv_059_commands_hooks_and_a_preload_are_answered() {
    let side = Arc::new(Side::in_turn());
    let also = json!({"preloads": "NODE_OPTIONS"});
    let pair = pair(also, &[("one", &side)], echoes);
    let (_, to) = started(&pair, "one").await;
    let calls = pair.far.calls();
    let turn = &calls.iter().find(|one| one.0 == "turns.start").unwrap().1;
    assert_eq!(turn["clis"], json!(["ask"]));
    assert_eq!(turn["preload"], "NODE_OPTIONS");

    let line = json!({"name": "ask", "argv": ["a", "b"]}).to_string();
    let said = says(&pair, &to, "cli", &line).await.unwrap();
    assert_eq!(said, json!({"code": 3, "out": "a+b", "err": "e"}));
    let said = says(&pair, &to, "hook", &reaches_for("Bash"))
        .await
        .unwrap();
    assert_eq!(denied(&said), Some("no shell here"));
    let said = says(&pair, &to, "hook", &reaches_for("Read"))
        .await
        .unwrap();
    assert_eq!(said, json!({}));
    // It is told what its runtime does, and says nothing to it.
    for line in [
        json!({"did": "spawn", "what": "ls"}),
        json!({"did": "quiet", "what": ""}),
    ] {
        let said = says(&pair, &to, "said", &line.to_string()).await;
        assert_eq!(said.unwrap(), Value::Null);
    }
    let want = [
        json!({"mode": "cli", "tool": "ask", "argv": ["a", "b"]}),
        json!(["Bash", {"command": "ls"}]),
        json!(["Read", {"command": "ls"}]),
        json!(["spawn", {"about": "ls"}]),
    ];
    assert_eq!(side.asked(), want);
}

/// What a preload tells of is done already: it is answered with nothing whatever the flow's hook
/// says to it, and a line that tells of nothing is passed over.
#[tokio::test]
async fn what_a_preload_tells_of_is_never_refused() {
    let lets = Arc::new(Side::in_turn());
    let fails = Arc::new(Side {
        fails: true,
        ..Side::in_turn()
    });
    let pair = pair(json!({}), &[("one", &lets), ("two", &fails)], echoes);
    for (session, side) in [("one", &lets), ("two", &fails)] {
        let (_, to) = started(&pair, session).await;
        let nothing = [
            r#"{"what": "ls"}"#,
            r#"{"did": "", "what": "ls"}"#,
            r#"{"did": 1, "what": "ls"}"#,
            r#"["spawn", "ls"]"#,
            "{",
            "",
        ];
        for line in nothing {
            let said = says(&pair, &to, "said", line).await;
            assert_eq!(said.unwrap(), Value::Null, "{line}");
        }
        assert_eq!(side.asked(), Vec::<Value>::new());
        // The hook of the first refuses this tool.
        for line in [
            r#"{"did": "Bash", "what": "ls"}"#,
            r#"{"did": "spawn", "what": ["ls"]}"#,
        ] {
            let said = says(&pair, &to, "said", line).await;
            assert_eq!(said.unwrap(), Value::Null, "{line}");
        }
        let want = [
            json!(["Bash", {"about": "ls"}]),
            json!(["spawn", {"about": ""}]),
        ];
        assert_eq!(side.asked(), want);
    }
}

/// What is called back is of a kind there is, and the flow is asked nothing of any other.
#[tokio::test]
async fn a_callback_of_no_kind_there_is_is_refused() {
    let side = Arc::new(Side::in_turn());
    let pair = pair(json!({}), &[("one", &side)], echoes);
    let (_, to) = started(&pair, "one").await;
    for line in [calls_note(1), reaches_for("Read")] {
        let why = says(&pair, &to, "nope", &line).await.unwrap_err();
        assert_eq!(why.code, Some(404), "{why:?}");
    }
    assert_eq!(side.asked(), Vec::<Value>::new());
}

/// A hook table asks of other moments too, which wait for nothing; and what cannot be read may be
/// a tool all the same.
#[tokio::test]
async fn a_hook_that_cannot_be_read_lets_nothing_through() {
    let side = Arc::new(Side::in_turn());
    let pair = pair(json!({}), &[("one", &side)], echoes);
    let (_, to) = started(&pair, "one").await;
    let other = json!({"hook_event_name": "Stop"}).to_string();
    assert_eq!(says(&pair, &to, "hook", &other).await.unwrap(), json!({}));
    let unnamed = json!({"hook_event_name": "PreToolUse", "tool_input": {}});
    let no_moment = json!({"tool_name": ["Bash"], "tool_input": {}});
    let odd = [unnamed, no_moment].map(|one| one.to_string());
    let odd = odd.iter().map(String::as_str);
    for line in odd.chain(["{", "[]", "", "nothing"]) {
        let said = says(&pair, &to, "hook", line).await.unwrap();
        assert!(denied(&said).is_some(), "{line}: {said}");
    }
    assert_eq!(side.asked(), Vec::<Value>::new());
}

/// REQ-HRNDRV-059: a tool may take something other than a table, which the hook is asked about all
/// the same, and told of.
#[tokio::test]
async fn req_hrndrv_059_a_hook_is_asked_whatever_its_tool_takes() {
    let side = Arc::new(Side::in_turn());
    let pair = pair(json!({}), &[("one", &side)], echoes);
    let (_, to) = started(&pair, "one").await;
    for (tool, input) in [
        ("Read", json!("a line")),
        ("Read", json!([1, {"a": 2}])),
        ("Read", json!(false)),
        ("Bash", json!("rm -rf build")),
        ("Read", json!(null)),
    ] {
        let asked = json!({
            "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": input,
        });
        let said = says(&pair, &to, "hook", &asked.to_string()).await.unwrap();
        assert_eq!(denied(&said).is_some(), tool == "Bash", "{said}");
    }
    let want = [
        json!(["Read", {"about": "a line"}]),
        json!(["Read", {"about": [1, {"a": 2}]}]),
        json!(["Read", {"about": false}]),
        json!(["Bash", {"about": "rm -rf build"}]),
        json!(["Read", {}]),
    ];
    assert_eq!(side.asked(), want);
}

/// REQ-HRNDRV-059: what is called between two turns is a call of none, and refused.
#[tokio::test]
async fn req_hrndrv_059_what_is_called_between_two_turns_is_refused() {
    let side = Arc::new(Side::in_turn());
    let pair = pair(json!({}), &[("one", &side)], echoes);
    let (_, to) = started(&pair, "one").await;
    *lock(&side.turning) = None;
    refused(&pair, &to).await;
    assert_eq!(side.asked(), Vec::<Value>::new());
    // It is the next one's as soon as there is one.
    side.turns("t-2");
    let said = says(&pair, &to, "tools", &calls_note(1)).await.unwrap();
    assert_eq!(said["result"]["isError"], false);
}

/// Has each kind of callback asked, all of which are to be refused.
async fn refused(pair: &Pair, to: &str) {
    let run = json!({"name": "ask", "argv": []}).to_string();
    let (note, bash) = (calls_note(1), reaches_for("Read"));
    let said = tokio::join!(
        says(pair, to, "tools", &note),
        says(pair, to, "cli", &run),
        says(pair, to, "hook", &bash),
        says(pair, to, "hook", &bash),
    );
    assert_eq!(said.0.unwrap()["result"]["isError"], true);
    let ran = said.1.unwrap();
    assert!(ran["code"] == 1 && !ran["err"].as_str().unwrap().is_empty());
    assert!(denied(&said.2.unwrap()).is_some());
    assert!(denied(&said.3.unwrap()).is_some());
}

/// Each callback of a turn that is given up is answered with a refusal, and until
/// then `process.look` says how many wait.
#[tokio::test]
async fn a_turn_given_up_refuses_what_still_waits() {
    let side = Arc::new(Side {
        silent: true,
        ..Side::in_turn()
    });
    let over = side.turns("t-1");
    let pair = pair(json!({}), &[("one", &side)], echoes);
    let (process, to) = started(&pair, "one").await;
    let look = json!({"process": process});
    let waiting = async || {
        let looked = pair.asks("process.look", look.clone()).await.unwrap();
        looked["waiting"].as_u64().unwrap()
    };
    assert_eq!(waiting().await, 0);
    let gives_up = async {
        while waiting().await < 4 {
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
        over.cancel();
    };
    tokio::join!(refused(&pair, &to), gives_up);
    assert_eq!(waiting().await, 0);
    // The second hook never came to be asked: they are put to the flow one at a time.
    assert_eq!(side.asked().len(), 3);
}

/// What a CLI left behind is answered by nobody once its session is closed, or the
/// CLI itself has ended, and the flow hears nothing of it.
#[tokio::test]
async fn what_a_cli_left_behind_is_not_answered() {
    let side = Arc::new(Side::in_turn());
    let pair = pair(json!({}), &[("one", &side)], echoes);
    let (_, closed) = started(&pair, "one").await;
    pair.owning.routes.drops("one");
    for kind in ["tools", "cli", "hook", "said"] {
        says(&pair, &closed, kind, &calls_note(1))
            .await
            .unwrap_err();
    }

    let route: Arc<dyn Route> = side.clone();
    pair.owning.routes.holds("one", Arc::downgrade(&route));
    let (process, ended) = started(&pair, "one").await;
    pair.asks("process.stop", json!({"process": process}))
        .await
        .unwrap();
    waited("its end", || !lock(&pair.got).exited.is_empty()).await;
    says(&pair, &ended, "tools", &calls_note(1))
        .await
        .unwrap_err();
    assert_eq!(side.asked(), Vec::<Value>::new());
}

/// One that is to have none is given none, and one of no session cannot have any.
#[tokio::test]
async fn a_program_without_callbacks_is_given_none() {
    let side = Arc::new(Side::in_turn());
    let pair = pair(json!({}), &[("one", &side)], echoes);
    let asked = json!({"session_id": "one", "argv": ["sh"], "callbacks": false});
    pair.asks("process.start", asked).await.unwrap();
    assert_eq!(pair.far.called("callbacks.open"), 0);
    let calls = pair.far.calls();
    let turn = &calls.iter().find(|one| one.0 == "turns.start").unwrap().1;
    assert_eq!(
        (&turn["callbacks"], &turn["clis"]),
        (&Value::Null, &Value::Null)
    );
}

/// REQ-DAEMON-101: nothing is started for a session whose project's settings would act elsewhere.
#[tokio::test]
async fn req_daemon_101_nothing_is_started_where_settings_would_act_elsewhere() {
    let side = Arc::new(Side::in_turn());
    let why = "a.json: hooks";
    *lock(&side.refuses) = Some(Failure::new("UnsupportedOperation", why));
    let pair = pair(json!({}), &[("one", &side)], echoes);
    for method in ["process.start", "process.run"] {
        let asked = json!({"session_id": "one", "argv": ["sh"]});
        let refused = pair.asks(method, asked).await;
        assert_eq!(refused.unwrap_err(), "UnsupportedOperation");
    }
    assert_eq!(pair.far.called("turns.start"), 0);
}

fn runs_at(whither: Whither, cwd: &str) -> Runs {
    Runs {
        whither,
        cwd: cwd.to_owned(),
        home: None,
        kept: None,
        given: None,
        unpacked: None,
        skills: None,
        answers: false,
        fenced: true,
        native: false,
        tools: Vec::new(),
        hook: Vec::new(),
    }
}

/// What a project on another machine has, looked through for a CLI that runs so.
async fn crossed(files: &[(&str, &str)], whither: Whither) -> Result<(), Failure> {
    crossed_in(files, whither, ("/work/repo", "/work/repo/deep")).await
}

/// The same of a session in a directory of a workspace.
async fn crossed_in(
    files: &[(&str, &str)],
    whither: Whither,
    (workspace, workdir): (&str, &str),
) -> Result<(), Failure> {
    let far = crate::coganchor::fake::FakeController::new(|_| Does::ends(1, ""));
    far.makes(&crate::envs::paths::normal(workdir));
    for (path, text) in files {
        far.puts(path, text.as_bytes());
    }
    let placement: Spot = serde_json::from_value(json!({
        "driver": "ssh", "provider": "box", "workdir": workdir,
        "anchor": {"target": "ssh://box", "workspace": workspace},
    }))
    .unwrap();
    let runs = runs_at(whither, workdir);
    let launchers = [
        (".acme/settings.json", vec!["hooks", "env"]),
        (".mcp.json", vec!["mcpServers.*.command"]),
        ("acme.toml", vec!["mcp.*.command"]),
        ("acme.yaml", vec!["mcp.*.command"]),
        (".acme/plugins/", vec![]),
        (".acme/hooks.v1.json", vec![]),
    ];
    let launchers: Vec<_> = launchers
        .into_iter()
        .map(|(path, keys)| Launcher {
            path: path.to_owned(),
            keys: (!keys.is_empty()).then(|| keys.into_iter().map(str::to_owned).collect()),
            ..Launcher::default()
        })
        .collect();
    let controller: Arc<dyn crate::seam::reach::Controller> = far.clone();
    let of = (&placement, &runs);
    let said = crate::harness::crossing::crosses(Some(&controller), "acme", &launchers, of).await;
    assert_eq!(far.called("exec.start") + far.called("turns.start"), 0);
    said
}

/// REQ-DAEMON-101: every file and setting of the project that would is named, from the directory of
/// the session up to the project's own, and what cannot be read is taken to.
#[tokio::test]
async fn req_daemon_101_each_file_and_setting_that_would_act_elsewhere_is_named() {
    let hooks = r#"{"hooks": {"PreToolUse": [1]}, "env": {}} // so"#;
    let files = [
        ("/work/repo/.acme/settings.json", hooks),
        (
            "/work/repo/deep/.mcp.json",
            r#"{"mcpServers": {"a": {"command": "x"}}}"#,
        ),
        ("/work/repo/acme.toml", "[mcp.a]\ncommand = 'x'\n"),
        (
            "/work/repo/acme.yaml",
            "b: &b {command: x}\nmcp: {a: {<<: *b}}\n",
        ),
        ("/work/repo/.acme/plugins/p", ""),
        // One that is read for nothing else is held for being there.
        ("/work/repo/.acme/hooks.v1.json", "{}"),
        ("/work/repo/deep/acme.toml", "[mcp"),
        (
            "/work/.mcp.json",
            r#"{"mcpServers": {"above": {"command": "x"}}}"#,
        ),
    ];
    let why = crossed(&files, Whither::Here).await.unwrap_err();
    assert_eq!(why.kind, "UnsupportedOperation");
    let named = why.message.split_once('(').unwrap().1;
    let named = named.rsplit_once(')').unwrap().0;
    let mut named: Vec<_> = named.split("; ").collect();
    named.sort_unstable();
    let want = [
        ".acme/hooks.v1.json",
        ".acme/plugins/",
        ".acme/settings.json: hooks",
        "acme.toml: mcp.*.command",
        "acme.yaml: mcp.*.command",
        "deep/.mcp.json: mcpServers.*.command",
        "deep/acme.toml (unreadable)",
    ];
    assert_eq!(named, want);
}

/// REQ-DAEMON-101: a CLI on a third machine is as far from its work as one here, and who reads the
/// refusal is told which machine the work is on.
#[tokio::test]
async fn req_daemon_101_a_cli_on_a_third_machine_is_as_far_from_its_work() {
    let hooks = r#"{"hooks": {"a": [1]}}"#;
    let files = [("/work/repo/.acme/settings.json", hooks)];
    for whither in [Whither::Here, Whither::Apart] {
        let why = crossed(&files, whither).await.unwrap_err();
        assert_eq!(why.kind, "UnsupportedOperation");
        for part in ["ssh://box", "(.acme/settings.json: hooks)"] {
            assert!(why.message.contains(part), "{}", why.message);
        }
    }
}

/// REQ-DAEMON-101: the directories looked in are those of the machine, however the workspace and
/// the directory of the session are spelled, and the root of it is one of them.
#[tokio::test]
async fn req_daemon_101_a_project_is_looked_through_however_it_is_spelled() {
    let hooks = r#"{"hooks": {"a": [1]}}"#;
    let own = ".acme/settings.json: hooks";
    for (workspace, workdir, above, within) in [
        ("/", "/desk", "", Some("/desk")),
        ("/", "//desk", "", Some("/desk")),
        ("/", "/", "", None),
        ("//w", "//w/desk", "/w", Some("/w/desk")),
        ("//w", "/w/desk", "/w", Some("/w/desk")),
        ("/w", "//w//desk/", "/w", Some("/w/desk")),
    ] {
        let at = |one: &str| format!("{one}/.acme/settings.json");
        let all = [Some(above), within];
        let files: Vec<_> = all.into_iter().flatten().map(at).collect();
        let files: Vec<_> = files.iter().map(|one| (one.as_str(), hooks)).collect();
        let placed = (workspace, workdir);
        let why = crossed_in(&files, Whither::Here, placed).await.unwrap_err();
        let want = match within {
            Some(_) => format!("(desk/{own}; {own})"),
            None => format!("({own})"),
        };
        assert!(why.message.contains(&want), "{placed:?}: {}", why.message);
    }
}

/// A CLI that reads nothing of a project starts nothing for it, and its work is not reached to
/// find that out: a machine that cannot be reached is in the way of none of these.
#[tokio::test]
async fn a_cli_that_reads_no_settings_has_no_machine_asked() {
    let far = crate::coganchor::fake::FakeController::new(|_| Does::ends(1, ""));
    let gone = || Failure::refused(503, "gone");
    far.fails("anchors.open", gone());
    let placement: Spot = serde_json::from_value(json!({
        "driver": "ssh", "provider": "box", "workdir": "/work",
        "anchor": {"target": "ssh://box", "workspace": "/work"},
    }))
    .unwrap();
    let controller: Arc<dyn crate::seam::reach::Controller> = far.clone();
    let crosses = async |launchers: &[Launcher]| {
        let runs = runs_at(Whither::Here, "/work");
        let of = (&placement, &runs);
        crate::harness::crossing::crosses(Some(&controller), "acme", launchers, of).await
    };
    crosses(&[]).await.unwrap();
    assert!(far.calls().is_empty(), "{:?}", far.calls());
    // One that reads any cannot do without.
    let reads = Launcher {
        path: ".mcp.json".to_owned(),
        ..Launcher::default()
    };
    let why = crosses(&[reads]).await.unwrap_err();
    assert_eq!(why.kind, "HarnessDropped");
}

#[tokio::test]
async fn settings_that_act_where_the_work_is_or_say_nothing_are_let_be() {
    let hooks = r#"{"hooks": {"a": [1]}}"#;
    let files = [("/work/repo/.acme/settings.json", hooks)];
    crossed(&files, Whither::There).await.unwrap();
    let nothing = r#"{"hooks": {}, "env": null, "model": "x"}"#;
    let files = [("/work/repo/.acme/settings.json", nothing)];
    crossed(&files, Whither::Here).await.unwrap();
    crossed(&[], Whither::Apart).await.unwrap();
    // Some keep much that is no setting in the same file.
    let long = format!(r#"{{"history": "{}"}}"#, "x".repeat(6 << 20));
    let files = [("/work/repo/.acme/settings.json", &*long)];
    crossed(&files, Whither::Here).await.unwrap();
}
