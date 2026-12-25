//! JSON as Python writes it, for records both implementations keep and hash.
//!
//! `serde_json` differs from `json.dumps` in the floats: Python writes `1e-07`, `1e+16` and `1.0`
//! where Rust writes `1e-7`, `1e16` and `1.0`. Text is escaped alike, but for what
//! `ensure_ascii` adds.

use std::fmt::Write as _;

use serde_json::Value;

/// How `json.dumps` was called.
#[derive(Debug, Clone, Copy)]
pub struct Style {
    /// `ensure_ascii`, which is Python's default.
    pub ascii: bool,
    /// `separators=(",", ":")`, in place of the default `(", ", ": ")`.
    pub compact: bool,
    /// `sort_keys`.
    pub sorted: bool,
}

impl Style {
    /// `json.dumps(value)`.
    pub const DEFAULT: Self = Self {
        ascii: true,
        compact: false,
        sorted: false,
    };
    /// `json.dumps(value, ensure_ascii=False)`.
    pub const TEXT: Self = Self {
        ascii: false,
        compact: false,
        sorted: false,
    };
    /// `json.dumps(value, ensure_ascii=False, separators=(",", ":"))`.
    pub const COMPACT: Self = Self {
        ascii: false,
        compact: true,
        sorted: false,
    };
}

/// `repr(text)` of a string: in single quotes, or in double ones where it has only single ones.
pub fn quoted(text: &str) -> String {
    let quote = if text.contains('\'') && !text.contains('"') {
        '"'
    } else {
        '\''
    };
    let mut out = String::from(quote);
    for one in text.chars() {
        match one {
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\\' => out.push_str("\\\\"),
            one if one == quote => out.extend(['\\', one]),
            one if (one as u32) < 0x100 && one.is_control() => {
                out.push_str(&format!("\\x{:02x}", one as u32));
            }
            one => out.push(one),
        }
    }
    out.push(quote);
    out
}

/// `json.dumps(value)` in one style, with no indent.
pub fn dumps(value: &Value, style: Style) -> String {
    let mut out = String::new();
    write(&mut out, value, style);
    out
}

fn write(out: &mut String, value: &Value, style: Style) {
    match value {
        Value::Null => out.push_str("null"),
        Value::Bool(true) => out.push_str("true"),
        Value::Bool(false) => out.push_str("false"),
        Value::Number(number) => match number.as_f64() {
            Some(float) if number.is_f64() => out.push_str(&repr(float)),
            _ => out.push_str(&number.to_string()),
        },
        Value::String(text) => quote(out, text, style.ascii),
        Value::Array(items) => {
            out.push('[');
            for (at, item) in items.iter().enumerate() {
                if at > 0 {
                    out.push_str(if style.compact { "," } else { ", " });
                }
                write(out, item, style);
            }
            out.push(']');
        }
        Value::Object(members) => {
            let mut pairs: Vec<_> = members.iter().collect();
            if style.sorted {
                // Python orders text by code point, which is the order of its UTF-8.
                pairs.sort_by(|one, other| one.0.cmp(other.0));
            }
            out.push('{');
            for (at, (key, item)) in pairs.into_iter().enumerate() {
                if at > 0 {
                    out.push_str(if style.compact { "," } else { ", " });
                }
                quote(out, key, style.ascii);
                out.push_str(if style.compact { ":" } else { ": " });
                write(out, item, style);
            }
            out.push('}');
        }
    }
}

fn quote(out: &mut String, text: &str, ascii: bool) {
    out.push('"');
    for one in text.chars() {
        match one {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\u{8}' => out.push_str("\\b"),
            '\u{c}' => out.push_str("\\f"),
            // DEL is no control character to Python's text form, and is one to its ASCII form.
            _ if (one as u32) < 0x20 || (ascii && one as u32 > 0x7e) => {
                for unit in one.encode_utf16(&mut [0; 2]) {
                    let _ = write!(out, "\\u{unit:04x}");
                }
            }
            _ => out.push(one),
        }
    }
    out.push('"');
}

/// `repr(float)`, and `json.dumps` of the infinities and NaN.
pub fn repr(float: f64) -> String {
    if float.is_nan() {
        return "NaN".into();
    }
    if float.is_infinite() {
        return if float > 0.0 { "Infinity" } else { "-Infinity" }.into();
    }
    if float == 0.0 {
        return if float.is_sign_negative() {
            "-0.0"
        } else {
            "0.0"
        }
        .into();
    }
    // The shortest digits that read back as the same float, which both languages give.
    let shortest = format!("{float:e}");
    let (digits, exponent) = shortest.split_once('e').expect("an exponent is written");
    let exponent: i32 = exponent.parse().expect("an exponent is a number");
    if !(-4..16).contains(&exponent) {
        let sign = if exponent < 0 { '-' } else { '+' };
        return format!("{digits}e{sign}{:02}", exponent.abs());
    }
    let plain = format!("{float}");
    if plain.contains('.') {
        plain
    } else {
        format!("{plain}.0")
    }
}
