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

use std::collections::HashMap;
use std::sync::LazyLock;

use serde_json::{Map, Value};
use uuid::Uuid;

use change::Mapping;
use table::Container;

/// A document that cannot be read, or a change there is no way to write.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Broken;

type Res<T> = Result<T, Broken>;

/// The one key of the object that stands for what TOML holds and JSON does not: a date, a time, a
/// float that is no number, or a whole number past 64 bits, as TOML writes it. It is another in
/// every process and never leaves it, so that nothing sent or read off a file is taken for one.
static LITERAL: LazyLock<String> = LazyLock::new(|| format!("toml-{}", Uuid::new_v4().simple()));

fn literal(raw: impl Into<String>) -> Value {
    let mut said = Map::new();
    said.insert(LITERAL.clone(), Value::String(raw.into()));
    Value::Object(said)
}

fn as_literal(value: &Value) -> Option<&str> {
    let one = value.as_object().filter(|one| one.len() == 1)?;
    one.get(&*LITERAL)?.as_str()
}

/// The members of a table, which a date held as an object is not.
fn as_table(value: &Value) -> Option<&Map<String, Value>> {
    value.as_object().filter(|_| as_literal(value).is_none())
}

/// A number as TOML writes it, or None for a date or a time.
fn as_number(raw: &str) -> Option<Value> {
    let (sign, rest) = raw.strip_prefix('-').map_or(("", raw), |rest| ("-", rest));
    match rest {
        "inf" => Some(format!("{sign}Infinity").into()),
        "nan" => Some("NaN".into()),
        _ if rest.bytes().all(|one| one.is_ascii_digit()) => {
            let whole = raw.parse::<u64>();
            Some(whole.map_or_else(|_| raw.into(), Value::from))
        }
        _ => None,
    }
}

/// What a document holds as JSON says it, and as a client is shown it: a date or a time as its
/// text, and so a number JSON has no room for: `Infinity`, `NaN`, or the digits of a whole one past
/// 64 bits, which no float holds.
pub fn plain(value: Value) -> Value {
    if let Some(raw) = as_literal(&value) {
        return as_number(raw).unwrap_or_else(|| raw.into());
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

/// What a file is to hold of what a change made, whoever made it: nothing that is null, which TOML
/// has none of, and every number as TOML says it. A date something was put beside is gone, as it was
/// taken for a table.
pub fn settled(said: Value) -> Value {
    if as_literal(&said).is_some() {
        return said;
    }
    match said {
        Value::Number(one) if one.is_u64() && !one.is_i64() => literal(one.to_string()),
        Value::Array(all) => {
            let all = all.into_iter().filter(|one| !one.is_null());
            all.map(settled).collect()
        }
        Value::Object(all) => {
            let all = all.into_iter();
            let all = all.filter(|(name, one)| !one.is_null() && *name != *LITERAL);
            Value::Object(all.map(|(name, one)| (name, settled(one))).collect())
        }
        other => other,
    }
}

/// What a client sent in place of `was`. Text that is how a number of `was` is shown is that number
/// sent back, wherever in it it was put; but text that was already there is text.
pub fn restored(sent: Value, was: &Value) -> Value {
    let mut shown = HashMap::new();
    numbers(was, &mut shown);
    restores(sent, was, &shown)
}

/// Every number of a document that is shown as text, by that text.
fn numbers<'a>(held: &'a Value, shown: &mut HashMap<String, &'a Value>) {
    if let Some(raw) = as_literal(held) {
        if let Some(Value::String(text)) = as_number(raw) {
            shown.insert(text, held);
        }
        return;
    }
    match held {
        Value::Array(all) => all.iter().for_each(|one| numbers(one, shown)),
        Value::Object(all) => all.values().for_each(|one| numbers(one, shown)),
        _ => {}
    }
}

fn restores(sent: Value, was: &Value, shown: &HashMap<String, &Value>) -> Value {
    if as_literal(&sent).is_some() {
        return sent;
    }
    match sent {
        Value::String(text) => match shown.get(&text) {
            Some(number) if was.as_str() != Some(&text) => (*number).clone(),
            _ => Value::String(text),
        },
        Value::Array(all) => {
            let had = was.as_array().map(Vec::as_slice).unwrap_or_default();
            let each = |(at, one): (usize, Value)| {
                // Moved within its list, but for the number that is still where it was.
                let is_text = one.is_string() && had.contains(&one);
                if is_text && plain(was[at].clone()) != one {
                    return one;
                }
                restores(one, &was[at], shown)
            };
            all.into_iter().enumerate().map(each).collect()
        }
        Value::Object(all) => {
            let each = |(name, one): (String, Value)| {
                let one = restores(one, &was[&name], shown);
                (name, one)
            };
            Value::Object(all.into_iter().map(each).collect())
        }
        other => other,
    }
}

/// What TOML holds, a date or a time as the object this module says it by.
pub fn of_toml(value: toml::Value) -> Value {
    match value {
        toml::Value::String(said) => match said.strip_prefix(&*LITERAL) {
            Some(raw) => literal(raw),
            None => Value::String(said),
        },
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
    let said = text.parse::<toml::Table>().or_else(|why| {
        // It has no room for a number TOML has a form for: read again with what stands for each.
        let mut whole = text.to_owned();
        let wide = parse::wide(text).map_err(|_| why)?;
        for (at, raw) in wide.into_iter().rev() {
            let float = raw.ends_with("inf");
            let raw = if float {
                raw
            } else {
                format!("\"{}{raw}\"", *LITERAL)
            };
            whole.replace_range(at, &raw);
        }
        whole.parse()
    });
    let said = said.ok()?;
    match of_toml(toml::Value::Table(said)) {
        Value::Object(all) => Some(all),
        _ => None,
    }
}

pub struct Document(Container);

impl Default for Document {
    fn default() -> Self {
        Self(Container::new(false))
    }
}

impl Document {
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
