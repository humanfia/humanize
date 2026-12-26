//! A TOML document changed in place: every part a change leaves as it was keeps its comments, its
//! order and its layout, and what is new is written as `tomlkit` writes it, whose text the same
//! file is held to by whoever else writes it.
//!
//! `toml_edit` keeps both too, and lays out what it is given otherwise.

mod change;
mod item;
mod made;
mod moment;
mod parse;
mod render;
mod spread;
mod table;

use serde_json::{Map, Value};

use change::Mapping;
use table::Container;

/// A document that cannot be read, or a change there is no way to write.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Broken;

type Res<T> = Result<T, Broken>;

/// The one key of the object that stands for what TOML holds and JSON does not: a date, a time,
/// or a float that is no number, as TOML writes it.
const LITERAL: &str = "\0toml";

fn literal(raw: impl Into<String>) -> Value {
    let mut said = Map::new();
    said.insert(LITERAL.to_owned(), Value::String(raw.into()));
    Value::Object(said)
}

fn as_literal(value: &Value) -> Option<&str> {
    value.as_object()?.get(LITERAL)?.as_str()
}

/// The members of a table, which a date held as an object is not.
fn as_table(value: &Value) -> Option<&Map<String, Value>> {
    value.as_object().filter(|one| !one.contains_key(LITERAL))
}

/// What a document holds as JSON says it: a date or a time as its text, and null for a float that
/// is no number.
pub fn plain(value: Value) -> Value {
    if let Some(raw) = as_literal(&value) {
        return match raw.trim_start_matches('-') {
            "inf" | "nan" => Value::Null,
            _ => Value::String(raw.to_owned()),
        };
    }
    match value {
        Value::Array(all) => all.into_iter().map(plain).collect(),
        Value::Object(all) => all
            .into_iter()
            .map(|(key, one)| (key, plain(one)))
            .collect(),
        other => other,
    }
}

/// What TOML holds, a date or a time as the object this module says it by.
pub fn of_toml(value: toml::Value) -> Value {
    match value {
        toml::Value::String(said) => Value::String(said),
        toml::Value::Integer(said) => said.into(),
        toml::Value::Float(said) if said.is_nan() => literal("nan"),
        toml::Value::Float(said) if said.is_infinite() => literal(format!("{said}")),
        toml::Value::Float(said) => said.into(),
        toml::Value::Boolean(said) => Value::Bool(said),
        toml::Value::Datetime(said) => {
            let said = said.to_string();
            literal(moment::read(&said).unwrap_or(said))
        }
        toml::Value::Array(all) => all.into_iter().map(of_toml).collect(),
        toml::Value::Table(all) => {
            let all = all.into_iter().map(|(key, one)| (key, of_toml(one)));
            Value::Object(all.collect())
        }
    }
}

/// What a text holds as TOML 1.0 has it, whatever order it says it in; None where it is not TOML.
pub fn standard(text: &str) -> Option<Map<String, Value>> {
    let said: toml::Table = text.parse().ok()?;
    match of_toml(toml::Value::Table(said)) {
        Value::Object(all) => Some(all),
        _ => None,
    }
}

pub struct Document(Container);

impl Document {
    pub fn new() -> Self {
        Self(Container::new(false))
    }

    pub fn parse(text: &str) -> Result<Self, Broken> {
        parse::parse(text).map(Self)
    }

    /// What it holds, in the order it holds it. What JSON has no form for is an object only this
    /// module reads, which a change may move about and hand back.
    pub fn value(&self) -> Result<Map<String, Value>, Broken> {
        self.0.value()
    }

    /// Makes it hold `held`, and nothing else.
    pub fn becomes(&self, held: &Map<String, Value>) -> Result<(), Broken> {
        change::onto(&Mapping::Root(self.0.clone()), held)
    }

    pub fn text(&self) -> String {
        render::document(&self.0)
    }
}

#[cfg(test)]
mod tests;
