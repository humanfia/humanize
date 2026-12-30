//! The JSON of a record, read as Python reads it, and its values said as Python says them.
//!
//! What `json.loads` takes and `serde_json` does not is taken: `NaN` and the infinities, which
//! read as those words, half a surrogate pair, which reads as U+FFFD, and a number too large for
//! a float, which reads as an infinity. A decimal reads as the float nearest to it, always.

mod reading;

use crate::wire::pyjson::{self, quoted};
use serde_json::{Map, Value};

use reading::Reading;
pub use reading::why_not;

/// How deep a value may be nested: as deep as the stack of a thread of the daemon's holds.
pub const DEEPEST: usize = 256;

/// A value, or None for what is no JSON.
pub fn loads(data: &[u8]) -> Option<Value> {
    Reading::of(data).ok()?.whole()
}

/// An object, or None for anything else.
pub fn object(data: &[u8]) -> Option<Map<String, Value>> {
    match loads(data) {
        Some(Value::Object(said)) => Some(said),
        _ => None,
    }
}

/// One member of an object, as the text it is written in: its last, where it is there twice.
pub fn written<'a>(data: &'a [u8], name: &str) -> Option<&'a str> {
    let mut reading = Reading::of(data).ok()?;
    let mut found = None;
    reading.members(|reading, key| {
        let from = reading.at;
        reading.value(1)?;
        if key == name {
            found = Some(&reading.text[from..reading.at]);
        }
        Some(())
    })?;
    found
}

/// `bool(value)`.
pub fn truthy(said: &Value) -> bool {
    match said {
        Value::Null => false,
        Value::Bool(one) => *one,
        Value::Number(one) => one.as_f64() != Some(0.0),
        Value::String(one) => !one.is_empty(),
        Value::Array(all) => !all.is_empty(),
        Value::Object(all) => !all.is_empty(),
    }
}

/// `str(value or "")`, of a member that may not be there.
pub fn text(said: Option<&Value>) -> String {
    match said {
        Some(Value::String(one)) => one.clone(),
        Some(one) if truthy(one) => repr(one),
        _ => String::new(),
    }
}

/// `type(value).__name__`.
pub fn kind(said: Option<&Value>) -> &'static str {
    match said {
        None | Some(Value::Null) => "NoneType",
        Some(Value::Bool(_)) => "bool",
        Some(Value::Number(one)) if one.is_f64() => "float",
        Some(Value::Number(_)) => "int",
        Some(Value::String(_)) => "str",
        Some(Value::Array(_)) => "list",
        Some(Value::Object(_)) => "dict",
    }
}

/// `repr(value)`.
pub fn repr(said: &Value) -> String {
    let all = |all: Vec<String>| all.join(", ");
    match said {
        Value::Null => "None".to_owned(),
        Value::Bool(one) => if *one { "True" } else { "False" }.to_owned(),
        Value::Number(one) => match one.as_f64() {
            Some(float) if one.is_f64() => pyjson::repr(float),
            _ => one.to_string(),
        },
        Value::String(one) => quoted(one),
        Value::Array(items) => format!("[{}]", all(items.iter().map(repr).collect())),
        Value::Object(members) => {
            let members = members.iter();
            let said = members.map(|(key, one)| format!("{}: {}", quoted(key), repr(one)));
            format!("{{{}}}", all(said.collect()))
        }
    }
}

/// `reprlib.repr(value)`: as `repr`, what is long in it cut short.
pub fn short(said: &Value) -> String {
    shortened(said, 6)
}

fn cut(said: &str, most: usize) -> String {
    let all: Vec<char> = said.chars().collect();
    if all.len() <= most {
        return said.to_owned();
    }
    let head = (most - 3) / 2;
    let tail = most - 3 - head;
    let (head, tail) = (&all[..head], &all[all.len() - tail..]);
    format!("{}...{}", String::from_iter(head), String::from_iter(tail))
}

fn shortened(said: &Value, level: usize) -> String {
    match said {
        Value::String(one) => {
            let all: Vec<char> = one.chars().collect();
            let shown = quoted(&all.iter().take(30).collect::<String>());
            if shown.chars().count() <= 30 {
                return shown;
            }
            // A slice from before the beginning is one from the end.
            let from = match all.len().checked_sub(14) {
                Some(from) => from,
                None => all.len().saturating_sub(14 - all.len()),
            };
            let ends = all[..13.min(all.len())].iter().chain(&all[from..]);
            let ends: Vec<char> = quoted(&ends.collect::<String>()).chars().collect();
            let head = &ends[..13.min(ends.len())];
            let tail = &ends[ends.len().saturating_sub(14)..];
            format!("{}...{}", String::from_iter(head), String::from_iter(tail))
        }
        Value::Number(one) if !one.is_f64() => cut(&repr(said), 40),
        Value::Array(items) => {
            if level == 0 && !items.is_empty() {
                return "[...]".to_owned();
            }
            let shown = items.iter().take(6).map(|one| shortened(one, level - 1));
            let mut shown: Vec<String> = shown.collect();
            if items.len() > 6 {
                shown.push("...".to_owned());
            }
            format!("[{}]", shown.join(", "))
        }
        Value::Object(members) if members.is_empty() => "{}".to_owned(),
        Value::Object(_) if level == 0 => "{...}".to_owned(),
        Value::Object(members) => {
            let mut keys: Vec<&String> = members.keys().collect();
            keys.sort();
            let shown = keys.iter().take(4).map(|key| {
                let named = shortened(&Value::String((*key).clone()), level - 1);
                format!("{named}: {}", shortened(&members[*key], level - 1))
            });
            let mut shown: Vec<String> = shown.collect();
            if members.len() > 4 {
                shown.push("...".to_owned());
            }
            format!("{{{}}}", shown.join(", "))
        }
        _ => cut(&repr(said), 30),
    }
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;

    #[test]
    fn json_is_read_as_python_reads_it() {
        let read = |said: &str| loads(said.as_bytes());
        for (said, value) in [
            (r#" {"a": [1, -2.5, 1e3], "a": null} "#, json!({"a": null})),
            (
                "[NaN, Infinity, -Infinity]",
                json!(["NaN", "Infinity", "-Infinity"]),
            ),
            ("1e999", json!("Infinity")),
            ("-0", json!(0)),
            ("18446744073709551615", json!(u64::MAX)),
            ("0.1234567890123456789", json!(0.123_456_789_012_345_68)),
            (r#""\ud83d\ude00\ud800x\/""#, json!("\u{1f600}\u{fffd}x/")),
            (r#""\ud800\u0041""#, json!("\u{fffd}A")),
            ("\u{feff}{}", json!({})),
            ("[]", json!([])),
        ] {
            assert_eq!(read(said), Some(value), "{said}");
        }
        for said in [
            "",
            "{",
            "[1,]",
            "{\"a\":1,}",
            "01",
            "1.",
            ".5",
            "+1",
            "'a'",
            "\"\n\"",
            "\"\\x\"",
            "nul",
            "{} {}",
            "{\"a\" 1}",
            "{1: 2}",
            "\"\\u12g4\"",
            "[1 2]",
        ] {
            assert_eq!(read(said), None, "{said}");
        }
        assert_eq!(loads(b"\"\xff\""), None);
        let line = br#"{"t": "set", "value": 1, "value":  {"n": NaN, "b": 1.50} }"#;
        assert_eq!(written(line, "value"), Some(r#"{"n": NaN, "b": 1.50}"#));
        assert_eq!(written(line, "none"), None);
        let nested = |deep: usize| format!("{}{}", "{\"a\":[".repeat(deep), "]}".repeat(deep));
        assert!(read(&nested(128)).is_some());
        assert_eq!(read(&nested(5000)), None);
    }

    /// In the words of Python 3.14.
    #[test]
    fn what_is_no_json_is_said_as_python_says_it() {
        for (data, why) in [
            (b"".as_slice(), "Expecting value: line 1 column 1 (char 0)"),
            (b" \n ", "Expecting value: line 2 column 2 (char 3)"),
            (
                b"{",
                "Expecting property name enclosed in double quotes: line 1 column 2 (char 1)",
            ),
            (
                b"[1,]",
                "Illegal trailing comma before end of array: line 1 column 3 (char 2)",
            ),
            (
                b"{\"a\":1 , }",
                "Illegal trailing comma before end of object: line 1 column 8 (char 7)",
            ),
            (
                b"[1 2]",
                "Expecting ',' delimiter: line 1 column 4 (char 3)",
            ),
            (
                b"{\"a\" 1}",
                "Expecting ':' delimiter: line 1 column 6 (char 5)",
            ),
            (
                b"{1: 2}",
                "Expecting property name enclosed in double quotes: line 1 column 2 (char 1)",
            ),
            (b"{\"a\":}", "Expecting value: line 1 column 6 (char 5)"),
            (b"nul", "Expecting value: line 1 column 1 (char 0)"),
            (b"01", "Extra data: line 1 column 2 (char 1)"),
            (b"{}\n {}", "Extra data: line 2 column 2 (char 4)"),
            (
                b"\"\xc3\xa9\n\"",
                "Invalid control character at: line 1 column 3 (char 2)",
            ),
            (
                b"{\"a\": \"b",
                "Unterminated string starting at: line 1 column 7 (char 6)",
            ),
            (
                b"\"a\\",
                "Unterminated string starting at: line 1 column 1 (char 0)",
            ),
            (b"\"a\\x\"", "Invalid \\escape: line 1 column 3 (char 2)"),
            (
                b"\"\\u12g4\"",
                "Invalid \\uXXXX escape: line 1 column 3 (char 2)",
            ),
            (
                b"\"\\u1234",
                "Invalid \\uXXXX escape: line 1 column 3 (char 2)",
            ),
            (
                b"\"\\ud83d\\ude0\"",
                "Invalid \\uXXXX escape: line 1 column 9 (char 8)",
            ),
            (
                b"{\n \"\xc3\xa9\": 1,\n \"b\": ?\n}",
                "Expecting value: line 3 column 7 (char 17)",
            ),
            (
                b"\xef\xbb\xbf\"\xff\"",
                "'utf-8' codec can't decode byte 0xff in position 1: invalid start byte",
            ),
            (
                b"\"\xe2\x82\"",
                "'utf-8' codec can't decode bytes in position 1-2: invalid continuation byte",
            ),
            (
                b"\"\xe2\x82",
                "'utf-8' codec can't decode bytes in position 1-2: unexpected end of data",
            ),
            (
                b"\"\xc3",
                "'utf-8' codec can't decode byte 0xc3 in position 1: unexpected end of data",
            ),
            (
                b"\"\xed \"",
                "'utf-8' codec can't decode byte 0xed in position 1: invalid continuation byte",
            ),
        ] {
            assert_eq!(loads(data), None, "{why}");
            assert_eq!(why_not(data), why);
        }
        let nested = "[".repeat(5000);
        assert_eq!(why_not(nested.as_bytes()), "it is nested too deep");
    }

    #[test]
    fn values_are_said_as_python_says_them() {
        assert_eq!(text(Some(&json!(0))), "");
        assert_eq!(
            text(Some(&json!([true, null, "a'b", 1.0]))),
            "[True, None, \"a'b\", 1.0]"
        );
        assert_eq!(
            short(&json!("abcdefghijklmnopqrstuvwxyz0123456789")),
            "'abcdefghijkl...xyz0123456789'"
        );
        assert_eq!(
            short(&json!([1, 2, 3, 4, 5, 6, 7])),
            "[1, 2, 3, 4, 5, 6, ...]"
        );
        assert_eq!(
            short(&json!({"e": 1, "d": 2, "c": {"x": []}, "b": 4, "a": 5})),
            "{'a': 5, 'b': 4, 'c': {'x': []}, 'd': 2, ...}"
        );
    }
}
