//! What of an answer is a secret by its question's form, which nobody but the flow is shown.

use std::collections::{HashMap, HashSet};

use regex::Regex;
use serde_json::{Map, Value, json};

use super::fits::{is_a, same};

#[cfg(test)]
mod tests;

const HIDDEN: &str = "***";
/// What another part of a form, which is of the same value, is named by.
const NAMES: [&str; 3] = ["$ref", "$dynamicRef", "$recursiveRef"];
/// What says of a value what more it is, each by a list of forms.
const CHOICES: [&str; 3] = ["allOf", "anyOf", "oneOf"];
/// From how many characters on a secret is looked for anywhere in what is said of an answer: a
/// shorter one is in any word.
const TELLING: usize = 4;

type Node = Map<String, Value>;

/// An answer as it is told: each secret in it `***`, and so is what may be one, where the form
/// does not say which of its parts a value is of.
pub(super) fn told(text: &str, schema: Option<&Value>) -> String {
    let Some(schema) = schema.filter(|_| !text.is_empty()) else {
        return text.to_owned();
    };
    let mut form = Form::new(schema);
    let told = match serde_json::from_str::<Value>(text) {
        Ok(value) => form.hides(value, &[schema]),
        Err(_) if form.holds(schema) => form.hidden(&json!(text)),
        Err(_) => return text.to_owned(),
    };
    crate::wire::pyjson::dumps(&told, crate::wire::pyjson::Style::TEXT)
}

/// What is wrong with an answer, with no secret of it said: a flow says that in words of its own.
/// Why its check `failed` may quote a secret cut short, which nothing finds in it.
pub(super) fn untold(wrong: Vec<Value>, failed: bool, value: &Value, schema: &Value) -> Vec<Value> {
    let mut form = Form::new(schema);
    // One that does not fit may be tagged as what it was not meant to be.
    form.is_wary = true;
    form.hides(value.clone(), &[schema]);
    if failed && form.secrets.iter().any(|one| is_telling(one)) {
        return vec![json!({"path": [], "message": "the flow could not check it"})];
    }
    if form.secrets.is_empty() {
        return wrong;
    }
    // The longest first: one may be part of another.
    form.secrets.sort_by_key(|one| std::cmp::Reverse(one.len()));
    wrong.into_iter().map(|one| form.strikes(one)).collect()
}

fn is_telling(text: &str) -> bool {
    text.chars().count() >= TELLING
}

fn is_secret(node: &Node) -> bool {
    let extra = node
        .get("json_schema_extra")
        .and_then(|one| one.get("hmz:widget"));
    let widget = node.get("hmz:widget").or(extra);
    widget == Some(&json!("secret"))
        || node.get("format") == Some(&json!("password"))
        || node.get("writeOnly") == Some(&json!(true))
}

/// Whether a part of a form says that it is of values such as this one.
fn is_of(node: &Node, value: &Value) -> bool {
    let has = |names: &[&str]| names.iter().any(|name| node.contains_key(*name));
    match node.get("type") {
        Some(Value::String(kind)) => is_a(value, kind),
        Some(Value::Array(kinds)) => {
            let mut kinds = kinds.iter().filter_map(Value::as_str);
            kinds.any(|kind| is_a(value, kind))
        }
        _ if has(&["const", "enum"]) => !is_another(node, value),
        _ if has(&["properties", "patternProperties", "additionalProperties"]) => value.is_object(),
        _ if has(&["items", "prefixItems"]) => value.is_array(),
        // One that says nothing is of anything, and one that names others is what they are.
        _ => !has(&NAMES) && !has(&CHOICES) && !has(&["if", "not"]),
    }
}

/// Whether a value is none of those a part of a form lists.
fn is_another(node: &Node, value: &Value) -> bool {
    let only = node.get("const").is_some_and(|only| !same(only, value));
    let some = node.get("enum").and_then(Value::as_array);
    only || some.is_some_and(|some| !some.iter().any(|one| same(one, value)))
}

fn list<'a>(node: &'a Node, name: &str) -> &'a [Value] {
    node.get(name)
        .and_then(Value::as_array)
        .map_or(&[], Vec::as_slice)
}

struct Form<'a> {
    root: &'a Value,
    /// Whether each part looked at has a secret somewhere in it, by where it is held.
    holds: HashMap<*const Value, bool>,
    /// Each pattern of the form, or None for one this cannot read.
    patterns: HashMap<&'a str, Option<Regex>>,
    /// Every text and number that was hidden.
    secrets: Vec<String>,
    /// Whether no part is left out for what a value says that it is.
    is_wary: bool,
}

impl<'a> Form<'a> {
    fn new(root: &'a Value) -> Self {
        Self {
            root,
            holds: HashMap::new(),
            patterns: HashMap::new(),
            secrets: Vec::new(),
            is_wary: false,
        }
    }

    fn named(&self, name: &Value) -> Option<&'a Value> {
        self.root.pointer(name.as_str()?.strip_prefix('#')?)
    }

    /// Every part of the form that a value may be of by these, and those left out as it says that
    /// it is of another. None where one of the first is secret, or is not there to be read.
    fn parts(&self, of: &[&'a Value], value: &Value) -> Option<[Vec<&'a Value>; 2]> {
        let (mut left, mut seen, mut parts) = (of.to_vec(), HashSet::new(), Vec::new());
        let mut others = Vec::new();
        while let Some(one) = left.pop() {
            let Some(node) = one.as_object() else {
                continue;
            };
            if !seen.insert(std::ptr::from_ref(one)) {
                continue;
            }
            if is_secret(node) {
                return None;
            }
            for name in NAMES.iter().filter_map(|name| node.get(*name)) {
                left.push(self.named(name)?);
            }
            left.extend(list(node, "allOf"));
            for name in ["anyOf", "oneOf"] {
                let some = list(node, name);
                let (no, may): (Vec<_>, Vec<_>) =
                    some.iter().partition(|one| self.is_tagged(one, value));
                // One that is tagged as none of them may still be any.
                if self.is_wary || may.is_empty() {
                    left.extend(some);
                } else {
                    left.extend(may);
                    others.extend(no);
                }
            }
            left.extend(
                ["if", "then", "else"]
                    .iter()
                    .filter_map(|name| node.get(*name)),
            );
            let more = node.get("dependentSchemas").and_then(Value::as_object);
            left.extend(more.into_iter().flat_map(Map::values));
            parts.push(one);
        }
        Some([parts, others])
    }

    /// Whether an object says, by a member that is one of a few words, that it is of another
    /// part of the form than this.
    fn is_tagged(&self, mut part: &'a Value, value: &Value) -> bool {
        for _ in 0..64 {
            match part.get("$ref").and_then(|name| self.named(name)) {
                Some(named) => part = named,
                None => break,
            }
        }
        let members = part.get("properties").and_then(Value::as_object);
        members.into_iter().flatten().any(|(name, node)| {
            let (node, said) = (node.as_object(), value.get(name));
            node.zip(said)
                .is_some_and(|(node, said)| is_another(node, said))
        })
    }

    /// Whether a part of the form has a secret in it, or names one, however deep.
    fn holds(&mut self, part: &'a Value) -> bool {
        let at = std::ptr::from_ref(part);
        if let Some(holds) = self.holds.get(&at) {
            return *holds;
        }
        let (mut left, mut seen, mut holds) = (vec![part], HashSet::new(), false);
        while let Some(one) = left.pop() {
            if !seen.insert(std::ptr::from_ref(one)) {
                continue;
            }
            match one {
                Value::Array(some) => left.extend(some),
                Value::Object(node) => {
                    let names = NAMES.iter().filter_map(|name| node.get(*name));
                    let named: Option<Vec<_>> = names.map(|name| self.named(name)).collect();
                    holds = is_secret(node) || named.is_none();
                    if holds {
                        break;
                    }
                    left.extend(named.into_iter().flatten());
                    // Those of the whole form are looked at where they are named.
                    let is_root = std::ptr::eq(one, self.root);
                    let parts = node.iter().filter(|(name, _)| !is_root || *name != "$defs");
                    left.extend(parts.map(|one| one.1));
                }
                _ => {}
            }
        }
        self.holds.insert(at, holds);
        holds
    }

    /// Whether a name matches a pattern of the form, or may: one is not read here that is of
    /// another kind than this reads.
    fn matches(&mut self, pattern: &'a str, name: &str) -> bool {
        let read = self.patterns.entry(pattern);
        let read = read.or_insert_with(|| Regex::new(pattern).ok());
        read.as_ref().is_none_or(|one| one.is_match(name))
    }

    /// A value of these parts of the form, with every secret in it hidden.
    fn hides(&mut self, value: Value, of: &[&'a Value]) -> Value {
        let Some([parts, others]) = self.parts(of, &value) else {
            return self.hidden(&value);
        };
        // What a part left out has a secret for may be said beside what the value is tagged as.
        if !parts.iter().chain(&others).any(|one| self.holds(one)) {
            return value;
        }
        let nodes: Vec<&'a Node> = parts.iter().filter_map(|one| one.as_object()).collect();
        let is_text = |node: &&Node| node.contains_key("contentSchema") && value.is_string();
        if !nodes.iter().any(|node| is_of(node, &value)) || nodes.iter().any(is_text) {
            // Of none that is here, and so perhaps of the one with the secret, read some other
            // way by the flow.
            return self.hidden(&value);
        }
        match value {
            Value::Array(some) => {
                let some = some.into_iter().enumerate();
                let some = some.map(|(at, one)| {
                    let of = Self::item(&nodes, at);
                    self.member(one, &of)
                });
                Value::Array(some.collect())
            }
            Value::Object(said) => {
                let mut told = Map::new();
                for (name, one) in said {
                    let of = self.value_of(&nodes, &name);
                    let one = self.member(one, &of);
                    let names = nodes.iter().filter_map(|node| node.get("propertyNames"));
                    let names: Vec<_> = names.collect();
                    let name = self.hides(Value::String(name), &names);
                    told.insert(name.as_str().unwrap_or(HIDDEN).to_owned(), one);
                }
                Value::Object(told)
            }
            other => other,
        }
    }

    /// A value inside one that has secrets, which is hidden where the form says nothing of it.
    fn member(&mut self, value: Value, of: &[&'a Value]) -> Value {
        match of.is_empty() {
            true => self.hidden(&value),
            false => self.hides(value, of),
        }
    }

    /// What an item is of, by its place.
    fn item(nodes: &[&'a Node], at: usize) -> Vec<&'a Value> {
        let mut of = Vec::new();
        for node in nodes {
            let first = list(node, "prefixItems");
            // As the drafts before 2020-12 said what `prefixItems` does.
            let listed = list(node, "items");
            match first.get(at).or_else(|| listed.get(at)) {
                Some(one) => of.push(one),
                None if listed.is_empty() => of.extend(node.get("items")),
                None => of.extend(node.get("additionalItems")),
            }
            let more = ["contains", "unevaluatedItems"];
            of.extend(more.iter().filter_map(|name| node.get(*name)));
        }
        of
    }

    /// What the value of a member is of, by its name.
    fn value_of(&mut self, nodes: &[&'a Node], name: &str) -> Vec<&'a Value> {
        let mut of = Vec::new();
        for node in nodes {
            let object = |part: &str| node.get(part).and_then(Value::as_object);
            let mut own: Vec<_> = object("properties")
                .and_then(|known| known.get(name))
                .into_iter()
                .collect();
            for (pattern, part) in object("patternProperties").into_iter().flatten() {
                if self.matches(pattern, name) {
                    own.push(part);
                }
            }
            if own.is_empty() {
                own.extend(node.get("additionalProperties"));
            }
            own.extend(node.get("unevaluatedProperties"));
            of.extend(own.into_iter().filter(|one| **one != Value::Bool(false)));
        }
        of
    }

    /// Whether the form itself says a member's name, which is then no secret.
    fn is_said(&self, name: &str) -> bool {
        let mut left = vec![self.root];
        while let Some(one) = left.pop() {
            match one {
                Value::Array(some) => left.extend(some),
                Value::Object(node) => {
                    let known = node.get("properties").and_then(Value::as_object);
                    if known.is_some_and(|known| known.contains_key(name)) {
                        return true;
                    }
                    left.extend(node.values());
                }
                _ => {}
            }
        }
        false
    }

    /// Hides a value, and remembers all that was in it.
    fn hidden(&mut self, value: &Value) -> Value {
        let mut left = vec![value];
        while let Some(one) = left.pop() {
            match one {
                Value::String(one) => self.secrets.push(one.clone()),
                Value::Number(one) => self.secrets.push(one.to_string()),
                Value::Array(some) => left.extend(some),
                Value::Object(some) => {
                    let names = some.keys().filter(|name| !self.is_said(name));
                    let names: Vec<_> = names.cloned().collect();
                    self.secrets.extend(names);
                    left.extend(some.values());
                }
                Value::Null | Value::Bool(_) => {}
            }
        }
        json!(HIDDEN)
    }

    /// A text or whatever else is said of an answer, without what was hidden of that.
    fn strikes(&self, said: Value) -> Value {
        match said {
            Value::String(mut said) => {
                for one in self.secrets.iter().filter(|one| !one.is_empty()) {
                    let written = json!(one).to_string();
                    let written = &written[1..written.len() - 1];
                    for one in [one.as_str(), written] {
                        if said == one || is_telling(one) {
                            said = said.replace(one, HIDDEN);
                        } else {
                            for quote in ['\'', '"', '`'] {
                                let quoted = format!("{quote}{one}{quote}");
                                said = said.replace(&quoted, HIDDEN);
                            }
                        }
                    }
                }
                Value::String(said)
            }
            Value::Array(some) => some.into_iter().map(|one| self.strikes(one)).collect(),
            Value::Object(some) => {
                let some = some.into_iter();
                Value::Object(some.map(|(name, one)| (name, self.strikes(one))).collect())
            }
            other => other,
        }
    }
}
