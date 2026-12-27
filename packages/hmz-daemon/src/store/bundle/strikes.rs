//! The credentials taken out of a line a CLI wrote: what its account keeps in its variables, by
//! value, and any other by its shape.

use std::collections::BTreeSet;
use std::ops::Range;

use super::scrub::{ENOUGH, cut, shaped, spellings};

/// What strikes the credentials out of the lines of one session's CLI. No `Debug`: it holds them.
#[derive(Clone, Default)]
pub struct Strikes {
    values: BTreeSet<String>,
}

impl Strikes {
    /// Has these values struck from now on, beside those it knew.
    pub fn learns<'a>(&mut self, values: impl IntoIterator<Item = &'a String>) {
        for value in values {
            // Each line of one of several is written on a line of its own.
            let lines = value.split(['\r', '\n']);
            // As it is, and without what is around it.
            let lines = lines.flat_map(|one| [one, one.trim()]);
            let lines = lines.filter(|one| one.chars().count() >= ENOUGH);
            self.values.extend(lines.flat_map(spellings));
        }
    }

    /// The line, with what is instead of a credential in place of each.
    ///
    /// Each is found in the line as it was written, so that none is left in part where it runs into
    /// another.
    pub fn struck(&self, line: &str) -> String {
        let mut found = shaped(line);
        for value in &self.values {
            let mut from = 0;
            while let Some(at) = line[from..].find(&**value) {
                let begins = from + at;
                found.push(begins..begins + value.len());
                // One may begin within it.
                from = begins + value.chars().next().map_or(1, char::len_utf8);
            }
        }
        cut(line, joined(found))
    }
}

/// Spans in order, those that overlap as one.
fn joined(mut found: Vec<Range<usize>>) -> Vec<Range<usize>> {
    found.sort_by_key(|one| (one.start, one.end));
    let mut all: Vec<Range<usize>> = Vec::with_capacity(found.len());
    for one in found {
        match all.last_mut() {
            Some(last) if one.start < last.end => last.end = last.end.max(one.end),
            _ => all.push(one),
        }
    }
    all
}

#[cfg(test)]
mod tests {
    use proptest::prelude::*;
    use serde_json::{Value, json};

    use super::super::scrub::{REDACTED, plain};
    use super::*;

    fn striking(values: &[&str]) -> Strikes {
        let values: Vec<String> = values.iter().map(|one| (*one).to_owned()).collect();
        let mut strikes = Strikes::default();
        strikes.learns(&values);
        strikes
    }

    /// REQ-DAEMON-055: two that overlap are both struck whole, and so is a key that begins with
    /// the value of an account.
    #[test]
    fn none_is_left_in_part_where_it_runs_into_another() {
        let strikes = striking(&["alpha-bravo-charlie", "charlie-delta-echo", "ghp_begin"]);
        for said in [
            "alpha-bravo-charlie-delta-echo",
            "ghp_beginAndGoesOnForAWhile",
            "charlie-delta-echo",
        ] {
            assert_eq!(strikes.struck(&format!("a {said} b")), "a [redacted] b");
        }
        let twice = striking(&["abcabcabc"]);
        assert_eq!(twice.struck("-abcabcabcabc-"), "-[redacted]-");
    }

    /// REQ-DAEMON-055: each line of a value, with what is around it and without, and no word.
    #[test]
    fn each_line_of_a_value_is_struck() {
        let strikes = striking(&["-----BEGIN-----\r\n  MIIEpAIBAA  \nshort\n", "true"]);
        assert_eq!(
            strikes.struck("-----BEGIN----- short true"),
            "[redacted] short true"
        );
        assert_eq!(strikes.struck("<MIIEpAIBAA>"), "<[redacted]>");
        assert_eq!(strikes.struck("<  MIIEpAIBAA  >"), "<[redacted]>");
        assert_eq!(striking(&[]).struck(" as it is "), " as it is ");
    }

    /// REQ-DAEMON-055: a CLI logs in JSON, or in JSON written into JSON.
    #[test]
    fn a_value_is_struck_as_json_spells_it() {
        let value = "p@ss\"word\\1x<\u{5bc6}&";
        let strikes = striking(&[value]);
        let mut said = value.to_owned();
        for _ in 0..3 {
            let line = json!({"msg": format!("bad {said}!")}).to_string();
            let struck: Value = serde_json::from_str(&strikes.struck(&line)).unwrap();
            assert_eq!(struck, json!({"msg": "bad [redacted]!"}));
            said = json!(said).to_string();
            said = said[1..said.len() - 1].to_owned();
        }
    }

    /// REQ-DAEMON-055: what an exported epic has struck out by its shape is struck out here too,
    /// but where one shape runs into another, or that strikes what is left of one again.
    #[test]
    fn every_shape_an_export_strikes_is_struck() {
        let strikes = striking(&[]);
        let lines = include_str!("scrub.jsonl").lines();
        let differs = |[said, struck]: &[String; 2]| strikes.struck(said) != *struck;
        let others: Vec<_> = lines
            .map(|line| serde_json::from_str(line).unwrap())
            .filter(differs)
            .collect();
        assert_eq!(others.len(), 12, "{others:?}");
    }

    proptest! {
        #![proptest_config(ProptestConfig::with_cases(500))]

        /// REQ-DAEMON-055: no value and no key survives, wherever it stands and whatever it runs
        /// into, and what is around them is left.
        #[test]
        fn no_credential_survives(
            values in prop::collection::vec("[ -~\u{e9}\u{4e2d}]{8,14}", 1..5),
            key in "sk-[A-Za-z0-9]{16,30}",
            parts in prop::collection::vec((0..6_usize, 0..14_usize, "[ #\u{e9}\u{1f680}]{0,4}"), 1..8),
        ) {
            let strikes = striking(&values.iter().map(|one| &**one).collect::<Vec<_>>());
            let mut line = String::new();
            for (which, from, around) in &parts {
                // Whole, or from its middle on, beside the end of another.
                match values.get(*which) {
                    Some(one) => line.extend(one.chars().skip(from.saturating_sub(7))),
                    None => line += &format!(" {key} "),
                }
                line += around;
            }
            let struck = strikes.struck(&line);
            // Only what is struck out by no more than a part may still be there.
            let left: Vec<&str> = struck.split(REDACTED).collect();
            for one in &left {
                prop_assert!(!one.contains(&key));
                for value in values.iter().filter(|one| one.trim().chars().count() >= ENOUGH) {
                    prop_assert!(!one.contains(value.trim()), "{line:?}: {struck:?}");
                }
            }
            // Nothing is added, and what is left is in the order it was in.
            let mut rest = &*line;
            for one in left {
                let at = rest.find(one);
                prop_assert!(at.is_some(), "{line:?}: {struck:?}");
                rest = &rest[at.unwrap() + one.len()..];
            }
            prop_assert_eq!(plain(&struck).matches(&key).count(), 0);
        }
    }
}
