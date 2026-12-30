//! The env-driver messages against `protocol/envdriver/openrpc.json`: every sample is valid
//! there, is read, and is written again as it was.
//!
//! Beside the samples, every member the document declares is left out, made each other type and
//! joined by a stranger, and a type has to take just what its schema does.
//!
//! - `REQ-ENVDRV-003`, `INV-ENVDRV-002`: `machine` and its legacy spelling
//! - `REQ-ENVDRV-010`: error kinds and their codes

use std::collections::BTreeSet;
use std::fmt::Debug;
use std::sync::LazyLock;

use hmz_daemon::wire::env::{self, *};
use proptest::prelude::*;
use serde::{Serialize, de::DeserializeOwned};
use serde_json::{Value, json};

/// The schemas a type of the module, or a type of the same shape, is written for.
const SCHEMAS: [&str; 15] = [
    "ErrorKind",
    "ErrorData",
    "Nothing",
    "Owner",
    "Plugin",
    "DriverInfo",
    "ConfigSchema",
    "Hints",
    "Config",
    "Resources",
    "Given",
    "OpenRequest",
    "Sandbox",
    "Check",
    // Within Check in the document, and there without a name.
    "Check/properties/details",
];

/// Schemas with no type, each with why. There are none.
const UNTYPED: [(&str, &str); 0] = [];

const METHODS: [&str; 11] = [
    method::DRIVER_HELLO,
    method::DRIVER_PREPARE,
    method::DRIVER_INFO,
    method::ENV_VALIDATE,
    method::ENV_OPEN,
    method::ENV_CLOSE,
    method::ENV_CHECK,
    method::ENV_SWEEP,
    method::ENV_DISCOVER,
    method::ENV_ADDRESS,
    method::ENV_UNFENCED,
];

const NOTIFICATIONS: [&str; 2] = [method::RPC_CANCEL, method::ENV_PROGRESS];

static DOCUMENT: LazyLock<Value> = LazyLock::new(|| {
    let path = concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/../../protocol/envdriver/openrpc.json"
    );
    serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap()
});

/// One schema of the document, its components beside it for its references.
fn rooted(mut schema: Value) -> Value {
    schema["components"] = DOCUMENT["components"].clone();
    schema
}

fn schema(name: &str) -> Value {
    let pointer = format!("/components/schemas/{name}");
    assert!(DOCUMENT.pointer(&pointer).is_some(), "no schema {name}");
    rooted(json!({ "$ref": format!("#{pointer}") }))
}

/// The method or notification of a name.
fn called(name: &str) -> &'static Value {
    ["methods", "x-notifications"]
        .iter()
        .flat_map(|part| DOCUMENT[part].as_array().unwrap())
        .find(|one| one["name"] == name)
        .unwrap_or_else(|| panic!("no method {name}"))
}

/// The object a method's by-name parameters make up.
fn params(name: &str) -> Value {
    let mut properties = json!({});
    let mut required = Vec::new();
    for one in called(name)["params"].as_array().unwrap() {
        let param = one["name"].as_str().unwrap();
        properties[param] = one["schema"].clone();
        if one["required"] == true {
            required.push(param);
        }
    }
    rooted(json!({
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": false,
    }))
}

fn result(name: &str) -> Value {
    rooted(called(name)["result"]["schema"].clone())
}

fn valid(schema: &Value, said: &Value) -> bool {
    jsonschema::validator_for(schema).unwrap().is_valid(said)
}

fn read<T: DeserializeOwned>(said: &Value) -> Result<T, serde_json::Error> {
    // Through text and through a value, as serde reads some shapes differently from each.
    let text = serde_json::from_str::<T>(&said.to_string());
    let value = serde_json::from_value::<T>(said.clone());
    assert_eq!(text.is_ok(), value.is_ok(), "{said}: read only one way");
    value
}

/// Samples the schema allows, which come back from `T` as they were.
fn same<T: DeserializeOwned + Serialize + PartialEq + Debug>(
    schema: &Value,
    samples: impl IntoIterator<Item = Value>,
) {
    for sample in samples {
        assert!(valid(schema, &sample), "not in the contract: {sample}");
        let one: T = read(&sample).unwrap_or_else(|why| panic!("{sample}: {why}"));
        let again = serde_json::to_value(&one).unwrap();
        assert_eq!(again, sample);
        assert!(valid(schema, &again));
        assert_eq!(read::<T>(&again).unwrap(), one);
    }
}

/// Samples neither the schema nor `T` takes.
fn refused<T: DeserializeOwned + Debug>(schema: &Value, samples: impl IntoIterator<Item = Value>) {
    for sample in samples {
        assert!(!valid(schema, &sample), "in the contract: {sample}");
        assert!(read::<T>(&sample).is_err(), "read: {sample}");
    }
}

/// Everything a value may be put to in place of one that is right.
fn others() -> Vec<Value> {
    vec![
        Value::Null,
        json!(true),
        json!(-1),
        json!(0),
        json!(1),
        json!(2.0),
        json!(0.5),
        json!(""),
        json!("0"),
        json!("1"),
        json!("2"),
        json!("-a"),
        json!("a_b"),
        json!("a1-"),
        json!("/"),
        json!("~"),
        json!("~me"),
        json!("/a:b"),
        json!("/a\nb"),
        json!([]),
        json!([null]),
        json!(["/a"]),
        json!(["~/a", "a"]),
        json!(["ptrace", "ptrace"]),
        json!(["exec", "exec"]),
        json!({}),
        json!({"name": 1}),
        json!({"1": null}),
        json!({"object": null}),
        json!({"stranger": {}}),
    ]
}

/// Every value one change away from `said`: a part of it left out, replaced, or added to.
fn changed(said: &Value) -> Vec<Value> {
    let mut all = others();
    match said {
        Value::Object(members) => {
            // What serde takes for a struct of its own accord.
            all.push(members.values().cloned().collect());
            let mut more = members.clone();
            more.insert("stranger".into(), json!(1));
            all.push(Value::Object(more));
            for (key, held) in members {
                let mut less = members.clone();
                less.remove(key);
                all.push(Value::Object(less));
                for other in changed(held) {
                    let mut one = members.clone();
                    one[key] = other;
                    all.push(Value::Object(one));
                }
            }
        }
        Value::Array(items) => {
            for (at, held) in items.iter().enumerate() {
                for other in changed(held) {
                    let mut one = items.clone();
                    one[at] = other;
                    all.push(Value::Array(one));
                }
            }
        }
        Value::String(word) => {
            // What serde takes for a variant of its own accord.
            all.push(json!({ word: null }));
            all.push(json!(word.to_uppercase()));
        }
        _ => {}
    }
    all
}

/// What the schema lets by and its words do not: `object` is sent for format 0 alone.
fn ruled_out(one: &Value) -> bool {
    let plugin = one.get("plugin").unwrap_or(one);
    plugin["format"] == "1" && plugin.get("object").is_some()
}

/// That `T` takes a change of `full` where, and only where, the schema does. `full` is to hold
/// every member the schema declares, so that one added to the document fails here.
fn agrees<T: DeserializeOwned + Serialize>(schema: &Value, full: &Value) {
    covers(schema, full, "");
    let contract = jsonschema::validator_for(schema).unwrap();
    assert!(contract.is_valid(full), "not in the contract: {full}");
    for one in changed(full) {
        match (contract.is_valid(&one), read::<T>(&one)) {
            (true, Ok(taken)) => {
                let again = serde_json::to_value(&taken).unwrap();
                assert!(contract.is_valid(&again), "{one} is written {again}");
            }
            (true, Err(_)) if ruled_out(&one) => {}
            (true, Err(why)) => panic!("in the contract, but not read: {one}: {why}"),
            (false, Ok(_)) => panic!("not in the contract, but read: {one}"),
            (false, Err(_)) => {}
        }
    }
}

/// That `full` has every member and every word that `schema` declares.
fn covers(schema: &Value, full: &Value, at: &str) {
    let mut schema = schema;
    while let Some(to) = schema.get("$ref") {
        let pointer = to.as_str().unwrap().strip_prefix('#').unwrap();
        schema = DOCUMENT.pointer(pointer).unwrap();
    }
    for one in schema["oneOf"].as_array().into_iter().flatten() {
        if one["type"] != "null" {
            covers(one, full, at);
        }
    }
    for (name, member) in schema["properties"].as_object().into_iter().flatten() {
        let deprecated = member["deprecated"] == true;
        match full.get(name) {
            Some(held) => covers(member, held, &format!("{at}/{name}")),
            None => assert!(deprecated, "no sample of {at}/{name}"),
        }
    }
    if let Some(words) = schema["items"]["enum"].as_array() {
        let held = full.as_array().unwrap();
        assert!(
            words.iter().all(|word| held.contains(word)),
            "{at}: {words:?}"
        );
    }
    if let Some(items) = full.as_array().filter(|_| schema["items"].is_object()) {
        assert!(!items.is_empty(), "no sample in {at}");
        for item in items {
            covers(&schema["items"], item, at);
        }
    }
}

fn names(at: &Value) -> BTreeSet<&str> {
    let names = at.as_array().unwrap().iter();
    names.map(|one| one["name"].as_str().unwrap()).collect()
}

fn config() -> Value {
    json!({"name": "box", "image": "ubuntu:24.04", "gpus": ["0", "1"], "env": {"A": null}})
}

fn request() -> Value {
    json!({
        "name": "run-1-coder",
        "machine": "gpu-box",
        "role": "coder",
        "workdir": "~/work",
        "cpu_count": 0,
        "memory": 8_589_934_592_u64,
        "gpu_count": 1,
        "gpu_memory": 0,
        "image": "",
        "needs": ["ptrace"],
        "labels": {"humanize.pid": "4242"},
    })
}

fn sandbox() -> Value {
    json!({
        "handle": "c0ffee",
        "target": "docker://c0ffee",
        "workdir": "/work",
        "resources": {"cpu_count": 4, "memory": 1024, "gpu_count": 0, "gpu_memory": 0},
        "managed": true,
        "mirrored": false,
        "path": ["~", "~/bin", "/opt/bin"],
    })
}

fn bare_sandbox() -> Value {
    json!({"handle": "", "target": "local", "workdir": "~"})
}

fn hints() -> Value {
    json!({
        "label": "API key",
        "order": -1,
        "secret": true,
        "file": false,
        "textarea": false,
        "advanced": true,
        "readOnly": false,
        "type": "string",
        "default": null,
    })
}

fn config_schema() -> Value {
    json!({
        "type": "object",
        "properties": {"zone": hints(), "api": {}, "name": {"readOnly": true}},
        "required": ["name"],
        "$defs": {"A": {"type": "string"}},
        "additionalProperties": false,
    })
}

fn plugin() -> Value {
    json!({"id": "docker", "root": "/opt/docker", "format": "0", "object": "hmz.x:Docker"})
}

fn owner() -> Value {
    json!({"pid": 4242, "started": "2026-12-25T08:00:00Z", "run": "r1"})
}

fn amounts() -> Value {
    json!({"cpu_count": 1, "memory": u64::MAX, "gpu_count": 0, "gpu_memory": 0})
}

fn info() -> Value {
    json!({
        "id": "docker",
        "config_schema": config_schema(),
        "capabilities": ["sweep", "discover", "address", "unfenced", "exec"],
    })
}

fn details() -> Value {
    json!({
        "version": "29.1",
        "short": ["1 GPU"],
        "gpus": ["0", "1"],
        "usable": ["0"],
        "runtimes": ["runc", "kata"],
        "nodes": ["n1"],
        "home": "/root",
    })
}

fn checked() -> Value {
    json!({"ok": true, "message": "", "resources": amounts(), "details": details()})
}

#[test]
fn schemas_and_types_agree() {
    agrees::<ErrorKind>(&schema("ErrorKind"), &json!("EnvError"));
    agrees::<ErrorData>(&schema("ErrorData"), &json!({"kind": "EnvError"}));
    agrees::<Nothing>(&schema("Nothing"), &json!({}));
    agrees::<Owner>(&schema("Owner"), &owner());
    agrees::<Plugin>(&schema("Plugin"), &plugin());
    agrees::<DriverInfo>(&schema("DriverInfo"), &info());
    agrees::<ConfigSchema>(&schema("ConfigSchema"), &config_schema());
    agrees::<Hints>(&schema("Hints"), &hints());
    agrees::<Config>(&schema("Config"), &config());
    agrees::<Resources>(&schema("Resources"), &amounts());
    agrees::<Given>(&schema("Given"), &amounts());
    agrees::<OpenRequest>(&schema("OpenRequest"), &request());
    let mut legacy = request();
    legacy["runtime"] = json!("gpu-box");
    agrees::<OpenRequest>(&schema("OpenRequest"), &legacy);
    agrees::<Sandbox>(&schema("Sandbox"), &sandbox());
    agrees::<Check>(&schema("Check"), &checked());
    agrees::<Details>(&schema("Check/properties/details"), &details());
}

#[test]
fn calls_and_types_agree() {
    let nothing = json!({});
    let config = json!({"config": config()});
    let hello = json!({"protocol": "1", "owner": owner(), "plugin": plugin()});
    agrees::<HelloParams>(&params(method::DRIVER_HELLO), &hello);
    agrees::<HelloResult>(&result(method::DRIVER_HELLO), &json!({"protocol": "1"}));
    agrees::<Nothing>(&params(method::DRIVER_PREPARE), &nothing);
    agrees::<Nothing>(&result(method::DRIVER_PREPARE), &nothing);
    agrees::<Nothing>(&params(method::DRIVER_INFO), &nothing);
    agrees::<DriverInfo>(&result(method::DRIVER_INFO), &info());
    agrees::<ValidateParams>(&params(method::ENV_VALIDATE), &config);
    agrees::<Nothing>(&result(method::ENV_VALIDATE), &nothing);
    let open = json!({"config": self::config(), "request": request()});
    agrees::<OpenParams>(&params(method::ENV_OPEN), &open);
    agrees::<Sandbox>(&result(method::ENV_OPEN), &sandbox());
    agrees::<CloseParams>(&params(method::ENV_CLOSE), &json!({"sandbox": sandbox()}));
    agrees::<Nothing>(&result(method::ENV_CLOSE), &nothing);
    agrees::<CheckParams>(&params(method::ENV_CHECK), &config);
    agrees::<Check>(&result(method::ENV_CHECK), &checked());
    agrees::<SweepParams>(&params(method::ENV_SWEEP), &config);
    agrees::<Nothing>(&result(method::ENV_SWEEP), &nothing);
    agrees::<DiscoverParams>(&params(method::ENV_DISCOVER), &json!({"source": "a"}));
    let found = json!({"machines": [self::config()]});
    agrees::<DiscoverResult>(&result(method::ENV_DISCOVER), &found);
    agrees::<AddressParams>(&params(method::ENV_ADDRESS), &json!({"address": "a"}));
    agrees::<Config>(&result(method::ENV_ADDRESS), &self::config());
    agrees::<UnfencedParams>(&params(method::ENV_UNFENCED), &config);
    let unfenced = json!({"unfenced": true});
    agrees::<UnfencedResult>(&result(method::ENV_UNFENCED), &unfenced);
    agrees::<CancelParams>(&params(method::RPC_CANCEL), &json!({"id": 7}));
    let progress = json!({"request_id": 7, "line": "pulling"});
    agrees::<ProgressParams>(&params(method::ENV_PROGRESS), &progress);
}

#[test]
fn everything_the_document_names_is_here() {
    let typed: BTreeSet<&str> = SCHEMAS
        .into_iter()
        .filter(|name| !name.contains('/'))
        .chain(UNTYPED.map(|(name, _)| name))
        .collect();
    let schemas = DOCUMENT["components"]["schemas"].as_object().unwrap();
    assert_eq!(
        schemas.keys().map(String::as_str).collect::<BTreeSet<_>>(),
        typed
    );
    assert_eq!(names(&DOCUMENT["methods"]), BTreeSet::from(METHODS));
    assert_eq!(
        names(&DOCUMENT["x-notifications"]),
        BTreeSet::from(NOTIFICATIONS)
    );
    for hello in [params(method::DRIVER_HELLO), result(method::DRIVER_HELLO)] {
        assert_eq!(hello["properties"]["protocol"]["const"], env::PROTOCOL);
    }
    assert_eq!(serde_json::to_value(Protocol::V1).unwrap(), env::PROTOCOL);
}

/// REQ-ENVDRV-010
#[test]
fn error_kinds_are_the_documents() {
    let kinds: Vec<&str> = ErrorKind::ALL.iter().map(|kind| kind.as_str()).collect();
    assert_eq!(
        json!(kinds),
        DOCUMENT["components"]["schemas"]["ErrorKind"]["enum"]
    );
    let errors = DOCUMENT["components"]["errors"].as_object().unwrap();
    assert_eq!(errors.len(), kinds.len());
    for kind in ErrorKind::ALL {
        let error = &errors[kind.as_str()];
        assert_eq!(error["code"], kind.code());
        let fault = kind.fault(error["message"].as_str().unwrap());
        assert_eq!(&fault.to_json(), error);
        assert_eq!(fault.kind().parse(), Ok(kind));
        assert_eq!(json!(kind), kind.as_str());
        assert_eq!(kind.to_string(), kind.as_str());
        same::<ErrorKind>(&schema("ErrorKind"), [json!(kind)]);
        same::<ErrorData>(&schema("ErrorData"), [error["data"].clone()]);
    }
    assert!("envError".parse::<ErrorKind>().is_err());
    refused::<ErrorKind>(&schema("ErrorKind"), [json!("Conflict"), json!("enverror")]);
    refused::<ErrorData>(
        &schema("ErrorData"),
        [
            json!({}),
            json!({"kind": "Internal"}),
            json!({"kind": "EnvError", "why": ""}),
        ],
    );
}

#[test]
fn owner_and_plugin() {
    let owner = schema("Owner");
    let full = json!({"pid": 4242, "started": "2026-12-25T08:00:00Z", "run": "r1"});
    let least = json!({"pid": 1, "started": "2026-12-25T08:00:00Z"});
    same::<Owner>(&owner, [full, least]);
    refused::<Owner>(
        &owner,
        [
            json!({"pid": 1}),
            json!({"pid": -1, "started": "2026-12-25T08:00:00Z"}),
            json!({"pid": 1, "started": "2026-12-25T08:00:00Z", "run": null}),
            json!({"pid": 1, "started": "2026-12-25T08:00:00Z", "host": "a"}),
        ],
    );

    same::<Plugin>(
        &schema("Plugin"),
        [
            plugin(),
            json!({"id": "e2b", "root": "/opt/e2b", "format": "1"}),
        ],
    );
    refused::<Plugin>(
        &schema("Plugin"),
        [
            json!({"id": "e2b", "root": "/opt/e2b"}),
            json!({"id": "e2b", "root": "/opt/e2b", "format": "0"}),
            json!({"id": "e2b", "root": "/opt/e2b", "format": "2"}),
            json!({"id": "e2b", "root": "/opt/e2b", "format": 1}),
            json!({"id": "e2b", "root": "/opt/e2b", "format": "1", "exec": "x"}),
            json!({"id": "e2b", "root": "/", "format": "0", "object": "a:B", "exec": "x"}),
        ],
    );
}

#[test]
fn driver_info() {
    let info = schema("DriverInfo");
    let full = json!({
        "id": "docker",
        "config_schema": config_schema(),
        "capabilities": ["sweep", "discover", "address", "unfenced", "exec"],
    });
    let bare = json!({"type": "object", "properties": {}});
    let least = json!({"id": "d", "config_schema": bare, "capabilities": []});
    same::<DriverInfo>(&info, [full, least]);
    refused::<DriverInfo>(
        &info,
        [
            json!({"id": "d", "config_schema": bare}),
            json!({"id": "d", "config_schema": bare, "capabilities": ["fly"]}),
            json!({"id": "d", "config_schema": bare, "capabilities": [], "version": "1"}),
        ],
    );

    same::<ConfigSchema>(&schema("ConfigSchema"), [config_schema(), bare]);
    refused::<ConfigSchema>(
        &schema("ConfigSchema"),
        [
            json!({"type": "object"}),
            json!({"type": "array", "properties": {}}),
            json!({"type": "object", "properties": {"a": {"secret": "yes"}}}),
            json!({"type": "object", "properties": {"a": true}}),
        ],
    );

    same::<Hints>(&schema("Hints"), [hints(), json!({})]);
    refused::<Hints>(
        &schema("Hints"),
        [
            json!({"label": null}),
            json!({"order": "1"}),
            json!({"readOnly": 1}),
        ],
    );
}

/// Fields with no `order` are drawn as they are declared.
#[test]
fn fields_keep_their_order() {
    let read: ConfigSchema = read(&config_schema()).unwrap();
    let declared: Vec<&str> = read
        .properties
        .0
        .iter()
        .map(|(name, _)| name.as_str())
        .collect();
    assert_eq!(declared, ["zone", "api", "name"]);
    let again = serde_json::to_value(&read).unwrap();
    let fields: Vec<&String> = again["properties"].as_object().unwrap().keys().collect();
    assert_eq!(fields, declared);
}

#[test]
fn config_and_amounts() {
    same::<Config>(&schema("Config"), [config(), json!({"name": ""})]);
    refused::<Config>(
        &schema("Config"),
        [json!({"image": "a"}), json!({"name": null})],
    );

    let amounts = json!({"cpu_count": 1, "memory": u64::MAX, "gpu_count": 0, "gpu_memory": 0});
    same::<Resources>(&schema("Resources"), [amounts.clone()]);
    refused::<Resources>(
        &schema("Resources"),
        [
            json!({"cpu_count": 1, "memory": 1, "gpu_count": 1}),
            json!({"cpu_count": -1, "memory": 1, "gpu_count": 0, "gpu_memory": 0}),
            json!({"cpu_count": 1, "memory": 1, "gpu_count": 0, "gpu_memory": 0, "tpu": 1}),
        ],
    );
    same::<Given>(
        &schema("Given"),
        [amounts, json!({"gpu_count": 0}), json!({})],
    );
    refused::<Given>(
        &schema("Given"),
        [
            json!({"cpu_count": null}),
            json!({"cpu_count": 0.5}),
            json!({"tpu": 1}),
        ],
    );
}

/// REQ-ENVDRV-003
#[test]
fn open_request() {
    let schema = schema("OpenRequest");
    let least = json!({"name": "a", "machine": "", "role": "", "workdir": "~"});
    same::<OpenRequest>(&schema, [request(), least.clone()]);

    let with = |key: &str, value: Value| {
        let mut one = least.clone();
        one[key] = value;
        one
    };
    let mut neither = least.clone();
    neither.as_object_mut().unwrap().remove("machine");
    refused::<OpenRequest>(
        &schema,
        [
            neither,
            with("needs", json!(["root"])),
            with("placement", json!("a")),
            with("runtime", json!(1)),
            with("memory", json!(null)),
            with("labels", json!({"a": 1})),
        ],
    );
}

/// REQ-ENVDRV-004.
#[test]
fn sandbox_as_it_was() {
    let schema = schema("Sandbox");
    same::<Sandbox>(&schema, [sandbox(), bare_sandbox()]);
    let with = |key: &str, value: Value| {
        let mut one = bare_sandbox();
        one[key] = value;
        one
    };
    refused::<Sandbox>(
        &schema,
        [
            json!({"handle": "", "target": "local"}),
            with("placement_harness", json!("a")),
            with("resources", json!(null)),
            with("resources", json!({"tpu": 1})),
            with("managed", json!("yes")),
        ],
    );

    let bare: Sandbox = read(&bare_sandbox()).unwrap();
    assert!(bare.is_managed() && !bare.is_mirrored());
    let other: Sandbox = read(&with("managed", json!(false))).unwrap();
    assert!(!other.is_managed());
    let other: Sandbox = read(&with("mirrored", json!(true))).unwrap();
    assert!(other.is_mirrored());
}

#[test]
fn check() {
    let schema = schema("Check");
    let amounts = json!({"cpu_count": 1, "memory": 2, "gpu_count": 3, "gpu_memory": 4});
    let details = json!({
        "version": "29.1",
        "short": ["1 GPU"],
        "gpus": ["0", "1"],
        "usable": ["0"],
        "runtimes": ["runc", "kata"],
        "nodes": ["n1"],
        "home": "/root",
    });
    let full = json!({"ok": true, "message": "", "resources": amounts, "details": details});
    same::<Check>(&schema, [full, json!({"ok": false})]);
    let within = self::schema("Check/properties/details");
    same::<Details>(&within, [details, json!({"usable": null}), json!({})]);

    let null = json!({"ok": true, "resources": null});
    assert!(valid(&schema, &null));
    assert_eq!(
        read::<Check>(&null).unwrap(),
        read(&json!({"ok": true})).unwrap()
    );
    let more = json!({"home": "/root", "arch": 64});
    assert!(valid(&within, &more));
    assert_eq!(
        read::<Details>(&more).unwrap(),
        read(&json!({"home": "/root"})).unwrap()
    );

    // Nor does such a one fail the check it is in.
    let more = json!({"ok": true, "details": {"home": "/root", "arch": {"of": [1]}}});
    assert!(valid(&schema, &more));
    assert_eq!(
        read::<Check>(&more).unwrap(),
        read(&json!({"ok": true, "details": {"home": "/root"}})).unwrap()
    );

    refused::<Check>(
        &schema,
        [
            json!({}),
            json!({"ok": true, "message": null}),
            json!({"ok": true, "resources": {}}),
            json!({"ok": true, "details": null}),
            json!({"ok": true, "usable": []}),
        ],
    );
    refused::<Details>(&within, [json!({"gpus": null}), json!({"version": 29})]);
}

#[test]
fn hello() {
    let owner = json!({"pid": 4242, "started": "2026-12-25T08:00:00Z"});
    let least = json!({"id": "e2b", "root": "/opt/e2b", "format": "1"});
    let asked = params(method::DRIVER_HELLO);
    same::<HelloParams>(
        &asked,
        [
            json!({"protocol": "1", "owner": owner, "plugin": plugin()}),
            json!({"protocol": "1", "owner": owner, "plugin": least}),
        ],
    );
    refused::<HelloParams>(
        &asked,
        [
            json!({"protocol": "2", "owner": owner, "plugin": least}),
            json!({"protocol": "1", "owner": owner}),
            json!({"protocol": "1", "owner": owner, "plugin": least, "client": "a"}),
        ],
    );
    let answered = result(method::DRIVER_HELLO);
    same::<HelloResult>(&answered, [json!({"protocol": "1"})]);
    refused::<HelloResult>(
        &answered,
        [
            json!({}),
            json!({"protocol": "2"}),
            json!({"protocol": "1", "id": "a"}),
        ],
    );
}

#[test]
fn calls_of_nothing() {
    same::<Nothing>(&schema("Nothing"), [json!({})]);
    for name in [method::DRIVER_PREPARE, method::DRIVER_INFO] {
        same::<Nothing>(&params(name), [json!({})]);
        refused::<Nothing>(&params(name), [json!({"a": 1})]);
    }
    for name in [
        method::DRIVER_PREPARE,
        method::ENV_VALIDATE,
        method::ENV_CLOSE,
        method::ENV_SWEEP,
    ] {
        same::<Nothing>(&result(name), [json!({})]);
        refused::<Nothing>(&result(name), [json!({"a": 1}), json!(null)]);
    }
}

fn takes_a_config<T: DeserializeOwned + Serialize + PartialEq + Debug>(name: &str) {
    let least = json!({"config": {"name": ""}});
    same::<T>(&params(name), [json!({"config": config()}), least]);
    refused::<T>(
        &params(name),
        [
            json!({}),
            json!({"config": {}}),
            json!({"config": config(), "a": 1}),
        ],
    );
}

#[test]
fn calls_on_a_config() {
    takes_a_config::<ValidateParams>(method::ENV_VALIDATE);
    takes_a_config::<CheckParams>(method::ENV_CHECK);
    takes_a_config::<SweepParams>(method::ENV_SWEEP);
    takes_a_config::<UnfencedParams>(method::ENV_UNFENCED);
    same::<Check>(&result(method::ENV_CHECK), [json!({"ok": true})]);
    let unfenced = result(method::ENV_UNFENCED);
    same::<UnfencedResult>(
        &unfenced,
        [true.into(), false.into(), Value::Null].map(|said| json!({ "unfenced": said })),
    );
    refused::<UnfencedResult>(
        &unfenced,
        [
            json!({}),
            json!({"unfenced": "no"}),
            json!({"unfenced": null, "why": ""}),
        ],
    );
}

#[test]
fn opening_and_closing() {
    let least = json!({
        "config": {"name": ""},
        "request": {"name": "a", "machine": "", "role": "", "workdir": "/"},
    });
    let open = params(method::ENV_OPEN);
    same::<OpenParams>(
        &open,
        [json!({"config": config(), "request": request()}), least],
    );
    refused::<OpenParams>(
        &open,
        [
            json!({"config": config()}),
            json!({"config": config(), "request": request(), "a": 1}),
        ],
    );
    same::<Sandbox>(&result(method::ENV_OPEN), [sandbox(), bare_sandbox()]);
    let close = params(method::ENV_CLOSE);
    same::<CloseParams>(
        &close,
        [
            json!({"sandbox": sandbox()}),
            json!({"sandbox": bare_sandbox()}),
        ],
    );
    refused::<CloseParams>(&close, [json!({}), json!({"sandbox": sandbox(), "a": 1})]);
}

#[test]
fn finding_machines() {
    let discover = params(method::ENV_DISCOVER);
    same::<DiscoverParams>(&discover, [json!({"source": "~/.ssh/config"}), json!({})]);
    refused::<DiscoverParams>(&discover, [json!({"source": null}), json!({"path": ""})]);
    let found = result(method::ENV_DISCOVER);
    same::<DiscoverResult>(
        &found,
        [
            json!({"machines": [config(), {"name": "b"}]}),
            json!({"machines": []}),
        ],
    );
    refused::<DiscoverResult>(
        &found,
        [
            json!({}),
            json!({"machines": [{}]}),
            json!({"machines": [], "more": 1}),
        ],
    );
    let address = params(method::ENV_ADDRESS);
    same::<AddressParams>(&address, [json!({"address": "me@host:22"})]);
    refused::<AddressParams>(&address, [json!({}), json!({"address": "a", "b": 1})]);
    same::<Config>(
        &result(method::ENV_ADDRESS),
        [json!({"name": "", "host": "h"})],
    );
    let bare = json!({"type": "object", "properties": {}});
    same::<DriverInfo>(
        &result(method::DRIVER_INFO),
        [json!({"id": "d", "config_schema": bare, "capabilities": ["exec"]})],
    );
}

#[test]
fn notifications() {
    let cancel = params(method::RPC_CANCEL);
    same::<CancelParams>(&cancel, [json!({"id": 7}), json!({"id": "a7"})]);
    refused::<CancelParams>(
        &cancel,
        [
            json!({}),
            json!({"id": null}),
            json!({"id": 1.5}),
            json!({"id": 1, "why": ""}),
        ],
    );
    let progress = params(method::ENV_PROGRESS);
    same::<ProgressParams>(
        &progress,
        [
            json!({"request_id": 7, "line": "pulling"}),
            json!({"request_id": "a", "line": ""}),
        ],
    );
    refused::<ProgressParams>(
        &progress,
        [
            json!({"request_id": 7}),
            json!({"request_id": true, "line": ""}),
            json!({"request_id": 7, "line": "", "at": 1}),
        ],
    );
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(200))]

    /// INV-ENVDRV-002: whichever spelling a request comes in, it is written with `machine`, and
    /// that reads and writes the same again.
    #[test]
    fn a_machine_is_written_as_one(
        machine in prop::option::of(".{0,12}"),
        runtime in ".{0,12}",
        cpu_count in prop::option::of(any::<u64>()),
        labels in prop::option::of(prop::collection::btree_map(".{0,6}", ".{0,6}", 0..4)),
    ) {
        let mut said = json!({"name": "a", "runtime": runtime, "role": "", "workdir": "/"});
        if let Some(machine) = &machine {
            said["machine"] = json!(machine);
        }
        if let Some(count) = cpu_count {
            said["cpu_count"] = json!(count);
        }
        if let Some(labels) = labels {
            said["labels"] = json!(labels);
        }
        let read: OpenRequest = read(&said).unwrap();
        let written = serde_json::to_value(&read).unwrap();
        said.as_object_mut().unwrap().remove("runtime");
        said["machine"] = json!(machine.unwrap_or(runtime));
        prop_assert_eq!(&written, &said);
        prop_assert_eq!(serde_json::from_value::<OpenRequest>(written).unwrap(), read);
    }
}
