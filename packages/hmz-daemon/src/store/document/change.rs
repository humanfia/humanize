//! Making what a document holds something else, leaving alone every part that is so already.

use serde_json::{Map, Value};

use super::item::Item;
use super::made::New;
use super::spread::Spread;
use super::table::{Container, Got};
use super::{Broken, Res, as_literal, as_table};

/// A table to be changed.
pub enum Mapping {
    /// The document's own.
    Root(Container),
    /// One written in one place, of either form.
    Table(Item),
    Spread(Spread),
}

impl Mapping {
    fn names(&self) -> Vec<String> {
        match self {
            Self::Root(body) => body.names(),
            Self::Table(item) => item.members().expect("a table").names(),
            Self::Spread(spread) => spread.names(),
        }
    }

    fn get(&self, name: &str) -> Res<Option<Got>> {
        match self {
            Self::Root(body) => body.get(name),
            Self::Table(item) => item.members().expect("a table").get(name),
            Self::Spread(spread) => spread.get(name),
        }
    }

    fn set(&self, name: &str, new: &New) -> Res<()> {
        match self {
            Self::Root(body) => body.set(name, &new.item(false)?),
            Self::Table(item) => new.put(item, name),
            Self::Spread(spread) => spread.set(name, new),
        }
    }

    fn remove(&self, name: &str) -> Res<()> {
        match self {
            Self::Root(body) => body.remove(name),
            Self::Table(item) => item.members().expect("a table").remove(name),
            Self::Spread(spread) => spread.remove(name),
        }
    }
}

pub fn onto(kept: &Mapping, held: &Map<String, Value>) -> Res<()> {
    for gone in kept.names() {
        if !held.contains_key(&gone) {
            kept.remove(&gone)?;
        }
    }
    for (name, value) in held {
        let was = kept.get(name)?;
        let same = match &was {
            None => false,
            Some(Got::Spread(spread)) => {
                if let Some(value) = as_table(value) {
                    onto(&Mapping::Spread(spread.clone()), value)?;
                    continue;
                }
                false
            }
            Some(Got::Item(item)) => {
                if let Some(value) = as_table(value)
                    && item.members().is_some()
                {
                    onto(&Mapping::Table(item.clone()), value)?;
                    continue;
                }
                same(&item.value()?, value)
            }
        };
        if !same {
            kept.set(name, &New::Value(value))?;
        }
    }
    // In the order they were left, as a part renamed in place is.
    if !kept.names().iter().eq(held.keys()) {
        let mut moved = Vec::new();
        for name in held.keys() {
            moved.push((name, New::of(kept.get(name)?.ok_or(Broken)?)));
        }
        for (name, _) in &moved {
            kept.remove(name)?;
        }
        for (name, one) in &moved {
            kept.set(name, one)?;
        }
    }
    Ok(())
}

/// Whether two values are one, telling `1` from `1.0` as TOML does.
pub fn same(was: &Value, value: &Value) -> bool {
    if let (Some(was), Some(value)) = (as_literal(was), as_literal(value)) {
        return was == value && was != "nan";
    }
    match (was, value) {
        (Value::Object(was), Value::Object(value)) => {
            was.len() == value.len()
                && was
                    .iter()
                    .all(|(name, one)| value.get(name).is_some_and(|value| same(one, value)))
        }
        (Value::Array(was), Value::Array(value)) => {
            was.len() == value.len() && was.iter().zip(value).all(|(was, value)| same(was, value))
        }
        (was, value) => was == value,
    }
}
