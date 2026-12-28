//! How the values of an answer are to one another, and to those a form names.

use std::cmp::Ordering;
use std::collections::HashSet;
use std::fmt::Write;

use serde_json::{Number, Value};

/// Whether two values are one: numbers by what they come to, however they are written.
pub fn same(one: &Value, other: &Value) -> bool {
    match (one, other) {
        (Value::Number(one), Value::Number(other)) => {
            one == other || (one.is_f64() || other.is_f64()) && one.as_f64() == other.as_f64()
        }
        (Value::Array(one), Value::Array(other)) => {
            one.len() == other.len() && one.iter().zip(other).all(|(one, other)| same(one, other))
        }
        (Value::Object(one), Value::Object(other)) => {
            one.len() == other.len()
                && one
                    .iter()
                    .all(|(name, one)| other.get(name).is_some_and(|other| same(one, other)))
        }
        _ => one == other,
    }
}

/// Writes a value so that two are written alike where they are the same.
fn writes(value: &Value, into: &mut String) {
    let _ = match value {
        Value::Number(one) => match (one.as_i128(), one.as_f64().unwrap_or(0.0)) {
            (Some(whole), _) => write!(into, "{whole}"),
            // Past this an integer of an answer is too long to be one.
            (_, one) if one.fract() == 0.0 && one.abs() < 1e30 => write!(into, "{}", one as i128),
            (_, one) => write!(into, "{one}"),
        },
        Value::Array(some) => {
            into.push('[');
            for one in some {
                writes(one, into);
                into.push(',');
            }
            into.write_str("]")
        }
        Value::Object(some) => {
            let mut some: Vec<_> = some.iter().collect();
            some.sort_by_key(|one| one.0);
            into.push('{');
            for (name, one) in some {
                let _ = write!(into, "{name:?}:");
                writes(one, into);
                into.push(',');
            }
            into.write_str("}")
        }
        one => write!(into, "{one}"),
    };
}

/// Whether one of some values is there twice.
pub fn is_twice(some: &[Value]) -> bool {
    let mut had = HashSet::new();
    some.iter().any(|one| {
        let mut written = String::new();
        writes(one, &mut written);
        !had.insert(written)
    })
}

/// How one number is to another: whole ones exactly, however large.
pub fn against(one: &Number, other: &Number) -> Option<Ordering> {
    match (one.as_i128(), other.as_i128()) {
        (Some(one), Some(other)) => Some(one.cmp(&other)),
        _ => one.as_f64()?.partial_cmp(&other.as_f64()?),
    }
}

/// Whether one number is so many times another.
pub fn is_multiple(value: &Number, of: &Number) -> bool {
    if let (Some(value), Some(of)) = (value.as_i128(), of.as_i128()) {
        return of != 0 && value % of == 0;
    }
    let (value, of) = (value.as_f64().unwrap_or(0.0), of.as_f64().unwrap_or(0.0));
    let times = value / of;
    // As near as what is written in tenths comes in twos.
    (times - times.round()).abs() <= 4.0 * f64::EPSILON * times.abs()
}
