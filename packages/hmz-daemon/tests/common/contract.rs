//! `protocol/daemon/openrpc.json`, which everything the daemon says is held to.

use std::collections::HashMap;
use std::sync::{Arc, LazyLock, Mutex};

use jsonschema::Validator;
use serde_json::{Value, json};

static CONTRACT: LazyLock<Value> = LazyLock::new(|| {
    let said = include_str!("../../../../protocol/daemon/openrpc.json");
    serde_json::from_str(said).unwrap()
});

/// A schema of the contract, compiled once with the components it refers to.
fn compiled(name: &str, schema: impl FnOnce() -> Value) -> Arc<Validator> {
    static KEPT: LazyLock<Mutex<HashMap<String, Arc<Validator>>>> = LazyLock::new(Mutex::default);
    if let Some(kept) = KEPT.lock().unwrap().get(name) {
        return kept.clone();
    }
    let whole = json!({
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "components": {"schemas": CONTRACT["components"]["schemas"]},
        "allOf": [schema()],
    });
    let made = Arc::new(jsonschema::validator_for(&whole).unwrap());
    KEPT.lock().unwrap().insert(name.to_owned(), made.clone());
    made
}

fn method<'a>(group: &str, name: &str) -> Option<&'a Value> {
    let mut all = CONTRACT[group].as_array().unwrap().iter();
    all.find(|one| one["name"] == name)
}

fn holds(schema: &Validator, said: &Value, what: &str) {
    let whys: Vec<String> = schema
        .iter_errors(said)
        .map(|why| format!("{}: {why}", why.instance_path()))
        .collect();
    assert!(
        whys.is_empty(),
        "{what} breaks the contract: {whys:#?}\n{said}"
    );
}

/// Holds the answer of a call to what its method states: its result, or one of its errors.
pub fn answered(name: &str, answer: &Value) {
    let Some(method) = method("methods", name) else {
        return;
    };
    if let Some(result) = answer.get("result") {
        let schema = compiled(name, || method["result"]["schema"].clone());
        return holds(&schema, result, &format!("the result of {name}"));
    }
    let code = &answer["error"]["code"];
    let errors = &CONTRACT["components"]["errors"];
    let mut stated = method["errors"]
        .as_array()
        .into_iter()
        .flatten()
        .map(|one| {
            let named = one["$ref"].as_str().and_then(|one| one.rsplit('/').next());
            named.map_or(&one["code"], |named| &errors[named]["code"])
        });
    // What is not implemented yet says so with the code of any failure nobody foresaw, and any
    // write is refused a key another method was given.
    let mut params = method["params"].as_array().into_iter().flatten();
    let keyed = params.any(|one| one["name"] == "idem");
    assert!(
        *code == json!(-32603) || keyed && *code == json!(409) || stated.any(|one| one == code),
        "{name} states no error {code}: {answer}"
    );
}

/// Holds a `settings.toml` the daemon wrote to its schema.
pub fn kept(at: &std::path::Path) {
    static SCHEMA: LazyLock<Validator> = LazyLock::new(|| {
        let said = include_str!("../../../../protocol/daemon/schemas/settings.schema.json");
        jsonschema::validator_for(&serde_json::from_str(said).unwrap()).unwrap()
    });
    let held = hmz_daemon::store::settings::read_settings_json(at).unwrap();
    holds(&SCHEMA, &held, "settings.toml");
}

/// Holds a notification to what it states.
pub fn told(said: &Value) {
    let name = said["method"].as_str().unwrap();
    let stated = method("x-notifications", name);
    let stated = stated.unwrap_or_else(|| panic!("{name} is no notification of the contract"));
    let schema = compiled(name, || {
        let params = stated["params"].as_array().unwrap();
        let named = |one: &Value| one["name"].as_str().unwrap().to_owned();
        let of = params.iter().map(|one| (named(one), one["schema"].clone()));
        let required = params
            .iter()
            .filter(|one| one["required"] == true)
            .map(named);
        json!({
            "type": "object", "additionalProperties": false,
            "properties": of.collect::<serde_json::Map<_, _>>(),
            "required": required.collect::<Vec<_>>(),
        })
    });
    holds(&schema, &said["params"], name);
}
