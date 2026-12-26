//! Files of JSON lines, read as Python wrote them.

use hmz_wire::pyjson;
use serde_json::{Map, Value};

/// One line of a record.
pub type Event = Map<String, Value>;

/// Every line of a file of JSON lines read as an object, and whether each of them was one.
///
/// A last line without its newline is what a process was writing as it went, and no line; nor
/// is an empty one.
pub fn framed(data: &[u8]) -> (Vec<Event>, bool) {
    let complete = data.iter().rposition(|one| *one == b'\n').unwrap_or(0);
    let mut held = Vec::new();
    let mut whole = true;
    for line in data[..complete].split(|one| *one == b'\n') {
        if line.is_empty() {
            continue;
        }
        match parsed(line) {
            Some(Value::Object(said)) => held.push(said),
            _ => whole = false,
        }
    }
    (held, whole)
}

/// One JSON value, in what Python writes and takes too: half of a surrogate pair, and a number
/// that is not finite, which here is null.
pub fn parsed(said: &[u8]) -> Option<Value> {
    if let Ok(value) = serde_json::from_slice(said) {
        return Some(value);
    }
    serde_json::from_str(&mended(std::str::from_utf8(said).ok()?)).ok()
}

fn mended(said: &str) -> String {
    const WORDS: [&str; 3] = ["-Infinity", "Infinity", "NaN"];
    let half = |at: &str, most: u32| {
        let code = at.strip_prefix("\\u")?.get(..4)?;
        let code = u32::from_str_radix(code, 16).ok()?;
        (code & 0xfc00 == most).then_some(())
    };
    let mut held = String::with_capacity(said.len());
    let (mut rest, mut quoted) = (said, false);
    while let Some(one) = rest.chars().next() {
        let mut cut = one.len_utf8();
        if !quoted {
            if let Some(word) = WORDS.iter().find(|word| rest.starts_with(**word)) {
                held.push_str("null");
                rest = &rest[word.len()..];
                continue;
            }
            quoted = one == '"';
        } else if one == '"' {
            quoted = false;
        } else if one == '\\' {
            if half(rest, 0xd800).is_some() && half(&rest[6..], 0xdc00).is_some() {
                cut = 12;
            } else if half(rest, 0xd800).or(half(rest, 0xdc00)).is_some() {
                held.push_str("\\ufffd");
                rest = &rest[6..];
                continue;
            } else {
                cut += rest[1..].chars().next().map_or(0, char::len_utf8);
            }
        }
        held.push_str(&rest[..cut]);
        rest = &rest[cut..];
    }
    held
}

/// What a value says as text, where a record may say anything: "" for nothing at all.
pub fn text(said: Option<&Value>) -> String {
    said.filter(|said| truth(Some(said)))
        .map_or_else(String::new, spelled)
}

/// A value as the text Python makes of it, which is what other versions show.
pub fn spelled(said: &Value) -> String {
    match said {
        Value::String(said) => said.clone(),
        said => repr(said),
    }
}

/// The same as Python shows a value, a text in it quoted.
pub(super) fn repr(said: &Value) -> String {
    let all = |all: Vec<String>| all.join(", ");
    match said {
        Value::Null => "None".to_owned(),
        Value::Bool(true) => "True".to_owned(),
        Value::Bool(false) => "False".to_owned(),
        Value::Number(one) if one.is_f64() => pyjson::repr(one.as_f64().unwrap_or_default()),
        Value::Number(one) => one.to_string(),
        Value::String(said) => pyjson::quoted(said),
        Value::Array(held) => format!("[{}]", all(held.iter().map(repr).collect())),
        Value::Object(held) => {
            let held = held.iter();
            let held = held.map(|(name, one)| format!("{}: {}", pyjson::quoted(name), repr(one)));
            format!("{{{}}}", all(held.collect()))
        }
    }
}

/// Whether a value says anything: neither null, false, nought nor empty.
pub fn truth(said: Option<&Value>) -> bool {
    match said {
        None | Some(Value::Null) => false,
        Some(Value::Bool(said)) => *said,
        Some(Value::Number(said)) => said.as_f64() != Some(0.0),
        Some(Value::String(said)) => !said.is_empty(),
        Some(Value::Array(said)) => !said.is_empty(),
        Some(Value::Object(said)) => !said.is_empty(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn a_line_cut_short_is_none_and_a_bad_one_is_said() {
        let (held, whole) = framed(b"{\"a\": 1}\n\n{\"b\": 2}\n{\"c\"");
        assert_eq!((held.len(), whole), (2, true));
        assert!(!framed(b"[1]\n").1);
        assert!(!framed(b"{\n{}\n").1);
        assert_eq!(framed(b"{}"), (Vec::new(), true));
    }

    #[test]
    fn what_python_writes_is_read() {
        let said = br#"{"a": "x\ud800\\ud801\"NaN", "b": [NaN, -Infinity], "c": "\ud83d\ude00"}"#;
        let expected = json!({"a": "x\u{fffd}\\ud801\"NaN", "b": [null, null], "c": "\u{1f600}"});
        assert_eq!(parsed(said), Some(expected));
        assert_eq!(parsed(b"{\"a\": \"\xff\"}"), None);
        assert_eq!(parsed(b"\"\\ud800\\u00"), None);
    }

    #[test]
    fn what_is_no_text_is_said_as_python_says_it() {
        for (said, text_) in [
            (json!(null), ""),
            (json!(0), ""),
            (json!(5), "5"),
            (json!(1.0), "1.0"),
            (json!(true), "True"),
            (json!([]), ""),
            (json!("a"), "a"),
        ] {
            assert_eq!(text(Some(&said)), text_);
        }
    }
}
