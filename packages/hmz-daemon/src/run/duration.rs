//! Durations as a person writes one, and as a budget is given one.

use std::sync::LazyLock;

use crate::wire::pyjson::quoted;
use regex::Regex;

/// The longest a duration is, in days.
const LONGEST: f64 = 999_999_999.0;
const DAY: f64 = 86_400.0;

/// Reads a duration as a person writes one: seconds, units each at most once (`1h30m`), ISO 8601 or
/// `HH:MM:SS`. In seconds.
pub fn written(text: &str) -> Result<f64, String> {
    static UNITED: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"\A(?:\d+(?:\.\d+)?[wdhms])+\z").expect("a pattern"));
    static UNIT: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"(\d+(?:\.\d+)?)([wdhms])").expect("a pattern"));
    let said = text.trim();
    if let Some(seconds) = super::budget::float(said) {
        return held(seconds, text);
    }
    let low = said.to_lowercase();
    if UNITED.is_match(&low) {
        let (mut seconds, mut units) = (0.0, String::new());
        for one in UNIT.captures_iter(&low) {
            if units.contains(&one[2]) {
                return Err(format!("{} names a unit twice", quoted(text)));
            }
            units.push_str(&one[2]);
            let each = match &one[2] {
                "w" => 7.0 * DAY,
                "d" => DAY,
                "h" => 3600.0,
                "m" => 60.0,
                _ => 1.0,
            };
            seconds += one[1].parse::<f64>().unwrap_or(f64::INFINITY) * each;
        }
        return held(seconds, text);
    }
    match read(said) {
        Ok(seconds) if seconds < 0.0 => Err(format!("{} is negative", quoted(text))),
        Ok(seconds) => Ok(seconds),
        Err(_) => Err(format!(
            "{} is not a duration: use seconds, 1h30m, or ISO 8601 like PT1H30M",
            quoted(text)
        )),
    }
}

fn held(seconds: f64, text: &str) -> Result<f64, String> {
    if !seconds.is_finite() || seconds < 0.0 {
        return Err(format!(
            "{} is not a valid duration: must be finite and not negative",
            quoted(text)
        ));
    }
    if seconds >= (LONGEST + 1.0) * DAY {
        return Err(format!("duration {} is too long", quoted(text)));
    }
    Ok(rounded(seconds))
}

/// To the microsecond, which is the finest a duration is kept to.
pub fn rounded(seconds: f64) -> f64 {
    // The part of a second alone: the longest there is would lose it otherwise.
    seconds.trunc() + (seconds.fract() * 1e6).round_ties_even() / 1e6
}

const SHORT: &str = "input is too short";
const DIGIT: &str = "invalid digit in duration";

/// Reads ISO 8601, `HH:MM[:SS]`, or `<count> day[s][,] [HH:MM[:SS]]`, any with a sign, in seconds;
/// or why it is none of them.
pub fn read(said: &str) -> Result<f64, &'static str> {
    let bytes = said.as_bytes();
    let (sign, rest) = match bytes {
        [] => return Err(SHORT),
        [b'-', rest @ ..] => (-1.0, rest),
        [b'+', rest @ ..] => (1.0, rest),
        _ => (1.0, bytes),
    };
    let seconds = match rest {
        [b'P', rest @ ..] => iso(rest)?,
        _ if bytes.len() < 5 || bytes.iter().any(|one| b"dD".contains(one)) => days(rest)?,
        _ => clock(rest, false)?,
    };
    Ok(sign * seconds)
}

/// Digits, as a number, and what follows them.
fn digits(said: &[u8]) -> Option<(f64, &[u8])> {
    let count = said.iter().take_while(|one| one.is_ascii_digit()).count();
    let read = std::str::from_utf8(&said[..count]).ok()?;
    Some((read.parse().ok()?, &said[count..]))
}

/// What follows the `P` of an ISO 8601 duration.
fn iso(said: &[u8]) -> Result<f64, &'static str> {
    let (mut seconds, mut timed, mut left) = (0.0, false, said);
    let mut any = false;
    while !left.is_empty() {
        if let ([b'T', rest @ ..], false) = (left, timed) {
            (timed, left) = (true, rest);
            continue;
        }
        let (mut count, mut rest) = digits(left).ok_or(DIGIT)?;
        let mut part = false;
        if let [b'.' | b',', fine @ ..] = rest {
            let (value, after) = digits(fine).ok_or(DIGIT)?;
            count += value / 10f64.powi((fine.len() - after.len()) as i32);
            (part, rest) = (true, after);
        }
        let each = match (rest.first(), timed) {
            (Some(b'Y'), false) => 365.0 * DAY,
            (Some(b'M'), false) => 30.0 * DAY,
            (Some(b'W'), false) => 7.0 * DAY,
            (Some(b'D'), false) => DAY,
            (Some(b'H'), true) => 3600.0,
            (Some(b'M'), true) => 60.0,
            (Some(b'S'), true) => 1.0,
            (_, false) => return Err("quantity invalid in date part of duration"),
            (_, true) => return Err("quantity invalid in time part of duration"),
        };
        (left, any) = (&rest[1..], true);
        if part && !left.is_empty() {
            return Err("quantity fraction invalid in duration");
        }
        seconds += count * each;
        if seconds >= (LONGEST + 1.0) * DAY {
            return Err("durations may not exceed 999,999,999 days");
        }
    }
    if any { Ok(seconds) } else { Err(SHORT) }
}

/// `<hours>:MM[:SS[.ffffff]]`: after a count of days, of less than one.
fn clock(said: &[u8], within: bool) -> Result<f64, &'static str> {
    if said.len() < 5 {
        return Err(SHORT);
    }
    let (hours, rest) = digits(said).ok_or("invalid character in hour")?;
    let [b':', rest @ ..] = rest else {
        return Err("invalid character in hour");
    };
    if hours > if within { 23.0 } else { LONGEST } {
        return Err("durations may not exceed 999,999,999 hours");
    }
    let two = |said: &[u8]| match said {
        [ten @ b'0'..=b'9', one @ b'0'..=b'9', ..] => Some((ten - b'0') * 10 + one - b'0'),
        _ => None,
    };
    let minutes = two(rest).ok_or("invalid character in minute")?;
    if minutes > 59 {
        return Err("minute value is outside expected range of 0-59");
    }
    let mut seconds = hours * 3600.0 + f64::from(minutes) * 60.0;
    let mut rest = &rest[2..];
    if let [b':', after @ ..] = rest {
        let second = two(after).ok_or("invalid character in second")?;
        if second > 59 {
            return Err("second value is outside expected range of 0-59");
        }
        (seconds, rest) = (seconds + f64::from(second), &after[2..]);
        if let [b'.' | b',', fine @ ..] = rest {
            let (_, after) =
                digits(fine).ok_or("second fraction value is more than 6 digits long")?;
            let kept = &fine[..(fine.len() - after.len()).min(6)];
            seconds += digits(kept).map_or(0.0, |one| one.0) / 10f64.powi(kept.len() as i32);
            rest = after;
        }
    }
    if rest.is_empty() {
        Ok(seconds)
    } else {
        Err("unexpected extra characters at the end of the input")
    }
}

/// `<count> day[s][,] [HH:MM[:SS]]`.
fn days(said: &[u8]) -> Result<f64, &'static str> {
    const UNDAYED: &str = "\"day\" identifier in duration not correctly formatted";
    if said.is_empty() {
        return Err(SHORT);
    }
    let (count, rest) = digits(said).ok_or(DIGIT)?;
    let rest = rest.strip_prefix(b" ").unwrap_or(rest);
    let [b'd' | b'D', rest @ ..] = rest else {
        return Err(UNDAYED);
    };
    let rest = match rest {
        [b'a' | b'A', b'y' | b'Y', b's' | b'S', rest @ ..]
        | [b'a' | b'A', b'y' | b'Y', rest @ ..] => rest,
        [b'a' | b'A', ..] => return Err(UNDAYED),
        _ => rest,
    };
    let rest = rest.strip_prefix(b",").unwrap_or(rest);
    let rest = rest.strip_prefix(b" ").unwrap_or(rest);
    if count > LONGEST {
        return Err("durations may not exceed 999,999,999 days");
    }
    let time = if rest.is_empty() {
        0.0
    } else {
        clock(rest, true)?
    };
    Ok(count * DAY + time)
}
