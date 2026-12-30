//! Budgets as they are given: as JSON, and as `-p budget.<limit>=` on a command line.

use std::sync::LazyLock;

use crate::wire::pyjson::{quoted, repr};
use regex::Regex;
use serde_json::{Map, Value, json};

use super::duration;
use super::items::{BUDGET, params};
use crate::seam::money::{Budget, Limit};

/// Where what is wrong with a value of a budget is told of.
const ERRORS: &str = "https://errors.pydantic.dev/2.13/v";
const LIMITS: [&str; 3] = ["duration", "cost", "output_tokens"];
/// The seconds of the longest duration, and what a timedelta's days are written in.
const DAY: i64 = 86_400;

/// Reads a number as Python's `float` does: spaces about it, and `_` between its digits.
pub fn float(said: &str) -> Option<f64> {
    static NUMBER: LazyLock<Regex> = LazyLock::new(|| {
        let digits = r"\d(?:_?\d)*";
        Regex::new(&format!(
            r"(?i)\A[+-]?(?:(?:{digits}(?:\.(?:{digits})?)?|\.{digits})(?:e[+-]?{digits})?|inf(?:inity)?|nan)\z"
        ))
        .expect("a pattern")
    });
    let said = said.trim();
    if !said.is_ascii() || !NUMBER.is_match(said) {
        return None;
    }
    said.replace('_', "").parse().ok()
}

/// What is wrong with one value of a budget.
struct Wrong {
    at: String,
    what: String,
    kind: &'static str,
    /// The value, and its type, as Python writes them.
    given: (String, &'static str),
}

impl Wrong {
    fn new(at: &str, what: &str, kind: &'static str, given: &Value) -> Self {
        Self {
            at: at.to_owned(),
            what: what.to_owned(),
            kind,
            given: (written(given), typed(given)),
        }
    }
}

fn typed(value: &Value) -> &'static str {
    match value {
        Value::Null => "NoneType",
        Value::Bool(_) => "bool",
        Value::Number(one) if one.is_f64() => "float",
        Value::Number(_) => "int",
        Value::String(_) => "str",
        Value::Array(_) => "list",
        Value::Object(_) => "dict",
    }
}

/// A value as Python's `repr` writes it.
fn written(value: &Value) -> String {
    match value {
        Value::Null => "None".to_owned(),
        Value::Bool(true) => "True".to_owned(),
        Value::Bool(false) => "False".to_owned(),
        Value::Number(one) => match one.as_f64().filter(|_| one.is_f64()) {
            Some(one) => repr(one),
            None => one.to_string(),
        },
        Value::String(one) => quoted(one),
        Value::Array(all) => {
            let all: Vec<String> = all.iter().map(written).collect();
            format!("[{}]", all.join(", "))
        }
        Value::Object(all) => {
            let all = all
                .iter()
                .map(|(key, value)| format!("{}: {}", quoted(key), written(value)));
            format!("{{{}}}", all.collect::<Vec<_>>().join(", "))
        }
    }
}

/// A value cut to what one line of an error shows of it.
fn cut(said: &str) -> String {
    const MOST: usize = 50;
    if said.len() <= MOST {
        return said.to_owned();
    }
    let half = MOST.div_ceil(2);
    let mut head = half;
    while !said.is_char_boundary(head) {
        head -= 1;
    }
    let mut tail = said.len() - (half - 1);
    while !said.is_char_boundary(tail) {
        tail += 1;
    }
    format!("{}...{}", &said[..head], &said[tail..])
}

/// Every fault of a budget, as whoever wrote it is told them.
fn faults(all: &[Wrong]) -> String {
    let many = if all.len() == 1 { "" } else { "s" };
    let mut said = format!("{} validation error{many} for Budget", all.len());
    for one in all {
        if !one.at.is_empty() {
            said.push_str(&format!("\n{}", one.at));
        }
        said.push_str(&format!(
            "\n  {} [type={}, input_value={}, input_type={}]\n    For further information visit {ERRORS}/{}",
            one.what,
            one.kind,
            cut(&one.given.0),
            one.given.1,
            one.kind,
        ));
    }
    said
}

/// Reads a budget as it is given in JSON: its duration in seconds or in ISO 8601.
pub fn read(said: &Map<String, Value>) -> Result<Asked, String> {
    let mut wrong = Vec::new();
    let given = |name: &str| said.get(name).filter(|one| !one.is_null());
    let mut take = |found: Result<f64, Wrong>| found.map_err(|why| wrong.push(why)).ok();
    let duration = given("duration").and_then(|one| take(lasting(one)));
    let cost = given("cost").and_then(|one| take(dollars(one)));
    let mut tokens = None;
    match given("output_tokens").map(count) {
        Some(Ok(one)) => tokens = Some(one),
        Some(Err(why)) => wrong.push(why),
        None => {}
    }
    let graces = match said.get("graceful") {
        None => [true; 3],
        Some(one) => graces(one).unwrap_or_else(|why| {
            wrong.extend(why);
            [true; 3]
        }),
    };
    let known = |name: &str| LIMITS.contains(&name) || name == "graceful";
    for (name, value) in said.iter().filter(|one| !known(one.0)) {
        wrong.push(extra(name, value));
    }
    if !wrong.is_empty() {
        return Err(faults(&wrong));
    }
    if duration.is_none() && cost.is_none() && tokens.is_none() {
        let none = Value::Object(said.clone());
        return Err(faults(&[Wrong::new(
            "",
            &format!("Value error, {UNLIMITED}"),
            "value_error",
            &none,
        )]));
    }
    Ok(limited(duration, cost, tokens, graces))
}

const UNLIMITED: &str = "a budget sets at least one of duration, cost, output_tokens";

/// A budget, and what it says of each limit, those it does not set among them.
#[derive(Debug, Clone, Copy, Default, PartialEq)]
pub struct Asked {
    pub budget: Budget,
    /// Whether each of the duration, the cost and the output tokens is graceful.
    pub graces: [bool; 3],
}

impl Asked {
    /// As pydantic writes the `hmz.flows.Budget` it was given as.
    pub fn to_json(&self) -> Value {
        let [first, second, third] = self.graces;
        let mut said = self.budget.to_json();
        said["graceful"] = if first == second && second == third {
            json!(first)
        } else {
            json!({"duration": first, "cost": second, "output_tokens": third})
        };
        said
    }

    /// The most it may cost, where that is a sum a run could run out of.
    pub fn capped(&self) -> Option<f64> {
        let cost = self.budget.cost.map(|one| one.most);
        cost.filter(|one| one.is_finite())
    }
}

fn limited(
    duration: Option<f64>,
    cost: Option<f64>,
    tokens: Option<u64>,
    graces: [bool; 3],
) -> Asked {
    let [first, second, third] = graces;
    let budget = Budget {
        duration: duration.map(|most| Limit {
            most,
            graceful: first,
        }),
        cost: cost.map(|most| Limit {
            most,
            graceful: second,
        }),
        output_tokens: tokens.map(|most| Limit {
            most,
            graceful: third,
        }),
    };
    Asked { budget, graces }
}

fn extra(at: &str, value: &Value) -> Wrong {
    Wrong::new(
        at,
        "Extra inputs are not permitted",
        "extra_forbidden",
        value,
    )
}

/// The seconds of a duration as a client says one, of either sign, or None where it is none.
pub fn duration(given: &Value) -> Option<f64> {
    spanning(given).ok()
}

fn spanning(given: &Value) -> Result<f64, Wrong> {
    let bad = |why: &str| {
        let what = format!("Input should be a valid timedelta, {why}");
        Wrong::new("duration", &what, "time_delta_parsing", given)
    };
    match given {
        Value::Bool(one) => Ok(f64::from(u8::from(*one))),
        Value::Number(one) => {
            let seconds = one.as_f64().unwrap_or(f64::INFINITY);
            if seconds.abs() > 999_999_999.0 * DAY as f64 {
                return Err(bad("durations may not exceed 999,999,999 days"));
            }
            Ok(seconds)
        }
        Value::String(one) => duration::read(one).map_err(bad),
        _ => {
            let what = "Input should be a valid timedelta";
            Err(Wrong::new("duration", what, "time_delta_type", given))
        }
    }
}

fn lasting(given: &Value) -> Result<f64, Wrong> {
    let seconds = spanning(given)?;
    if seconds < 0.0 {
        let mut wrong = Wrong::new(
            "duration",
            "Input should be greater than or equal to 0 seconds",
            "greater_than_equal",
            given,
        );
        wrong.given = (timedelta(seconds), "timedelta");
        return Err(wrong);
    }
    Ok(duration::rounded(seconds))
}

/// A number of seconds as Python writes the `timedelta` of it.
fn timedelta(seconds: f64) -> String {
    let micros = (seconds * 1e6).round_ties_even() as i64;
    let whole = micros.div_euclid(1_000_000);
    let parts = [
        ("days", whole.div_euclid(DAY)),
        ("seconds", whole.rem_euclid(DAY)),
        ("microseconds", micros.rem_euclid(1_000_000)),
    ];
    let said = parts.iter().filter(|one| one.1 != 0);
    let said: Vec<String> = said
        .map(|(name, count)| format!("{name}={count}"))
        .collect();
    let said = if said.is_empty() {
        "0".to_owned()
    } else {
        said.join(", ")
    };
    format!("datetime.timedelta({said})")
}

fn dollars(given: &Value) -> Result<f64, Wrong> {
    let cost = match given {
        Value::Bool(one) => f64::from(u8::from(*one)),
        Value::Number(one) => one.as_f64().unwrap_or(f64::INFINITY),
        Value::String(one) => float(one).ok_or_else(|| {
            let what = "Input should be a valid number, unable to parse string as a number";
            Wrong::new("cost", what, "float_parsing", given)
        })?,
        _ => {
            let what = "Input should be a valid number";
            return Err(Wrong::new("cost", what, "float_type", given));
        }
    };
    if cost >= 0.0 {
        Ok(cost)
    } else {
        Err(below("cost", given))
    }
}

fn below(at: &str, given: &Value) -> Wrong {
    let what = "Input should be greater than or equal to 0";
    Wrong::new(at, what, "greater_than_equal", given)
}

/// A count of tokens. One past what is counted here is as good as one nobody reaches.
fn count(given: &Value) -> Result<u64, Wrong> {
    let at = "output_tokens";
    let whole = |one: f64| {
        if one.fract() != 0.0 {
            let what = "Input should be a valid integer, got a number with a fractional part";
            return Err(Wrong::new(at, what, "int_from_float", given));
        }
        if one < 0.0 {
            Err(below(at, given))
        } else {
            Ok(one as u64)
        }
    };
    match given {
        Value::Bool(one) => Ok(u64::from(*one)),
        Value::Number(one) => match (one.as_u64(), one.as_f64()) {
            (Some(one), _) => Ok(one),
            (None, Some(one)) if one.is_finite() => whole(one),
            _ => {
                let what = "Input should be a finite number";
                Err(Wrong::new(at, what, "finite_number", given))
            }
        },
        Value::String(one) => {
            static WHOLE: LazyLock<Regex> = LazyLock::new(|| {
                Regex::new(r"\A([+-]?\d(?:_?\d)*)(?:\.0+)?\z").expect("a pattern")
            });
            let read = WHOLE.captures(one.trim()).filter(|_| one.is_ascii());
            let read = read.ok_or_else(|| {
                let what = "Input should be a valid integer, unable to parse string as an integer";
                Wrong::new(at, what, "int_parsing", given)
            })?;
            whole(read[1].replace('_', "").parse().unwrap_or(0.0))
        }
        _ => {
            let what = "Input should be a valid integer";
            Err(Wrong::new(at, what, "int_type", given))
        }
    }
}

/// A yes or no, as lax as a model's is.
fn flag(at: &str, given: &Value) -> Result<bool, Wrong> {
    const YES: [&str; 6] = ["1", "true", "t", "yes", "y", "on"];
    const NO: [&str; 6] = ["0", "false", "f", "no", "n", "off"];
    let unread = || {
        let what = "Input should be a valid boolean, unable to interpret input";
        Err(Wrong::new(at, what, "bool_parsing", given))
    };
    match given {
        Value::Bool(one) => Ok(*one),
        Value::Number(one) => match one.as_f64() {
            Some(0.0) => Ok(false),
            Some(1.0) => Ok(true),
            _ => unread(),
        },
        Value::String(one) => match one.to_lowercase().as_str() {
            low if YES.contains(&low) => Ok(true),
            low if NO.contains(&low) => Ok(false),
            _ => unread(),
        },
        _ => {
            let what = "Input should be a valid boolean";
            Err(Wrong::new(at, what, "bool_type", given))
        }
    }
}

/// Whether each limit is graceful, given once for all of them or one apiece.
fn graces(given: &Value) -> Result<[bool; 3], Vec<Wrong>> {
    let wrong = match flag("graceful.bool", given) {
        Ok(one) => return Ok([one; 3]),
        Err(why) => why,
    };
    let Some(each) = given.as_object() else {
        let what = "Input should be a valid dictionary or instance of Graceful";
        let other = Wrong::new("graceful.Graceful", what, "model_type", given);
        return Err(vec![wrong, other]);
    };
    let (mut graces, mut wrong, mut any) = ([true; 3], vec![wrong], false);
    for (at, name) in LIMITS.iter().enumerate() {
        let read = each
            .get(*name)
            .map(|one| flag(&format!("graceful.Graceful.{name}"), one));
        match read {
            Some(Ok(one)) => graces[at] = one,
            Some(Err(why)) => {
                wrong.push(why);
                any = true;
            }
            None => {}
        }
    }
    for (name, value) in each.iter().filter(|one| !LIMITS.contains(&one.0.as_str())) {
        wrong.push(extra(&format!("graceful.Graceful.{name}"), value));
        any = true;
    }
    if any { Err(wrong) } else { Ok(graces) }
}

// ---------------------------------------------------------------------- as a command line gives one

/// Every `-p` that is a param of the flow's, exactly as written after its `=`.
pub fn flow_params(values: &[String]) -> Result<Vec<(String, String)>, String> {
    let mut params = params(values)?;
    params.retain(|one| !one.0.starts_with("budget."));
    Ok(params)
}

fn cost(text: &str) -> Result<f64, String> {
    let said = text.trim();
    let read = float(said.strip_prefix('$').unwrap_or(said));
    read.filter(|one| *one >= 0.0)
        .ok_or_else(|| format!("{} is not a valid USD cost", quoted(text)))
}

fn tokens(text: &str) -> Result<u64, String> {
    static TOKENS: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"\A(\d+)(?:\.(\d+))?([km]?)\z").expect("a pattern"));
    let said = text.trim().to_lowercase().replace('_', "");
    let Some(read) = TOKENS.captures(&said) else {
        return Err(format!(
            "{} is not a valid token count: expected a number like 200000 or 200k",
            quoted(text)
        ));
    };
    let shift = match &read[3] {
        "k" => 3,
        "m" => 6,
        _ => 0,
    };
    // Digit by digit, so that 1.001k is 1001 and a long count stays exact.
    let part = read
        .get(2)
        .map_or("", |one| one.as_str())
        .trim_end_matches('0');
    if part.len() > shift {
        return Err(format!("{} must be a whole number of tokens", quoted(text)));
    }
    let digits = format!("{}{part:0<shift$}", &read[1]);
    Ok(digits.parse().unwrap_or(u64::MAX))
}

fn yes(text: &str) -> Result<bool, String> {
    match text.trim().to_lowercase().as_str() {
        "1" | "true" | "yes" | "on" => Ok(true),
        "0" | "false" | "no" | "off" => Ok(false),
        _ => Err(format!("{} must be true or false", quoted(text))),
    }
}

/// Reads every `-p budget.<limit>=` into one budget; None where no `-p` names a limit.
pub fn parse_budget(values: &[String]) -> Result<Option<Asked>, String> {
    const TAKEN: [&str; 7] = [
        "duration",
        "cost",
        "output_tokens",
        "graceful",
        "graceful.duration",
        "graceful.cost",
        "graceful.output_tokens",
    ];
    let mut said = params(values)?;
    said.retain_mut(|one| match one.0.strip_prefix("budget.") {
        Some(key) => {
            one.0 = key.to_owned();
            true
        }
        None => false,
    });
    if said.is_empty() {
        return Ok(None);
    }
    if let Some((key, _)) = said.iter().find(|one| !TAKEN.contains(&one.0.as_str())) {
        let all = TAKEN.map(|one| format!("{BUDGET}.{one}")).join(", ");
        return Err(format!("-p {BUDGET}.{key}: not a limit; one of {all}"));
    }
    let (mut lasts, mut costs, mut counts) = (None, None, None);
    let (mut every, mut each) = (true, [None; 3]);
    for (key, value) in &said {
        let read = match key.as_str() {
            "duration" => duration::written(value).map(|one| lasts = Some(one)),
            "cost" => cost(value).map(|one| costs = Some(one)),
            "output_tokens" => tokens(value).map(|one| counts = Some(one)),
            "graceful" => yes(value).map(|one| every = one),
            limit => {
                let at = LIMITS.iter().position(|one| limit.ends_with(one));
                yes(value).map(|one| each[at.unwrap_or_default()] = Some(one))
            }
        };
        read.map_err(|why| format!("-p {BUDGET}.{key}: {why}"))?;
    }
    if lasts.is_none() && costs.is_none() && counts.is_none() {
        return Err(format!("-p {BUDGET}.*: Value error, {UNLIMITED}"));
    }
    let graces = each.map(|one| one.unwrap_or(every));
    Ok(Some(limited(lasts, costs, counts, graces)))
}
