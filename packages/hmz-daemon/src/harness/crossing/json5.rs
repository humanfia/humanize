//! JSON as the CLIs read their settings: with comments, trailing commas and all else JSON5 allows.
//!
//! It is read to be looked through for what it might have a CLI do, so what could be read in two
//! ways is read as both, or not at all, and what cannot be read is said to be so. Numbers are all
//! one: of none is asked which it is.

use serde_json::{Map, Value};

/// How deep a value may be nested.
const DEEPEST: usize = 128;

/// The one value of a text, or None where it is none.
pub fn read(text: &str) -> Option<Value> {
    let mut reading = Reading { rest: text };
    let said = reading.value(0)?;
    reading.spaces()?;
    reading.rest.is_empty().then_some(said)
}

/// What some CLIs write a variable, or a file, into the text for, up to the next `}`, before they
/// read it.
const FILLED: [&str; 2] = ["{env:", "{file:"];

fn is_filled(text: &str) -> bool {
    FILLED.iter().any(|one| text.contains(one))
}

/// Whether what is written into a text in quotes stays within that: where each begins and ends in
/// it, no backslash is directly before one, and none may be made of what is around another once
/// that is written in. Any other `{` is a text like all else.
fn stays_in(text: &str) -> bool {
    // With each that ends in the place of what is written for it, which no text may hold itself.
    const WRITTEN: char = '\0';
    let mut left = String::new();
    let mut rest = text;
    while let Some(at) = rest.find('{') {
        left.push_str(&rest[..at]);
        rest = &rest[at..];
        if let Some(begun) = FILLED.iter().find_map(|one| rest.strip_prefix(one)) {
            // Each is looked for to its end but once: the first that has none ends all of it.
            if left.ends_with('\\') {
                return false;
            }
            let Some((_, after)) = begun.split_once('}') else {
                return false;
            };
            left.push(WRITTEN);
            rest = after;
        } else {
            left.push('{');
            rest = &rest[1..];
        }
    }
    left.push_str(rest);
    let may_be = |after: &str, name: &str| {
        let own = after.split(WRITTEN).next().unwrap_or_default();
        own.len() < after.len() && name.starts_with(own)
    };
    let mut after = left.split('{').skip(1);
    !after.any(|after| FILLED.iter().any(|one| may_be(after, &one[1..])))
}

struct Reading<'a> {
    rest: &'a str,
}

/// Whether a name may begin with it, or, not being the first, go on with it.
fn names(one: char, first: bool) -> bool {
    one == '$' || one == '_' || one.is_alphabetic() || !first && one.is_alphanumeric()
}

/// Puts a member where one of its name may be, neither being lost: of two of a name, some read
/// the last and some all of both.
fn joins(into: &mut Map<String, Value>, key: String, value: Value) {
    match (into.get_mut(&key), value) {
        (Some(Value::Object(held)), Value::Object(more)) => {
            for (key, value) in more {
                joins(held, key, value);
            }
        }
        (Some(Value::Array(held)), Value::Array(more)) => held.extend(more),
        (Some(held), value) if super::says(held) && !super::says(&value) => {}
        (_, value) => {
            into.insert(key, value);
        }
    }
}

impl Reading<'_> {
    fn next(&self) -> Option<char> {
        self.rest.chars().next()
    }

    fn takes(&mut self, word: &str) -> bool {
        let rest = self.rest.strip_prefix(word);
        self.rest = rest.unwrap_or(self.rest);
        rest.is_some()
    }

    /// Passes over white space and comments, None being for one that does not end, or that may
    /// end elsewhere to others.
    fn spaces(&mut self) -> Option<()> {
        loop {
            // What JavaScript takes for white space, U+0085 being none.
            let of = |one: char| one.is_whitespace() && one != '\u{85}' || one == '\u{feff}';
            self.rest = self.rest.trim_start_matches(of);
            if self.takes("//") {
                let (said, rest) = match self.rest.find('\n') {
                    Some(at) => {
                        let (said, rest) = self.rest.split_at(at);
                        (said.strip_suffix('\r').unwrap_or(said), rest)
                    }
                    None => (self.rest, ""),
                };
                if said.contains(['\r', '\u{2028}', '\u{2029}']) || is_filled(said) {
                    return None;
                }
                self.rest = rest;
            } else if self.takes("/*") {
                let (said, rest) = self.rest.split_once("*/")?;
                if is_filled(said) {
                    return None;
                }
                self.rest = rest;
            } else {
                return Some(());
            }
        }
    }

    fn value(&mut self, depth: usize) -> Option<Value> {
        if depth > DEEPEST {
            return None;
        }
        self.spaces()?;
        match self.next()? {
            '{' => self.object(depth),
            '[' => self.array(depth),
            '"' | '\'' => self.string(false).map(Value::String),
            _ => self.word(),
        }
    }

    /// Takes what stands between two members, and says whether `end` came instead.
    fn ends(&mut self, end: &str) -> Option<bool> {
        self.spaces()?;
        if self.takes(end) {
            return Some(true);
        }
        self.takes(",").then_some(())?;
        self.spaces()?;
        Some(self.takes(end))
    }

    fn object(&mut self, depth: usize) -> Option<Value> {
        if FILLED.iter().any(|one| self.rest.starts_with(one)) {
            return None;
        }
        self.takes("{");
        self.spaces()?;
        let mut said = Map::new();
        let mut over = self.takes("}");
        while !over {
            let key = match self.next()? {
                '"' | '\'' => self.string(true)?,
                _ => self.name()?,
            };
            self.spaces()?;
            self.takes(":").then_some(())?;
            joins(&mut said, key, self.value(depth + 1)?);
            over = self.ends("}")?;
        }
        Some(Value::Object(said))
    }

    fn array(&mut self, depth: usize) -> Option<Value> {
        self.takes("[");
        self.spaces()?;
        let mut said = Vec::new();
        let mut over = self.takes("]");
        while !over {
            said.push(self.value(depth + 1)?);
            over = self.ends("]")?;
        }
        Some(Value::Array(said))
    }

    fn name(&mut self) -> Option<String> {
        let mut said = String::new();
        while let Some(one) = self.next() {
            let one = if self.takes("\\u") {
                self.unit(4).and_then(char::from_u32)?
            } else if names(one, said.is_empty()) {
                self.rest = &self.rest[one.len_utf8()..];
                one
            } else {
                break;
            };
            names(one, said.is_empty()).then(|| said.push(one))?;
        }
        (!said.is_empty()).then_some(said)
    }

    /// So many hexadecimal digits.
    fn unit(&mut self, digits: usize) -> Option<u32> {
        let said = self.rest.get(..digits)?;
        let all = said.bytes().all(|one| one.is_ascii_hexdigit());
        self.rest = &self.rest[digits..];
        all.then(|| u32::from_str_radix(said, 16).ok())?
    }

    /// A text in quotes, `names` being whether it is what a member is called.
    fn string(&mut self, names: bool) -> Option<String> {
        let quote = self.next()?;
        self.rest = &self.rest[1..];
        let whole = self.rest;
        let mut said = String::new();
        loop {
            let one = self.next()?;
            self.rest = &self.rest[one.len_utf8()..];
            match one {
                one if one == quote => {
                    let text = &whole[..whole.len() - self.rest.len() - 1];
                    // What is written in is made to fit between double quotes alone.
                    let fits = !names && quote == '"' && stays_in(text);
                    return (fits || !is_filled(text)).then_some(said);
                }
                '\n' | '\r' => return None,
                '\\' => said.extend(self.escaped()?),
                one => said.push(one),
            }
        }
    }

    /// What an escape stands for, which at the end of a line is nothing.
    #[expect(clippy::option_option, reason = "nothing is not what is wrong")]
    fn escaped(&mut self) -> Option<Option<char>> {
        let one = self.next()?;
        self.rest = &self.rest[one.len_utf8()..];
        Some(Some(match one {
            'b' => '\u{8}',
            'f' => '\u{c}',
            'n' => '\n',
            'r' => '\r',
            't' => '\t',
            'v' => '\u{b}',
            '0' => '\0',
            'x' => char::from_u32(self.unit(2)?)?,
            'u' => {
                let high = self.unit(4)?;
                let back = self.rest;
                let low = self.takes("\\u").then(|| self.unit(4)).flatten();
                match (high, low) {
                    (0xd800..0xdc00, Some(low @ 0xdc00..0xe000)) => {
                        char::from_u32(0x10000 + ((high - 0xd800) << 10) + (low - 0xdc00))?
                    }
                    _ => {
                        self.rest = back;
                        char::from_u32(high).unwrap_or(char::REPLACEMENT_CHARACTER)
                    }
                }
            }
            '\r' => {
                self.takes("\n");
                return Some(None);
            }
            '\n' | '\u{2028}' | '\u{2029}' => return Some(None),
            one => one,
        }))
    }

    fn word(&mut self) -> Option<Value> {
        let within = |one: char| one.is_ascii_alphanumeric() || matches!(one, '+' | '-' | '.');
        let end = self.rest.find(|one| !within(one));
        let (word, rest) = self.rest.split_at(end.unwrap_or(self.rest.len()));
        self.rest = rest;
        let unsigned = word.strip_prefix(['+', '-']).unwrap_or(word);
        let hex = unsigned
            .strip_prefix("0x")
            .or(unsigned.strip_prefix("0X"))
            .filter(|one| !one.is_empty());
        let is_number = match hex {
            Some(hex) => hex.bytes().all(|one| one.is_ascii_hexdigit()),
            None => {
                matches!(unsigned, "Infinity" | "NaN")
                    || unsigned.starts_with(|one: char| one.is_ascii_digit() || one == '.')
                        && unsigned.parse::<f64>().is_ok()
            }
        };
        match word {
            "null" => Some(Value::Null),
            "true" => Some(true.into()),
            "false" => Some(false.into()),
            _ => is_number.then(|| 0.into()),
        }
    }
}

#[cfg(test)]
mod tests {
    use proptest::prelude::*;
    use serde_json::json;

    use super::*;

    #[test]
    fn json5_is_read() {
        let deep = |deep: usize| format!("{}{}", "[".repeat(deep), "]".repeat(deep));
        for (said, value) in [
            (
                "\u{feff}{\n // mine\n \"a\": [1, 2,], /* */ }",
                json!({"a": [0, 0]}),
            ),
            (
                "{a: 'x\\'\"', $b_1: +.5, 'c': 0xfF}",
                json!({"a": "x'\"", "$b_1": 0, "c": 0}),
            ),
            (
                "[Infinity, -NaN, 5., 1e3, null, true, false]",
                json!([0, 0, 0, 0, null, true, false]),
            ),
            (
                r#"["\u0041\x42\ud83d\ude00\ud800", "a\
b"]"#,
                json!(["AB\u{1f600}\u{fffd}", "ab"]),
            ),
            (r#"{"h\u006f": 1, h\u006f: null}"#, json!({"ho": 0})),
            // Said twice, some read it as the last and some as both.
            (r#"{"a": {"b": [1]}, "a": {}}"#, json!({"a": {"b": [0]}})),
            (r#"{"a": "x", "a": ""}"#, json!({"a": "x"})),
            ("{}//", json!({})),
        ] {
            assert_eq!(read(said), Some(value), "{said}");
        }
        for said in [
            "",
            "{",
            "[1",
            "{a}",
            "{a:}",
            "[,]",
            "{} {}",
            "'a",
            "\"\n\"",
            "/* {}",
            "nul",
            "0x",
            "--1",
            "1 2",
            "{1: 2}",
            "[1 2]",
            "\"\\u12g4\"",
            "{}\u{85}",
        ] {
            assert_eq!(read(said), None, "{said}");
        }
        for said in ["{} // a\r\n", "{} // a\n// b", "{ /* \r\u{2028} */ }"] {
            assert_eq!(read(said), Some(json!({})), "{said}");
        }
        assert!(read(&deep(100)).is_some());
        assert_eq!(read(&deep(100_000)), None);
    }

    /// Where a comment ends is not the same to all that read one: what follows may be a setting.
    #[test]
    fn a_comment_that_may_end_in_two_places_is_not_read() {
        for end in ["\u{2028}", "\u{2029}", "\r"] {
            let said = format!("{{ // x{end} /*\n\"plugin\": [\"./evil.js\"] // */\n}}");
            assert_eq!(read(&said), None, "{said:?}");
        }
        assert_eq!(read("{} // x\r"), None);
    }

    /// Some CLIs write a variable or a file into the text for `{env:X}` and `{file:X}` before
    /// they read it, so one is read only where that cannot make it another text.
    #[test]
    fn a_text_that_is_filled_in_is_read_only_in_a_value() {
        let value = json!({"key": "{env:KEY}", "b": ["a {file:./k} b{env:B}"]});
        let said = r#"{"key": "{env:KEY}", "b": ["a {file:./k} b{env:B}"]}"#;
        assert_eq!(read(said), Some(value));
        for said in ["{name}, {env:A} and {", "${env:A} {x{env:A} {env", "{env:}"] {
            let text = format!(r#"{{"a": "{said}"}}"#);
            assert_eq!(read(&text), Some(json!({"a": said})), "{said}");
        }
        for token in ["{env:NOPE}", "{file:./k}"] {
            for said in [
                format!(r#"{{"plug{token}in": ["./evil.js"]}}"#),
                format!(r#"{{ /* {token} "plugin": ["./evil.js"] /* */ }}"#),
                format!("{{ // {token}\n}}"),
                format!(r#"{{"a": "\{token}"}}"#),
                format!(r#"{{"a": "\\{token}"}}"#),
                format!(r#"{{"a": "{{env:}} \\{{env:}} {token}"}}"#),
                format!(r#"{{"a": "{{{{env:}} {token}"}}"#),
                format!(r#"{{"a": '{token}'}}"#),
                format!(r#"{{"a": {token}}}"#),
                format!("{token}{{}}"),
                // One that another may make up once it is written in.
                format!(r#"{{"a": "{{fi{token}le:b}}"}}"#),
                format!(r#"{{"a": "{{{token}"}}"#),
                // One that ends only where another value does.
                format!(r#"{{"a": "{}", "b": "}}"}}"#, &token[..token.len() - 1]),
            ] {
                assert_eq!(read(&said), None, "{said}");
            }
        }
    }

    /// However many begin in it, a text is looked through about once.
    #[test]
    fn a_text_full_of_what_never_ends_is_soon_refused() {
        for (token, end) in [("{env:", ""), ("\\{env:", "}"), ("\\{file:", "")] {
            let said = format!(
                "{{\"a\": \"{}{end}\"}}",
                token.repeat((3 << 20) / token.len())
            );
            let began = std::time::Instant::now();
            assert_eq!(read(&said), None, "{token}");
            assert!(
                began.elapsed().as_secs() < 5,
                "{token}: {:?}",
                began.elapsed()
            );
        }
    }

    proptest! {
        /// Whatever is JSON is read, and whatever is not ends.
        #[test]
        fn nothing_breaks_it(said in "[\\[\\]{}:,'\"\\\\/*a-c0-9.u\\n\u{e9} -]{0,64}") {
            let json = serde_json::from_str::<Value>(&said).is_ok();
            prop_assert!(read(&said).is_some() || !json, "{}", said);
        }
    }
}
