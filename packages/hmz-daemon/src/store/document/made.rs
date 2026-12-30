//! What is new in a document, laid out as `tomlkit` lays it out.

use crate::wire::pyjson;
use serde_json::{Map, Value};

use super::item::{Item, Kind, Part, Trivia};
use super::spread::Spread;
use super::table::{Container, Got};
use super::{Broken, Res, as_literal, as_table};

/// What a name is given: a value, or what another name or place had.
pub enum New<'a> {
    Value(&'a Value),
    Item(Item),
    Spread(Spread),
}

impl New<'_> {
    pub fn of(got: Got) -> Self {
        match got {
            // A boolean is read as no more than what it is.
            Got::Item(item) => match &item.kind {
                Kind::Plain { value, .. } if value.is_boolean() => {
                    Self::Item(made(value, false).expect("a boolean has a form"))
                }
                _ => Self::Item(item),
            },
            Got::Spread(spread) => Self::Spread(spread),
        }
    }

    /// It as a part of a document, `inline` where that is written on one line.
    pub fn item(&self, inline: bool) -> Res<Item> {
        match self {
            Self::Value(value) => made(value, inline),
            Self::Item(item) => Ok(item.clone()),
            Self::Spread(spread) => {
                let table = empty(inline, false);
                for name in spread.names() {
                    let one = spread.get(&name)?.ok_or(Broken)?;
                    New::of(one).put(&table, &name)?;
                }
                Ok(table)
            }
        }
    }

    /// Writes it under a name of a table of either form, indented as that is where it is new.
    pub fn put(&self, table: &Item, name: &str) -> Res<()> {
        let inline = matches!(table.kind, Kind::Inline { .. });
        let item = self.item(inline)?;
        if inline {
            item.trivia.borrow_mut().comment.clear();
            if item.as_table().is_some() {
                return Err(Broken);
            }
        }
        let body = table.members().expect("a table");
        let there = body.get(name)?.is_some();
        body.set(name, &item)?;
        if !there {
            table.indents(&item);
        }
        Ok(())
    }
}

/// A table with nothing in it yet: on one line, or under a header.
fn empty(inline: bool, element: bool) -> Item {
    let body = Container::new(false);
    if inline {
        let new = element;
        return Item::new(Kind::Inline { body, new }, Trivia::line());
    }
    Item::table(body, element, None, Trivia::line())
}

fn made(value: &Value, inline: bool) -> Res<Item> {
    let raw = match value {
        Value::Null => return Err(Broken),
        Value::Array(all) => return listed(all, inline),
        Value::Object(all) if as_literal(value).is_none() => {
            let table = empty(inline, false);
            filled(&table, all.iter())?;
            return Ok(table);
        }
        Value::Object(_) => as_literal(value).expect("checked").to_owned(),
        Value::Bool(said) => said.to_string(),
        Value::Number(said) if said.is_f64() => pyjson::repr(said.as_f64().expect("a float")),
        Value::Number(said) => said.as_i64().ok_or(Broken)?.to_string(),
        Value::String(said) => format!("\"{}\"", escaped(said)),
    };
    let value = value.clone();
    Ok(Item::new(Kind::Plain { raw, value }, Trivia::line()))
}

fn filled<'a>(table: &Item, all: impl Iterator<Item = (&'a String, &'a Value)>) -> Res<()> {
    for (name, value) in all {
        New::Value(value).put(table, name)?;
    }
    Ok(())
}

/// A list: tables under headers where it is of nothing else, or else an array on one line.
fn listed(all: &[Value], inline: bool) -> Res<Item> {
    let tables = !inline && !all.is_empty() && all.iter().all(|one| as_table(one).is_some());
    let element = |one: &Map<String, Value>| {
        let table = empty(!tables, true);
        // Its values are written before its tables.
        let (headed, plain): (Vec<_>, Vec<_>) =
            one.iter().partition(|(_, one)| as_table(one).is_some());
        filled(&table, plain.into_iter().chain(headed))?;
        Ok(table)
    };
    if tables {
        let made = all.iter().filter_map(as_table).map(element);
        return Ok(Item::tables(made.collect::<Res<_>>()?, false));
    }
    let mut parts = Vec::new();
    for one in all {
        if !parts.is_empty() {
            parts.push(Part::Text(", ".to_owned()));
        }
        parts.push(Part::Value(match as_table(one) {
            Some(table) => element(table)?,
            None => made(one, true)?,
        }));
    }
    Ok(Item::new(Kind::Array(parts), Trivia::line()))
}

/// Text as it is written between double quotes.
pub fn escaped(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    for one in text.chars() {
        match one {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\u{8}' => out.push_str("\\b"),
            '\t' => out.push_str("\\t"),
            '\n' => out.push_str("\\n"),
            '\u{c}' => out.push_str("\\f"),
            '\r' => out.push_str("\\r"),
            '\0'..='\u{1f}' | '\u{7f}' => out.push_str(&format!("\\u{:04x}", one as u32)),
            one => out.push(one),
        }
    }
    out
}
