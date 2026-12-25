//! Times as a record writes them, and as a person says them.
//!
//! A person may say an ISO date and time, a clock time of a day, how long ago something was or how
//! long until it is, and a Unix timestamp, in English. A time with no offset is this machine's.
//! Anything else is no time.

use std::sync::LazyLock;

use jiff::civil::{Date, DateTime, Time};
use jiff::tz::{Offset, TimeZone};
use jiff::{Span, Timestamp, Zoned};
use regex::Regex;

/// A clock time, and where it is said to be: see [`clock`].
const CLOCK: &str = r"(?:\d{1,2}:\d{1,2}(?::\d{1,2}(?:\.\d+)?)?(?: ?[ap]\.?m\.?)?|\d{1,2} ?[ap]\.?m\.?|noon|midnight)(?: ?(?:z|utc|gmt)| ?[+-]\d\d:?\d\d)?";
/// So much of one unit of time.
const AMOUNT: &str = r"(?:(\d+(?:\.\d+)?) ?|(an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve) )(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h|days?|d|weeks?|wk|w|months?|mo|years?|yr|y|decades?)\b";

static STAMPED: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^(\d{10})(\d{3})?(\d{3})?$").expect("a pattern"));
static DATED: LazyLock<Regex> = LazyLock::new(|| {
    let after = format!("(?:(?: at |, ?| ?t| )({CLOCK}))?");
    Regex::new(&format!(
        r"^(?:on )?(\d{{4}})[-/.](\d{{1,2}})[-/.](\d{{1,2}}){after}$"
    ))
    .expect("a pattern")
});
static DAY_THEN_CLOCK: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(&format!(r"^(.*?)(?:^at |^| ?, ?| )(?:at )?({CLOCK})$")).expect("a pattern")
});
static CLOCK_THEN_DAY: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(&format!(r"^({CLOCK}) (today|yesterday|tomorrow)$")).expect("a pattern")
});
static CLOCKED: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"^(\d+)(?::(\d+))?(?::(\d+))?(?:\.(\d+))?(?: ?([ap])\.?m\.?)?$").expect("a pattern")
});
static SHIFTED: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^(.*?) ?(z|utc|gmt|[+-]\d\d:?\d\d)$").expect("a pattern"));
static AMOUNTS: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(&format!(
        r"^(in )?({AMOUNT}(?:(?: ?, ?| )?(?:and )?{AMOUNT})*)( ago| from now)?$"
    ))
    .expect("a pattern")
});
static EACH: LazyLock<Regex> = LazyLock::new(|| Regex::new(AMOUNT).expect("a pattern"));
/// Where one amount runs into the next, as in `1h30m`.
static RUN_ON: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"([a-z])(\d)").expect("a pattern"));

/// A moment a record holds, in epoch seconds, or None for what is not one.
pub fn moment(said: &str) -> Option<f64> {
    if let Ok(at) = said.parse::<Timestamp>() {
        return Some(seconds(at));
    }
    resolved(said.parse().ok()?, &TimeZone::system())
}

/// The time a person says, in epoch seconds, as said at `now`.
pub fn read(said: &str, now: &Zoned) -> Option<f64> {
    let words: Vec<&str> = said.split_whitespace().collect();
    let said = words.join(" ").to_lowercase();
    if let Some(found) = STAMPED.captures(&said) {
        let part = |at| found.get(at).map_or("0", |one| one.as_str()).parse::<i64>();
        let micros = part(1).ok()? * 1_000_000 + part(2).ok()? * 1000 + part(3).ok()?;
        return Some(micros as f64 / 1e6);
    }
    if let Some(found) = DATED.captures(&said) {
        let part = |at: usize| found[at].parse::<i16>().ok();
        let (month, day) = (part(2)?.try_into().ok()?, part(3)?.try_into().ok()?);
        let year = part(1).filter(|one| *one > 0)?;
        let date = Date::new(year, month, day).ok()?;
        let (time, zone) = match found.get(4) {
            Some(said) => clock(said.as_str())?,
            None => (Time::midnight(), None),
        };
        return resolved(
            date.to_datetime(time),
            &zone.unwrap_or(now.time_zone().clone()),
        );
    }
    if let Some(at) = relative(&said, &now.datetime()) {
        return resolved(at, now.time_zone());
    }
    let (day, said) = if let Some(found) = CLOCK_THEN_DAY.captures(&said) {
        (found[2].to_owned(), found[1].to_owned())
    } else {
        let found = DAY_THEN_CLOCK.captures(&said)?;
        (found[1].to_owned(), found[2].to_owned())
    };
    let (time, zone) = clock(&said)?;
    let zone = zone.unwrap_or(now.time_zone().clone());
    // The day is the one it is where the clock is.
    let there = now.with_time_zone(zone.clone()).datetime();
    let day = match day.as_str() {
        "" => there,
        day => relative(day, &there)?,
    };
    resolved(day.date().to_datetime(time), &zone)
}

fn seconds(at: Timestamp) -> f64 {
    at.as_microsecond() as f64 / 1e6
}

/// Where the clocks go forward past a time, as though they had not yet; where they go back over
/// one, the first.
fn resolved(at: DateTime, zone: &TimeZone) -> Option<f64> {
    let at = zone.to_ambiguous_zoned(at).compatible().ok()?;
    Some(seconds(at.timestamp()))
}

/// A clock time, and where it is said to be.
fn clock(said: &str) -> Option<(Time, Option<TimeZone>)> {
    let (said, zone) = match SHIFTED.captures(said) {
        Some(found) => (found[1].to_owned(), Some(shifted(&found[2])?)),
        None => (said.to_owned(), None),
    };
    let time = match said.as_str() {
        "noon" => Time::constant(12, 0, 0, 0),
        "midnight" => Time::midnight(),
        said => {
            let found = CLOCKED.captures(said)?;
            let part = |at| found.get(at).map_or("0", |one| one.as_str()).parse::<i8>();
            let (hour, minute, second) = (part(1).ok()?, part(2).ok()?, part(3).ok()?);
            let half = found.get(5).map(|one| one.as_str());
            let hour = match half {
                // Told in both ways at once where it is past the half: the hour says enough.
                Some("p") if (1..12).contains(&hour) => hour + 12,
                Some("a") if hour == 12 => 0,
                Some(_) if hour == 0 || hour > 12 => return None,
                _ => hour,
            };
            let part = found.get(4).map_or("", |one| one.as_str());
            let part: String = part.chars().chain("000000".chars()).take(6).collect();
            Time::new(hour, minute, second, part.parse::<i32>().ok()? * 1000).ok()?
        }
    };
    Some((time, zone))
}

fn shifted(said: &str) -> Option<TimeZone> {
    if said.starts_with(char::is_alphabetic) {
        return Some(TimeZone::UTC);
    }
    let digits: String = said.chars().filter(char::is_ascii_digit).collect();
    let (hours, minutes) = (digits[..2].parse::<i32>(), digits[2..].parse::<i32>());
    let minutes = Some(minutes.ok()?).filter(|one| *one < 60)?;
    let away = hours.ok()? * 3600 + minutes * 60;
    let away = if said.starts_with('-') { -away } else { away };
    Some(TimeZone::fixed(Offset::from_seconds(away).ok()?))
}

/// A time said by how far it is from now, by this machine's clock on the wall: a day is as long
/// as from one time of it to the same of the next, whatever the clocks did between.
fn relative(said: &str, now: &DateTime) -> Option<DateTime> {
    let (months, days) = match said.strip_prefix("the ").unwrap_or(said) {
        "now" | "just now" | "today" | "this week" | "this month" | "this year" => (0, 0),
        "yesterday" => (0, -1),
        "tomorrow" => (0, 1),
        "day before yesterday" => (0, -2),
        "day after tomorrow" => (0, 2),
        "last week" => (0, -7),
        "next week" => (0, 7),
        "last month" => (-1, 0),
        "next month" => (1, 0),
        "last year" => (-12, 0),
        "next year" => (12, 0),
        said => return apart(said, now),
    };
    now.checked_add(Span::new().months(months).days(days)).ok()
}

fn apart(said: &str, now: &DateTime) -> Option<DateTime> {
    let said = RUN_ON.replace_all(said, "$1 $2");
    let found = AMOUNTS.captures(&said)?;
    let (into, after) = (found.get(1), found.iter().last().flatten());
    let forward = match (into, after.map(|one| one.as_str())) {
        (Some(_), None) | (None, Some(" from now")) => 1,
        (None, None | Some(" ago")) => -1,
        _ => return None,
    };
    let (mut months, mut micros) = (0_i64, 0_f64);
    for one in EACH.captures_iter(&found[2]) {
        let count = match (one.get(1), one.get(2)) {
            (Some(said), _) => said.as_str().parse().ok()?,
            (_, word) => {
                let word = word.map_or("", |one| one.as_str());
                let at = WORDS.iter().position(|one| *one == word);
                at.map_or(1, |at| at + 1) as f64
            }
        };
        let mut whole = |each: i64| {
            (count.fract() == 0.0 && count < 1e6).then(|| months += count as i64 * each)
        };
        // Of a minute, a month and a second, which begin alike, only the month has an `o`.
        let seconds = match &one[3] {
            said if said.starts_with("mo") => {
                whole(1)?;
                continue;
            }
            said if said.starts_with('y') => {
                whole(12)?;
                continue;
            }
            said if said.starts_with("de") => {
                whole(120)?;
                continue;
            }
            said => match said.as_bytes()[0] {
                b's' => 1.0,
                b'm' => 60.0,
                b'h' => 3600.0,
                b'd' => 86_400.0,
                _ => 604_800.0,
            },
        };
        micros += count * seconds * 1e6;
    }
    let days = Span::new().try_months(forward * months).ok()?;
    let rest = Span::new().try_microseconds(forward * micros.round() as i64);
    now.checked_add(days).ok()?.checked_add(rest.ok()?).ok()
}

const WORDS: [&str; 12] = [
    "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
    "twelve",
];

#[cfg(test)]
mod tests {
    use super::*;

    /// What was said, and what dateparser made of it at 2026-03-09T10:20:30.123456 in New York:
    /// epoch seconds, or nothing where it is no time.
    const READ: &str = include_str!("../../tests/golden/when.tsv");

    fn now() -> Zoned {
        let zone = TimeZone::get("America/New_York").unwrap();
        let at: DateTime = "2026-03-09T10:20:30.123456".parse().unwrap();
        at.to_zoned(zone).unwrap()
    }

    /// REQ-DAEMON-038
    #[test]
    fn times_are_read_as_dateparser_reads_them() {
        let mut wrong = Vec::new();
        for line in READ.lines() {
            let (said, expected) = line.split_once('\t').unwrap();
            let expected = expected.parse::<f64>().ok();
            let read = read(said, &now());
            if read != expected {
                wrong.push(format!("{said:?}: {read:?}, not {expected:?}"));
            }
        }
        assert!(wrong.is_empty(), "{}", wrong.join("\n"));
    }

    #[test]
    fn a_clock_time_is_of_the_day_it_is_there() {
        let zone = TimeZone::get("America/New_York").unwrap();
        let late: DateTime = "2026-03-09T23:00:00".parse().unwrap();
        let late = late.to_zoned(zone).unwrap();
        let at = |said: &str| moment(said).unwrap();
        assert_eq!(read("09:00", &late), Some(at("2026-03-09T09:00:00-04:00")));
        assert_eq!(read("09:00Z", &late), Some(at("2026-03-10T09:00:00Z")));
    }

    #[test]
    fn moments_of_a_record() {
        assert_eq!(moment("2026-01-01T00:00:00+00:00"), Some(1_767_225_600.0));
        assert_eq!(moment("2026-01-01T00:00:00.250Z"), Some(1_767_225_600.25));
        assert_eq!(moment(""), None);
        assert_eq!(moment("yesterday"), None);
    }
}
