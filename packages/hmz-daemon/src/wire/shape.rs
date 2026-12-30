//! What stands where in a contract's messages, read from the contract itself: a blob holds the
//! text of a string, the bytes of a `Bytes`, and the JSON of anything else.

use std::sync::LazyLock;

use serde_json::{Map, Value, json};

/// What a blob holds in one place of a message.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Stands {
    Text,
    Bytes,
    /// JSON of a shape the contract states, whose members have places of their own.
    Json,
    /// JSON of any shape: nothing within it has a place the contract knows.
    Free,
}

/// One contract: an OpenRPC document.
pub struct Contract(Value);

/// The schema of one place.
#[derive(Clone, Copy)]
pub struct Shape<'a> {
    of: &'a Contract,
    schema: Option<&'a Value>,
}

static FLOW: LazyLock<Contract> =
    LazyLock::new(|| Contract::read(include_str!("../../../../protocol/flow/openrpc.json")));
static HARNESS: LazyLock<Contract> = LazyLock::new(|| {
    Contract::read(include_str!(
        "../../../../protocol/harnessdriver/openrpc.json"
    ))
});

impl Contract {
    /// Reads a document, the params of each method made one schema by name.
    fn read(text: &str) -> Self {
        let mut said: Value = serde_json::from_str(text).expect("a contract is JSON");
        let mut methods = Map::new();
        for group in [
            "methods",
            "x-notifications",
            "x-calls",
            "x-call-notifications",
        ] {
            for method in said[group].as_array().into_iter().flatten() {
                let params = method["params"].as_array().into_iter().flatten();
                let params: Map<String, Value> = params
                    .map(|one| {
                        let name = one["name"].as_str().unwrap_or("").to_owned();
                        (name, one["schema"].clone())
                    })
                    .collect();
                let name = method["name"].as_str().unwrap_or("").to_owned();
                let params = json!({
                    "type": "object", "additionalProperties": false, "properties": params,
                });
                let shapes = json!({
                    "params": params, "result": method["result"]["schema"],
                    "sync": method["x-sync"],
                });
                methods.insert(name, shapes);
            }
        }
        let schemas = said["components"]["schemas"].take();
        Self(json!({"methods": methods, "schemas": schemas}))
    }

    /// `protocol/flow`.
    pub fn flow() -> &'static Self {
        &FLOW
    }

    /// `protocol/harnessdriver`.
    pub fn harness() -> &'static Self {
        &HARNESS
    }

    fn of<'a>(&'a self, schema: &'a Value) -> Shape<'a> {
        Shape {
            of: self,
            schema: Some(schema).filter(|one| !one.is_null()),
        }
    }

    pub fn params(&self, method: &str) -> Shape<'_> {
        self.of(&self.0["methods"][method]["params"])
    }

    pub fn result(&self, method: &str) -> Shape<'_> {
        self.of(&self.0["methods"][method]["result"])
    }

    /// Whether whoever calls it does nothing else until it is answered, reading blobs included.
    pub fn is_sync(&self, method: &str) -> bool {
        self.0["methods"][method]["sync"] == json!(true)
    }

    /// `error.data`.
    pub fn error(&self) -> Shape<'_> {
        self.of(&self.0["schemas"]["ErrorData"])
    }
}

impl<'a> Shape<'a> {
    /// The schemas this one is any of, its references followed.
    fn branches(self) -> Vec<&'a Map<String, Value>> {
        let mut found = Vec::new();
        let mut left: Vec<&'a Value> = self.schema.into_iter().collect();
        while let Some(one) = left.pop() {
            let Some(held) = one.as_object() else {
                continue;
            };
            if let Some(name) = held.get("$ref").and_then(Value::as_str) {
                let name = name.rsplit('/').next().unwrap_or("");
                left.push(&self.of.0["schemas"][name]);
                continue;
            }
            let mut split = false;
            for key in ["oneOf", "anyOf", "allOf"] {
                for branch in held
                    .get(key)
                    .and_then(Value::as_array)
                    .into_iter()
                    .flatten()
                {
                    left.push(branch);
                    split = true;
                }
            }
            // One that only names which of its members go together is itself what it is.
            if !split || held.contains_key("properties") {
                found.push(held);
            }
        }
        found
    }

    pub fn stands(self) -> Stands {
        let branches = self.branches();
        let is = |held: &Map<String, Value>, kind: &str| match held.get("type") {
            Some(Value::String(one)) => one == kind,
            Some(Value::Array(some)) => some.iter().any(|one| one == kind),
            _ => {
                let said = held.get("const").into_iter();
                let listed = held.get("enum").and_then(Value::as_array);
                kind == "string"
                    && said
                        .chain(listed.into_iter().flatten())
                        .any(Value::is_string)
            }
        };
        if let Some(text) = branches.iter().find(|held| is(held, "string")) {
            return match text.get("contentEncoding").and_then(Value::as_str) {
                Some("base64") => Stands::Bytes,
                _ => Stands::Text,
            };
        }
        let stated = |held: &&Map<String, Value>| {
            ["properties", "items", "additionalProperties"]
                .iter()
                .any(|key| held.get(*key).is_some_and(|one| one.is_object()))
                || held.get("additionalProperties") == Some(&json!(false))
                || held.contains_key("type") && !is(held, "object") && !is(held, "array")
        };
        if !branches.is_empty() && branches.iter().all(stated) {
            Stands::Json
        } else {
            Stands::Free
        }
    }

    /// Whether all that may stand here are numbers, truths and fixed words, and objects of such:
    /// nothing that is ever too long for a line.
    pub fn is_short(self) -> bool {
        let is_short = |held: &&Map<String, Value>| {
            if held.contains_key("const") || held.contains_key("enum") {
                return true;
            }
            let short = |kind: &Value| match kind.as_str() {
                Some("number" | "integer" | "boolean" | "null") => true,
                Some("object") => {
                    let members = held.get("properties").and_then(Value::as_object);
                    held.get("additionalProperties") == Some(&json!(false))
                        && members
                            .into_iter()
                            .flat_map(Map::values)
                            .all(|one| self.of.of(one).is_short())
                }
                _ => false,
            };
            match held.get("type") {
                Some(Value::Array(some)) => some.iter().all(short),
                Some(one) => short(one),
                None => false,
            }
        };
        let branches = self.branches();
        !branches.is_empty() && branches.iter().all(is_short)
    }

    /// The shape of one member of an object here. The members of a `oneOf` that share a name are
    /// taken for the first that says one.
    pub fn member(self, name: &str) -> Self {
        let within = |held: &'a Map<String, Value>| {
            held.get("properties")
                .and_then(|one| one.get(name))
                .or_else(|| held.get("additionalProperties"))
                .filter(|one| one.is_object())
        };
        Self {
            schema: self.branches().into_iter().find_map(within),
            ..self
        }
    }

    /// The shape of one item of a list here.
    pub fn item(self) -> Self {
        Self {
            schema: self
                .branches()
                .into_iter()
                .find_map(|held| held.get("items")),
            ..self
        }
    }
}
