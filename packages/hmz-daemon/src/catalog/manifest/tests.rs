use proptest::prelude::*;
use serde_json::Value as Json;

use super::*;

fn table(text: &str) -> Vec<Json> {
    serde_json::from_str(text).expect("a table of cases")
}

/// What Python said of a format, and of an env mixin, which are not all there are.
fn since(said: &str) -> String {
    said.replace("should be '0'", "should be '0' or '1'")
        .replace(
            "\"0\" -- format = \"0\" -- not 1",
            "\"1\" -- format = \"1\" -- not 1",
        )
        .replace(
            "is not an env mixin: [a-z][a-z0-9_-]*",
            "is not an env mixin: one of cpu, memory, gpu, image",
        )
}

/// What of a manifest read here Python's own said as well, as its table writes it.
fn as_said(one: &Manifest) -> Json {
    match one {
        Manifest::Ref(one) if one.of == "flow" => json!({"ref": {"of": one.of, "id": one.id}}),
        Manifest::Ref(one) => json!({"ref": {"of": one.of, "url": one.url}}),
        Manifest::Flowverse(one) => json!({
            "name": one.name, "description": one.description, "url": one.url, "flows": one.flows,
        }),
        Manifest::Package(one) if one.kind == "flow" => {
            let entries = one.entries.as_object().unwrap().iter().map(|(key, one)| {
                let text = |name: &str| one.get(name).cloned().unwrap_or(json!(""));
                let entry = json!({
                    "function": one["function"], "name": text("name"),
                    "description": text("description"),
                });
                (key.clone(), entry)
            });
            // A flow is known by where it is: its hmz.toml names no id and no place of its own.
            json!({
                "name": one.name, "description": one.description,
                "entries": Json::Object(entries.collect()),
            })
        }
        Manifest::Package(one) => {
            let mut said = json!({
                "id": one.id, "name": one.name, "description": one.description, "url": one.url,
                "dependencies": one.dependencies, "requires-python": one.requires_python,
                "driver": {"object": one.object()},
            });
            let driver = &mut said["driver"];
            if one.kind == "env-driver" {
                driver["env-mixins"] = json!(one.words("env-mixins").unwrap_or_default());
                driver["pool"] = json!(one.pool());
                driver["here-default"] = json!(one.here_default());
                driver["address"] = one.driver.get("address").cloned().unwrap_or(Json::Null);
            } else {
                driver["aliases"] = json!(one.words("aliases").unwrap_or_default());
                driver["agent-mixins"] = json!(one.words("agent-mixins").unwrap_or_default());
                driver["reflective"] = json!(one.reflective());
                driver["environment"] = json!(one.environment());
                driver["order"] = json!(one.order());
            }
            said
        }
    }
}

/// REQ-FLOW-012.
#[test]
fn manifests_read_as_they_did() {
    let all = table(include_str!("../../../tests/tables/manifests.json"));
    for case in &all {
        let text = case["text"].as_str().unwrap();
        match (loads(text), case["error"].as_str()) {
            (Err(why), Some(was)) => assert_eq!(why, since(was), "{text}"),
            (Ok(one), None) => {
                let said = as_said(&one);
                for (key, value) in said.as_object().unwrap() {
                    assert_eq!(value, &case["said"][key], "{key} of {text}");
                }
            }
            (now, was) => panic!("{text}\nwas {was:?}\nis {now:?}"),
        }
    }
    assert!(all.len() > 300);
}

fn refused(text: &str, why: &str) {
    let said = loads(text).unwrap_err();
    assert!(said.contains(why), "{text}\n{said}");
}

#[test]
fn a_program_says_what_starts_it() {
    let head = "format = \"1\"\ntype = \"env-driver\"\nid = \"x\"\nname = \"X\"\n";
    let whole = format!(
        "{head}[exec]\ncommand = [\"run\", \"-v\"]\nexec-command = [\"in\"]\nsetup = [\"make\"]\n"
    );
    let Ok(Manifest::Package(one)) = loads(&whole) else {
        panic!("{:?}", loads(&whole));
    };
    let exec = one.exec.unwrap();
    assert_eq!(exec.command, ["run", "-v"]);
    assert_eq!(exec.exec_command.unwrap(), ["in"]);
    assert_eq!(exec.setup.unwrap(), ["make"]);
    refused(head, "exec: Field required");
    refused(
        &format!("{head}exec = {{}}"),
        "exec.command: Field required",
    );
    refused(&format!("{head}exec.command = []"), "exec.command: ");
    refused(&format!("{head}exec.command = [\"\"]"), "exec.command.0: ");
    refused(
        &format!("{whole}cwd = 1"),
        "exec.cwd: Extra inputs are not permitted",
    );
    refused(
        &format!("{whole}[driver]\nobject = \"a:b\""),
        "driver.object: Extra inputs are not permitted",
    );
    let harness = whole.replace("env-driver", "harness-driver");
    refused(&harness, "exec.exec-command: Extra inputs");
    let flow = "format = \"1\"\ntype = \"flow\"\nexec.command = [\"run\"]";
    let Ok(Manifest::Package(one)) = loads(flow) else {
        panic!("{:?}", loads(flow));
    };
    assert_eq!((one.name.as_str(), &one.entries), ("", &json!({})));
}

#[test]
fn what_is_no_toml_says_where() {
    let why = loads("format = \"0\"\ntype = flow\n").unwrap_err();
    assert!(why.starts_with("hmz.toml is not TOML: "), "{why}");
    assert!(why.ends_with("(at line 2, column 8)"), "{why}");
}

#[test]
fn a_ref_is_followed_once_and_to_what_it_says() {
    let one = |text: &str| loads(text).unwrap();
    let flow =
        "format = \"0\"\ntype = \"flow\"\nid = \"x\"\nname = \"x\"\nentries.a.function = \"a:b\"";
    one(flow).followed("flow", "x").unwrap();
    let why = one(flow).followed("env-driver", "x").unwrap_err();
    assert_eq!(why, "x is a flow, not the env-driver its ref says");
    let ref_ = "format = \"1\"\ntype = \"ref\"\nref = {of = \"flow\", id = \"git.example/x/y\"}";
    let why = one(ref_).followed("flow", "x").unwrap_err();
    assert_eq!(
        why,
        "x is a ref to a flow itself; a ref is followed once, never on to another"
    );
}

/// The schemas of `protocol/` that say what a manifest holds.
fn schema(kind: &str) -> jsonschema::Validator {
    let text = match kind {
        "flow" => include_str!("../../../../../protocol/flow/schemas/flow.schema.json"),
        "ref" => include_str!("../../../../../protocol/flow/schemas/ref.schema.json"),
        "env-driver" => {
            include_str!("../../../../../protocol/envdriver/schemas/env-driver.schema.json")
        }
        _ => {
            include_str!("../../../../../protocol/harnessdriver/schemas/harness-driver.schema.json")
        }
    };
    jsonschema::validator_for(&serde_json::from_str(text).unwrap()).unwrap()
}

/// A value a key may be given: most often one it takes.
fn value() -> impl Strategy<Value = Json> {
    prop_oneof![
        6 => prop::sample::select(vec![
            json!("0"), json!("1"), json!("x"), json!("a:b"), json!("a.b:c.d"), json!("none"),
            json!(true), json!(false), json!(3), json!(-1), json!(""),
        ]),
        6 => prop::sample::select(vec![
            json!([]), json!(["run"]), json!([""]), json!(["cpu", "gpu"]), json!(["cpu", "cpu"]),
            json!(["fork"]), json!(["mcp"]), json!(["cli", "mcp"]), json!(["y", "z"]), json!([1]),
        ]),
    ]
}

/// A table with some of these keys, each given what `fits` says or something else.
fn some(fits: &'static [(&'static str, &'static str)]) -> impl Strategy<Value = Json> {
    let keys = prop::collection::vec((any::<prop::sample::Index>(), value()), 0..3);
    let left = prop::collection::vec(prop::bool::weighted(0.7), fits.len());
    (keys, left).prop_map(move |(changed, left)| {
        let mut held = serde_json::Map::new();
        for ((key, fit), left) in fits.iter().zip(left) {
            if left {
                held.insert((*key).into(), serde_json::from_str(fit).unwrap());
            }
        }
        for (at, value) in changed {
            held.insert(at.get(fits).0.into(), value);
        }
        Json::Object(held)
    })
}

const TOP: &[(&str, &str)] = &[
    ("format", "\"0\""),
    ("name", "\"n\""),
    ("id", "\"x\""),
    ("description", "\"about\""),
    ("later", "1"),
];
const EXEC: &[(&str, &str)] = &[
    ("command", "[\"run\"]"),
    ("exec-command", "[\"in\"]"),
    ("setup", "[\"make\"]"),
];
const DRIVER: &[(&str, &str)] = &[
    ("object", "\"a:b\""),
    ("env-mixins", "[\"cpu\"]"),
    ("pool", "\"none\""),
    ("here-default", "true"),
    ("aliases", "[\"y\"]"),
    ("agent-mixins", "[\"fork\"]"),
    ("reflective", "[\"mcp\"]"),
    ("environment", "true"),
    ("order", "3"),
];

/// What a flow may say it depends on, and what it may not.
fn depends() -> impl Strategy<Value = Json> {
    let dependencies = prop::sample::select(vec![
        json!(["httpx>=0.28", "dep @ git+https://example.com/dep@v1"]),
        json!(["dep@https://example.com/dep-1-py3-none-any.whl"]),
        json!(["--index-url=https://example.com"]),
        json!(["./dep"]),
        json!(["dep @ file:///srv/dep"]),
        json!(["dep @ https://example.com/${HOME}/dep.whl"]),
        json!(["dep @ git+ssh://git@example.com/dep"]),
        json!(["httpx", "dep @ http://example.com/dep.whl"]),
        json!([" httpx"]),
        json!(["httpx\n"]),
    ]);
    prop_oneof![value(), dependencies]
}

proptest! {
    #![proptest_config(ProptestConfig { cases: 2000, ..ProptestConfig::default() })]

    /// REQ-FLOW-012: a manifest is read as its schema says it is
    /// written, whatever of it is missing or of another type.
    #[test]
    fn a_manifest_is_taken_as_its_schema_takes_it(
        kind in prop::sample::select(vec!["flow", "env-driver", "harness-driver"]),
        format in prop::sample::select(vec!["0", "1"]),
        mut top in some(TOP),
        exec in some(EXEC),
        driver in some(DRIVER),
        entry in prop::option::of(value()),
        on in prop::option::of(depends()),
        left in any::<[bool; 2]>(),
    ) {
        top["type"] = json!(kind);
        if top["format"] == json!("0") {
            top["format"] = json!(format);
        }
        if left[0] || format == "1" {
            top["exec"] = exec;
        }
        if kind == "flow" {
            if let Some(entry) = entry {
                top["entries"] = json!({"main": {"function": entry}});
            }
            if let Some(on) = on {
                top["dependencies"] = on;
            }
        } else if left[1] || format == "0" {
            top["driver"] = driver;
        }
        let text = toml::to_string(&top).unwrap();
        let taken = schema(kind).is_valid(&top);
        // Only said in words by the schema: a driver that works nowhere has no shell.
        let none = json!(["cli", "mcp"]);
        let shell = top["driver"].get("reflective").unwrap_or(&none);
        let nowhere = kind == "harness-driver" && top["driver"]["environment"] == json!(false)
            && top["driver"].get("reflective").is_some()
            && shell.as_array().is_some_and(|all| all.contains(&json!("cli")));
        let read = loads(&text);
        prop_assert_eq!(read.is_ok(), taken && !nowhere, "{}\n{:?}", text, read);
    }
}
