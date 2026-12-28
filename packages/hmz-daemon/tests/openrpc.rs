//! `protocol/daemon/openrpc.json` as a document: that it is an OpenRPC one, and that what is read
//! off it of every method, by the daemon and by its clients, is there.
//!
//! The meta-schemas of `tables` are `@open-rpc/meta-schema` 1.14.9 and the
//! `@json-schema-tools/meta-schema` 1.8.3 it refers to for every schema, as published.

use std::collections::{BTreeMap, BTreeSet};

use jsonschema::{Draft, Registry, Validator};
use serde_json::{Value, json};

fn document() -> Value {
    let said = include_str!("../../../protocol/daemon/openrpc.json");
    serde_json::from_str(said).unwrap()
}

fn all<'a>(document: &'a Value, group: &str) -> &'a Vec<Value> {
    document[group].as_array().unwrap()
}

fn name(one: &Value) -> &str {
    one["name"].as_str().unwrap()
}

/// What a method takes, by name.
fn takes(method: &Value) -> BTreeSet<&str> {
    all(method, "params").iter().map(name).collect()
}

fn meta() -> Validator {
    // Each says its own dialect, which is draft 7 under an `$id` of its own.
    let read = |said: &str| {
        let mut held: Value = serde_json::from_str(said).unwrap();
        held.as_object_mut().unwrap().remove("$schema");
        held
    };
    let schemas = read(include_str!("tables/json-schema-meta-schema.json"));
    let registry = Registry::new()
        .draft(Draft::Draft7)
        .add("https://meta.json-schema.tools", &schemas)
        .unwrap()
        .add("https://meta.json-schema.tools/", &schemas)
        .unwrap()
        .prepare()
        .unwrap();
    let whole = read(include_str!("tables/openrpc-meta-schema.json"));
    let options = jsonschema::options().with_draft(Draft::Draft7);
    options.with_registry(&registry).build(&whole).unwrap()
}

/// openrpc.json: it is by the meta-schema of OpenRPC, which refuses one that is not.
#[test]
fn it_is_an_openrpc_document() {
    let (meta, mut document) = (meta(), document());
    let whys: Vec<String> = meta
        .iter_errors(&document)
        .map(|why| format!("{}: {why}", why.instance_path()))
        .collect();
    assert!(whys.is_empty(), "{whys:#?}");
    document["methods"][0]["params"] = json!([{"schema": {"type": 5}}]);
    assert!(!meta.is_valid(&document));
}

/// openrpc.json: every schema in it is one.
#[test]
fn every_schema_in_it_is_a_schema() {
    let document = document();
    let schemas = document["components"]["schemas"].as_object().unwrap();
    let mut found: Vec<(&str, &Value)> = schemas
        .iter()
        .map(|(name, one)| (name.as_str(), one))
        .collect();
    let told = all(&document, "x-notifications");
    for method in all(&document, "methods").iter().chain(told) {
        let params = all(method, "params").iter().map(|one| &one["schema"]);
        let result = method.get("result").map(|one| &one["schema"]);
        found.extend(params.chain(result).map(|one| (name(method), one)));
    }
    for (of, schema) in found {
        assert!(schema.is_object(), "{of} has no schema");
        if let Err(why) = jsonschema::draft7::meta::validate(schema) {
            panic!("{of}: {}: {why}", why.instance_path());
        }
    }
}

/// openrpc.json, `errors`: every method lists what any call may be answered, and what is said
/// with no answer lists none and has no result.
#[test]
fn every_method_lists_what_any_call_may_be_answered() {
    let document = document();
    let errors = &document["components"]["errors"];
    let every = BTreeSet::from([-32603, -32602, -32600, -32800, 413]);
    for method in all(&document, "methods") {
        let of = name(method);
        if method["x-notification"] == true {
            assert_eq!((method.get("result"), method.get("errors")), (None, None));
            continue;
        }
        assert!(method.get("result").is_some(), "{of} says no result");
        let codes: BTreeSet<i64> = all(method, "errors")
            .iter()
            .map(|one| {
                let named = one["$ref"].as_str().unwrap().rsplit('/').next().unwrap();
                errors[named]["code"].as_i64().unwrap()
            })
            .collect();
        assert!(codes.is_superset(&every), "{of} lists only {codes:?}");
        // A session is let in or not before it calls anything.
        assert!(!codes.contains(&401), "{of}");
    }
}

/// Every `$ref` under a value.
fn refs<'a>(held: &'a Value, found: &mut BTreeSet<&'a str>) {
    match held {
        Value::Object(all) => {
            found.extend(all.get("$ref").and_then(Value::as_str));
            all.values().for_each(|one| refs(one, found));
        }
        Value::Array(all) => all.iter().for_each(|one| refs(one, found)),
        _ => {}
    }
}

/// openrpc.json: every reference in it leads to something of it.
#[test]
fn every_reference_in_it_leads_somewhere() {
    let document = document();
    let mut found = BTreeSet::new();
    refs(&document, &mut found);
    assert!(found.len() > 50, "{found:?}");
    for one in found {
        let at = one.strip_prefix('#');
        let at = at.unwrap_or_else(|| panic!("{one} leads out of the document"));
        assert!(document.pointer(at).is_some(), "{one} leads nowhere");
    }
}

/// openrpc.json: each method is called by name and is the only one of its name, a notification
/// among them.
#[test]
fn every_method_is_called_by_name_and_named_once() {
    let document = document();
    let methods = all(&document, "methods");
    let mut times = BTreeMap::new();
    for one in methods.iter().chain(all(&document, "x-notifications")) {
        *times.entry(name(one)).or_insert(0) += 1;
    }
    times.retain(|_, times| *times > 1);
    assert!(times.is_empty(), "{times:?}");
    for method in methods {
        assert_eq!(method["paramStructure"], "by-name", "{}", name(method));
    }
}

/// openrpc.json, `x-hmz-reach` and `x-hmz-writes`; REQ-DAEMON-003: every method says what a call
/// of it reaches, by parameters it has, and whether it writes; and what takes an `idem` does. One
/// that left the first out would be out of nobody's reach, and one that left the second out
/// carried out twice under one key.
#[test]
fn every_method_says_its_reach_and_whether_it_writes() {
    let document = document();
    for method in all(&document, "methods") {
        let of = name(method);
        let takes = takes(method);
        let reach = method["x-hmz-reach"].as_object();
        let reach = reach.unwrap_or_else(|| panic!("{of} says no reach"));
        let scope = reach["scope"].as_str().unwrap();
        let scopes = ["any", "daemon", "workspace", "epic", "never"];
        assert!(scopes.contains(&scope), "{of}: {scope}");
        for (what, by) in reach.iter().filter(|one| one.0 != "scope") {
            let known = ["workspace", "slot", "epic", "sub"];
            assert!(known.contains(&what.as_str()), "{of}: {what}");
            assert!(takes.contains(by.as_str().unwrap()), "{of} takes no {by}");
        }
        let writes = method["x-hmz-writes"].as_bool();
        let writes = writes.unwrap_or_else(|| panic!("{of} says not whether it writes"));
        assert!(writes || !takes.contains("idem"), "{of} takes an idem");
        let read = &hmz_daemon::rpc::catalog().methods;
        if method["x-notification"] != true {
            assert_eq!(read[of].writes, writes, "{of}");
            assert_eq!(read[of].reach_scope, scope, "{of}");
        }
    }
}

/// openrpc.json, `slot`: one that may be of a chat and of an exec may be of Ai-chan between them,
/// and of the workspace alone.
#[test]
fn a_slot_of_any_host_may_be_one_of_ai_chan() {
    let document = document();
    let mut found = 0;
    for method in all(&document, "methods") {
        let params = all(method, "params").iter();
        for param in params.filter(|one| name(one) == "slot") {
            let mut schema = &param["schema"];
            if let Some(at) = schema["$ref"].as_str() {
                schema = document.pointer(&at[1..]).unwrap();
            }
            let schema = jsonschema::draft7::new(schema).unwrap();
            let takes = |slot: &str| schema.is_valid(&json!(slot));
            if takes("chat:01") && takes("exec:01") {
                found += 1;
                assert!(takes("ai:01") && takes(""), "{}", name(method));
            }
        }
    }
    assert!(found > 0, "no slot is of any host");
}
