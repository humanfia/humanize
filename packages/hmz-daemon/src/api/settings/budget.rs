//! A budget as the settings keep one: a duration in ISO 8601, a cost that is a number or
//! `Infinity`, a whole number of output tokens, and which of them are graceful.

use serde_json::{Map, Value, json};

use crate::seam::money::lasting_micros;

/// Reads one, nothing coerced into it, as it is kept. An empty one limits nothing, and stays so.
/// Refused with what of it is wrong.
pub fn kept(said: &Map<String, Value>) -> Result<Map<String, Value>, String> {
    if said.is_empty() {
        return Ok(Map::new());
    }
    let given = |name: &str| said.get(name).filter(|one| !one.is_null());
    let duration = given("duration").map(|one| {
        let one = one.as_str().unwrap_or("");
        lasting(one).map_err(|why| format!("duration: Input should be a valid duration, {why}"))
    });
    let duration = duration.transpose()?;
    let cost = given("cost").map(|one| match one {
        Value::String(one) if one == "Infinity" => Ok(f64::INFINITY),
        Value::Number(one) => positive("cost", one.as_f64().unwrap_or(f64::INFINITY)),
        _ => Err("cost: Input should be a valid number".to_owned()),
    });
    let cost = cost.transpose()?;
    let tokens = given("output_tokens").map(|one| match one {
        Value::Number(one) if one.is_u64() => Ok(one.as_u64().unwrap_or_default()),
        Value::Number(one) if one.is_i64() => positive("output_tokens", -1.0).map(|_| 0),
        _ => Err("output_tokens: Input should be a valid integer".to_owned()),
    });
    let tokens = tokens.transpose()?;
    let graceful = graces(said.get("graceful"))?;
    const NAMES: [&str; 4] = ["duration", "cost", "output_tokens", "graceful"];
    if let Some(other) = said.keys().find(|one| !NAMES.contains(&one.as_str())) {
        return Err(format!("{other}: Extra inputs are not permitted"));
    }
    if duration.is_none() && cost.is_none() && tokens.is_none() {
        return Err("a budget sets at least one of duration, cost, output_tokens".to_owned());
    }
    let mut kept = Map::new();
    if let Some(micros) = duration {
        kept.insert("duration".into(), json!(lasting_micros(micros)));
    }
    if let Some(cost) = cost {
        let cost = if cost.is_finite() {
            json!(cost)
        } else {
            json!("Infinity")
        };
        kept.insert("cost".into(), cost);
    }
    if let Some(tokens) = tokens {
        kept.insert("output_tokens".into(), json!(tokens));
    }
    // One not set is said of too, as it was sent.
    let graceful = if graceful.iter().all(|one| *one == graceful[0]) {
        json!(graceful[0])
    } else {
        json!({ "duration": graceful[0], "cost": graceful[1], "output_tokens": graceful[2] })
    };
    kept.insert("graceful".into(), graceful);
    Ok(kept)
}

fn positive(name: &str, said: f64) -> Result<f64, String> {
    if said < 0.0 {
        return Err(format!(
            "{name}: Input should be greater than or equal to 0"
        ));
    }
    Ok(said)
}

/// Whether each limit is graceful, by the order they are said in.
fn graces(said: Option<&Value>) -> Result<[bool; 3], String> {
    const LIMITS: [&str; 3] = ["duration", "cost", "output_tokens"];
    let wrong = || "graceful: Input should be a valid boolean, or one for each limit".to_owned();
    match said {
        None => Ok([true; 3]),
        Some(Value::Bool(every)) => Ok([*every; 3]),
        Some(Value::Object(each)) => {
            let mut graces = [true; 3];
            for (name, one) in each {
                let limit = LIMITS.iter().position(|limit| limit == name);
                graces[limit.ok_or_else(wrong)?] = one.as_bool().ok_or_else(wrong)?;
            }
            Ok(graces)
        }
        Some(_) => Err(wrong()),
    }
}

/// How many microseconds an ISO 8601 duration lasts, a year being 365 days and a month 30.
pub fn lasting(said: &str) -> Result<u128, &'static str> {
    const LARGE: &str = "a numeric value in the duration is too large";
    let mut left = said.strip_prefix('P').ok_or("invalid digit in duration")?;
    let (mut days, mut seconds, mut micros) = (0_u32, 0_u32, 0_u32);
    let (mut timed, mut parted) = (false, false);
    let add = |to: &mut u32, more: Option<u32>| {
        *to = more.and_then(|more| to.checked_add(more)).ok_or(LARGE)?;
        Ok::<(), &'static str>(())
    };
    // The whole seconds of a part of one, and the microseconds left over.
    #[expect(
        clippy::cast_possible_truncation,
        clippy::cast_sign_loss,
        reason = "both are small"
    )]
    let split = |of: f64| (of.trunc() as u32, (of.fract() * 1e6).round() as u32);
    while let Some(first) = left.chars().next() {
        if first == 'T' {
            if timed {
                return Err("t character repeated in duration");
            }
            (timed, left) = (true, &left[1..]);
            continue;
        }
        let digits = |text: &str| text.bytes().take_while(u8::is_ascii_digit).count();
        let whole = digits(left);
        if whole == 0 {
            return Err("invalid digit in duration");
        }
        let value: u32 = left[..whole].parse().map_err(|_| LARGE)?;
        left = &left[whole..];
        let mut part = None;
        if let Some(rest) = left.strip_prefix(['.', ',']) {
            let read = digits(rest);
            part = Some(
                format!("0.{}0", &rest[..read])
                    .parse::<f64>()
                    .unwrap_or(0.0),
            );
            left = &rest[read..];
        }
        if parted {
            return Err("quantity fraction invalid in duration");
        }
        parted = part.is_some();
        let unit = left.chars().next();
        let many = match (timed, unit) {
            (true, Some('H')) => 3600,
            (true, Some('M')) => 60,
            (true, Some('S')) | (false, Some('D')) => 1,
            (true, _) => return Err("quantity invalid in time part of duration"),
            (false, Some('Y')) => 365,
            (false, Some('M')) => 30,
            (false, Some('W')) => 7,
            (false, _) => return Err("quantity invalid in date part of duration"),
        };
        left = &left[1..];
        let extra = part.unwrap_or(0.0) * f64::from(many);
        let extra = if timed {
            add(&mut seconds, value.checked_mul(many))?;
            extra
        } else {
            add(&mut days, value.checked_mul(many))?;
            add(&mut days, Some(split(extra).0))?;
            extra.fract() * 86_400.0
        };
        let (more, rest) = split(extra);
        add(&mut seconds, Some(more))?;
        micros += rest;
    }
    if said.len() < 3 {
        return Err("input is too short");
    }
    let seconds = u64::from(days) * 86_400 + u64::from(seconds) + u64::from(micros / 1_000_000);
    if seconds >= 1_000_000_000 * 86_400 {
        return Err("durations may not exceed 999,999,999 days");
    }
    Ok(u128::from(seconds) * 1_000_000 + u128::from(micros % 1_000_000))
}
