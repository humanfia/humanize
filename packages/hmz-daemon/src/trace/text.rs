//! Moments, numbers and lines of text as a trace writes them.

use serde_json::{Value, json};
use time::OffsetDateTime;
use time::macros::format_description;

/// An epoch second as an ISO 8601 UTC moment, to the microsecond where it has one, or "" for one
/// no calendar has.
pub fn stamp(at: f64) -> String {
    let whole = at.trunc();
    let micros = ((at - whole) * 1e6).round_ties_even();
    let moment = OffsetDateTime::from_unix_timestamp(whole as i64);
    let after = time::Duration::microseconds(micros as i64);
    let Some(moment) = moment.ok().and_then(|one| one.checked_add(after)) else {
        return String::new();
    };
    let said = if moment.microsecond() == 0 {
        moment.format(format_description!(
            "[year]-[month]-[day]T[hour]:[minute]:[second]+00:00"
        ))
    } else {
        moment.format(format_description!(
            "[year]-[month]-[day]T[hour]:[minute]:[second].[subsecond digits:6]+00:00"
        ))
    };
    said.unwrap_or_default()
}

/// Seconds as whole microseconds, a half to the even one.
pub fn micros(seconds: f64) -> i64 {
    (seconds * 1e6).round_ties_even() as i64
}

/// A number to three digits after its point.
pub fn thousandths(number: f64) -> Value {
    json!(format!("{number:.3}").parse::<f64>().unwrap_or(number))
}

/// Text as one short line, cut to `limit` characters with an ellipsis.
pub fn summarize(text: &str, limit: usize) -> String {
    let space = |one: char| one.is_whitespace() || ('\x1c'..='\x1f').contains(&one);
    let words = text.split(space).filter(|one| !one.is_empty());
    let line = words.collect::<Vec<_>>().join(" ");
    if line.chars().count() <= limit {
        return line;
    }
    let mut cut: String = line.chars().take(limit - 1).collect();
    cut.push('…');
    cut
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_moment_says_its_microseconds_where_it_has_any() {
        assert_eq!(stamp(1_767_225_600.0), "2026-01-01T00:00:00+00:00");
        assert_eq!(stamp(1_767_225_600.25), "2026-01-01T00:00:00.250000+00:00");
        assert_eq!(stamp(1.999_999_9), "1970-01-01T00:00:02+00:00");
        assert_eq!(stamp(-0.5), "1969-12-31T23:59:59.500000+00:00");
        assert_eq!(stamp(1e300), "");
    }

    #[test]
    fn numbers_round_to_the_even_digit() {
        assert_eq!([0.000_000_5, 0.000_001_5].map(micros), [0, 2]);
        assert_eq!(
            [0.0625, 0.1875, 1.0].map(thousandths),
            [json!(0.062), json!(0.188), json!(1.0)]
        );
    }

    #[test]
    fn a_line_is_cut_by_its_characters() {
        assert_eq!(summarize("  a\n\tb\x1c c ", 10), "a b c");
        assert_eq!(summarize("éééé", 4), "éééé");
        assert_eq!(summarize("ééééé", 4), "ééé…");
    }
}
