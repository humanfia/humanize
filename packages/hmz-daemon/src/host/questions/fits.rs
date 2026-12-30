//! Whether a value is one of a JSON Schema: every way it is not, each with its path.

use std::cmp::Ordering;
use std::collections::HashMap;
use std::rc::Rc;

use crate::wire::pyjson::{self, Style};
use regex::Regex;
use serde_json::{Map, Number, Value, json};

pub(super) use same::same;
use same::{against, is_multiple, is_twice};

mod same;
#[cfg(test)]
mod tests;

/// How many schemas are read within one another, as many as a thread's stack holds.
const DEEPEST: usize = 1024;
/// How many ways one value does not fit one schema are kept, the first of them. Each part of a
/// form keeps its own, and what they come to together is held in memory.
const MOST: usize = 256;

/// How many characters of what is expected are said, of a form that lists a great many.
const LONGEST: usize = 1000;
/// How many bytes of names the paths of one refusal take, past the first.
const NAMED: usize = 256 * 1024;

/// One way a value does not fit: where, and what is expected there.
type Wrong = Rc<(Option<Rc<Step>>, String)>;

/// One place inside a value, and the place that is in: every place of an answer is held once,
/// however long its names are and however much is wrong there. That it is `Eq` lets an `Rc` know
/// the place it holds itself without reading its names, which is slow where they are long.
#[derive(PartialEq, Eq)]
struct Step {
    inside: Option<Rc<Step>>,
    name: Value,
    deep: usize,
}

fn deep(at: Option<&Rc<Step>>) -> usize {
    at.map_or(0, |one| one.deep)
}

fn path(at: Option<&Rc<Step>>) -> Vec<Value> {
    let steps = std::iter::successors(at, |one| one.inside.as_ref());
    let mut path: Vec<_> = steps.map(|one| one.name.clone()).collect();
    path.reverse();
    path
}

/// One place of the value and one schema, by where they are held.
type Pair = (*const Value, *const Value);

/// Every way a value does not fit, as `{path, message}`, in the order the schema says them.
pub(super) fn misfits(value: &Value, schema: &Value) -> Vec<Value> {
    let mut fits = Fits::new(schema);
    fits.reads(value, schema);
    if fits.lost {
        // What was read before it was given up on says nothing of the rest.
        return vec![json!({"path": [], "message": "its form is nested too deeply to be read"})];
    }
    let mut named = 0;
    let wrong = fits.wrong.iter().take_while(|one| {
        let room = named < NAMED;
        let steps = std::iter::successors(one.0.as_ref(), |one| one.inside.as_ref());
        named += steps
            .map(|one| one.name.as_str().map_or(1, str::len))
            .sum::<usize>();
        room
    });
    wrong
        .map(|one| json!({"path": path(one.0.as_ref()), "message": one.1}))
        .collect()
}

struct Fits<'a> {
    root: &'a Value,
    path: Option<Rc<Step>>,
    wrong: Vec<Wrong>,
    /// What is being read now, which a schema that is only itself again would read for ever.
    reading: Vec<Pair>,
    /// Whether it was too deep to be read, after which nothing more is.
    lost: bool,
    /// What each value came to by each schema, which forms that share a part would each read
    /// over again.
    read: HashMap<Pair, Vec<Wrong>>,
    /// Each pattern of the form, or None for one this cannot read, which holds nobody to
    /// anything.
    patterns: HashMap<&'a str, Option<Regex>>,
}

fn said(value: &Value) -> String {
    pyjson::dumps(value, Style::TEXT)
}

fn is_whole(number: &Number) -> bool {
    number.is_i64() || number.is_u64() || number.as_f64().is_some_and(|one| one.fract() == 0.0)
}

pub(super) fn is_a(value: &Value, kind: &str) -> bool {
    match (value, kind) {
        (Value::Null, "null")
        | (Value::Bool(_), "boolean")
        | (Value::Number(_), "number")
        | (Value::String(_), "string")
        | (Value::Array(_), "array")
        | (Value::Object(_), "object") => true,
        (Value::Number(one), "integer") => is_whole(one),
        _ => false,
    }
}

fn article(kind: &str) -> String {
    let an = kind.starts_with(['a', 'i', 'o']);
    format!("{} {kind}", if an { "an" } else { "a" })
}

fn several(count: u64, one: &str) -> String {
    format!("{count} {one}{}", if count == 1 { "" } else { "s" })
}

impl<'a> Fits<'a> {
    fn new(root: &'a Value) -> Self {
        Self {
            root,
            path: None,
            wrong: Vec::new(),
            reading: Vec::new(),
            lost: false,
            read: HashMap::new(),
            patterns: HashMap::new(),
        }
    }

    fn says(&mut self, message: impl Into<String>) {
        let mut message = message.into();
        if let Some((end, _)) = message.char_indices().nth(LONGEST) {
            message.truncate(end);
            message.push_str("...");
        }
        self.takes(vec![Rc::new((self.path.clone(), message))]);
    }

    /// Takes on what is wrong, each once and no more than are kept.
    fn takes(&mut self, wrong: Vec<Wrong>) {
        for one in wrong {
            if self.wrong.len() == MOST {
                return;
            }
            if !self.wrong.contains(&one) {
                self.wrong.push(one);
            }
        }
    }

    fn at(&mut self, step: Value, does: impl FnOnce(&mut Self)) {
        let inside = self.path.take();
        self.path = Some(Rc::new(Step {
            deep: deep(inside.as_ref()) + 1,
            inside: inside.clone(),
            name: step,
        }));
        does(self);
        self.path = inside;
    }

    /// Whether a text matches a pattern of the form.
    fn matches(&mut self, pattern: &'a str, value: &str) -> Option<bool> {
        let read = self.patterns.entry(pattern);
        let read = read.or_insert_with(|| Regex::new(pattern).ok());
        read.as_ref().map(|one| one.is_match(value))
    }

    /// What is wrong with a value by one more schema of its own, kept apart.
    fn apart(&mut self, value: &Value, schema: &'a Value) -> Vec<Wrong> {
        let before = std::mem::take(&mut self.wrong);
        self.reads(value, schema);
        std::mem::replace(&mut self.wrong, before)
    }

    fn reads(&mut self, value: &Value, schema: &'a Value) {
        let Some(said) = schema.as_object() else {
            if schema == &Value::Bool(false) {
                self.says("nothing is expected here");
            }
            return;
        };
        if self.lost {
            return;
        }
        let pair: Pair = (value, schema);
        if let Some(wrong) = self.read.get(&pair) {
            return self.takes(wrong.clone());
        }
        if self.reading.len() == DEEPEST || self.reading.contains(&pair) {
            self.lost = true;
            return;
        }
        let wrong = {
            let before = std::mem::take(&mut self.wrong);
            self.reading.push(pair);
            self.reads_all(value, said);
            self.reading.pop();
            std::mem::replace(&mut self.wrong, before)
        };
        self.read.insert(pair, wrong.clone());
        self.takes(wrong);
    }

    fn reads_all(&mut self, value: &Value, schema: &'a Map<String, Value>) {
        if let Some(Value::String(named)) = schema.get("$ref") {
            let at = named.strip_prefix('#');
            match at.and_then(|at| self.root.pointer(at)) {
                Some(schema) => self.reads(value, schema),
                None => self.says(format!("the form names {named}, which it does not have")),
            }
        }
        self.reads_kind(value, schema);
        self.reads_choice(value, schema);
        match value {
            Value::Number(one) => self.reads_number(one, schema),
            Value::String(one) => self.reads_text(one, schema),
            Value::Array(one) => self.reads_list(one, schema),
            Value::Object(one) => self.reads_object(value, one, schema),
            Value::Null | Value::Bool(_) => {}
        }
    }

    fn reads_kind(&mut self, value: &Value, schema: &Map<String, Value>) {
        let kinds: Vec<&str> = match schema.get("type") {
            Some(Value::String(one)) => vec![one],
            Some(Value::Array(some)) => some.iter().filter_map(Value::as_str).collect(),
            _ => return,
        };
        if !kinds.iter().any(|one| is_a(value, one)) {
            let kinds: Vec<_> = kinds.into_iter().map(article).collect();
            self.says(format!("{} is expected", kinds.join(" or ")));
        }
    }

    fn reads_choice(&mut self, value: &Value, schema: &'a Map<String, Value>) {
        if let Some(only) = schema.get("const")
            && !same(only, value)
        {
            self.says(format!("{} is expected", said(only)));
        }
        if let Some(Value::Array(some)) = schema.get("enum")
            && !some.iter().any(|one| same(one, value))
        {
            let some: Vec<_> = some.iter().map(said).collect();
            self.says(format!("one of {} is expected", some.join(", ")));
        }
        let of = |name: &str| schema.get(name).and_then(Value::as_array);
        for one in of("allOf").into_iter().flatten() {
            self.reads(value, one);
        }
        if let Some(some) = of("anyOf") {
            let mut wrong = Vec::new();
            let fits = some.iter().any(|one| {
                wrong.push(self.apart(value, one));
                wrong.last().is_some_and(Vec::is_empty)
            });
            if !fits {
                self.says_nearest(wrong);
            }
        }
        if let Some(some) = of("oneOf") {
            let wrong: Vec<_> = some.iter().map(|one| self.apart(value, one)).collect();
            match wrong.iter().filter(|one| one.is_empty()).count() {
                0 => self.says_nearest(wrong),
                1 => {}
                _ => self.says("it is of more than one of the forms, and only one is expected"),
            }
        }
        if let Some(not) = schema.get("not")
            && self.apart(value, not).is_empty()
        {
            self.says("it is what it may not be");
        }
        if let Some(when) = schema.get("if") {
            let holds = self.apart(value, when).is_empty();
            if let Some(schema) = schema.get(if holds { "then" } else { "else" }) {
                self.reads(value, schema);
            }
        }
    }

    /// Of several forms none of which a value is of, what is wrong by the one it got furthest
    /// into; or each, where it is of the kind of none.
    fn says_nearest(&mut self, wrong: Vec<Vec<Wrong>>) {
        let here = deep(self.path.as_ref());
        let inside = |one: &Vec<Wrong>| one.iter().all(|one| deep(one.0.as_ref()) > here);
        let Some(nearest) = wrong.iter().position(inside) else {
            let mut kept: Vec<String> = Vec::new();
            for one in wrong
                .iter()
                .flatten()
                .filter(|one| deep(one.0.as_ref()) == here)
            {
                if kept.iter().map(String::len).sum::<usize>() > 4 * LONGEST {
                    break;
                }
                if !kept.contains(&one.1) {
                    kept.push(one.1.clone());
                }
            }
            return self.says(kept.join(", or "));
        };
        self.takes(wrong.into_iter().nth(nearest).unwrap_or_default());
    }

    fn reads_number(&mut self, value: &Number, schema: &Map<String, Value>) {
        type Holds = fn(Ordering) -> bool;
        let bounds: [(&str, &str, Holds); 4] = [
            ("minimum", "at least", Ordering::is_ge),
            ("maximum", "at most", Ordering::is_le),
            ("exclusiveMinimum", "more than", Ordering::is_gt),
            ("exclusiveMaximum", "less than", Ordering::is_lt),
        ];
        for (name, words, holds) in bounds {
            if let Some(Value::Number(by)) = schema.get(name)
                && !against(value, by).is_some_and(holds)
            {
                self.says(format!("{words} {by} is expected"));
            }
        }
        if let Some(Value::Number(of)) = schema.get("multipleOf")
            && !is_multiple(value, of)
        {
            self.says(format!("a multiple of {of} is expected"));
        }
    }

    fn counts(&mut self, count: usize, what: &str, schema: &Map<String, Value>, names: [&str; 2]) {
        let count = count as u64;
        let of = |name: &str| schema.get(name).and_then(Value::as_u64);
        if let Some(least) = of(names[0]).filter(|one| count < *one) {
            self.says(format!("at least {} expected", are(least, what)));
        }
        if let Some(most) = of(names[1]).filter(|one| count > *one) {
            self.says(format!("at most {} expected", are(most, what)));
        }
    }

    fn reads_text(&mut self, value: &str, schema: &'a Map<String, Value>) {
        let count = value.chars().count();
        self.counts(count, "character", schema, ["minLength", "maxLength"]);
        if let Some(Value::String(pattern)) = schema.get("pattern")
            && self.matches(pattern, value) == Some(false)
        {
            self.says(format!("text that matches {pattern} is expected"));
        }
    }

    fn reads_list(&mut self, value: &[Value], schema: &'a Map<String, Value>) {
        self.counts(value.len(), "item", schema, ["minItems", "maxItems"]);
        if schema.get("uniqueItems") == Some(&Value::Bool(true)) && is_twice(value) {
            self.says("no item twice is expected");
        }
        let first = schema.get("prefixItems").and_then(Value::as_array);
        let first = first.map_or(&[][..], Vec::as_slice);
        for (at, one) in value.iter().enumerate() {
            if let Some(schema) = first.get(at).or_else(|| schema.get("items")) {
                self.at(json!(at), |fits| fits.reads(one, schema));
            }
        }
        if let Some(wanted) = schema.get("contains") {
            let one = |one: &&Value| self.apart(one, wanted).is_empty();
            let count = value.iter().filter(one).count() as u64;
            let of = |name: &str| schema.get(name).and_then(Value::as_u64);
            if count < of("minContains").unwrap_or(1)
                || of("maxContains").is_some_and(|most| count > most)
            {
                let wanted = said(wanted);
                self.says(format!("another number of items of {wanted} is expected"));
            }
        }
    }

    fn reads_object(
        &mut self,
        whole: &Value,
        value: &Map<String, Value>,
        schema: &'a Map<String, Value>,
    ) {
        let count = value.len();
        self.counts(count, "member", schema, ["minProperties", "maxProperties"]);
        let needed = schema.get("required").and_then(Value::as_array);
        for name in needed.into_iter().flatten().filter_map(Value::as_str) {
            if !value.contains_key(name) {
                self.at(json!(name), |fits| fits.says("it is required"));
            }
        }
        let known = schema.get("properties").and_then(Value::as_object);
        for (name, schema) in known.into_iter().flatten() {
            if let Some(one) = value.get(name) {
                self.at(json!(name), |fits| fits.reads(one, schema));
            }
        }
        let of = |name: &str| schema.get(name).and_then(Value::as_object);
        let patterns = of("patternProperties");
        let other = schema.get("additionalProperties");
        for (name, one) in value {
            let mut is_known = known.is_some_and(|known| known.contains_key(name));
            for (pattern, schema) in patterns.into_iter().flatten() {
                if self.matches(pattern, name) != Some(true) {
                    continue;
                }
                is_known = true;
                self.at(json!(name), |fits| fits.reads(one, schema));
            }
            if let Some(schema) = other.filter(|_| !is_known) {
                self.at(json!(name), |fits| fits.reads(one, schema));
            }
            if let Some(schema) = schema.get("propertyNames") {
                // Of a value of its own, so that nothing kept of another is taken for it, but
                // for the patterns, which are the form's.
                let mut names = Fits::new(self.root);
                std::mem::swap(&mut names.patterns, &mut self.patterns);
                names.reads(&json!(name), schema);
                std::mem::swap(&mut names.patterns, &mut self.patterns);
                self.lost |= names.lost;
                for wrong in &names.wrong {
                    let message = format!("as a name, {}", wrong.1);
                    self.at(json!(name), |fits| fits.says(message));
                }
            }
        }
        for (name, needed) in of("dependentRequired").into_iter().flatten() {
            let needed = needed.as_array().filter(|_| value.contains_key(name));
            for needed in needed.into_iter().flatten().filter_map(Value::as_str) {
                if !value.contains_key(needed) {
                    self.at(json!(needed), |fits| {
                        fits.says(format!("it is required with {name}"))
                    });
                }
            }
        }
        for (name, schema) in of("dependentSchemas").into_iter().flatten() {
            if value.contains_key(name) {
                self.reads(whole, schema);
            }
        }
    }
}

fn are(count: u64, what: &str) -> String {
    let is = if count == 1 { "is" } else { "are" };
    format!("{} {is}", several(count, what))
}
