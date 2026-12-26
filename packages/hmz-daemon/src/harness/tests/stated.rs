//! Every call of the daemon to a harness driver, held to what the document of drivers says of it.

use std::collections::HashMap;
use std::sync::LazyLock;

use jsonschema::Validator;
use serde_json::{Map, Value, json};

/// What the parameters of each call are.
static CALLS: LazyLock<HashMap<String, Validator>> = LazyLock::new(|| {
    let said = include_str!("../../../../../protocol/harnessdriver/openrpc.json");
    let said: Value = serde_json::from_str(said).unwrap();
    let methods = said["methods"].as_array().unwrap().iter();
    let read = |one: &Value| {
        let params = one["params"].as_array().unwrap();
        let name = |one: &Value| one["name"].as_str().unwrap().to_owned();
        let of = params.iter().map(|one| (name(one), one["schema"].clone()));
        let required = params.iter().filter(|one| one["required"] == true);
        let whole = json!({
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "components": {"schemas": said["components"]["schemas"]},
            "type": "object",
            "additionalProperties": false,
            "properties": of.collect::<Map<_, _>>(),
            "required": required.map(name).collect::<Vec<_>>(),
        });
        (name(one), jsonschema::validator_for(&whole).unwrap())
    };
    methods.map(read).collect()
});

/// Fails where a call says what its document does not. One that names a long value by reference
/// says the value elsewhere, and is not read for it.
pub fn holds(call: &Value) {
    let Some(method) = call["method"].as_str().filter(|one| *one != "rpc.cancel") else {
        return;
    };
    let stated = CALLS.get(method);
    let stated = stated.unwrap_or_else(|| panic!("{method} is no call of a driver"));
    let nothing = json!({});
    let params = call.get("params").unwrap_or(&nothing);
    let named = |why: &jsonschema::ValidationError<'_>| why.instance().get("$blob").is_some();
    let whys = stated.iter_errors(params).filter(|why| !named(why));
    let whys: Vec<_> = whys
        .map(|why| format!("{}: {why}", why.instance_path()))
        .collect();
    assert!(whys.is_empty(), "{method}: {whys:#?}\n{params}");
}
