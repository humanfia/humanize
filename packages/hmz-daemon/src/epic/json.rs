//! The JSON of a record, read as Python reads it, and its values said as Python says them.
//!
//! What `json.loads` takes and `serde_json` does not is taken: `NaN` and the infinities, which
//! read as those words, half a surrogate pair, which reads as U+FFFD, and a number too large for
//! a float, which reads as an infinity. A decimal reads as the float nearest to it, always.

use hmz_wire::pyjson::{self, quoted};
use serde_json::{Map, Number, Value};

/// How deep a value may be nested: as deep as the stack of a thread of the daemon's holds.
pub const DEEPEST: usize = 256;

/// A value, or None for what is no JSON.
pub fn loads(data: &[u8]) -> Option<Value> {
    let mut reading = Reading::of(data)?;
    let said = reading.value(0)?;
    reading.ends().then_some(said)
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
    let mut reading = Reading::of(data)?;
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

struct Reading<'a> {
    text: &'a str,
    at: usize,
}

impl<'a> Reading<'a> {
    fn of(data: &'a [u8]) -> Option<Self> {
        let text = std::str::from_utf8(data).ok()?;
        let text = text.strip_prefix('\u{feff}').unwrap_or(text);
        let mut reading = Self { text, at: 0 };
        reading.spaces();
        Some(reading)
    }

    fn next(&self) -> Option<u8> {
        self.text.as_bytes().get(self.at).copied()
    }

    fn spaces(&mut self) {
        while matches!(self.next(), Some(b' ' | b'\t' | b'\n' | b'\r')) {
            self.at += 1;
        }
    }

    fn ends(&mut self) -> bool {
        self.spaces();
        self.at == self.text.len()
    }

    fn takes(&mut self, word: &str) -> bool {
        let there = self.text[self.at..].starts_with(word);
        self.at += if there { word.len() } else { 0 };
        there
    }

    fn value(&mut self, depth: usize) -> Option<Value> {
        if depth > DEEPEST {
            return None;
        }
        match self.next()? {
            b'"' => self.string().map(Value::String),
            b'{' => {
                let mut said = Map::new();
                self.members(|reading, key| {
                    let value = reading.value(depth + 1)?;
                    said.insert(key, value);
                    Some(())
                })?;
                Some(Value::Object(said))
            }
            b'[' => self.items(depth).map(Value::Array),
            _ => {
                for (word, value) in [
                    ("null", Value::Null),
                    ("true", Value::Bool(true)),
                    ("false", Value::Bool(false)),
                    ("NaN", "NaN".into()),
                    ("Infinity", "Infinity".into()),
                    ("-Infinity", "-Infinity".into()),
                ] {
                    if self.takes(word) {
                        return Some(value);
                    }
                }
                self.number()
            }
        }
    }

    fn items(&mut self, depth: usize) -> Option<Vec<Value>> {
        self.at += 1;
        let mut said = Vec::new();
        self.spaces();
        if self.takes("]") {
            return Some(said);
        }
        loop {
            self.spaces();
            said.push(self.value(depth + 1)?);
            self.spaces();
            if self.takes("]") {
                return Some(said);
            }
            self.takes(",").then_some(())?;
        }
    }

    /// Reads an object, `each` reading the value of every member as it is come to.
    fn members(&mut self, mut each: impl FnMut(&mut Self, String) -> Option<()>) -> Option<()> {
        self.takes("{").then_some(())?;
        self.spaces();
        if self.takes("}") {
            return Some(());
        }
        loop {
            self.spaces();
            let key = self.string()?;
            self.spaces();
            self.takes(":").then_some(())?;
            self.spaces();
            each(self, key)?;
            self.spaces();
            if self.takes("}") {
                return Some(());
            }
            self.takes(",").then_some(())?;
        }
    }

    fn string(&mut self) -> Option<String> {
        self.takes("\"").then_some(())?;
        let mut said = String::new();
        loop {
            let rest = &self.text[self.at..];
            let plain = rest.find(|one: char| one == '"' || one == '\\' || one < ' ')?;
            said.push_str(&rest[..plain]);
            self.at += plain + 1;
            match rest.as_bytes()[plain] {
                b'"' => return Some(said),
                b'\\' => said.push(self.escaped()?),
                _ => return None,
            }
        }
    }

    fn escaped(&mut self) -> Option<char> {
        let one = self.next()?;
        self.at += 1;
        Some(match one {
            b'"' | b'\\' | b'/' => one as char,
            b'b' => '\u{8}',
            b'f' => '\u{c}',
            b'n' => '\n',
            b'r' => '\r',
            b't' => '\t',
            b'u' => {
                let unit = self.unit()?;
                if (0xd800..0xdc00).contains(&unit) && self.text[self.at..].starts_with("\\u") {
                    let back = self.at;
                    self.at += 2;
                    let low = self.unit()?;
                    if (0xdc00..0xe000).contains(&low) {
                        let whole = 0x10000 + ((unit - 0xd800) << 10) + (low - 0xdc00);
                        return char::from_u32(whole);
                    }
                    self.at = back;
                }
                char::from_u32(unit).unwrap_or(char::REPLACEMENT_CHARACTER)
            }
            _ => return None,
        })
    }

    fn unit(&mut self) -> Option<u32> {
        let said = self.text.get(self.at..self.at + 4)?;
        said.bytes()
            .all(|one| one.is_ascii_hexdigit())
            .then_some(())?;
        self.at += 4;
        u32::from_str_radix(said, 16).ok()
    }

    fn digits(&mut self) -> usize {
        let from = self.at;
        while self.next().is_some_and(|one| one.is_ascii_digit()) {
            self.at += 1;
        }
        self.at - from
    }

    fn number(&mut self) -> Option<Value> {
        let from = self.at;
        self.takes("-");
        if !self.takes("0") && self.digits() == 0 {
            return None;
        }
        let mut whole = true;
        let back = self.at;
        if self.takes(".") {
            if self.digits() == 0 {
                self.at = back;
            } else {
                whole = false;
            }
        }
        let back = self.at;
        if self.takes("e") || self.takes("E") {
            let _ = self.takes("+") || self.takes("-");
            if self.digits() == 0 {
                self.at = back;
            } else {
                whole = false;
            }
        }
        let said = &self.text[from..self.at];
        if whole {
            if let Ok(one) = said.parse::<i64>() {
                return Some(one.into());
            }
            if let Ok(one) = said.parse::<u64>() {
                return Some(one.into());
            }
        }
        let float: f64 = said.parse().ok()?;
        Some(match Number::from_f64(float) {
            Some(one) => Value::Number(one),
            None => pyjson::repr(float).into(),
        })
    }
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
