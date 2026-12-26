//! What a request says, read: its numbers, its bytes, and its paths.

use base64::Engine;
use base64::alphabet;
use base64::engine::general_purpose::STANDARD;
use base64::engine::{GeneralPurpose, GeneralPurposeConfig};
use serde_json::{Map, Value};

use super::no;
use crate::seam::Failure;

/// The members of a `json!` object.
pub(super) fn members(said: Value) -> Map<String, Value> {
    match said {
        Value::Object(said) => said,
        _ => Map::new(),
    }
}

/// A parameter that is a number, and `default` where it is left out.
pub(super) fn int(said: &Map<String, Value>, key: &str, default: i64) -> Result<i64, Failure> {
    match said.get(key) {
        None | Some(Value::Null) => Ok(default),
        Some(Value::Number(one)) => Ok(one
            .as_i64()
            .unwrap_or_else(|| one.as_f64().unwrap_or(0.0) as i64)),
        Some(_) => Err(no(format!("{key} is a number"))),
    }
}

pub(super) fn flag(said: &Map<String, Value>, key: &str) -> bool {
    said.get(key).and_then(Value::as_bool).unwrap_or(false)
}

/// The path said, or the working directory.
pub(super) fn path(said: &Map<String, Value>) -> Result<&str, Failure> {
    match said.get("path") {
        None | Some(Value::Null) => Ok("."),
        Some(Value::String(path)) if path.is_empty() => Ok("."),
        Some(Value::String(path)) => Ok(path),
        Some(_) => Err(no("path is text")),
    }
}

/// The bytes of `data`, in base64.
pub(super) fn data(said: &Map<String, Value>) -> Result<Vec<u8>, Failure> {
    let data = said.get("data").and_then(Value::as_str);
    data.and_then(decoded).ok_or_else(|| no("data is base64"))
}

/// What base64 spells: padded, and with whatever its last bits are left at.
pub(super) fn decoded(data: &str) -> Option<Vec<u8>> {
    const LENIENT: GeneralPurpose = GeneralPurpose::new(
        &alphabet::STANDARD,
        GeneralPurposeConfig::new().with_decode_allow_trailing_bits(true),
    );
    LENIENT.decode(data).ok()
}

pub(super) fn encoded(data: impl AsRef<[u8]>) -> String {
    STANDARD.encode(data)
}

/// A path written plainly: with no `.`, no `//`, and each `..` taken back.
pub(super) fn normal(path: &str) -> String {
    let rooted = path.starts_with('/');
    let mut kept: Vec<&str> = Vec::new();
    for part in path.split('/') {
        match part {
            "" | "." => {}
            ".." if kept.last().is_some_and(|last| *last != "..") => {
                kept.pop();
            }
            ".." if rooted => {}
            part => kept.push(part),
        }
    }
    match (rooted, kept.join("/")) {
        (true, whole) => format!("/{whole}"),
        (false, whole) if whole.is_empty() => ".".to_owned(),
        (false, whole) => whole,
    }
}

pub(super) fn joined(under: &str, path: &str) -> String {
    if path.starts_with('/') || under.is_empty() {
        return path.to_owned();
    }
    format!("{}/{path}", under.trim_end_matches('/'))
}

/// A path as a driver is given it: whole, its `..` left for the machine to take after the links
/// before them, so that two names that are two files are never one here.
pub(super) fn named(workdir: &str, path: &str) -> String {
    let whole = match path.split('/').next() {
        Some("" | "~") => path.to_owned(),
        _ => joined(workdir, path),
    };
    match whole.trim_end_matches('/') {
        "" => "/".to_owned(),
        whole => whole.to_owned(),
    }
}

pub(super) fn is_under(path: &str, above: &str) -> bool {
    let above = above.trim_end_matches('/');
    let rest = path.strip_prefix(above);
    rest.is_some_and(|rest| rest.is_empty() || rest.starts_with('/'))
}
