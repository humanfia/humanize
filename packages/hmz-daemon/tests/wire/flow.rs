//! The types of the flow worker wire against `protocol/flow/openrpc.json` and `asyncapi.yaml`:

use std::collections::{BTreeMap, BTreeSet};
use std::sync::LazyLock;

use hmz_daemon::wire::Fault;
use hmz_daemon::wire::flow::*;
use jsonschema::Validator;
use proptest::prelude::*;
use serde::{Serialize, de::DeserializeOwned};
use serde_json::{Map, Value, json};

static DOCUMENT: LazyLock<Value> = LazyLock::new(|| {
    let path = concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/../../protocol/flow/openrpc.json"
    );
    serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap()
});

/// The document without what the types leave to whoever uses a value: lengths, bounds, patterns,
/// and which protocol a worker names.
static LOOSE: LazyLock<Value> = LazyLock::new(|| loosened(&DOCUMENT));

/// The lists of the document that name methods.
const LISTS: [&str; 4] = [
    "methods",
    "x-notifications",
    "x-calls",
    "x-call-notifications",
];

/// The keywords of a schema that say a length, a bound or a pattern.
const LEFT: [&str; 7] = [
    "minLength",
    "maxLength",
    "pattern",
    "minimum",
    "maximum",
    "minItems",
    "uniqueItems",
];

const HASH: &str = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08";

/// One schema, the type that stands for it, and samples of it.
struct Typed {
    what: String,
    schema: Value,
    validator: Validator,
    /// Of the same schema in [`LOOSE`].
    loose: Validator,
    /// Reads a value as the type and writes it again.
    again: fn(&Value) -> Result<Value, String>,
    samples: Vec<Value>,
    /// Whether the contract, or what [`LOOSE`] leaves of it, refuses in words what its schema
    /// takes.
    in_words: fn(&Value, &'static Value) -> bool,
}

fn again<T: Serialize + DeserializeOwned>(said: &Value) -> Result<Value, String> {
    let written = |read: T| serde_json::to_value(read).unwrap();
    let value = serde_json::from_value(said.clone()).map(written);
    // The same through text, which serde reads by another way.
    let text = serde_json::from_str(&said.to_string()).map(written);
    assert_eq!(value.as_ref().ok(), text.as_ref().ok(), "{said}");
    value.map_err(|error| error.to_string())
}

fn loosened(schema: &Value) -> Value {
    match schema {
        Value::Object(members) if members.get("const") == Some(&json!(PROTOCOL)) => {
            json!({"type": "string"})
        }
        Value::Object(members) => members
            .iter()
            // A member of an object may be called as a keyword is.
            .filter(|(name, held)| held.is_object() || !LEFT.contains(&name.as_str()))
            .map(|(name, held)| (name.clone(), loosened(held)))
            .collect(),
        Value::Array(items) => items.iter().map(loosened).collect(),
        other => other.clone(),
    }
}

fn validator(schema: &Value, document: &Value) -> Validator {
    let whole = json!({
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "components": document["components"],
        "allOf": [schema],
    });
    jsonschema::validator_for(&whole).unwrap()
}

/// What a method is sent with, as one schema.
fn params_schema(method: &Value) -> Value {
    let params = method["params"].as_array().unwrap();
    let properties: Map<String, Value> = params
        .iter()
        .map(|one| (one["name"].as_str().unwrap().into(), one["schema"].clone()))
        .collect();
    let required: Vec<&Value> = params
        .iter()
        .filter(|one| one["required"] == true)
        .map(|one| &one["name"])
        .collect();
    json!({
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": false,
    })
}

/// What the daemon asks with, by method.
fn asked(document: &'static Value) -> BTreeMap<&'static str, Validator> {
    let lists = LISTS[2..].iter();
    lists
        .flat_map(|list| document[list].as_array().unwrap())
        .map(|one| {
            let name = one["name"].as_str().unwrap();
            (name, validator(&params_schema(one), document))
        })
        .collect()
}

static ASKED: LazyLock<BTreeMap<&str, Validator>> = LazyLock::new(|| asked(&DOCUMENT));
static ASKED_LOOSE: LazyLock<BTreeMap<&str, Validator>> = LazyLock::new(|| asked(&LOOSE));

/// Whether an answer of `worker.take` holds a call that is none of the contract's.
fn hands_out_no_call(answer: &Value, document: &'static Value) -> bool {
    let strict = std::ptr::eq(document, &*DOCUMENT);
    let all = if strict { &ASKED } else { &ASKED_LOOSE };
    answer["calls"].as_array().into_iter().flatten().any(|one| {
        let asked = one["method"].as_str().and_then(|name| all.get(name));
        asked.is_none_or(|params| !params.is_valid(&one["params"]))
    })
}

/// Whether a `worker.done` says both of result and error, or neither.
fn is_no_answer(done: &Value, _: &Value) -> bool {
    done.get("result").is_some() == done.get("error").is_some()
}

fn listed(list: &str, method: &str) -> &'static Value {
    let all = DOCUMENT[list].as_array().unwrap();
    all.iter()
        .find(|one| one["name"] == method)
        .unwrap_or_else(|| panic!("{list} has no {method}"))
}

#[derive(Default)]
struct Table {
    typed: Vec<Typed>,
    schemas: BTreeSet<String>,
    params: BTreeSet<(String, String)>,
    results: BTreeSet<(String, String)>,
}

impl Table {
    fn add<T: Serialize + DeserializeOwned>(
        &mut self,
        what: String,
        schema: Value,
        samples: Vec<Value>,
    ) {
        self.typed.push(Typed {
            what,
            validator: validator(&schema, &DOCUMENT),
            loose: validator(&loosened(&schema), &LOOSE),
            schema,
            again: again::<T>,
            samples,
            in_words: |_, _| false,
        });
    }

    fn schema<T: Serialize + DeserializeOwned>(&mut self, name: &str, samples: Vec<Value>) {
        let schema = DOCUMENT["components"]["schemas"][name].clone();
        self.add::<T>(name.into(), schema, samples);
        self.schemas.insert(name.into());
    }

    fn params<T: Serialize + DeserializeOwned>(
        &mut self,
        list: &str,
        method: &str,
        samples: Vec<Value>,
    ) {
        let schema = params_schema(listed(list, method));
        self.add::<T>(format!("params of {list} {method}"), schema, samples);
        self.params.insert((list.into(), method.into()));
    }

    fn result<T: Serialize + DeserializeOwned>(
        &mut self,
        list: &str,
        method: &str,
        samples: Vec<Value>,
    ) {
        let schema = listed(list, method)["result"]["schema"].clone();
        self.add::<T>(format!("result of {list} {method}"), schema, samples);
        self.results.insert((list.into(), method.into()));
    }

    /// What the contract says in words of the last one.
    fn in_words(&mut self, refuses: fn(&Value, &'static Value) -> bool) {
        self.typed.last_mut().unwrap().in_words = refuses;
    }
}

fn permission() -> Value {
    json!({
        "preset": "workspace-write",
        "network": true,
        "granular": [{"path": "docs", "access": "read"}, {"path": "/x", "access": "none"}],
    })
}

fn budget() -> Value {
    json!({
        "duration": 60.5,
        "cost": 1.25,
        "output_tokens": 1000,
        "graceful": {"duration": true, "cost": false, "output_tokens": true},
    })
}

fn usage() -> Value {
    json!({
        "duration": 1.5,
        "cost": "Infinity",
        "output_tokens": 7,
        "cost_complete": true,
        "cost_accounted": false,
        "api_equivalent": 0.25,
    })
}

fn amounts() -> Value {
    json!({"cpu_count": 4, "memory": 1_073_741_824, "gpu_count": 1, "gpu_memory": 80_000_000_000_u64})
}

fn tool() -> Value {
    json!({"name": "look", "about": "Looks.", "mode": "mcp", "takes": {"type": "object"}})
}

fn agent_role() -> Value {
    json!({
        "name": "coder",
        "required": true,
        "multiple": false,
        "outworlder": false,
        "harness": "claude",
        "capabilities": ["StopHookAgentMixin"],
        "permission": permission(),
        "skills": ["review"],
        "tools": [tool()],
        "default_agent": "claude@main/opus:high",
    })
}

fn env_role() -> Value {
    json!({
        "name": "repo",
        "required": false,
        "local": false,
        "driver": "docker",
        "capabilities": ["GitEnvMixin"],
        "amounts": amounts(),
        "image": "debian",
        "default_env": "docker:debian",
    })
}

fn env_role_least() -> Value {
    json!({"name": "", "required": true, "local": true, "capabilities": []})
}

fn pool_role() -> Value {
    json!({
        "name": "boxes",
        "required": true,
        "env": env_role(),
        "max": amounts(),
        "total": {"cpu_count": 16},
    })
}

fn spec() -> Value {
    json!({
        "ref": "/flows/fix:main",
        "name": "fix",
        "description": "Fixes.",
        "hidden": false,
        "resumable": true,
        "at": "/flows/fix",
        "files": "0123456789abcdef0123456789abcdef",
        "params": {"type": "object", "properties": {"n": {"type": "integer"}}},
        "agents": [agent_role()],
        "envs": [env_role()],
        "pools": [pool_role()],
        "flow_env": env_role_least(),
    })
}

fn spec_least() -> Value {
    json!({
        "ref": "fix",
        "name": "fix",
        "description": "",
        "hidden": false,
        "resumable": false,
        "at": "",
        "params": {},
        "agents": [],
        "envs": [],
        "pools": [],
    })
}

fn agent_handle() -> Value {
    json!({
        "agent": "a1",
        "role": "coder",
        "harness": "claude",
        "provider": "main",
        "model": "opus",
        "effort": "high",
        "capabilities": ["StopHookAgentMixin"],
        "permission": permission(),
        "skills": ["review"],
    })
}

fn outworlder_handle() -> Value {
    json!({"outworlder": "o1", "role": "human", "made": false})
}

fn made_handle() -> Value {
    json!({"outworlder": null, "role": "human", "made": true})
}

fn env_handle() -> Value {
    json!({
        "env": "e1",
        "role": "repo",
        "workdir": "/w",
        "machine": "m1",
        "chain": "local:/w",
        "capabilities": ["GitEnvMixin"],
    })
}

fn pool_handle() -> Value {
    json!({
        "pool": "p1",
        "role": "boxes",
        "capabilities": ["CpuEnvMixin"],
        "max": amounts(),
        "total": {},
    })
}

fn kept() -> Value {
    json!({"harness": "claude", "id": "s", "at": "/w", "role": "coder"})
}

fn block() -> Value {
    json!({"type": "table", "rows": [[1, null], ["a", 0.5]], "title": "T"})
}

fn refused() -> Value {
    json!({"path": ["rounds", 0], "message": "Input should be a valid integer"})
}

fn moments() -> Vec<Value> {
    vec![
        json!({"hook": "session_start"}),
        json!({"hook": "user_prompt_submit", "prompt": "go"}),
        json!({"hook": "pre_tool_use", "tool": "Bash", "input": {"command": "ls"}}),
        json!({"hook": "permission_request", "tool": "Bash", "input": {}}),
        json!({"hook": "notification", "message": "waiting"}),
        json!({"hook": "stop", "said": "done", "again": 2}),
        json!({"hook": "session_end"}),
        json!({"hook": "subagent_start", "subagent": "look", "task": "find"}),
        json!({"hook": "subagent_stop", "subagent": "look", "said": "found"}),
        json!({"hook": "ask_user", "question": "Which?", "options": ["a", "b"]}),
    ]
}

fn verdicts() -> Vec<Value> {
    vec![
        json!({"hook": "session_start", "context": "c"}),
        json!({"hook": "user_prompt_submit", "block": true, "reason": "no", "context": ""}),
        json!({"hook": "pre_tool_use", "block": true, "reason": "no"}),
        json!({"hook": "permission_request", "allow": true, "reason": ""}),
        json!({"hook": "notification"}),
        json!({"hook": "stop", "block": false, "reason": ""}),
        json!({"hook": "session_end"}),
        json!({"hook": "subagent_start", "context": ""}),
        json!({"hook": "subagent_stop", "block": false, "reason": ""}),
        json!({"hook": "ask_user", "answer": "a"}),
        json!({"hook": "ask_user", "answer": null}),
    ]
}

fn error_data() -> Value {
    json!({
        "kind": "EnvCommandFailed",
        "message": "whole",
        "type": "app.Stuck",
        "refused": "HarnessThrottled",
        "raised": "7",
        "traceback": "Traceback",
        "own": true,
        "returncode": -9,
        "stdout": "1\n",
        "stderr": "",
        "errors": [refused()],
    })
}

fn flow_run() -> Value {
    json!({
        "at": "/c/r/-/0a/fix",
        "entry": "main",
        "place": "github.com/o/r/fix",
        "root": "/c/r/-/0a",
        "call": "c0",
        "attempt": "1",
        "task": "fix it",
        "params": {"key": "abc"},
        "agents": {"coder": "a1", "human": {"made": true}, "many": ["a2", "a3"]},
        "envs": {"repo": "e1"},
        "pools": {"boxes": "p1"},
        "flow_env": "e2",
        "default_env": "e0",
        "profile": true,
    })
}

fn flow_run_least() -> Value {
    json!({
        "at": "/f",
        "entry": "main",
        "call": "c0",
        "attempt": "",
        "task": "",
        "params": {},
        "agents": {},
        "envs": {},
        "pools": {},
        "default_env": "e0",
        "profile": false,
    })
}

/// One line of every call and notification the daemon makes.
fn handed_out() -> Vec<Value> {
    let call = |id: Value, method: &str, params: Value| json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params});
    let mut all = vec![
        call(json!(1), "flow.run", flow_run()),
        call(
            json!("a"),
            "flow.describe",
            json!({"at": "/f", "entry": "main"}),
        ),
        call(
            json!(2),
            "flow.params",
            json!({"at": "/f", "entry": "main", "params": {}}),
        ),
        call(
            json!(4),
            "tool.call",
            json!({"session": "s1", "tool": "look", "arguments": {"a": 1}}),
        ),
        call(
            json!(5),
            "cli.run",
            json!({"session": "s1", "tool": "look", "argv": ["-v"]}),
        ),
        call(
            json!(6),
            "answer.check",
            json!({"ask": "run-1", "value": null}),
        ),
        json!({"jsonrpc": "2.0", "method": "rpc.cancel", "params": {"id": 4}}),
        json!({"jsonrpc": "2.0", "method": "call.expire", "params": {"call": "c1", "message": "Out of time."}}),
    ];
    all.extend(moments().into_iter().map(|moment| {
        call(
            json!(3),
            "hook.fire",
            json!({"session": "s1", "moment": moment}),
        )
    }));
    all
}

fn schemas(table: &mut Table) {
    let kinds = DOCUMENT["components"]["schemas"]["ErrorKind"]["enum"].as_array();
    table.schema::<ErrorKind>("ErrorKind", kinds.unwrap().clone());
    table.schema::<ErrorData>("ErrorData", vec![error_data(), json!({"kind": "Raised"})]);
    table.schema::<Refused>("Fault", vec![refused(), json!({"path": [], "message": ""})]);
    table.schema::<Nothing>("Nothing", vec![json!({})]);
    table.schema::<Blob>(
        "Blob",
        vec![json!({"$blob": {"id": "b1", "size": 0, "sha256": HASH}})],
    );
    table.schema::<Bytes>("Bytes", vec![json!("YWJj"), json!("")]);
    table.schema::<Id>("Id", vec![json!("x")]);
    table.schema::<Num>(
        "Num",
        vec![
            json!(0.5),
            json!(-1.0),
            json!("Infinity"),
            json!("-Infinity"),
            json!("NaN"),
        ],
    );
    table.schema::<RequestId>("RequestId", vec![json!("a"), json!(-3), json!(3)]);
    table.schema::<JsonText>("JsonText", vec![json!("{\"n\":NaN}"), json!("")]);
    table.schema::<Schema>("Schema", vec![json!({"type": "object"}), json!({})]);
    table.schema::<Mode>("Mode", vec![json!("mcp"), json!("cli")]);
    let mut permissions = vec![permission()];
    for preset in ["read-only", "workspace-write", "danger-full-access"] {
        permissions.push(json!({"preset": preset, "network": false, "granular": []}));
    }
    for access in ["none", "read", "write"] {
        permissions.push(json!({
            "preset": "read-only",
            "network": false,
            "granular": [{"path": "p", "access": access}],
        }));
    }
    table.schema::<Permission>("Permission", permissions);
    table.schema::<Budget>("Budget", vec![budget(), json!({}), json!({"cost": "NaN"})]);
    table.schema::<Usage>("Usage", vec![usage()]);
    table.schema::<Amounts>("Amounts", vec![amounts(), json!({})]);
    table.schema::<Tool>(
        "Tool",
        vec![tool(), json!({"name": "t", "about": "", "mode": "cli"})],
    );
    table.schema::<AgentRole>(
        "AgentRole",
        vec![
            agent_role(),
            json!({
                "name": "human",
                "required": false,
                "multiple": true,
                "outworlder": true,
                "capabilities": [],
                "permission": {"preset": "read-only", "network": false, "granular": []},
                "skills": [],
                "tools": [],
            }),
        ],
    );
    table.schema::<EnvRole>("EnvRole", vec![env_role(), env_role_least()]);
    table.schema::<PoolRole>(
        "PoolRole",
        vec![
            pool_role(),
            json!({"name": "p", "required": false, "env": env_role_least()}),
        ],
    );
    table.schema::<FlowSpec>("FlowSpec", vec![spec(), spec_least()]);
    table.schema::<AgentHandle>("AgentHandle", vec![agent_handle()]);
    table.schema::<OutworlderHandle>("OutworlderHandle", vec![outworlder_handle(), made_handle()]);
    table.schema::<Handed>("Handed", vec![agent_handle(), made_handle()]);
    table.schema::<EnvHandle>("EnvHandle", vec![env_handle()]);
    table.schema::<PoolHandle>("PoolHandle", vec![pool_handle()]);
    table.schema::<Given>("Given", vec![json!("a1"), json!({"made": true})]);
    table.schema::<GivenAgent>(
        "GivenAgent",
        vec![
            json!("a1"),
            json!({"made": true}),
            json!([]),
            json!(["a1", {"made": true}]),
        ],
    );
    table.schema::<HandedAgent>(
        "HandedAgent",
        vec![
            agent_handle(),
            outworlder_handle(),
            json!([agent_handle(), made_handle()]),
            json!([]),
        ],
    );
    table.schema::<Kept>("Kept", vec![kept()]);
    table.schema::<ExecResult>(
        "ExecResult",
        vec![json!({"returncode": -15, "stdout": "a", "stderr": ""})],
    );
    table.schema::<Block>("Block", vec![block(), json!({"type": "json"})]);
    table.schema::<Moment>("Moment", moments());
    table.schema::<Verdict>("Verdict", verdicts());
    let hooks = moments().iter().map(|one| one["hook"].clone()).collect();
    table.schema::<Hook>("Hook", hooks);
}

fn methods(table: &mut Table) {
    const M: &str = "methods";
    let nothing = || vec![json!({})];

    table.params::<WorkerTakeParams>(
        M,
        method::WORKER_TAKE,
        vec![
            json!({"protocol": PROTOCOL, "wait": 0}),
            json!({"protocol": "1"}),
        ],
    );
    table.result::<WorkerTakeResult>(
        M,
        method::WORKER_TAKE,
        vec![
            json!({"calls": handed_out(), "stop": false}),
            json!({"calls": [], "stop": true}),
        ],
    );
    table.in_words(hands_out_no_call);
    table.params::<WorkerDoneParams>(
        M,
        method::WORKER_DONE,
        vec![
            json!({"id": 1, "result": {"value": [1]}}),
            json!({"id": "a", "result": null}),
            json!({"id": 1, "error": {"code": 502, "message": "gone", "data": error_data()}}),
            json!({"id": 1, "error": {"code": -32800, "message": "", "data": {"kind": "Cancelled"}}}),
        ],
    );
    table.in_words(is_no_answer);
    table.result::<Nothing>(M, method::WORKER_DONE, nothing());

    table.params::<BlobCreateParams>(
        M,
        method::BLOB_CREATE,
        vec![json!({"size": 3, "sha256": HASH})],
    );
    table.result::<BlobCreateResult>(M, method::BLOB_CREATE, vec![json!({"id": "b1"})]);
    table.params::<BlobWriteParams>(
        M,
        method::BLOB_WRITE,
        vec![json!({"blob": "b1", "offset": 0, "data": "YWJj"})],
    );
    table.result::<Nothing>(M, method::BLOB_WRITE, nothing());
    table.params::<BlobReadParams>(
        M,
        method::BLOB_READ,
        vec![json!({"blob": "b1", "offset": 1, "length": PIECE})],
    );
    table.result::<BlobReadResult>(M, method::BLOB_READ, vec![json!({"data": "YWJj"})]);
    table.params::<BlobCloseParams>(M, method::BLOB_CLOSE, vec![json!({"blob": "b1"})]);
    table.result::<Nothing>(M, method::BLOB_CLOSE, nothing());

    table.params::<FlowFetchParams>(
        M,
        method::FLOW_FETCH,
        vec![
            json!({"id": "github.com/o/r/fix@v1"}),
            json!({"id": "git.example/team/flows//fix"}),
        ],
    );
    table.result::<FlowFetchResult>(
        M,
        method::FLOW_FETCH,
        vec![json!({"at": "/c/r/-/0a/fix", "root": "/c/r/-/0a", "commit": "0a".repeat(20)})],
    );
    table.params::<DriverGetParams>(
        M,
        method::DRIVER_GET,
        vec![
            json!({"type": "harness", "id": "claude"}),
            json!({"type": "env", "id": "docker"}),
        ],
    );
    let mut drivers = vec![
        json!({"agent_mixins": ["StopHookAgentMixin"], "reflective": ["mcp", "cli"], "environment": true}),
        json!({"agent_mixins": [], "reflective": [], "environment": false}),
        json!({"env_mixins": ["cpu", "memory", "gpu", "image"], "pool": "accelerated"}),
    ];
    for pool in ["compute", "none"] {
        drivers.push(json!({"env_mixins": [], "pool": pool}));
    }
    table.result::<DriverGetResult>(M, method::DRIVER_GET, drivers);

    table.params::<CallBeginParams>(
        M,
        method::CALL_BEGIN,
        vec![
            json!({
                "parent": "c0",
                "flow": spec(),
                "task": "fix it",
                "digest": "0123456789abcdef0123456789abcdef",
                "agents": {"coder": "a1", "human": {"made": true}, "many": ["a2"]},
                "envs": {"repo": "e1"},
                "pools": {"boxes": "p1"},
                "budget": budget(),
                "flow_env": "e2",
                "default_env": "e0",
            }),
            json!({
                "parent": "c0",
                "flow": spec_least(),
                "task": "",
                "agents": {},
                "envs": {},
                "pools": {},
                "default_env": "e0",
            }),
        ],
    );
    table.result::<CallBeginResult>(
        M,
        method::CALL_BEGIN,
        vec![
            json!({
                "call": "c1",
                "resumed": true,
                "state": {"n": "3", "a": "NaN"},
                "agents": {"coder": agent_handle(), "human": [made_handle()]},
                "envs": {"repo": env_handle()},
                "pools": {"boxes": pool_handle()},
                "default_env": env_handle(),
            }),
            json!({
                "call": "c1",
                "resumed": false,
                "state": null,
                "agents": {},
                "envs": {},
                "pools": {},
                "default_env": env_handle(),
            }),
        ],
    );
    table.params::<CallEndParams>(
        M,
        method::CALL_END,
        vec![
            json!({"call": "c1", "ok": true}),
            json!({"call": "c1", "ok": false, "cause": "spent"}),
            json!({"call": "c1", "ok": false, "cause": "cancelled"}),
            json!({"call": "c1", "ok": false, "cause": "raised"}),
        ],
    );
    table.result::<Nothing>(M, method::CALL_END, nothing());
    table.params::<CallStatusParams>(M, method::CALL_STATUS, vec![json!({"call": "c1"})]);
    table.result::<CallStatusResult>(
        M,
        method::CALL_STATUS,
        vec![
            json!({"budget": budget(), "usage": usage()}),
            json!({"budget": {}, "usage": usage()}),
        ],
    );
    table.params::<CallCheckParams>(
        M,
        method::CALL_CHECK,
        vec![
            json!({"call": "c1", "budget": budget()}),
            json!({"call": "c1"}),
        ],
    );
    table.result::<Nothing>(M, method::CALL_CHECK, nothing());
    table.params::<CallProgressParams>(
        M,
        method::CALL_PROGRESS,
        vec![
            json!({"call": "c1", "done": 1.5, "total": 3.0}),
            json!({"call": "c1", "done": "NaN"}),
        ],
    );
    table.result::<Nothing>(M, method::CALL_PROGRESS, nothing());

    table.params::<StateSetParams>(
        M,
        method::STATE_SET,
        vec![json!({"call": "c1", "key": "", "value": "{\"a\":Infinity}"})],
    );
    table.result::<Nothing>(M, method::STATE_SET, nothing());
    table.params::<StateDeleteParams>(
        M,
        method::STATE_DELETE,
        vec![json!({"call": "c1", "key": "n"})],
    );
    table.result::<Nothing>(M, method::STATE_DELETE, nothing());
    table.params::<ArtifactAddParams>(
        M,
        method::ARTIFACT_ADD,
        vec![json!({"call": "c1", "name": "a.txt", "data": "YWJj"})],
    );
    table.result::<Nothing>(M, method::ARTIFACT_ADD, nothing());

    table.params::<AgentDeriveParams>(
        M,
        method::AGENT_DERIVE,
        vec![
            json!({"agent": "a1", "permission": permission(), "skills": ["x"]}),
            json!({"agent": "a1", "permission": null, "skills": null}),
        ],
    );
    table.result::<AgentHandle>(M, method::AGENT_DERIVE, vec![agent_handle()]);
    table.params::<AgentHookParams>(
        M,
        method::AGENT_HOOK,
        vec![json!({"agent": "a1", "hook": "ask_user", "hung": false})],
    );
    table.result::<Nothing>(M, method::AGENT_HOOK, nothing());
    table.params::<SessionOpenParams>(
        M,
        method::SESSION_OPEN,
        vec![
            json!({"agent": "a1", "fork_of": "s0"}),
            json!({"agent": "a1", "kept": kept()}),
            json!({"agent": "a1"}),
        ],
    );
    table.result::<SessionOpenResult>(M, method::SESSION_OPEN, vec![json!({"session": "s1"})]);
    table.params::<SessionCloseParams>(M, method::SESSION_CLOSE, vec![json!({"session": "s1"})]);
    table.result::<Nothing>(M, method::SESSION_CLOSE, nothing());
    table.params::<SessionStatusParams>(M, method::SESSION_STATUS, vec![json!({"session": "s1"})]);
    table.result::<SessionStatusResult>(M, method::SESSION_STATUS, vec![json!({"usage": usage()})]);
    table.params::<SessionKeepParams>(
        M,
        method::SESSION_KEEP,
        vec![json!({"call": "c1", "session": "s1"})],
    );
    table.result::<Kept>(M, method::SESSION_KEEP, vec![kept()]);
    table.params::<AgentRunParams>(
        M,
        method::AGENT_RUN,
        vec![
            json!({
                "agent": "a1",
                "session": "s1",
                "prompt": "go",
                "env": "e1",
                "default_env": "e0",
                "harness_env": "e2",
                "output_schema": {"type": "object"},
                "budget": budget(),
                "effort": "high",
            }),
            json!({"agent": "a1", "session": "s1", "prompt": "", "default_env": "e0"}),
        ],
    );
    table.result::<AgentRunResult>(M, method::AGENT_RUN, vec![json!({"text": "done"})]);
    table.params::<AgentSteerParams>(
        M,
        method::AGENT_STEER,
        vec![json!({"agent": "a1", "session": "s1", "prompt": "stop", "queued": true})],
    );
    table.result::<Nothing>(M, method::AGENT_STEER, nothing());

    table.params::<EnvStatusParams>(M, method::ENV_STATUS, vec![json!({"env": "e1"})]);
    table.result::<EnvStatusResult>(M, method::ENV_STATUS, vec![json!({"available": true})]);
    let of = ["cpu_count", "memory", "gpu_count", "gpu_memory"];
    let asked = of.map(|of| json!({"env": "e1", "of": of}));
    table.params::<EnvAmountParams>(M, method::ENV_AMOUNT, asked.to_vec());
    let told = [0_u64, 137_438_953_472].map(|one| json!({"amount": one}));
    table.result::<EnvAmountResult>(M, method::ENV_AMOUNT, told.to_vec());
    table.params::<EnvExecParams>(
        M,
        method::ENV_EXEC,
        vec![
            json!({"env": "e1", "argv": ["ls", "-l"], "timeout": 2.5}),
            json!({"env": "e1", "script": "ls"}),
        ],
    );
    table.result::<ExecResult>(
        M,
        method::ENV_EXEC,
        vec![json!({"returncode": 0, "stdout": "", "stderr": ""})],
    );
    table.params::<EnvSetenvParams>(
        M,
        method::ENV_SETENV,
        vec![
            json!({"env": "e1", "name": "A", "value": "1"}),
            json!({"env": "e1", "name": "A", "value": null}),
        ],
    );
    table.result::<Nothing>(M, method::ENV_SETENV, nothing());
    table.params::<EnvReadParams>(M, method::ENV_READ, vec![json!({"env": "e1", "path": "a"})]);
    table.result::<EnvReadResult>(M, method::ENV_READ, vec![json!({"data": ""})]);
    table.params::<EnvWriteParams>(
        M,
        method::ENV_WRITE,
        vec![json!({"env": "e1", "path": "a", "data": "YWJj"})],
    );
    table.result::<Nothing>(M, method::ENV_WRITE, nothing());
    let derived = [
        json!({"kind": "subdir", "subdir": "a"}),
        json!({"kind": "worktree", "ref": "main", "dir": "w"}),
        json!({"kind": "worktree"}),
        json!({"kind": "temp_clone", "id": "t"}),
        json!({"kind": "scratch", "id": "t", "capabilities": ["GitEnvMixin"]}),
        json!({"kind": "scratch", "id": "t"}),
    ];
    table.params::<EnvDeriveParams>(
        M,
        method::ENV_DERIVE,
        derived.map(|how| json!({"env": "e1", "how": how})).to_vec(),
    );
    table.result::<EnvHandle>(M, method::ENV_DERIVE, vec![env_handle()]);
    table.params::<EnvDestroyParams>(
        M,
        method::ENV_DESTROY,
        vec![
            json!({"env": "e1", "kind": "temp_clone", "id": "t"}),
            json!({"env": "e1", "kind": "scratch", "id": "t"}),
        ],
    );
    table.result::<Nothing>(M, method::ENV_DESTROY, nothing());
    table.params::<EnvReleaseParams>(M, method::ENV_RELEASE, vec![json!({"env": "e1"})]);
    table.result::<Nothing>(M, method::ENV_RELEASE, nothing());
    table.params::<EnvSnapshotParams>(
        M,
        method::ENV_SNAPSHOT,
        vec![json!({"env": "e1", "name": "n"}), json!({"env": "e1"})],
    );
    table.result::<EnvSnapshotResult>(M, method::ENV_SNAPSHOT, vec![json!({"ref": "r"})]);
    table.params::<EnvRewindParams>(
        M,
        method::ENV_REWIND,
        vec![json!({"env": "e1", "ref": "r"})],
    );
    table.result::<Nothing>(M, method::ENV_REWIND, nothing());
    table.params::<EnvSnapshotsParams>(M, method::ENV_SNAPSHOTS, vec![json!({"env": "e1"})]);
    table.result::<EnvSnapshotsResult>(
        M,
        method::ENV_SNAPSHOTS,
        vec![json!({"refs": ["r"]}), json!({"refs": []})],
    );
    table.params::<PoolAcquireParams>(
        M,
        method::POOL_ACQUIRE,
        vec![
            json!({"call": "c1", "pool": "p1", "amounts": amounts()}),
            json!({"call": "c1", "pool": "p1", "amounts": {}}),
        ],
    );
    table.result::<EnvHandle>(M, method::POOL_ACQUIRE, vec![env_handle()]);

    table.params::<OutworlderOpenParams>(
        M,
        method::OUTWORLDER_OPEN,
        vec![
            json!({"outworlder": "o1", "face": {"html": "<p>", "title": "T", "hash": HASH}}),
            json!({"outworlder": "o1"}),
        ],
    );
    table.result::<OutworlderOpenResult>(
        M,
        method::OUTWORLDER_OPEN,
        vec![json!({"session": "s1"})],
    );
    table.params::<OutworlderRunParams>(
        M,
        method::OUTWORLDER_RUN,
        vec![
            json!({
                "outworlder": "o1",
                "session": "s1",
                "prompt": "Which?",
                "context": [block()],
                "output_schema": {"type": "object"},
                "budget": budget(),
            }),
            json!({"outworlder": "o1", "session": "s1", "prompt": "", "context": []}),
        ],
    );
    table.result::<OutworlderRunResult>(
        M,
        method::OUTWORLDER_RUN,
        vec![
            json!({"text": "a"}),
            json!({"value": {"n": 1}}),
            json!({"value": null}),
            json!({"away": true}),
        ],
    );
    table.params::<OutworlderShowParams>(
        M,
        method::OUTWORLDER_SHOW,
        vec![
            json!({"outworlder": "o1", "session": "s1", "context": [block()]}),
            json!({"outworlder": "o1", "session": "s1", "context": []}),
        ],
    );
    table.result::<Nothing>(M, method::OUTWORLDER_SHOW, nothing());
    table.params::<OutworlderStatusParams>(
        M,
        method::OUTWORLDER_STATUS,
        vec![json!({"outworlder": "o1"})],
    );
    table.result::<OutworlderStatusResult>(
        M,
        method::OUTWORLDER_STATUS,
        vec![json!({"away": false})],
    );
    table.params::<ProfileWriteParams>(
        M,
        method::PROFILE_WRITE,
        vec![
            json!({"samples": [{"t": 1.5, "dt": 0.01, "stack": ["main a.py:1", "f a.py:2"]}]}),
            json!({"samples": []}),
        ],
    );
    table.result::<Nothing>(M, method::PROFILE_WRITE, nothing());
}

fn calls(table: &mut Table) {
    const C: &str = "x-calls";
    table.params::<RpcCancelParams>(
        "x-notifications",
        method::RPC_CANCEL,
        vec![json!({"id": 1}), json!({"id": "a"})],
    );
    table.params::<RpcCancelParams>(
        "x-call-notifications",
        method::RPC_CANCEL,
        vec![json!({"id": 1})],
    );
    table.params::<CallExpireParams>(
        "x-call-notifications",
        method::CALL_EXPIRE,
        vec![json!({"call": "c1", "message": "Out of time."})],
    );

    table.params::<FlowDescribeParams>(
        C,
        method::FLOW_DESCRIBE,
        vec![
            json!({"at": "/f", "entry": "main"}),
            json!({"at": "/c/r/-/0a/f", "entry": "main", "place": "github.com/o/r/f@v1", "root": "/c/r/-/0a"}),
        ],
    );
    table.result::<FlowSpec>(C, method::FLOW_DESCRIBE, vec![spec(), spec_least()]);
    table.params::<FlowParamsParams>(
        C,
        method::FLOW_PARAMS,
        vec![
            json!({"at": "/f", "entry": "main", "params": {"rounds": "[1, 2]"}}),
            json!({"at": "/c/r/-/0a/f", "entry": "main", "params": {}, "place": "github.com/o/r/f@v1", "root": "/c/r/-/0a"}),
        ],
    );
    table.result::<FlowParamsResult>(
        C,
        method::FLOW_PARAMS,
        vec![json!({"params": {"rounds": [1, 2]}}), json!({"params": {}})],
    );
    table.params::<FlowRunParams>(C, method::FLOW_RUN, vec![flow_run(), flow_run_least()]);
    table.result::<FlowRunResult>(
        C,
        method::FLOW_RUN,
        vec![json!({"value": {"a": [1]}}), json!({"value": null})],
    );
    let fired = moments().into_iter();
    table.params::<HookFireParams>(
        C,
        method::HOOK_FIRE,
        fired
            .map(|moment| json!({"session": "s1", "moment": moment}))
            .collect(),
    );
    table.result::<Verdict>(C, method::HOOK_FIRE, verdicts());
    table.params::<ToolCallParams>(
        C,
        method::TOOL_CALL,
        vec![json!({"session": "s1", "tool": "look", "arguments": {}})],
    );
    table.result::<ToolCallResult>(
        C,
        method::TOOL_CALL,
        vec![json!({"text": "ValueError: no such row", "failed": true})],
    );
    table.params::<CliRunParams>(
        C,
        method::CLI_RUN,
        vec![
            json!({"session": "s1", "tool": "look", "argv": ["-v"]}),
            json!({"session": "s1", "tool": "look", "argv": []}),
        ],
    );
    table.result::<CliRunResult>(
        C,
        method::CLI_RUN,
        vec![json!({"code": 2, "out": "", "err": "usage"})],
    );
    table.params::<AnswerCheckParams>(
        C,
        method::ANSWER_CHECK,
        vec![
            json!({"ask": 7, "value": {"n": -1}}),
            json!({"ask": "a", "value": null}),
        ],
    );
    table.result::<AnswerCheckResult>(
        C,
        method::ANSWER_CHECK,
        vec![json!({"errors": [refused()]}), json!({"errors": []})],
    );
}

fn table() -> Table {
    let mut table = Table::default();
    schemas(&mut table);
    methods(&mut table);
    calls(&mut table);
    table
}

/// Every value one change away from `value`.
fn mutants(value: &Value) -> Vec<Value> {
    fn walk(at: &str, whole: &Value, made: &mut Vec<Value>) {
        let here = whole.pointer(at).unwrap();
        let mut put = |new: Value| {
            let mut changed = whole.clone();
            *changed.pointer_mut(at).unwrap() = new;
            made.push(changed);
        };
        put(Value::Null);
        put(json!(true));
        put(json!(false));
        put(json!("no such word"));
        put(json!(""));
        put(json!([]));
        put(json!({"zz": 1}));
        for number in [json!(0), json!(-1), json!(7.0), json!(7.5)] {
            put(number);
        }
        match here {
            Value::String(word) => put(json!({ word: null })),
            Value::Object(members) => {
                put(members.values().cloned().collect());
                let mut more = members.clone();
                more.insert("zz".into(), json!(1));
                put(more.into());
                for name in members.keys() {
                    let mut fewer = members.clone();
                    fewer.remove(name);
                    put(fewer.into());
                }
                for name in members.keys() {
                    walk(&format!("{at}/{name}"), whole, made);
                }
            }
            Value::Array(items) => {
                for index in 0..items.len() {
                    walk(&format!("{at}/{index}"), whole, made);
                }
            }
            _ => {}
        }
    }
    let mut made = Vec::new();
    walk("", value, &mut made);
    made
}

#[test]
fn samples_are_the_contracts_and_come_back_the_same() {
    for typed in table().typed {
        for sample in &typed.samples {
            let what = &typed.what;
            if let Err(error) = typed.validator.validate(sample) {
                panic!("{what}: {sample} is no sample: {error}");
            }
            let back = (typed.again)(sample).unwrap_or_else(|error| panic!("{what}: {error}"));
            assert_eq!(&back, sample, "{what}");
            assert!(typed.validator.is_valid(&back), "{what}: {back}");
        }
    }
}

/// Whether two values are the same, `7` and `7.0` too.
fn same(one: &Value, other: &Value) -> bool {
    match (one, other) {
        (Value::Number(one), Value::Number(other)) => one.as_f64() == other.as_f64(),
        (Value::Array(one), Value::Array(other)) => {
            one.len() == other.len() && one.iter().zip(other).all(|(one, other)| same(one, other))
        }
        (Value::Object(one), Value::Object(other)) => {
            let held = |(name, one)| other.get(name).is_some_and(|other| same(one, other));
            one.len() == other.len() && one.iter().all(held)
        }
        _ => one == other,
    }
}

/// What the schema refuses the type refuses, save for what is left to whoever uses the value,
/// and what the schema takes so does the type.
#[test]
fn a_sample_with_one_change_is_refused_as_the_contract_refuses_it() {
    let mut refused = 0;
    for typed in table().typed {
        for mutant in typed.samples.iter().flat_map(mutants) {
            let what = &typed.what;
            match (typed.again)(&mutant) {
                Ok(back) => {
                    assert!(typed.loose.is_valid(&mutant), "{what} takes {mutant}");
                    assert!(!(typed.in_words)(&mutant, &LOOSE), "{what} takes {mutant}");
                    assert!(same(&back, &mutant), "{what}: {mutant} becomes {back}");
                }
                Err(error) => {
                    let stated =
                        typed.validator.is_valid(&mutant) && !(typed.in_words)(&mutant, &DOCUMENT);
                    assert!(!stated, "{what} refuses {mutant}: {error}");
                    refused += 1;
                }
            }
        }
    }
    assert!(refused > 1000);
}

/// What a schema states that no sample holds. What it refers to has samples of its own.
fn unseen(schema: &Value, held: &[&Value], at: &str, found: &mut Vec<String>) {
    if held.is_empty() {
        found.push(at.into());
        return;
    }
    for word in schema["enum"].as_array().into_iter().flatten() {
        if !held.contains(&word) {
            found.push(format!("{at}: {word}"));
        }
    }
    for kind in schema["type"].as_array().into_iter().flatten() {
        let kind = validator(&json!({ "type": kind }), &DOCUMENT);
        if !held.iter().any(|one| kind.is_valid(one)) {
            found.push(format!("{at}: {:?}", schema["type"]));
        }
    }
    for which in ["oneOf", "anyOf"] {
        for (index, branch) in schema[which].as_array().into_iter().flatten().enumerate() {
            let valid = validator(branch, &DOCUMENT);
            let held: Vec<&Value> = held
                .iter()
                .copied()
                .filter(|one| valid.is_valid(one))
                .collect();
            unseen(branch, &held, &format!("{at}/{which}/{index}"), found);
        }
    }
    let properties = schema["properties"].as_object();
    let required = schema["required"].as_array();
    for (name, property) in properties.into_iter().flatten() {
        let there: Vec<&Value> = held.iter().filter_map(|one| one.get(name)).collect();
        unseen(property, &there, &format!("{at}/{name}"), found);
        if !required.is_some_and(|all| all.contains(&json!(name))) && there.len() == held.len() {
            found.push(format!("{at} without {name}"));
        }
    }
    if schema["items"].is_object() {
        let items: Vec<&Value> = held
            .iter()
            .filter_map(|one| one.as_array())
            .flatten()
            .collect();
        unseen(&schema["items"], &items, &format!("{at}/items"), found);
    }
    if schema["additionalProperties"].is_object() {
        let objects = held.iter().filter_map(|one| one.as_object());
        let members: Vec<&Value> = objects.flat_map(|one| one.values()).collect();
        unseen(
            &schema["additionalProperties"],
            &members,
            &format!("{at}/*"),
            found,
        );
    }
}

/// So that a member, a word or a shape the contract gains is one the types are held to.
#[test]
fn the_samples_hold_all_the_contract_states() {
    let mut found = Vec::new();
    for typed in table().typed {
        let held: Vec<&Value> = typed.samples.iter().collect();
        unseen(&typed.schema, &held, &typed.what, &mut found);
    }
    assert!(found.is_empty(), "{found:#?}");
}

fn names(list: &str) -> BTreeSet<(String, String)> {
    let all = DOCUMENT[list].as_array().unwrap().iter();
    all.map(|one| (list.into(), one["name"].as_str().unwrap().into()))
        .collect()
}

#[test]
fn everything_the_contract_names_has_a_type() {
    let table = table();
    let schemas: BTreeSet<String> = DOCUMENT["components"]["schemas"]
        .as_object()
        .unwrap()
        .keys()
        .cloned()
        .collect();
    assert_eq!(table.schemas, schemas);

    let listed: BTreeSet<_> = LISTS.iter().flat_map(|list| names(list)).collect();
    assert_eq!(table.params, listed);
    let answered: BTreeSet<_> = [LISTS[0], LISTS[2]].iter().flat_map(|l| names(l)).collect();
    assert_eq!(table.results, answered);
}

#[test]
fn constants_are_the_contracts() {
    let take = &listed("methods", method::WORKER_TAKE)["params"];
    assert_eq!(take[0]["schema"]["const"], PROTOCOL);
    assert_eq!(take[1]["schema"]["default"], WAIT);
    assert_eq!(take[1]["schema"]["maximum"], LONGEST_WAIT);
    let read = &listed("methods", method::BLOB_READ)["params"];
    assert_eq!(read[2]["schema"]["maximum"], PIECE);

    let path = concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/../../protocol/flow/asyncapi.yaml"
    );
    let transport = std::fs::read_to_string(path).unwrap();
    let hello = format!("method: {{ const: {} }}", method::CALLBACK_HELLO);
    assert!(transport.contains(&hello));
    assert!(transport.contains("required: [token]"));
    assert!(transport.contains("token: { type: string, minLength: 1 }"));
    let longest = format!("message: {{ type: string, maxLength: {LONGEST_MESSAGE} }}");
    assert!(transport.contains(&longest));
}

#[test]
fn a_connection_begins_with_its_token() {
    let hello = json!({"token": "t"});
    assert_eq!(again::<CallbackHelloParams>(&hello).unwrap(), hello);
    for wrong in [
        json!({}),
        json!({"token": 1}),
        json!({"token": "t", "a": 1}),
    ] {
        again::<CallbackHelloParams>(&wrong).unwrap_err();
    }
}

#[test]
fn every_kind_has_its_code() {
    let codes = DOCUMENT["x-codes"].as_object().unwrap();
    let kinds = DOCUMENT["components"]["schemas"]["ErrorKind"]["enum"].as_array();
    let named: Vec<&str> = ErrorKind::ALL.iter().map(|kind| kind.as_str()).collect();
    assert_eq!(&json!(named), &Value::Array(kinds.unwrap().clone()));
    assert_eq!(named.len(), codes.len());
    for kind in ErrorKind::ALL {
        let code = codes[kind.as_str()].as_i64().unwrap();
        assert_eq!(kind.code(), code, "{}", kind.as_str());
        assert!(DOCUMENT["components"]["errors"][format!("E{code}")].is_object());
        assert_eq!(kind.as_str().parse::<ErrorKind>().unwrap(), kind);
        assert_eq!(json!(kind), kind.as_str());
        assert_eq!(kind.fault("why"), Fault::of(code, kind.as_str(), "why"));
    }
    "Oops".parse::<ErrorKind>().unwrap_err();
}

#[test]
fn an_error_keeps_the_members_of_its_class() {
    let data = ErrorData {
        own: Some(true),
        ..ErrorData::new(ErrorKind::CostExceeded)
    };
    let fault = data.clone().fault("spent");
    assert_eq!(
        fault.to_json(),
        json!({"code": 409, "message": "spent", "data": {"kind": "CostExceeded", "own": true}})
    );
    assert_eq!(ErrorData::try_from(&fault).unwrap(), data);
    // And what a refusal a flow ended by was raised from, told from there being none.
    for refused in ["", "HarnessThrottled"] {
        let said = json!({"kind": "Raised", "refused": refused});
        let read: ErrorData = serde_json::from_value(said.clone()).unwrap();
        assert_eq!(read.refused.as_deref(), Some(refused));
        assert_eq!(json!(read), said);
    }
    ErrorData::try_from(&Fault::new(413, "too long")).unwrap_err();

    let done: WorkerDoneParams = serde_json::from_value(json!({
        "id": 1,
        "error": {"code": -32603, "message": "no", "data": {"kind": "Raised", "raised": "7"}},
    }))
    .unwrap();
    let raised = Fault::from(done.outcome.unwrap_err());
    assert_eq!(raised.member("raised"), "7");
    assert_eq!((raised.code, raised.kind()), (-32603, "Raised"));
}

#[test]
fn a_call_is_answered_by_one_of_result_and_error() {
    let error = json!({"code": 502, "message": "", "data": {"kind": "HarnessError"}});
    for wrong in [
        json!({"id": 1}),
        json!({"id": 1, "result": {}, "error": error}),
        json!({"id": 1, "error": null}),
    ] {
        again::<WorkerDoneParams>(&wrong).unwrap_err();
    }
}

#[test]
fn a_call_handed_out_is_one_of_the_contracts() {
    for wrong in [
        json!({"jsonrpc": "2.0", "id": 1, "method": "flow.walk", "params": {}}),
        json!({"jsonrpc": "1.0", "method": "rpc.cancel", "params": {"id": 1}}),
        json!({"jsonrpc": "2.0", "method": "rpc.cancel", "params": {"id": 1, "why": ""}}),
        json!({"jsonrpc": "2.0", "method": "rpc.cancel", "params": {"id": 1}, "why": ""}),
    ] {
        again::<HandedOut>(&wrong).unwrap_err();
    }
    for sent in handed_out() {
        let read: HandedOut = serde_json::from_value(sent.clone()).unwrap();
        assert_eq!(read.call.method(), sent["method"]);
        assert_eq!(HandedOut::new(read.id.clone(), read.call.clone()), read);
    }
}

#[test]
fn a_moment_and_a_verdict_say_their_hook() {
    for said in moments() {
        let moment: Moment = serde_json::from_value(said.clone()).unwrap();
        assert_eq!(json!(moment.hook()), said["hook"]);
    }
    for said in verdicts() {
        let verdict: Verdict = serde_json::from_value(said.clone()).unwrap();
        assert_eq!(json!(verdict.hook()), said["hook"]);
    }
}

#[test]
fn a_whole_number_is_a_number() {
    let budget: Budget = serde_json::from_value(json!({"duration": 60, "cost": 1})).unwrap();
    assert_eq!((budget.duration, budget.cost), (Some(60.0), Some(Num(1.0))));
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(200))]

    /// A state keeps its texts, and the order of its keys.
    #[test]
    fn a_state_comes_back_as_it_was(texts in prop::collection::vec(any::<(String, String)>(), 0..8)) {
        let state: Members<JsonText> = texts.iter().cloned().collect();
        let line = serde_json::to_string(&state).unwrap();
        let back: Members<JsonText> = serde_json::from_str(&line).unwrap();
        prop_assert_eq!(&back, &state);
        for (key, _) in &texts {
            let last = texts.iter().rev().find(|(name, _)| name == key).map(|(_, text)| text);
            prop_assert_eq!(back.get(key), last);
        }
        let keys: BTreeSet<&String> = texts.iter().map(|(key, _)| key).collect();
        prop_assert_eq!(back.iter().count(), keys.len());
    }

    /// No message is lost to the limit on its length.
    #[test]
    fn a_long_message_is_kept_whole(letter in any::<char>(), over in 0usize..3, more in any::<String>()) {
        let whole = letter.to_string().repeat(LONGEST_MESSAGE - 1 + over) + &more;
        let fault = ErrorKind::FlowException.fault(whole.clone());
        let data = ErrorData::try_from(&fault).unwrap();
        prop_assert!(fault.message.chars().count() <= LONGEST_MESSAGE);
        prop_assert_eq!(data.message.is_some(), whole.chars().count() > LONGEST_MESSAGE);
        prop_assert!(whole.starts_with(&fault.message));
        prop_assert_eq!(data.message.unwrap_or(fault.message), whole);
    }

    #[test]
    fn a_number_comes_back_as_it_was(number in any::<f64>()) {
        let back: Num = serde_json::from_value(json!(Num(number))).unwrap();
        prop_assert!(back.0 == number || back.0.is_nan() && number.is_nan());
        prop_assert_eq!(json!(Num(number)).is_string(), !number.is_finite());
    }

    #[test]
    fn bytes_come_back_as_they_were(data in any::<Vec<u8>>()) {
        prop_assert_eq!(Bytes::of(&data).decode().unwrap(), data);
    }
}
