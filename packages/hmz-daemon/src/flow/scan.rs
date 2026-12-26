//! JSON as Python writes it, which has words for the infinities and NaN: read where it stands,
//! each value kept as the text it was written as.

use serde_json::Value;

const WORDS: [&str; 3] = ["-Infinity", "Infinity", "NaN"];

/// Where a string beginning at `at` ends, past its last quote.
fn string(text: &str, at: usize) -> Option<usize> {
    let bytes = text.as_bytes();
    let mut next = at + 1;
    loop {
        match bytes.get(next)? {
            b'"' => return Some(next + 1),
            b'\\' => next += 2,
            _ => next += 1,
        }
    }
}

/// JSON text with each word that is none in JSON as null.
fn plain(text: &str) -> Option<String> {
    let mut out = String::with_capacity(text.len());
    let mut at = 0;
    while at < text.len() {
        let rest = &text[at..];
        if rest.starts_with('"') {
            let end = string(text, at)?;
            out.push_str(text.get(at..end)?);
            at = end;
        } else if let Some(word) = WORDS.iter().find(|one| rest.starts_with(**one)) {
            out.push_str("null");
            at += word.len();
        } else {
            let one = rest.chars().next()?;
            out.push(one);
            at += one.len_utf8();
        }
    }
    Some(out)
}

/// Reads JSON as Python writes it, the infinities and NaN read as null.
pub fn read(text: &str) -> Option<Value> {
    if !WORDS.iter().any(|one| text.contains(one)) {
        return serde_json::from_str(text).ok();
    }
    serde_json::from_str(&plain(text)?).ok()
}

/// The text one member of an object written on a line has, as it stands there: that of the last
/// of the name.
pub fn member<'a>(line: &'a str, name: &str) -> Option<&'a str> {
    let bytes = line.as_bytes();
    let mut at = line.find('{')? + 1;
    let mut found = None;
    loop {
        while matches!(bytes.get(at)?, b' ' | b',' | b'\t' | b'\r') {
            at += 1;
        }
        if bytes[at] == b'}' {
            return found;
        }
        let end = string(line, at)?;
        let key: String = serde_json::from_str(line.get(at..end)?).ok()?;
        at = end + line.get(end..)?.find(':')? + 1;
        let begins = at;
        let mut deep = 0;
        loop {
            match bytes.get(at)? {
                b'"' => at = string(line, at)?,
                b'{' | b'[' => {
                    deep += 1;
                    at += 1;
                }
                b'}' | b']' if deep > 0 => {
                    deep -= 1;
                    at += 1;
                }
                b'}' | b',' if deep == 0 => break,
                _ => at += 1,
            }
        }
        if key == name {
            found = Some(line.get(begins..at)?.trim());
        }
    }
}
