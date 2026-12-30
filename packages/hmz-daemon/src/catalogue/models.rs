//! What each harness said it runs under each account, kept until it is asked again.
//!
//! Asking is a harness driver's `models.list`: what it answers is handed to [`keep`]. A harness
//! never asked offers nothing but what [`offered`] is told may stand in for its answer, rather
//! than a guess.

use std::io;
use std::path::PathBuf;
use std::sync::LazyLock;
use std::time::{Duration, SystemTime};

use crate::wire::harness::Model;
use regex::Regex;
use serde_json::{Value, json};
use time::OffsetDateTime;
use time::format_description::BorrowedFormatItem;
use time::macros::format_description;

use super::loose;
use crate::places::{Places, atomic_write};

/// How old an answer may get before it is worth asking again unasked.
const STALE: Duration = Duration::from_secs(7 * 24 * 3600);

/// The account nobody made: the harness as this machine is signed in. No account may be called
/// so.
const LOCAL: &str = "_local";

const STAMP: &[BorrowedFormatItem<'_>] =
    format_description!("[year]-[month]-[day]T[hour]:[minute]:[second]Z");

/// What an account, and a harness, may be called.
static NAMED: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"^[A-Za-z0-9][A-Za-z0-9._-]*$").expect("a pattern of this file's")
});

/// What was last answered for one account, and when.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Catalogue {
    /// The moment, as it was written down, or "" for never.
    pub asked: String,
    /// In the order the harness gave them.
    pub models: Vec<Model>,
}

impl Catalogue {
    /// Whether it is too old to go on offering unasked, as one never asked for is.
    pub fn is_stale(&self, now: SystemTime) -> bool {
        let Ok(asked) = time::PrimitiveDateTime::parse(&self.asked, STAMP) else {
            return true;
        };
        OffsetDateTime::from(now) - asked.assume_utc() > STALE
    }

    /// What a prompt may name: what was answered, and else a row each for the models its driver
    /// `advises`, at every effort the harness has. A harness added by hand advises its hardest
    /// effort, so that there is a row to configure an agent by.
    pub fn offered(&self, advises: &[String], efforts: &[String], swarms: bool) -> Vec<Model> {
        if !self.models.is_empty() {
            return self.models.clone();
        }
        let row = |name: &String| Model {
            name: name.clone(),
            efforts: efforts.to_vec(),
            swarms: Some(swarms),
        };
        advises.iter().map(row).collect()
    }
}

/// Where the answer for one account is kept: `provider` its name, or "" for the one nobody made.
fn at(places: &Places, harness: &str, provider: &str) -> io::Result<PathBuf> {
    for one in [harness, provider] {
        if !one.is_empty() && !NAMED.is_match(one) || harness.is_empty() {
            let why = format!("{one:?} names no file of a catalogue.");
            return Err(io::Error::new(io::ErrorKind::InvalidInput, why));
        }
    }
    let provider = if provider.is_empty() { LOCAL } else { provider };
    let under = places.machine.join("models").join(harness);
    Ok(under.join(format!("{provider}.json")))
}

/// What is kept for one account: nothing where nothing readable is.
pub fn kept(places: &Places, harness: &str, provider: &str) -> Catalogue {
    let read = at(places, harness, provider).and_then(std::fs::read);
    let Some(said) = read.ok().and_then(|said| loose::read(&said)) else {
        return Catalogue::default();
    };
    let models = said.get("models").and_then(Value::as_array);
    let models = models.into_iter().flatten().filter_map(|one| {
        let name = one.get("name")?.as_str().filter(|name| !name.is_empty())?;
        let efforts = one.get("efforts")?.as_array()?;
        Some(Model {
            name: name.to_owned(),
            efforts: efforts.iter().map(|one| loose::text(Some(one))).collect(),
            swarms: Some(one.get("swarms").is_some_and(is_true)),
        })
    });
    Catalogue {
        asked: said["asked"].as_str().unwrap_or("").to_owned(),
        models: models.collect(),
    }
}

/// `bool(said)`.
fn is_true(said: &Value) -> bool {
    match said {
        Value::Null => false,
        Value::Bool(one) => *one,
        Value::Number(one) => one.as_f64() != Some(0.0),
        Value::String(one) => !one.is_empty(),
        Value::Array(one) => !one.is_empty(),
        Value::Object(one) => !one.is_empty(),
    }
}

/// Writes down what a harness answered `now` for one account, each model once, and gives what is
/// kept. None, said where its endpoint would not answer, leaves what is there.
pub fn keep(
    places: &Places,
    harness: &str,
    provider: &str,
    answered: Option<Vec<Model>>,
    now: SystemTime,
) -> io::Result<Vec<Model>> {
    let Some(answered) = answered else {
        return Ok(kept(places, harness, provider).models);
    };
    let mut models: Vec<Model> = Vec::new();
    for one in answered {
        if !one.name.is_empty() && models.iter().all(|other| other.name != one.name) {
            let swarms = Some(one.swarms == Some(true));
            models.push(Model { swarms, ..one });
        }
    }
    let asked = OffsetDateTime::from(now).format(STAMP);
    let rows = models
        .iter()
        .map(|one| json!({"name": one.name, "efforts": one.efforts, "swarms": one.swarms}));
    let said = json!({
        "asked": asked.map_err(io::Error::other)?,
        "models": rows.collect::<Vec<_>>(),
    });
    let said = ascii(&serde_json::to_string_pretty(&said)?) + "\n";
    let at = at(places, harness, provider)?;
    atomic_write(&at, said.as_bytes(), 0o600).map_err(io::Error::other)?;
    Ok(models)
}

/// Takes away what is kept for an account that is taken away.
pub fn forget(places: &Places, harness: &str, provider: &str) -> io::Result<()> {
    match std::fs::remove_file(at(places, harness, provider)?) {
        Err(why) if why.kind() != io::ErrorKind::NotFound => Err(why),
        _ => Ok(()),
    }
}

/// JSON with all that is not ASCII escaped, as Python writes it.
fn ascii(said: &str) -> String {
    let mut out = String::with_capacity(said.len());
    for one in said.chars() {
        if one < '\x7f' {
            out.push(one);
        } else {
            for unit in one.encode_utf16(&mut [0; 2]) {
                out.push_str(&format!("\\u{unit:04x}"));
            }
        }
    }
    out
}

#[cfg(test)]
mod tests;
