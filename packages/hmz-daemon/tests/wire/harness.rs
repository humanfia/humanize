//! The harness-driver messages against `protocol/harnessdriver/openrpc.json`: every shape the
//! document states is read and written back as it says, and what it does not allow is refused.
//! REQ-HRNDRV-008, REQ-HRNDRV-010, REQ-HRNDRV-015.

use std::collections::{BTreeMap, BTreeSet};
use std::fmt::Debug;
use std::str::FromStr;
use std::sync::LazyLock;

use hmz_daemon::wire::Fault;
use hmz_daemon::wire::harness::*;
use jsonschema::Validator;
use serde::Serialize;
use serde::de::DeserializeOwned;
use serde_json::{Map, Value, json};

static DOCUMENT: LazyLock<Value> = LazyLock::new(|| {
    let at = concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/../../protocol/harnessdriver/openrpc.json"
    );
    serde_json::from_str(&std::fs::read_to_string(at).unwrap()).unwrap()
});

/// Where the document states a shape.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
enum At {
    Schema(&'static str),
    /// What a method or a notification is sent with.
    Params(&'static str),
    Result(&'static str),
}
use At::{Params, Result as Answer, Schema};

/// A method or a notification.
fn called(name: &str) -> &'static Value {
    ["methods", "x-notifications"]
        .iter()
        .flat_map(|held| DOCUMENT[held].as_array().unwrap())
        .find(|one| one["name"] == name)
        .unwrap_or_else(|| panic!("there is no {name}"))
}

impl At {
    fn schema(self) -> Value {
        match self {
            Schema(name) => json!({"$ref": format!("#/components/schemas/{name}")}),
            Answer(name) => called(name)["result"]["schema"].clone(),
            Params(name) => {
                let params = called(name)["params"].as_array().unwrap();
                let properties: Map<String, Value> = params
                    .iter()
                    .map(|one| {
                        (
                            one["name"].as_str().unwrap().to_owned(),
                            one["schema"].clone(),
                        )
                    })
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
        }
    }
}

fn validator(schema: &Value) -> Validator {
    let mut root = schema.clone();
    root["components"] = DOCUMENT["components"].clone();
    jsonschema::validator_for(&root).unwrap()
}

/// A value of the document, and the type it is read as.
struct Sample {
    at: At,
    value: Value,
    /// Reads a value as the type and writes it back.
    turns: fn(Value) -> Result<Value, String>,
}

fn turns<T: Serialize + DeserializeOwned + PartialEq + Debug>(
    value: Value,
) -> Result<Value, String> {
    let read: T = serde_json::from_value(value.clone()).map_err(|why| why.to_string())?;
    // The same through text, which serde reads by another way.
    let text: T = serde_json::from_str(&value.to_string()).map_err(|why| why.to_string())?;
    assert_eq!(read, text);
    serde_json::to_value(read).map_err(|why| why.to_string())
}

fn sample<T: Serialize + DeserializeOwned + PartialEq + Debug>(at: At, value: Value) -> Sample {
    Sample {
        at,
        value,
        turns: turns::<T>,
    }
}

const HASH: &str = "0f1e2d3c4b5a69788796a5b4c3d2e1f00f1e2d3c4b5a69788796a5b4c3d2e1f0";

fn way() -> Value {
    json!({
        "name": "key",
        "about": "An API key.",
        "argv": ["acme", "login"],
        "asks": [
            {"env": "ACME_KEY", "about": "The key.", "secret": true, "keep": false, "fixed": "x"},
            {"env": "ACME_URL", "about": "Where."},
        ],
        "sets": [["ACME_MODE", "key"]],
        "args": ["--key"],
        "stdin": "y\n",
    })
}

fn account() -> Value {
    json!({
        "cli": "acme",
        "name": "work",
        "way": "key",
        "env": {"ACME_KEY": "secret"},
        "args": ["--key"],
        "made": "2026-01-02T03:04:05Z",
        "directory": "/home/a/.humanize/accounts/work",
    })
}

fn profile() -> Value {
    json!({
        "name": "acme",
        "aliases": ["acme", "ac"],
        "home_var": "ACME_HOME",
        "home_dir": ".acme",
        "logs": ["logs/*.jsonl"],
        "efforts": ["high", "low"],
        "home_in": "in",
        "encodes": true,
        "sessions": ["sessions/{id}*"],
        "told": true,
        "skills": ["skills"],
        "shared": ["shared"],
        "config": ["config.toml"],
        "works": ["works"],
        "rewrites": ["auth.json"],
        "outside": [["a", "b"]],
        "lodges": "lodges",
        "secures": "secures",
        "records": [["*.db", "sessions", "cwd"]],
        "home_flag": "--home",
        "beyond": ["beyond"],
        "swarms": true,
        "searches": true,
        "silence": 600.5,
        "restarts": false,
        "resumes": false,
        "shares": true,
        "forks": true,
        "hooks": {"seam": "flag", "name": "--hooks"},
        "preloads": "preloads",
        "bundles": [{"path": "a.js", "says": "x+", "digest": "d"}, {"path": "b.js", "says": "y"}],
        "creds": ["auth.json"],
        "ways": [way(), {"name": "env", "about": "The environment."}],
        "ambient": ["ACME_TOKEN"],
        "endpoint": "ACME_URL",
        "signs": [{"fault": "throttled", "says": "429"}],
        "journal": ["journal"],
        "installs": "npm i -g acme",
        "hosts": ["api.acme.test"],
        "launchers": [{"path": "bin/acme", "keys": ["bin"]}, {"path": "bin/ac"}],
    })
}

fn bare_profile() -> Value {
    json!({
        "name": "acme",
        "aliases": [],
        "home_var": "",
        "home_dir": "",
        "logs": [],
        "efforts": [],
    })
}

fn agent() -> Value {
    json!({
        "name": "builder",
        "harness": "acme",
        "command": ["acme", "--fast"],
        "model": "m1",
        "effort": "high",
        "service_tier": "flex",
        "account": account(),
        "goals": false,
        "memory": true,
        "memory_dir": "/memory",
        "fence_backend": "bwrap",
        "strictness": "exact",
        "offered": [{"name": "m1", "efforts": ["high"], "swarms": true}],
    })
}

fn bare_agent() -> Value {
    json!({
        "name": "builder",
        "harness": "acme",
        "model": "",
        "effort": "",
        "account": null,
        "strictness": "off",
    })
}

fn bare_placement() -> Value {
    json!({"driver": "local", "provider": "", "workdir": "~", "anchor": null})
}

fn placement() -> Value {
    json!({
        "driver": "docker",
        "provider": "box",
        "workdir": "/work",
        "anchor": {
            "target": "docker:box",
            "workspace": "/work",
            "shadow": "/shadow",
            "target_paths": ["/opt/bin"],
        },
        "env": "sandbox",
        "harness": {
            "kind": "env",
            "on": {
                "driver": "ssh",
                "provider": "far",
                "workdir": "~/w",
                "anchor": {"target": "ssh:far", "remote_path": "w"},
                "harness": {"kind": "auto"},
            },
            "env_vars": {"A": "1", "B": null},
        },
        "unfenced": false,
        "machine_id": "abc",
        "uid": 1000,
    })
}

fn permission() -> Value {
    json!({
        "preset": "workspace-write",
        "network": true,
        "granular": [
            {"path": "/secret", "access": "none"},
            {"path": "/etc", "access": "read"},
            {"path": "/tmp", "access": "write"},
        ],
    })
}

fn bare_permission() -> Value {
    json!({"preset": "read-only", "network": false})
}

fn usage() -> Value {
    json!({"kinds": {"input": 10.0, "cache_write": 2.5}, "hour": 1.0, "tiered": {"long": 3.0}})
}

fn charge() -> Value {
    json!({
        "session_id": "s",
        "turn_id": "t",
        "models": {"m1": usage(), "m2": {"kinds": {}}},
        "counting": "accounted",
        "billing": "subscribed",
    })
}

fn event() -> Value {
    json!({
        "session_id": "s",
        "turn_id": "t",
        "kind": "subagent-ends",
        "text": "Done.",
        "whose": "sub-1",
    })
}

fn bare_event() -> Value {
    json!({"session_id": "s", "turn_id": "t", "kind": "text", "text": ""})
}

fn kept() -> Value {
    json!({"harness": "acme", "id": "c1", "at": "/sessions/acme/.kept/1"})
}

fn holder() -> Value {
    json!({
        "kind": "supervised",
        "backend": "bwrap",
        "there": ["landlock"],
        "limitations": [{"code": "host-network", "where": "there"}],
    })
}

fn trace() -> Value {
    json!({
        "key": "acme:c1",
        "backend": "acme",
        "ident": "c1",
        "label": "builder",
        "title": "Fix it",
        "parent": "acme:c0",
        "agent": "builder",
        "args": {"any": [1, null]},
        "actions": [
            {
                "name": "Bash",
                "category": "tool",
                "start": 1.5,
                "end": 2.5,
                "args": {"command": "ls"},
                "spawn": "acme:c2",
            },
            {"name": "turn", "category": "turn", "start": 1.0, "end": 3.0},
        ],
    })
}

fn bare_trace() -> Value {
    json!({"key": "a:", "backend": "", "ident": "", "label": "", "title": "", "actions": []})
}

fn adoptable() -> Value {
    json!({
        "ident": "c1",
        "title": "Fix it",
        "began": 1.5,
        "updated": 2.5,
        "cwd": "/work",
        "model": "",
        "log": "/home/a/.acme/logs/c1.jsonl",
    })
}

fn tally_entries() -> Value {
    json!([
        {
            "model": "m1",
            "tokens": 12,
            "kinds": {"input": 12.0},
            "request": "r1",
            "written": 1.5,
            "hour": 3,
            "tier": "priority",
        },
        {
            "model": null,
            "tokens": 0,
            "kinds": {},
            "request": null,
            "written": null,
            "hour": 0,
            "tier": "",
        },
    ])
}

fn driver_info() -> Value {
    json!({
        "profile": profile(),
        "models": {"advisory": ["m1"]},
        "accounts": {"ways": "own", "local": "l", "unaccounted": "u"},
        "mirror": {"state_paths": ["a"], "launched": ["b"]},
        "adoption": {"carried": true, "package": "acme"},
        "tally": {"kinds": [["input", "input_tokens"]], "everywhere": false},
        "install": {"requirement": "acme>=1", "programless": true},
        "traces": true,
        "skills": false,
        "counts": ["input", "output"],
    })
}

fn commands() -> Value {
    json!([{"sigil": "/", "name": "model", "about": "Change it.", "how": "call"}])
}

fn skill() -> Value {
    json!({"name": "lint", "about": "Lints.", "whose": "this project"})
}

fn moments() -> [Value; 6] {
    [
        json!({"hook": "pre_tool_use", "tool": "Bash", "input": {"command": "ls"}}),
        json!({"hook": "permission_request", "tool": "Bash", "input": {}}),
        json!({"hook": "notification", "message": "Hi."}),
        json!({"hook": "subagent_start", "subagent": "sub-1", "task": "Look."}),
        json!({"hook": "subagent_stop", "subagent": "sub-1", "said": "Seen."}),
        json!({"hook": "ask_user", "question": "Which?", "options": ["a", "b"]}),
    ]
}

fn verdicts() -> [Value; 7] {
    [
        json!({"hook": "pre_tool_use", "block": true, "reason": "No."}),
        json!({"hook": "permission_request", "allow": false, "reason": "No."}),
        json!({"hook": "notification"}),
        json!({"hook": "subagent_start", "context": "Mind the gap."}),
        json!({"hook": "subagent_stop", "block": false, "reason": ""}),
        json!({"hook": "ask_user", "answer": "a"}),
        json!({"hook": "ask_user", "answer": null}),
    ]
}

fn runs() -> Value {
    json!({
        "where": "here",
        "cwd": "/w",
        "home": "/home/a/.acme",
        "kept": "/run/sessions/acme",
        "given": "/run/given",
        "unpacked": "/run/unpacked",
        "skills": "/run/skills",
        "answers": true,
        "fenced": true,
        "native": false,
        "tools": ["coganchor", "internal", "tools"],
        "hook": ["coganchor", "internal", "hook"],
    })
}

fn bare_runs() -> Value {
    json!({
        "where": "there",
        "cwd": "/w",
        "home": null,
        "kept": null,
        "given": null,
        "unpacked": null,
        "skills": null,
        "answers": false,
        "fenced": false,
        "native": true,
        "tools": ["tools"],
        "hook": ["hook"],
    })
}

fn needs() -> Value {
    json!({"read": ["/a"], "write": ["/b"], "listen": [8080], "hosts": ["api.acme.test"]})
}

/// What `process.start` and `process.run` share, all of it said, and `more`.
fn starts(more: Value) -> Value {
    let mut said = json!({
        "session_id": "s",
        "account": account(),
        "argv": ["acme", "--fast"],
        "cwd": "/w",
        "env": {"A": "1"},
        "unset": ["B"],
        "home": "h",
        "needs": needs(),
        "answered": [["/a", "/b"]],
        "native": true,
        "callbacks": false,
    });
    for (name, value) in more.as_object().unwrap() {
        said[name] = value.clone();
    }
    said
}

fn samples() -> Vec<Sample> {
    let blob = json!({"$blob": {"id": "b", "size": 3, "sha256": HASH}});
    let session = json!({"session_id": "s"});
    let mut all = vec![
        sample::<ErrorKind>(Schema("ErrorKind"), json!("HarnessThrottled")),
        sample::<ErrorData>(
            Schema("ErrorData"),
            json!({
                "kind": "HarnessThrottled",
                "fault": "spent",
                "fix": "Wait.",
                "returncode": -9,
                "final": true,
                "said": "So far.",
                "refusal": "between-turns",
                "lost": true,
            }),
        ),
        sample::<ErrorData>(Schema("ErrorData"), json!({"kind": "NotFound"})),
        sample::<Nothing>(Schema("Nothing"), json!({})),
        sample::<Owner>(
            Schema("Owner"),
            json!({"pid": 7, "started": "2026-01-02T03:04:05Z", "run": "r1"}),
        ),
        sample::<Owner>(
            Schema("Owner"),
            json!({"pid": 1, "started": "2026-01-02T03:04:05Z"}),
        ),
        sample::<Plugin>(
            Schema("Plugin"),
            json!({"id": "acme", "root": "/p", "format": "0", "object": "acme:driver"}),
        ),
        sample::<Plugin>(
            Schema("Plugin"),
            json!({"id": "acme", "root": "/p", "format": "1"}),
        ),
        sample::<Id>(Schema("Id"), json!("s")),
        sample::<Blob>(Schema("Blob"), blob.clone()),
        sample::<Model>(
            Schema("Model"),
            json!({"name": "m1", "efforts": ["high", "low"], "swarms": true}),
        ),
        sample::<Model>(Schema("Model"), json!({"name": "m1", "efforts": []})),
        sample::<Way>(Schema("Way"), way()),
        sample::<Way>(Schema("Way"), json!({"name": "", "about": ""})),
        sample::<Account>(Schema("Account"), account()),
        sample::<Account>(Schema("Account"), json!({"cli": "acme", "name": "a"})),
        sample::<Profile>(Schema("Profile"), profile()),
        sample::<Profile>(Schema("Profile"), bare_profile()),
        sample::<DriverInfo>(Schema("DriverInfo"), driver_info()),
        sample::<DriverInfo>(
            Schema("DriverInfo"),
            json!({
                "profile": bare_profile(),
                "models": null,
                "accounts": null,
                "mirror": null,
                "adoption": null,
                "tally": null,
                "install": null,
                "traces": false,
                "skills": true,
            }),
        ),
        sample::<Agent>(Schema("Agent"), agent()),
        sample::<Agent>(Schema("Agent"), bare_agent()),
        sample::<Placement>(Schema("Placement"), placement()),
        sample::<Placement>(Schema("Placement"), bare_placement()),
        sample::<Permission>(Schema("Permission"), permission()),
        sample::<Permission>(Schema("Permission"), bare_permission()),
        sample::<HookKind>(Schema("HookKind"), json!("ask_user")),
        sample::<Kept>(Schema("Kept"), kept()),
        sample::<Usage>(Schema("Usage"), usage()),
        sample::<Usage>(Schema("Usage"), json!({"kinds": {}})),
        sample::<Counting>(Schema("Counting"), json!("unknown")),
        sample::<Charge>(Schema("Charge"), charge()),
        sample::<Event>(Schema("Event"), event()),
        sample::<Event>(Schema("Event"), bare_event()),
        sample::<TurnResult>(
            Schema("TurnResult"),
            json!({"text": "Done.", "cut": "length", "model": "m1", "effort": "high"}),
        ),
        sample::<TurnResult>(
            Schema("TurnResult"),
            json!({"text": "", "model": "", "effort": ""}),
        ),
        sample::<NativeCommand>(Schema("NativeCommand"), commands()[0].clone()),
        sample::<Holder>(Schema("Holder"), holder()),
        sample::<Holder>(Schema("Holder"), json!({"kind": "none", "limitations": []})),
        sample::<Skill>(Schema("Skill"), skill()),
        sample::<Action>(Schema("Action"), trace()["actions"][0].clone()),
        sample::<Action>(Schema("Action"), trace()["actions"][1].clone()),
        sample::<TraceSession>(Schema("TraceSession"), trace()),
        sample::<TraceSession>(Schema("TraceSession"), bare_trace()),
        sample::<Adoptable>(Schema("Adoptable"), adoptable()),
        sample::<TallyEntry>(Schema("TallyEntry"), tally_entries()[0].clone()),
        sample::<TallyEntry>(Schema("TallyEntry"), tally_entries()[1].clone()),
        sample::<Prediction>(
            Schema("Prediction"),
            json!({"holder": "refused", "why": "It has no read-only."}),
        ),
        // Notifications.
        sample::<RpcCancelParams>(Params(method::RPC_CANCEL), json!({"id": 7})),
        sample::<RpcCancelParams>(Params(method::RPC_CANCEL), json!({"id": "7"})),
        sample::<Event>(Params(method::TURN_EVENT), event()),
        sample::<Event>(Params(method::TURN_EVENT), bare_event()),
        sample::<Charge>(Params(method::TURN_USAGE), charge()),
        sample::<TurnProcess>(
            Params(method::TURN_PROCESS),
            json!({"session_id": "s", "turn_id": "t", "pid": 1}),
        ),
        sample::<Printed>(
            Params(method::TURN_PRINTED),
            json!({"session_id": "s", "turn_id": "t", "text": "\u{e9}".repeat(65_600)}),
        ),
        sample::<Printed>(
            Schema("Printed"),
            json!({"session_id": "s", "turn_id": null, "text": ""}),
        ),
        // The driver and what it answers of itself.
        sample::<DriverHelloParams>(
            Params(method::DRIVER_HELLO),
            json!({
                "protocol": PROTOCOL,
                "owner": {"pid": 7, "started": "2026-01-02T03:04:05Z"},
                "plugin": {"id": "acme", "root": "/p", "format": "1"},
            }),
        ),
        sample::<DriverHelloResult>(Answer(method::DRIVER_HELLO), json!({"protocol": PROTOCOL})),
        sample::<DriverHelloResult>(
            Answer(method::DRIVER_HELLO),
            json!({"protocol": PROTOCOL, "starts": "owner"}),
        ),
        sample::<Nothing>(Params(method::DRIVER_PREPARE), json!({})),
        sample::<Nothing>(Answer(method::DRIVER_PREPARE), json!({})),
        sample::<Nothing>(Params(method::DRIVER_INFO), json!({})),
        sample::<DriverInfo>(Answer(method::DRIVER_INFO), driver_info()),
        sample::<InstallCheckParams>(Params(method::INSTALL_CHECK), json!({"workspace": "/w"})),
        sample::<InstallCheckResult>(
            Answer(method::INSTALL_CHECK),
            json!({"installed": false, "missing": "acme", "ready": false}),
        ),
        sample::<AccountCheckParams>(Params(method::ACCOUNT_CHECK), json!({"account": account()})),
        sample::<AccountCheckResult>(Answer(method::ACCOUNT_CHECK), json!({"usable": true})),
        sample::<ModelsListParams>(
            Params(method::MODELS_LIST),
            json!({"account": account(), "kept": true}),
        ),
        sample::<ModelsListParams>(Params(method::MODELS_LIST), json!({"account": null})),
        sample::<ModelsListResult>(
            Answer(method::MODELS_LIST),
            json!({"models": [{"name": "m1", "efforts": []}]}),
        ),
        sample::<ModelsListResult>(Answer(method::MODELS_LIST), json!({"models": null})),
        sample::<SkillsListParams>(Params(method::SKILLS_LIST), json!({"workspace": "/w"})),
        sample::<SkillsListResult>(Answer(method::SKILLS_LIST), json!({"skills": [skill()]})),
        sample::<TracesCollectParams>(
            Params(method::TRACES_COLLECT),
            json!({
                "home": "/h",
                "workspace": "/w",
                "sessions": ["acme:c1"],
                "window": [1.5, 2.5],
            }),
        ),
        sample::<TracesCollectParams>(
            Params(method::TRACES_COLLECT),
            json!({"home": "/h", "workspace": null, "sessions": null, "window": [0.0, 1.0]}),
        ),
        sample::<TracesCollectResult>(
            Answer(method::TRACES_COLLECT),
            json!({"sessions": [trace(), bare_trace()]}),
        ),
        sample::<SessionsAdoptListParams>(
            Params(method::SESSIONS_ADOPT_LIST),
            json!({"home": "/h", "workspace": "/w"}),
        ),
        sample::<SessionsAdoptListResult>(
            Answer(method::SESSIONS_ADOPT_LIST),
            json!({"sessions": [adoptable()]}),
        ),
        sample::<MirrorProgramsParams>(
            Params(method::MIRROR_PROGRAMS),
            json!({"program": "/bin/acme", "shebang": ["/usr/bin/env", "node"]}),
        ),
        sample::<MirrorProgramsResult>(
            Answer(method::MIRROR_PROGRAMS),
            json!({"programs": ["/bin/node"]}),
        ),
        sample::<TallyParseParams>(
            Params(method::TALLY_PARSE),
            json!({"rows": [{"any": {"thing": 1}}, {}]}),
        ),
        sample::<TallyParseResult>(
            Answer(method::TALLY_PARSE),
            json!({"entries": tally_entries()}),
        ),
        sample::<AgentCheckParams>(
            Params(method::AGENT_CHECK),
            json!({
                "agent": agent(),
                "permission": permission(),
                "dirs": ["/w"],
                "elsewhere": false,
                "fenceless": false,
                "probe": true,
            }),
        ),
        sample::<AgentCheckResult>(
            Answer(method::AGENT_CHECK),
            json!({
                "counting": "exact",
                "uncounted": "",
                "unheld": "",
                "prediction": {"holder": "native", "why": ""},
            }),
        ),
        sample::<AgentCheckResult>(
            Answer(method::AGENT_CHECK),
            json!({"counting": "unknown", "uncounted": "x", "unheld": "y", "prediction": null}),
        ),
        // Sessions.
        sample::<SessionOpenParams>(
            Params(method::SESSION_OPEN),
            json!({
                "session_id": "s",
                "agent": agent(),
                "placement": placement(),
                "permission": permission(),
                "skills": [{"name": "lint", "at": "/skills/lint"}],
                "hooks": ["pre_tool_use", "ask_user"],
                "tools": [{"name": "add", "about": "Adds.", "takes": {"type": "object"}}],
                "clis": ["deploy"],
                "sessions": "/run/sessions",
                "prices": blob,
                "fork_of": "s0",
            }),
        ),
        sample::<SessionOpenParams>(
            Params(method::SESSION_OPEN),
            json!({
                "session_id": "s",
                "agent": bare_agent(),
                "placement": bare_placement(),
                "permission": bare_permission(),
                "skills": [],
                "hooks": [],
                "tools": [],
                "clis": [],
                "sessions": null,
                "prices": {},
                "carry_on": kept(),
            }),
        ),
        sample::<SessionOpenParams>(
            Params(method::SESSION_OPEN),
            json!({
                "session_id": "s",
                "agent": bare_agent(),
                "placement": bare_placement(),
                "permission": bare_permission(),
                "skills": [],
                "hooks": [],
                "tools": [],
                "clis": [],
                "sessions": null,
                "prices": {},
                "carry_on": kept(),
                "regain": true,
                "runs": runs(),
            }),
        ),
        sample::<SessionOpenParams>(
            Params(method::SESSION_OPEN),
            json!({
                "session_id": "s",
                "agent": bare_agent(),
                "placement": bare_placement(),
                "permission": bare_permission(),
                "skills": [],
                "hooks": [],
                "tools": [],
                "clis": [],
                "sessions": null,
                "prices": {},
            }),
        ),
        sample::<Nothing>(Answer(method::SESSION_OPEN), json!({})),
        sample::<SessionMoveParams>(
            Params(method::SESSION_MOVE),
            json!({"session_id": "s", "placement": placement()}),
        ),
        sample::<SessionMoveParams>(
            Params(method::SESSION_MOVE),
            json!({"session_id": "s", "placement": placement(), "runs": bare_runs()}),
        ),
        sample::<SessionMoveResult>(Answer(method::SESSION_MOVE), json!({"renamed": true})),
        sample::<SessionKeepParams>(
            Params(method::SESSION_KEEP),
            json!({"session_id": "s", "sessions": "/run/sessions"}),
        ),
        sample::<Kept>(Answer(method::SESSION_KEEP), kept()),
        sample::<SessionNativesParams>(Params(method::SESSION_NATIVES), session.clone()),
        sample::<SessionNativesResult>(
            Answer(method::SESSION_NATIVES),
            json!({"commands": commands()}),
        ),
        sample::<SessionFenceParams>(Params(method::SESSION_FENCE), session.clone()),
        sample::<SessionFenceResult>(
            Answer(method::SESSION_FENCE),
            json!({"fence": {"any": ["thing"]}}),
        ),
        sample::<SessionFenceResult>(Answer(method::SESSION_FENCE), json!({"fence": null})),
        sample::<SessionCloseParams>(Params(method::SESSION_CLOSE), session),
        sample::<Nothing>(Answer(method::SESSION_CLOSE), json!({})),
        // Turns.
        sample::<TurnStartParams>(
            Params(method::TURN_START),
            json!({
                "session_id": "s",
                "turn_id": "t",
                "prompt": "Fix it.",
                "goal": true,
                "native": false,
                "onward": true,
                "effort": "",
                "hooks": ["permission_request"],
                "output_schema": {"type": "object"},
                "strictly_capped": true,
            }),
        ),
        sample::<TurnStartParams>(
            Params(method::TURN_START),
            json!({"session_id": "s", "turn_id": "t", "prompt": "", "hooks": []}),
        ),
        sample::<TurnResult>(
            Answer(method::TURN_START),
            json!({"text": "Done.", "model": "m1", "effort": ""}),
        ),
        sample::<TurnSteerParams>(
            Params(method::TURN_STEER),
            json!({"session_id": "s", "turn_id": "t", "text": "Stop."}),
        ),
        sample::<Nothing>(Answer(method::TURN_STEER), json!({})),
        // What a turn needs of the owner.
        sample::<ToolInvokeParams>(
            Params(method::TOOL_INVOKE),
            json!({
                "session_id": "s",
                "turn_id": "t",
                "call": {"mode": "mcp", "tool": "add", "arguments": {"a": 1}},
            }),
        ),
        sample::<ToolInvokeParams>(
            Params(method::TOOL_INVOKE),
            json!({
                "session_id": "s",
                "turn_id": "t",
                "call": {"mode": "cli", "tool": "deploy", "argv": ["--now"]},
            }),
        ),
        sample::<ToolInvokeResult>(
            Answer(method::TOOL_INVOKE),
            json!({"text": "2", "failed": false}),
        ),
        sample::<ToolInvokeResult>(
            Answer(method::TOOL_INVOKE),
            json!({"code": -1, "out": "", "err": "No."}),
        ),
        sample::<SessionRecordParams>(
            Params(method::SESSION_RECORD),
            json!({"session_id": "s", "conversation": "c1", "holder": holder()}),
        ),
        sample::<SessionRecordParams>(
            Params(method::SESSION_RECORD),
            json!({"session_id": "s", "conversation": "c1", "holder": null}),
        ),
        sample::<SessionRecordParams>(
            Params(method::SESSION_RECORD),
            json!({"session_id": "s", "conversation": "c1", "holder": null, "harness": "env"}),
        ),
        sample::<SessionRecordParams>(
            Params(method::SESSION_RECORD),
            json!({"session_id": "s", "conversation": "c1", "holder": null, "harness": "local"}),
        ),
        sample::<Nothing>(Answer(method::SESSION_RECORD), json!({})),
        // What a driver has its owner start.
        sample::<Runs>(Schema("Runs"), runs()),
        sample::<Runs>(Schema("Runs"), bare_runs()),
        sample::<Needs>(Schema("Needs"), needs()),
        sample::<Needs>(Schema("Needs"), json!({})),
        sample::<HomeOpenParams>(
            Params(method::HOME_OPEN),
            json!({
                "session_id": "s",
                "account": account(),
                "reads": ["config.toml"],
                "rewrites": ["a.json"],
                "without": ["*.db"],
                "scoped": [["given", "/run/given"]],
                "bare": true,
                "lodges": false,
            }),
        ),
        sample::<HomeOpenParams>(Params(method::HOME_OPEN), json!({"account": null})),
        sample::<HomeOpenParams>(Params(method::HOME_OPEN), json!({})),
        sample::<HomeOpenResult>(
            Answer(method::HOME_OPEN),
            json!({"home": "h", "at": "/h", "files": {"config.toml": "a = 1", "b": null}}),
        ),
        sample::<HomeOpenResult>(
            Answer(method::HOME_OPEN),
            json!({"home": "h", "at": null, "files": {}}),
        ),
        sample::<HomeWriteParams>(
            Params(method::HOME_WRITE),
            json!({
                "home": "h",
                "files": [{"path": "mcp.json", "text": "{}"}],
                "own": [{"path": "v2/sessions", "back": true}, {"path": "v3"}],
                "copies": [{"path": "agents", "less": ["agents/a"]}, {"path": "rules"}],
                "makes": ["v2/sqlite"],
            }),
        ),
        sample::<HomeWriteParams>(Params(method::HOME_WRITE), json!({"home": "h"})),
        sample::<Nothing>(Answer(method::HOME_WRITE), json!({})),
        sample::<HomeCloseParams>(Params(method::HOME_CLOSE), json!({"home": "h"})),
        sample::<Nothing>(Answer(method::HOME_CLOSE), json!({})),
        sample::<ProcessStartParams>(
            Params(method::PROCESS_START),
            starts(json!({"input": false})),
        ),
        sample::<ProcessStartParams>(
            Params(method::PROCESS_START),
            json!({"account": null, "argv": ["acme"]}),
        ),
        sample::<ProcessStartParams>(Params(method::PROCESS_START), json!({"argv": ["acme"]})),
        sample::<ProcessStartResult>(
            Answer(method::PROCESS_START),
            json!({"process": "p", "pid": 7, "holder": holder()}),
        ),
        sample::<ProcessStartResult>(
            Answer(method::PROCESS_START),
            json!({"process": "p", "pid": null, "holder": null}),
        ),
        sample::<ProcessRunParams>(
            Params(method::PROCESS_RUN),
            starts(json!({"stdin": "AAA=", "timeout_ms": 1000})),
        ),
        sample::<ProcessRunParams>(
            Params(method::PROCESS_RUN),
            json!({"account": null, "argv": ["acme"]}),
        ),
        sample::<ProcessRunParams>(Params(method::PROCESS_RUN), json!({"argv": ["acme"]})),
        sample::<ProcessRunResult>(
            Answer(method::PROCESS_RUN),
            json!({"code": 1, "signal": null, "out": "AAA=", "err": "", "timed_out": false}),
        ),
        sample::<ProcessRunResult>(
            Answer(method::PROCESS_RUN),
            json!({"code": null, "signal": 9, "out": "", "err": "", "timed_out": true}),
        ),
        sample::<ProcessWriteParams>(
            Params(method::PROCESS_WRITE),
            json!({"process": "p", "data": "AAA=", "eof": true}),
        ),
        sample::<ProcessWriteParams>(Params(method::PROCESS_WRITE), json!({"process": "p"})),
        sample::<ProcessWriteResult>(Answer(method::PROCESS_WRITE), json!({"open": true})),
        sample::<ProcessSignalParams>(
            Params(method::PROCESS_SIGNAL),
            json!({"process": "p", "signal": 2, "to": "tree", "pids": [7]}),
        ),
        sample::<ProcessSignalParams>(
            Params(method::PROCESS_SIGNAL),
            json!({"process": "p", "signal": 64, "to": "program"}),
        ),
        sample::<ProcessSignalParams>(
            Params(method::PROCESS_SIGNAL),
            json!({"process": "p", "signal": 1}),
        ),
        sample::<Nothing>(Answer(method::PROCESS_SIGNAL), json!({})),
        sample::<ProcessStopParams>(
            Params(method::PROCESS_STOP),
            json!({"process": "p", "grace_ms": 15_000}),
        ),
        sample::<ProcessStopParams>(Params(method::PROCESS_STOP), json!({"process": "p"})),
        sample::<ProcessStopResult>(
            Answer(method::PROCESS_STOP),
            json!({"code": null, "signal": 15}),
        ),
        sample::<ProcessStopResult>(
            Answer(method::PROCESS_STOP),
            json!({"code": 0, "signal": null}),
        ),
        sample::<ProcessLookParams>(Params(method::PROCESS_LOOK), json!({"process": "p"})),
        sample::<ProcessLookResult>(
            Answer(method::PROCESS_LOOK),
            json!({
                "running": true,
                "waiting": 1,
                "tree": [{"pid": 7, "parent": 1, "started": 1.5, "cpu_ms": 20}],
            }),
        ),
        sample::<ProcessLookResult>(
            Answer(method::PROCESS_LOOK),
            json!({"running": false, "waiting": 0, "tree": null}),
        ),
        sample::<WorkReadParams>(
            Params(method::WORK_READ),
            json!({"session_id": "s", "path": ".claude/settings.json"}),
        ),
        sample::<WorkReadResult>(Answer(method::WORK_READ), json!({"data": "AAA="})),
        sample::<WorkReadResult>(Answer(method::WORK_READ), json!({"data": null})),
        sample::<ProcessOutputParams>(
            Params(method::PROCESS_OUTPUT),
            json!({"process": "p", "stream": "stderr", "data": "AAA="}),
        ),
        sample::<ProcessOutputParams>(
            Params(method::PROCESS_OUTPUT),
            json!({"process": "p", "stream": "stdout", "data": "AAA="}),
        ),
        sample::<Nothing>(Answer(method::PROCESS_OUTPUT), json!({})),
        sample::<ProcessExitedParams>(
            Params(method::PROCESS_EXITED),
            json!({"process": "p", "code": 7, "signal": null}),
        ),
        sample::<ProcessExitedParams>(
            Params(method::PROCESS_EXITED),
            json!({"process": "p", "code": null, "signal": 9}),
        ),
        sample::<Nothing>(Answer(method::PROCESS_EXITED), json!({})),
        // Blobs.
        sample::<BlobCreateParams>(
            Params(method::BLOB_CREATE),
            json!({"size": 1_u64 << 40, "sha256": HASH}),
        ),
        sample::<BlobCreateResult>(Answer(method::BLOB_CREATE), json!({"id": "b"})),
        sample::<BlobWriteParams>(
            Params(method::BLOB_WRITE),
            json!({"blob": "b", "offset": 0, "data": "AAA="}),
        ),
        sample::<Nothing>(Answer(method::BLOB_WRITE), json!({})),
        sample::<BlobReadParams>(
            Params(method::BLOB_READ),
            json!({"blob": "b", "offset": 1, "length": 8_388_608}),
        ),
        sample::<BlobReadResult>(Answer(method::BLOB_READ), json!({"data": "AAA="})),
        sample::<BlobCloseParams>(Params(method::BLOB_CLOSE), json!({"blob": "b"})),
        sample::<Nothing>(Answer(method::BLOB_CLOSE), json!({})),
    ];
    for moment in moments() {
        let params = json!({"session_id": "s", "turn_id": "t", "moment": moment});
        all.push(sample::<Moment>(Schema("Moment"), moment));
        all.push(sample::<HookInvokeParams>(
            Params(method::HOOK_INVOKE),
            params,
        ));
    }
    for verdict in verdicts() {
        all.push(sample::<Verdict>(Schema("Verdict"), verdict.clone()));
        all.push(sample::<Verdict>(Answer(method::HOOK_INVOKE), verdict));
    }
    all
}

/// The methods whose names, params and results the module has.
const METHODS: &[&str] = &[
    method::DRIVER_HELLO,
    method::DRIVER_PREPARE,
    method::DRIVER_INFO,
    method::INSTALL_CHECK,
    method::ACCOUNT_CHECK,
    method::MODELS_LIST,
    method::SKILLS_LIST,
    method::TRACES_COLLECT,
    method::SESSIONS_ADOPT_LIST,
    method::MIRROR_PROGRAMS,
    method::TALLY_PARSE,
    method::AGENT_CHECK,
    method::SESSION_OPEN,
    method::SESSION_MOVE,
    method::SESSION_KEEP,
    method::SESSION_NATIVES,
    method::SESSION_FENCE,
    method::SESSION_CLOSE,
    method::TURN_START,
    method::TURN_STEER,
    method::PROCESS_OUTPUT,
    method::PROCESS_EXITED,
    method::HOOK_INVOKE,
    method::TOOL_INVOKE,
    method::SESSION_RECORD,
    method::HOME_OPEN,
    method::HOME_WRITE,
    method::HOME_CLOSE,
    method::PROCESS_START,
    method::PROCESS_RUN,
    method::PROCESS_WRITE,
    method::PROCESS_SIGNAL,
    method::PROCESS_STOP,
    method::PROCESS_LOOK,
    method::WORK_READ,
    method::BLOB_CREATE,
    method::BLOB_WRITE,
    method::BLOB_READ,
    method::BLOB_CLOSE,
];

const NOTIFICATIONS: &[&str] = &[
    method::RPC_CANCEL,
    method::TURN_EVENT,
    method::TURN_USAGE,
    method::TURN_PROCESS,
    method::TURN_PRINTED,
];

/// The schemas that have a type.
const SCHEMAS: &[&str] = &[
    "ErrorKind",
    "ErrorData",
    "Nothing",
    "Owner",
    "Plugin",
    "Id",
    "Blob",
    "Model",
    "Way",
    "Account",
    "Profile",
    "DriverInfo",
    "Agent",
    "Placement",
    "Permission",
    "HookKind",
    "Moment",
    "Verdict",
    "Kept",
    "Usage",
    "Counting",
    "Charge",
    "Event",
    "TurnResult",
    "NativeCommand",
    "Holder",
    "Skill",
    "Action",
    "TraceSession",
    "Adoptable",
    "TallyEntry",
    "Prediction",
    "Runs",
    "Needs",
    "Printed",
];

/// The schemas that have none, each with why. There are none such.
const UNTYPED: &[(&str, &str)] = &[];

fn names(held: &str) -> BTreeSet<&'static str> {
    let held = DOCUMENT[held].as_array().unwrap();
    held.iter()
        .map(|one| one["name"].as_str().unwrap())
        .collect()
}

fn keys(held: &'static Value) -> BTreeSet<&'static str> {
    let held = held.as_object().unwrap();
    held.keys().map(String::as_str).collect()
}

fn set(held: &[&'static str]) -> BTreeSet<&'static str> {
    held.iter().copied().collect()
}

#[test]
fn everything_the_document_names_has_a_counterpart() {
    assert_eq!(set(METHODS), names("methods"));
    assert_eq!(set(NOTIFICATIONS), names("x-notifications"));
    for name in METHODS {
        let to_owner = [
            "hook.",
            "tool.",
            "blob.",
            "home.",
            "work.",
            "session.record",
        ];
        let to_owner = to_owner.iter().any(|one| name.starts_with(one))
            || name.starts_with("process.")
                && ![method::PROCESS_OUTPUT, method::PROCESS_EXITED].contains(name);
        let way = ["owner-to-driver", "driver-to-owner"][usize::from(to_owner)];
        assert_eq!(called(name)["x-direction"], way, "{name}");
    }
    let mut schemas = set(SCHEMAS);
    schemas.extend(UNTYPED.iter().map(|one| one.0));
    assert_eq!(schemas, keys(&DOCUMENT["components"]["schemas"]));

    let mut wanted: BTreeSet<At> = SCHEMAS.iter().map(|name| Schema(name)).collect();
    wanted.extend(METHODS.iter().flat_map(|name| [Params(name), Answer(name)]));
    wanted.extend(NOTIFICATIONS.iter().map(|name| Params(name)));
    let sampled: BTreeSet<At> = samples().iter().map(|one| one.at).collect();
    assert_eq!(sampled, wanted);
}

#[test]
fn the_protocol_and_the_piece_are_the_documents() {
    let hello = called(method::DRIVER_HELLO);
    assert_eq!(hello["params"][0]["schema"]["const"], PROTOCOL);
    let result = &hello["result"]["schema"]["properties"]["protocol"];
    assert_eq!(result["const"], PROTOCOL);
    assert_eq!(json!(Protocol::default()), PROTOCOL);
    let read = called(method::BLOB_READ)["params"].as_array().unwrap();
    let length = read.iter().find(|one| one["name"] == "length").unwrap();
    assert_eq!(length["schema"]["maximum"], PIECE);
}

#[test]
fn every_sample_comes_back_as_it_was() {
    for Sample { at, value, turns } in samples() {
        let valid = validator(&at.schema());
        if let Err(why) = valid.validate(&value) {
            panic!("{at:?} is no sample: {why}\n{value}");
        }
        let back = turns(value.clone()).unwrap_or_else(|why| panic!("{at:?}: {why}\n{value}"));
        assert_eq!(back, value, "{at:?}");
        assert!(valid.is_valid(&back), "{at:?}");
    }
}

/// What the samples hold at each place of the document, by its pointer there.
type Seen = BTreeMap<String, (Value, Vec<Value>)>;

/// Goes through a schema and what of a sample stands at each part of it.
fn walk(schema: &Value, at: &str, value: Option<&Value>, seen: &mut Seen) {
    if let Some(to) = schema.get("$ref").and_then(Value::as_str) {
        let to = to.trim_start_matches('#');
        if value.is_none() && seen.contains_key(to) {
            return;
        }
        return walk(DOCUMENT.pointer(to).unwrap(), to, value, seen);
    }
    let held = seen
        .entry(at.to_owned())
        .or_insert_with(|| (schema.clone(), Vec::new()));
    held.1.extend(value.cloned());
    if let Some(properties) = schema.get("properties").and_then(Value::as_object) {
        for (key, one) in properties {
            let member = value.and_then(|value| value.get(key));
            if value.is_none() || member.is_some() {
                walk(one, &format!("{at}/properties/{key}"), member, seen);
            }
        }
    }
    if let Some(items) = schema.get("items") {
        let to = format!("{at}/items");
        match value.and_then(Value::as_array) {
            Some(held) => held
                .iter()
                .for_each(|one| walk(items, &to, Some(one), seen)),
            None if value.is_none() => walk(items, &to, None, seen),
            None => {}
        }
    }
    if let Some(rest) = schema.get("additionalProperties").filter(|r| r.is_object()) {
        let to = format!("{at}/additionalProperties");
        match value.and_then(Value::as_object) {
            Some(held) => held
                .values()
                .for_each(|one| walk(rest, &to, Some(one), seen)),
            None if value.is_none() => walk(rest, &to, None, seen),
            None => {}
        }
    }
    let branches = schema.get("oneOf").and_then(Value::as_array);
    for (which, one) in branches.into_iter().flatten().enumerate() {
        if one.get("required").is_some() && one.get("type").is_none() {
            continue; // Which members go together, not a shape.
        }
        if value.is_none_or(|value| validator(one).is_valid(value)) {
            walk(one, &format!("{at}/oneOf/{which}"), value, seen);
        }
    }
}

fn seen() -> Seen {
    let mut seen = Seen::new();
    let all = samples();
    let places: BTreeSet<At> = all.iter().map(|one| one.at).collect();
    for at in places {
        walk(&at.schema(), &format!("{at:?}"), None, &mut seen);
    }
    for one in &all {
        let at = format!("{:?}", one.at);
        walk(&one.at.schema(), &at, Some(&one.value), &mut seen);
    }
    seen
}

/// The samples leave no branch, no member and no absence of the document out.
#[test]
fn the_samples_are_full_and_minimal() {
    for (at, (schema, held)) in seen() {
        if schema == json!({"type": "null"}) {
            continue; // Put everywhere by `the_types_take_what_the_document_does`.
        }
        assert!(!held.is_empty(), "nothing is at {at}");
        let Some(properties) = schema.get("properties").and_then(Value::as_object) else {
            continue;
        };
        for key in properties.keys() {
            let had = held.iter().any(|one| one.get(key).is_some());
            assert!(had, "{key} is never at {at}");
        }
        let valid = validator(&schema);
        let least = held.iter().filter_map(Value::as_object).any(|one| {
            one.keys().all(|key| {
                let mut less = one.clone();
                less.shift_remove(key);
                !valid.is_valid(&Value::Object(less))
            })
        });
        assert!(least, "nothing is the least there may be at {at}");
    }
}

fn paths(value: &Value, at: &str, into: &mut Vec<String>) {
    into.push(at.to_owned());
    let mut goes = |key: &str, one: &Value| {
        let key = key.replace('~', "~0").replace('/', "~1");
        paths(one, &format!("{at}/{key}"), into);
    };
    match value {
        Value::Array(items) => items
            .iter()
            .enumerate()
            .for_each(|(which, one)| goes(&which.to_string(), one)),
        Value::Object(members) => members.iter().for_each(|(key, one)| goes(key, one)),
        _ => {}
    }
}

/// What a value is changed to, beside what is made of the value itself.
fn puts() -> Vec<Value> {
    vec![
        Value::Null,
        json!(true),
        json!(-1),
        json!(0),
        json!(7.0),
        json!(7.5),
        json!(-0.5),
        json!(8_388_609),
        json!(""),
        json!("/"),
        json!("a"),
        json!("A b"),
        json!("a:b"),
        json!(":b"),
        json!("a".repeat(128)),
        json!("\u{e9}".repeat(128)),
        json!("a".repeat(129)),
        json!(HASH),
        json!(HASH.to_uppercase()),
        json!([]),
        json!([""]),
        json!({}),
        json!({"": -1}),
        json!({"input": -0.5}),
        json!({"A b": 1.0}),
    ]
}

/// The same value in the shapes serde would take it in too.
fn disguises(value: &Value) -> Vec<Value> {
    match value {
        Value::String(word) => vec![json!({word: null}), json!([word])],
        Value::Object(members) => vec![members.values().cloned().collect()],
        Value::Array(items) => vec![[items.as_slice(), items].concat().into()],
        _ => Vec::new(),
    }
}

/// Changed in one place in any of these ways, a sample is taken exactly where the document
/// takes it.
#[test]
fn the_types_take_what_the_document_does() {
    let (mut taken, mut refused) = (0, 0);
    let mut wrong = BTreeSet::new();
    for Sample { at, value, turns } in samples() {
        if at == Schema("Id") {
            continue; // Text by itself: held to its length by whatever has one.
        }
        let valid = validator(&at.schema());
        let mut held = Vec::new();
        paths(&value, "", &mut held);
        let mut agrees = |changed: Value, path: &str, how: &str| {
            let (wants, reads) = (valid.is_valid(&changed), turns(changed));
            *(if wants { &mut taken } else { &mut refused }) += 1;
            let back = reads.as_ref().map_or(true, |back| valid.is_valid(back));
            if reads.is_ok() != wants || !back {
                wrong.insert(format!(
                    "{at:?} at {path:?}, {how}: {:?}",
                    reads.map(|_| ())
                ));
            }
        };
        for path in &held {
            let one = value.pointer(path).unwrap();
            for put in puts().into_iter().chain(disguises(one)) {
                let mut changed = value.clone();
                *changed.pointer_mut(path).unwrap() = put.clone();
                agrees(changed, path, &format!("as {put}"));
            }
            let Some(members) = one.as_object() else {
                continue;
            };
            let mut more = value.clone();
            more.pointer_mut(path).unwrap()["unheard_of"] = json!({});
            agrees(more, path, "with one more member");
            for key in members.keys() {
                let mut less = value.clone();
                let object = less.pointer_mut(path).unwrap().as_object_mut().unwrap();
                object.shift_remove(key);
                agrees(less, path, &format!("without {key}"));
            }
        }
    }
    let count = wrong.len();
    let wrong: Vec<String> = wrong.into_iter().take(40).collect();
    assert!(wrong.is_empty(), "{count}:\n{}", wrong.join("\n"));
    assert!(taken > 1000 && refused > 10_000, "{taken}, {refused}");
}

#[test]
fn what_the_document_does_not_allow_is_refused() {
    let hello = |protocol: &str| {
        json!({
            "protocol": protocol,
            "owner": {"pid": 7, "started": "2026-01-02T03:04:05Z"},
            "plugin": {"id": "acme", "root": "/p", "format": "1"},
        })
    };
    let mut wrong_preset = permission();
    wrong_preset["preset"] = json!("read_only");
    let mut wrong_strictness = agent();
    wrong_strictness["strictness"] = json!("accurate");
    let mut wrong_sign = profile();
    wrong_sign["signs"][0]["fault"] = json!("tired");
    let mut negative = tally_entries()[0].clone();
    negative["tokens"] = json!(-1);
    let mut ends = event();
    ends["kind"] = json!("ends");
    let mut short = profile();
    short["outside"] = json!([["a"]]);
    let mut long = profile();
    long["records"] = json!([["a", "b", "c", "d"]]);
    let mut both = placement();
    both["anchor"]["remote_path"] = json!("w");
    let window = json!({"home": "/h", "workspace": null, "sessions": null, "window": [0.0]});
    let refusals = [
        sample::<DriverHelloParams>(Params(method::DRIVER_HELLO), hello("2")),
        sample::<DriverHelloResult>(Answer(method::DRIVER_HELLO), json!({"protocol": "2"})),
        sample::<Permission>(Schema("Permission"), wrong_preset),
        sample::<Agent>(Schema("Agent"), wrong_strictness),
        sample::<Placement>(Schema("Placement"), both),
        sample::<Profile>(Schema("Profile"), wrong_sign),
        sample::<Profile>(Schema("Profile"), short),
        sample::<Profile>(Schema("Profile"), long),
        sample::<TallyEntry>(Schema("TallyEntry"), negative),
        sample::<Event>(Params(method::TURN_EVENT), ends),
        sample::<TracesCollectParams>(Params(method::TRACES_COLLECT), window),
        sample::<ErrorData>(Schema("ErrorData"), json!({"kind": "Forbidden"})),
        sample::<ErrorData>(
            Schema("ErrorData"),
            json!({"kind": "SessionError", "refusal": "no_turn"}),
        ),
        sample::<ErrorData>(
            Schema("ErrorData"),
            json!({"kind": "SessionError", "lost": null}),
        ),
        sample::<TurnProcess>(
            Params(method::TURN_PROCESS),
            json!({"session_id": "s", "turn_id": "t", "pid": 0}),
        ),
        sample::<Printed>(
            Params(method::TURN_PRINTED),
            json!({"session_id": "s", "turn_id": null, "text": "x".repeat(65_601)}),
        ),
        sample::<Printed>(
            Params(method::TURN_PRINTED),
            json!({"session_id": "s", "text": "whose?"}),
        ),
        sample::<SessionRecordParams>(
            Params(method::SESSION_RECORD),
            json!({"session_id": "s", "conversation": "c1", "holder": null, "harness": "auto"}),
        ),
        sample::<Moment>(Schema("Moment"), json!({"hook": "turn_end"})),
        sample::<Moment>(
            Schema("Moment"),
            json!({"hook": "notification", "message": "", "tool": "Bash"}),
        ),
        sample::<Verdict>(
            Schema("Verdict"),
            json!({"hook": "notification", "reason": ""}),
        ),
        sample::<Verdict>(
            Schema("Verdict"),
            json!({"hook": "permission_request", "block": true, "reason": ""}),
        ),
        sample::<ToolInvokeParams>(
            Params(method::TOOL_INVOKE),
            json!({
                "session_id": "s",
                "turn_id": "t",
                "call": {"mode": "mcp", "tool": "add", "argv": []},
            }),
        ),
        sample::<ToolInvokeResult>(
            Answer(method::TOOL_INVOKE),
            json!({"text": "", "failed": false, "code": 0}),
        ),
        sample::<RpcCancelParams>(Params(method::RPC_CANCEL), json!({"id": 1.5})),
        sample::<Nothing>(Schema("Nothing"), json!({"ok": true})),
    ];
    for Sample { at, value, turns } in refusals {
        assert!(!validator(&at.schema()).is_valid(&value), "{at:?} {value}");
        assert!(turns(value.clone()).is_err(), "{at:?} {value}");
    }
}

/// A member that may be absent or null is read alike either way, and written by leaving it out.
#[test]
fn a_null_that_may_be_absent_is_left_out() {
    let bare = json!({"session_id": "s", "turn_id": "t", "prompt": "", "hooks": []});
    let mut nulls = bare.clone();
    nulls["effort"] = Value::Null;
    nulls["output_schema"] = Value::Null;
    assert_eq!(turns::<TurnStartParams>(nulls), Ok(bare));
}

/// An account's `env` may hold secrets, which are never logged.
#[test]
fn an_account_is_printed_without_its_secrets() {
    let agent: Agent = serde_json::from_value(agent()).unwrap();
    let said = format!("{agent:?}");
    assert!(
        said.contains("ACME_KEY") && !said.contains("secret"),
        "{said}"
    );
}

/// The words a type writes, each read back from text and from JSON as itself.
fn words<T>(all: &[T], word: fn(T) -> &'static str) -> Vec<&'static str>
where
    T: Copy + Debug + PartialEq + Serialize + DeserializeOwned + FromStr<Err: Debug>,
{
    for one in all {
        assert_eq!(serde_json::to_value(one).unwrap(), word(*one));
        assert_eq!(
            serde_json::from_value::<T>(json!(word(*one))).unwrap(),
            *one
        );
        assert_eq!(word(*one).parse::<T>().unwrap(), *one);
    }
    assert!("unheard of".parse::<T>().is_err());
    assert!(serde_json::from_value::<T>(json!("unheard of")).is_err());
    all.iter().map(|one| word(*one)).collect()
}

/// Every closed set of words is one of the module's, spelled alike.
#[test]
fn the_words_are_the_documents() {
    macro_rules! of {
        ($($type:ident)*) => {[$((words($type::ALL, $type::as_str), stringify!($type))),*]};
    }
    let typed: BTreeMap<Vec<&str>, &str> = of![
        ErrorKind Trouble Refusal Format Seam Ways FenceBackend Strictness HarnessAt Preset Access
        HookKind Counting Billing EventKind Sigil How HolderKind Limit Side Whose Category Predicted
        HarnessRan Starts Whither Reach Written
    ]
    .into_iter()
    .collect();
    let mut used = BTreeSet::new();
    for (at, (schema, _)) in seen() {
        if let Some(said) = schema.get("enum").and_then(Value::as_array) {
            let said: Vec<&str> = said.iter().map(|one| one.as_str().unwrap()).collect();
            let name = typed.get(&said);
            used.insert(*name.unwrap_or_else(|| panic!("{at} has no type: {said:?}")));
        }
    }
    assert_eq!(used, typed.values().copied().collect());
}

#[test]
fn every_error_is_as_the_document_has_it() {
    let errors = DOCUMENT["components"]["errors"].as_object().unwrap();
    let known: BTreeSet<&str> = ErrorKind::ALL.iter().map(|kind| kind.as_str()).collect();
    assert_eq!(known, keys(&DOCUMENT["components"]["errors"]));
    for (name, error) in errors {
        let kind = ErrorKind::from_str(name).unwrap();
        assert_eq!(error["code"], kind.code(), "{name}");
        let message = error["message"].as_str().unwrap();
        assert_eq!(&kind.fault(message).to_json(), error);
        assert_eq!(&ErrorData::from(kind).to_fault(message).to_json(), error);
    }
}

/// REQ-HRNDRV-010.
#[test]
fn a_fault_gives_the_kind_the_document_says() {
    let said = DOCUMENT["components"]["schemas"]["ErrorData"]["properties"]["fault"]["description"]
        .as_str()
        .unwrap();
    let gives = said
        .split_once("It gives `kind`: ")
        .unwrap()
        .1
        .split_once(". ")
        .unwrap()
        .0;
    let mut told = BTreeSet::new();
    for one in gives.split("; ") {
        // `missing HarnessMissing, or HarnessNotInstalled where it exited 127` has two kinds.
        let one = one.split(", or ").next().unwrap();
        let (faults, kind) = one.rsplit_once(' ').unwrap();
        for fault in faults.split(", ") {
            let fault: Trouble = fault.parse().unwrap();
            assert_eq!(fault.kind(Some(1)).as_str(), kind);
            assert_eq!(fault.kind(None).as_str(), kind);
            let bare = fault == Trouble::Missing;
            let want = if bare { "HarnessNotInstalled" } else { kind };
            assert_eq!(fault.kind(Some(127)).as_str(), want);
            told.insert(fault.as_str());
        }
    }
    assert_eq!(told, Trouble::ALL.iter().map(|one| one.as_str()).collect());
}

/// REQ-HRNDRV-010, REQ-HRNDRV-015.
#[test]
fn error_data_goes_into_a_fault_and_comes_back() {
    let data = ErrorData {
        fault: Some(Trouble::Throttled),
        returncode: Some(1),
        r#final: Some(true),
        ..ErrorKind::HarnessThrottled.into()
    };
    let fault = data.to_fault("Slow down.");
    assert_eq!(fault.code, 503);
    assert_eq!(fault.message, "Slow down.");
    assert_eq!(fault.kind(), "HarnessThrottled");
    assert_eq!(
        fault.data,
        Some(json!({
            "kind": "HarnessThrottled", "fault": "throttled", "returncode": 1, "final": true,
        }))
    );
    assert_eq!(ErrorData::try_from(&fault).unwrap(), data);

    assert!(ErrorData::try_from(&Fault::new(503, "Bare.")).is_err());
    let other = Fault::of(503, "HarnessThrottled", "More.").with("more", json!(1));
    assert!(ErrorData::try_from(&other).is_err());
}
