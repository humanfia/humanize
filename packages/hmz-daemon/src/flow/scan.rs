//! JSON as Python writes it, which has words for the infinities and NaN: read where it stands,
//! each value kept as the text it was written as. A value may be nested however deep and a
//! number have however many digits: what a flow was told is kept is read again.

use serde_json::{Map, Value};

const WORDS: [&str; 3] = ["-Infinity", "Infinity", "NaN"];

/// Where a string beginning at `at` ends, past its last quote.
fn string(text: &str, at: usize) -> Option<usize> {
    let bytes = text.as_bytes();
    let mut next = at + 1;
    loop {
        match bytes.get(next)? {
            b'"' => return Some(next + 1),
            b'\\' => {
                let escaped = *bytes.get(next + 1)?;
                next += 2;
                if escaped == b'u' {
                    let digits = bytes.get(next..next + 4)?;
                    if !digits.iter().all(u8::is_ascii_hexdigit) {
                        return None;
                    }
                    next += 4;
                } else if !b"\"\\/bfnrt".contains(&escaped) {
                    return None;
                }
            }
            0..0x20 => return None,
            _ => next += 1,
        }
    }
}

/// Where a number beginning at `at` ends.
fn number(text: &str, at: usize) -> Option<usize> {
    let bytes = text.as_bytes();
    let digits = |from: usize| {
        let many = bytes[from..].iter().take_while(|one| one.is_ascii_digit());
        from + many.count()
    };
    let begins = at + usize::from(bytes.get(at) == Some(&b'-'));
    let mut end = digits(begins);
    if end == begins || (bytes[begins] == b'0' && end > begins + 1) {
        return None;
    }
    if bytes.get(end) == Some(&b'.') {
        let part = digits(end + 1);
        if part == end + 1 {
            return None;
        }
        end = part;
    }
    if matches!(bytes.get(end), Some(b'e' | b'E')) {
        let from = end + 1 + usize::from(matches!(bytes.get(end + 1), Some(b'+' | b'-')));
        end = digits(from);
        if end == from {
            return None;
        }
    }
    Some(end)
}

/// Where the white space from `at` on ends.
fn blank(text: &str, at: usize) -> usize {
    let blank = |one: &&u8| b" \t\r\n".contains(one);
    at + text.as_bytes()[at..].iter().take_while(blank).count()
}

/// Where the value beginning at `at` ends, or None where there is none.
fn value(text: &str, mut at: usize) -> Option<usize> {
    let bytes = text.as_bytes();
    // The closing bracket of each it is in, the innermost last.
    let mut within: Vec<u8> = Vec::new();
    let key = |at: usize| {
        let end = blank(
            text,
            string(text, at).filter(|_| bytes.get(at) == Some(&b'"'))?,
        );
        (bytes.get(end) == Some(&b':')).then(|| blank(text, end + 1))
    };
    'values: loop {
        match bytes.get(at)? {
            open @ (b'{' | b'[') => {
                let close = if *open == b'{' { b'}' } else { b']' };
                at = blank(text, at + 1);
                if bytes.get(at) == Some(&close) {
                    at += 1;
                } else {
                    within.push(close);
                    if close == b'}' {
                        at = key(at)?;
                    }
                    continue;
                }
            }
            b'"' => at = string(text, at)?,
            _ => {
                let rest = &text[at..];
                let words = ["null", "true", "false"].iter().chain(&WORDS);
                let word = words.into_iter().find(|one| rest.starts_with(**one));
                at = match word {
                    Some(word) => at + word.len(),
                    None => number(text, at)?,
                };
            }
        }
        while let Some(close) = within.last() {
            at = blank(text, at);
            let next = *bytes.get(at)?;
            at += 1;
            if next == b',' {
                at = blank(text, at);
                if *close == b'}' {
                    at = key(at)?;
                }
                continue 'values;
            }
            if next != *close {
                return None;
            }
            within.pop();
        }
        return Some(at);
    }
}

/// Whether some text is one value in JSON as Python writes it.
pub fn is_json(text: &str) -> bool {
    value(text, blank(text, 0)).is_some_and(|end| blank(text, end) == text.len())
}

/// How many lists and objects a value in JSON is in at its deepest.
pub fn depth(text: &str) -> usize {
    let (mut at, mut within, mut most) = (0, 0, 0);
    while let Some(one) = text.as_bytes().get(at) {
        match one {
            b'"' => match string(text, at) {
                Some(end) => {
                    at = end;
                    continue;
                }
                None => return most,
            },
            b'[' | b'{' => {
                within += 1;
                most = most.max(within);
            }
            b']' | b'}' => within = within.saturating_sub(1),
            _ => {}
        }
        at += 1;
    }
    most
}

/// Reads an object written on a line. Its member `value` is kept as the text it has, and as null
/// in what is read.
pub fn record(line: &str) -> Option<(Map<String, Value>, Option<&str>)> {
    if !is_json(line) {
        return None;
    }
    let mut at = blank(line, line.find('{')? + 1);
    if !line[..at].trim().starts_with('{') {
        return None;
    }
    let (mut said, mut kept) = (Map::new(), None);
    while line.as_bytes().get(at) == Some(&b'"') {
        let end = string(line, at)?;
        let name: String = serde_json::from_str(&line[at..end]).ok()?;
        let begins = blank(line, blank(line, end) + 1);
        let ends = value(line, begins)?;
        let text = &line[begins..ends];
        if name == "value" {
            kept = Some(text);
            said.insert(name, Value::Null);
        } else {
            said.insert(name, serde_json::from_str(text).ok()?);
        }
        at = blank(line, blank(line, ends) + 1);
    }
    Some((said, kept))
}

#[cfg(test)]
mod tests {
    use proptest::prelude::*;

    use super::*;

    /// REQ-FLOW-023: whatever Python writes as JSON is a value, and nothing else is.
    #[test]
    fn what_is_json_is_told_from_what_is_not() {
        let deep = format!("{}1{}", "[".repeat(100_000), "]".repeat(100_000));
        let huge = "9".repeat(5_000);
        for said in [
            "null",
            " true ",
            "-0",
            "0.5e-3",
            "1E+9",
            "1e999",
            "NaN",
            "[-Infinity, Infinity]",
            r#""\ud800""#,
            r#"{"a": [], "b": {}, "a": {"c": [1, "]}"]}}"#,
            "[[],[ ]]",
            "\"é\"",
            &deep,
            &huge,
        ] {
            assert!(is_json(said), "{said:.40}");
        }
        for said in [
            "",
            " ",
            "nul",
            "nulll",
            "01",
            "-",
            "1.",
            ".5",
            "1e",
            "1e+",
            "+1",
            "[1,]",
            "[,1]",
            "[1 2]",
            "[1}",
            "{1:2}",
            r#"{"a"}"#,
            r#"{"a":}"#,
            r#"{"a":1,}"#,
            "{",
            "[",
            "]",
            "\"",
            r#""\x""#,
            r#""\u12g4""#,
            "\"\t\"",
            "1 2",
            "'a'",
            &deep[1..],
            "-NaN",
            "é",
        ] {
            assert!(!is_json(said), "{said:.40}");
        }
    }

    fn some() -> impl Strategy<Value = Value> {
        let leaf = prop_oneof![
            Just(Value::Null),
            any::<bool>().prop_map(Value::from),
            any::<i64>().prop_map(Value::from),
            any::<f64>().prop_map(Value::from),
            any::<String>().prop_map(Value::from),
        ];
        leaf.prop_recursive(5, 40, 5, |inner| {
            prop_oneof![
                prop::collection::vec(inner.clone(), 0..5).prop_map(Value::from),
                prop::collection::vec((any::<String>(), inner), 0..5)
                    .prop_map(|all| Value::Object(all.into_iter().collect())),
            ]
        })
    }

    proptest! {
        #![proptest_config(ProptestConfig::with_cases(200))]

        /// INV-FLOW-007 pbt: the value of a record is read as the text it was written as, and cut short it is
        /// no record.
        #[test]
        fn a_value_is_kept_as_it_stands(value in some(), pretty in any::<bool>(), cut in any::<prop::sample::Index>()) {
            let text = if pretty {
                serde_json::to_string_pretty(&value).unwrap()
            } else {
                value.to_string()
            };
            let line = format!(r#" {{"t":"set", "value" : {text} , "id":3}}"#);
            let (said, kept) = record(&line).unwrap();
            prop_assert_eq!(kept, Some(text.as_str()));
            prop_assert_eq!(said.get("id"), Some(&Value::from(3)));
            let mut end = 1 + cut.index(line.len() - 1);
            while !line.is_char_boundary(end) {
                end -= 1;
            }
            prop_assert!(record(&line[..end]).is_none());
        }
    }
}
