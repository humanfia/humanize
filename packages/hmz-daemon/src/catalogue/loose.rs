//! JSON as Python reads it, whose numbers may be no numbers at all.

use serde_json::{Number, Value};

use crate::wire::pyjson;

/// What stands in a [`Value`] for a number a `serde_json` one cannot hold, before its spelling.
const ODD: &str = "\u{0}number:";

/// What a document says, or None where it is not one.
pub fn read(said: &[u8]) -> Option<Value> {
    if let Ok(read) = serde_json::from_slice(said) {
        return Some(read);
    }
    serde_json::from_str(&marked(std::str::from_utf8(said).ok()?)).ok()
}

/// The same document with every number that is not finite put into text.
fn marked(said: &str) -> String {
    let odd = |float: f64| format!("\"\\u0000{}{float}\"", &ODD[1..]);
    let mut out = String::with_capacity(said.len());
    let mut rest = said;
    while let Some(first) = rest.chars().next() {
        let taken = match first {
            '"' => {
                let mut escaped = false;
                let end = rest[1..].find(|one| {
                    let ends = one == '"' && !escaped;
                    escaped = one == '\\' && !escaped;
                    ends
                });
                end.map_or(rest.len(), |end| end + 2)
            }
            '-' | '0'..='9' => {
                let end = rest.find(|one| !matches!(one, '0'..='9' | '+' | '-' | '.' | 'e' | 'E'));
                let taken = end.unwrap_or(rest.len());
                if let Ok(float) = rest[..taken].parse::<f64>()
                    && float.is_infinite()
                {
                    out.push_str(&odd(float));
                    rest = &rest[taken..];
                    continue;
                }
                if &rest[..taken] == "-" && rest[1..].starts_with("Infinity") {
                    out.push_str(&odd(f64::NEG_INFINITY));
                    rest = &rest["-Infinity".len()..];
                    continue;
                }
                taken
            }
            'N' if rest.starts_with("NaN") => {
                out.push_str(&odd(f64::NAN));
                rest = &rest[3..];
                continue;
            }
            'I' if rest.starts_with("Infinity") => {
                out.push_str(&odd(f64::INFINITY));
                rest = &rest["Infinity".len()..];
                continue;
            }
            one => one.len_utf8(),
        };
        out.push_str(&rest[..taken]);
        rest = &rest[taken..];
    }
    out
}

/// A number, finite or not; None for anything else, a boolean among it.
pub fn number(said: &Value) -> Option<f64> {
    match said {
        Value::Number(number) => number.as_f64(),
        Value::String(text) => text.strip_prefix(ODD)?.parse().ok(),
        _ => None,
    }
}

/// `str(said or "")`.
pub fn text(said: Option<&Value>) -> String {
    match said {
        None | Some(Value::Null | Value::Bool(false)) => String::new(),
        Some(Value::Bool(true)) => "True".to_owned(),
        Some(Value::String(text)) => text.clone(),
        Some(Value::Number(number)) if number == &Number::from(0) => String::new(),
        Some(other) => pyjson::dumps(other, pyjson::Style::TEXT),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn what_python_reads_as_a_number_is_one() {
        let said =
            r#"{"a": NaN, "b\"NaN": [-Infinity, Infinity, 1e999, -1e999, 1.5, "NaN \\"], "c": -2}"#;
        let read = read(said.as_bytes()).unwrap();
        assert!(number(&read["a"]).unwrap().is_nan());
        let all: Vec<_> = read["b\"NaN"]
            .as_array()
            .unwrap()
            .iter()
            .map(number)
            .collect();
        let far = f64::INFINITY;
        assert_eq!(
            all,
            [
                Some(-far),
                Some(far),
                Some(far),
                Some(-far),
                Some(1.5),
                None
            ]
        );
        assert_eq!(read["b\"NaN"][5], "NaN \\");
        assert_eq!(number(&read["c"]), Some(-2.0));
        assert_eq!(number(&Value::Bool(true)), None);
        for broken in ["", "{", "[1,]", "\"", "nan", "[NaN", "-"] {
            assert_eq!(super::read(broken.as_bytes()), None, "{broken}");
        }
    }
}
