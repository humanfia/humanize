//! How the text of a value is read, and what is said of one that cannot be.

use crate::wire::pyjson;
use serde_json::{Map, Number, Value};

use super::DEEPEST;

/// A text, and how far it was read.
pub(super) struct Reading<'a> {
    pub text: &'a str,
    pub at: usize,
    /// What kept it from being read further, and where.
    wrong: Option<(&'static str, usize)>,
}

/// Why `loads` reads nothing of what it is given, in the words of `json.loads`.
pub fn why_not(data: &[u8]) -> String {
    let mut reading = match Reading::of(data) {
        Ok(reading) => reading,
        Err(why) => return why,
    };
    reading.whole();
    let Some((why, at)) = reading.wrong else {
        return "it is nested too deep".to_owned();
    };
    let before = &reading.text[..at];
    let line = before.matches('\n').count() + 1;
    let column = before.chars().rev().take_while(|one| *one != '\n').count() + 1;
    let at = before.chars().count();
    format!("{why}: line {line} column {column} (char {at})")
}

/// What Python says of bytes that are no text.
fn undecoded(data: &[u8], why: std::str::Utf8Error) -> String {
    let at = why.valid_up_to();
    let last = why.error_len().map_or(data.len(), |many| at + many) - 1;
    let of = if last == at {
        format!("byte {:#04x} in position {at}", data[at])
    } else {
        format!("bytes in position {at}-{last}")
    };
    let why = match (why.error_len(), data[at]) {
        (None, _) => "unexpected end of data",
        (_, 0xc2..=0xf4) => "invalid continuation byte",
        _ => "invalid start byte",
    };
    format!("'utf-8' codec can't decode {of}: {why}")
}

impl<'a> Reading<'a> {
    pub fn of(data: &'a [u8]) -> Result<Self, String> {
        let data = data.strip_prefix("\u{feff}".as_bytes()).unwrap_or(data);
        let text = std::str::from_utf8(data).map_err(|why| undecoded(data, why))?;
        let mut reading = Self {
            text,
            at: 0,
            wrong: None,
        };
        reading.spaces();
        Ok(reading)
    }

    /// The one value the text is of.
    pub fn whole(&mut self) -> Option<Value> {
        let said = self.value(0)?;
        self.spaces();
        if self.at < self.text.len() {
            return self.stops("Extra data", self.at);
        }
        Some(said)
    }

    fn stops<T>(&mut self, why: &'static str, at: usize) -> Option<T> {
        self.wrong = Some((why, at));
        None
    }

    fn next(&self) -> Option<u8> {
        self.text.as_bytes().get(self.at).copied()
    }

    fn spaces(&mut self) {
        while matches!(self.next(), Some(b' ' | b'\t' | b'\n' | b'\r')) {
            self.at += 1;
        }
    }

    fn takes(&mut self, word: &str) -> bool {
        let there = self.text[self.at..].starts_with(word);
        self.at += if there { word.len() } else { 0 };
        there
    }

    pub fn value(&mut self, depth: usize) -> Option<Value> {
        if depth > DEEPEST {
            return None;
        }
        let from = self.at;
        match self.next().unwrap_or_default() {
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
                match self.number() {
                    None => self.stops("Expecting value", from),
                    said => said,
                }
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
            self.goes_on("Illegal trailing comma before end of array", b']')?;
        }
    }

    /// Takes the comma between two of what `end` ends.
    fn goes_on(&mut self, trailing: &'static str, end: u8) -> Option<()> {
        let from = self.at;
        if !self.takes(",") {
            return self.stops("Expecting ',' delimiter", from);
        }
        self.spaces();
        if self.next() == Some(end) {
            return self.stops(trailing, from);
        }
        Some(())
    }

    /// Reads an object, `each` reading the value of every member as it is come to.
    pub fn members(&mut self, mut each: impl FnMut(&mut Self, String) -> Option<()>) -> Option<()> {
        self.takes("{").then_some(())?;
        self.spaces();
        if self.takes("}") {
            return Some(());
        }
        loop {
            self.spaces();
            if self.next() != Some(b'"') {
                let why = "Expecting property name enclosed in double quotes";
                return self.stops(why, self.at);
            }
            let key = self.string()?;
            self.spaces();
            if !self.takes(":") {
                return self.stops("Expecting ':' delimiter", self.at);
            }
            self.spaces();
            each(self, key)?;
            self.spaces();
            if self.takes("}") {
                return Some(());
            }
            self.goes_on("Illegal trailing comma before end of object", b'}')?;
        }
    }

    fn string(&mut self) -> Option<String> {
        let from = self.at;
        self.takes("\"").then_some(())?;
        let mut said = String::new();
        loop {
            let rest = &self.text[self.at..];
            let Some(plain) = rest.find(|one: char| one == '"' || one == '\\' || one < ' ') else {
                return self.stops("Unterminated string starting at", from);
            };
            said.push_str(&rest[..plain]);
            self.at += plain + 1;
            match rest.as_bytes()[plain] {
                b'"' => return Some(said),
                b'\\' if self.next().is_none() => {
                    return self.stops("Unterminated string starting at", from);
                }
                b'\\' => said.push(self.escaped()?),
                _ => return self.stops("Invalid control character at", self.at - 1),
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
            _ => return self.stops("Invalid \\escape", self.at - 2),
        })
    }

    fn unit(&mut self) -> Option<u32> {
        let said = self.text.get(self.at..self.at + 4);
        let said = said.filter(|said| said.bytes().all(|one| one.is_ascii_hexdigit()));
        // What it is in goes on, or it is taken for no whole one.
        let Some(said) = said.filter(|_| self.at + 4 < self.text.len()) else {
            return self.stops("Invalid \\uXXXX escape", self.at - 1);
        };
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
