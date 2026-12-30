//! Every credential taken out of a text.
//!
//! Those kept here are struck by their value, however JSON spells it; any other by its shape:
//! what a vendor mints, what is signed into a URL, and what is said to be a token, a secret, a
//! key or a password by the name beside it.

use std::borrow::Cow;
use std::collections::BTreeSet;
use std::ops::Range;
use std::path::Path;
use std::sync::OnceLock;

use crate::wire::pyjson::{Style, dumps};
use regex::{Captures, Regex};
use serde_json::Value;

use crate::epic::Had;
use crate::places::Places;

/// What stands where something was taken out.
pub const REDACTED: &str = "[redacted]";

/// What is taken out, in the words a manifest says.
pub const STRUCK: [&str; 4] = [
    "every account's own variables, by value, less what the run says it ran",
    "keys in the shapes the vendors mint them -- sk-, ghp_, AIza, a JWT",
    "whatever is signed into a URL, as a user, a password or a query",
    "anything a log named as a token, a secret, a key or a password",
];

/// The fewest characters of a value worth striking: a variable set to `true` is a word.
pub(super) const ENOUGH: usize = 8;

/// How deep in JSON written into JSON a value is looked for.
const DEEP: usize = 3;

/// Where a word begins, as a key does: after no ASCII letter -- a key right after a word of
/// another script is one -- or after an escape that ends in one, of JSON or of a terminal.
macro_rules! begins {
    ($shape:literal) => {
        concat!(
            r"(?:(?-u:\b)|(?P<kept>\\(?:[bfnrt]|u[0-9A-Fa-f]{4})|\[[0-9;]*m))",
            $shape,
            r"(?:\b|(?-u:\b))"
        )
    };
}

/// The shapes a credential has, in the order they are struck. Of a match, `kept` is what said
/// that one follows, and stays.
const SHAPES: [&str; 6] = [
    r#"(?P<kept>//)[^/\s\x1c-\x1f@"'<>]+(?P<after>@)"#,
    r#"(?i)(?P<kept>[?&](?:[a-z0-9.-]+[_-])?(?:access_token|token|api[_-]?key|key|secret|sig|signature|password|credential)=)[^&\s\x1c-\x1f"'<>]*[^&\s\x1c-\x1f"'<>\\]"#,
    begins!(
        r"(?:sk|pk|ghp|gho|ghu|ghs|ghr|github_pat|glpat|xai|xoxb|xoxp|hf)[-_][A-Za-z0-9_-]{12,}"
    ),
    begins!(r"AIza[A-Za-z0-9_-]{16,}"),
    begins!(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    r"(?i)(?P<kept>(?:(?-u:\b)|\\(?:[bfnrt]|u[0-9a-f]{4})|\[[0-9;]*m)bearer(?:[\s\x1c-\x1f]|\\[nrt])+)[A-Za-z0-9._~+/=-]{16,}",
];

/// A name that says its value is one, in JSON, to the quote that opens it; the backslashes
/// before each quote are those of the JSON it is written into.
const NAMED: &str = r#"(?i)"[A-Za-z0-9_.-]*(?:token|secret|api[_-]?key|password|credential)(?P<name>\\*)"[\s\x1c-\x1f]*:[\s\x1c-\x1f]*(?P<value>\\*)""#;

/// The same in an environment. `token`, never `tokens`: `input_tokens` is a count.
const SET: &str = r#"(?i)(?P<kept>[A-Za-z0-9_]*(?:token|secret|api[_-]?key|password|credential)=)[^\s\x1c-\x1f"',}]{3,}[^\s\x1c-\x1f"',}\\]"#;

struct Shapes {
    first: Vec<Regex>,
    named: Regex,
    set: Regex,
}

fn shapes() -> &'static Shapes {
    static SHAPED: OnceLock<Shapes> = OnceLock::new();
    let read = |said: &str| Regex::new(said).expect("a pattern of this file");
    SHAPED.get_or_init(|| Shapes {
        first: SHAPES.iter().map(|one| read(one)).collect(),
        named: read(NAMED),
        set: read(SET),
    })
}

/// What strikes the credentials out of everything one run is written into.
#[derive(Debug, Default)]
pub struct Scrubber {
    /// The values struck wherever they are, longest first.
    values: Vec<String>,
}

impl Scrubber {
    /// For one run: every account's values but what the run is read by, the names of what ran.
    pub fn of(places: &Places, ran: &Had) -> Self {
        let mut read_by: BTreeSet<&str> = ran.flow.split('/').collect();
        read_by.insert(&ran.flow);
        for one in &ran.agents {
            read_by.extend(one.model.split('/'));
            read_by.extend([&*one.backend, &one.model, &one.effort, &one.provider]);
        }
        for one in &ran.sessions {
            read_by.extend([&*one.agent, &one.backend, &one.provider]);
        }
        Self::striking(accounts(&places.data.join("providers")), &read_by)
    }

    fn striking(held: Vec<String>, read_by: &BTreeSet<&str>) -> Self {
        let mut struck = BTreeSet::new();
        for value in &held {
            // Each line of one of several too: a log is written a line at a time.
            for one in value.split(['\n', '\r']).chain([&**value]) {
                let one = one.trim();
                if one.chars().count() >= ENOUGH && !read_by.contains(one) {
                    struck.extend(spellings(one));
                }
            }
        }
        let mut values: Vec<String> = struck.into_iter().collect();
        values.sort_by_key(|one| std::cmp::Reverse(one.chars().count()));
        Self { values }
    }

    /// A text with every credential in it taken out, line by line, each still the JSON it was.
    pub fn text(&self, said: &str) -> String {
        said.split_inclusive('\n')
            .map(|line| self.json(line))
            .collect()
    }

    /// The same of what is one JSON value, or none.
    pub fn json(&self, said: &str) -> String {
        let struck = self.struck(said);
        // A value may begin with what ends an escape: struck there, what is left is no JSON.
        if struck != said
            && serde_json::from_str::<serde::de::IgnoredAny>(&struck).is_err()
            && let Ok(whole) = serde_json::from_str(said)
        {
            let ends = &said[said.trim_end_matches(['\r', '\n']).len()..];
            return dumps(&self.value(whole), Style::DEFAULT) + ends;
        }
        struck
    }

    fn value(&self, said: Value) -> Value {
        match said {
            Value::String(said) => self.struck(&said).into(),
            Value::Array(all) => all.into_iter().map(|one| self.value(one)).collect(),
            Value::Object(all) => {
                let all = all.into_iter().map(|(name, one)| {
                    let secret = one.is_string() && names_one(&name);
                    let one = if secret {
                        REDACTED.into()
                    } else {
                        self.value(one)
                    };
                    (self.struck(&name), one)
                });
                Value::Object(all.collect())
            }
            said => said,
        }
    }

    /// A text with every credential in it taken out.
    pub fn struck(&self, said: &str) -> String {
        let mut said = Cow::Borrowed(said);
        for one in &self.values {
            if said.contains(&**one) {
                said = Cow::Owned(said.replace(&**one, REDACTED));
            }
        }
        plain(&said)
    }
}

/// Every value of every account's variables.
fn accounts(kept: &Path) -> Vec<String> {
    let mut held = Vec::new();
    let listed = |at: &Path| std::fs::read_dir(at).into_iter().flatten().flatten();
    for one in listed(kept).flat_map(|harness| listed(&harness.path())) {
        let said = std::fs::read(one.path().join("provider.json"));
        let said = said.map_or(Value::Null, |said| {
            serde_json::from_slice(&said).unwrap_or_default()
        });
        let values = said["env"].as_object().into_iter().flatten();
        held.extend(values.filter_map(|(_, one)| one.as_str().map(ToOwned::to_owned)));
    }
    held
}

/// Every way a value is written: as it is, and in JSON, that in JSON again, and so on.
pub(super) fn spellings(value: &str) -> BTreeSet<String> {
    let mut all = BTreeSet::from([value.to_owned()]);
    let mut last = all.clone();
    for _ in 0..DEEP {
        let mut next = BTreeSet::new();
        for one in &last {
            for style in [Style::DEFAULT, Style::TEXT] {
                let said = dumps(&Value::from(&**one), style);
                let said = said[1..said.len() - 1].to_owned();
                // As Go writes it, safe within HTML.
                let html = said
                    .replace('<', "\\u003c")
                    .replace('>', "\\u003e")
                    .replace('&', "\\u0026");
                next.extend([html, said]);
            }
        }
        next.retain(|one| !all.contains(one));
        all.extend(next.iter().cloned());
        last = next;
    }
    all
}

/// A text with whatever is shaped as a credential struck out: whatever an answer or a record
/// says that a program or a setting said first.
pub fn plain(said: &str) -> String {
    let shapes = shapes();
    let instead = |found: &Captures<'_>| {
        let part = |name| found.name(name).map_or("", |one| one.as_str());
        format!("{}{REDACTED}{}", part("kept"), part("after"))
    };
    let mut said = Cow::Borrowed(said);
    for one in &shapes.first {
        if let Cow::Owned(struck) = one.replace_all(&said, instead) {
            said = Cow::Owned(struck);
        }
    }
    let said = named(&shapes.named, &said);
    shapes.set.replace_all(&said, instead).into_owned()
}

/// Where in a text, as it is, something shaped as a credential stands: in no order, and one may
/// run into another.
pub(super) fn shaped(said: &str) -> Vec<Range<usize>> {
    let shapes = shapes();
    let mut found = names(&shapes.named, said);
    for shape in shapes.first.iter().chain([&shapes.set]) {
        found.extend(shape.captures_iter(said).filter_map(|one| {
            let whole = one.get(0)?;
            let begins = one.name("kept").map_or(whole.start(), |kept| kept.end());
            let ends = one.name("after").map_or(whole.end(), |after| after.start());
            Some(begins..ends)
        }));
    }
    found
}

/// The values JSON names as credentials struck.
fn named(shape: &Regex, said: &str) -> String {
    cut(said, names(shape, said))
}

/// A text with [`REDACTED`] in place of each span, which are in order and apart.
pub(super) fn cut(said: &str, spans: impl IntoIterator<Item = Range<usize>>) -> String {
    let mut held = String::with_capacity(said.len());
    let mut done = 0;
    for span in spans {
        held.push_str(&said[done..span.start]);
        held.push_str(REDACTED);
        done = span.end;
    }
    held.push_str(&said[done..]);
    held
}

/// Where the values JSON names as credentials stand, each to the quote that closes it.
fn names(shape: &Regex, said: &str) -> Vec<Range<usize>> {
    const LEAST: usize = 4;
    let mut held = Vec::new();
    let mut done = 0;
    while let Some(found) = shape.captures_at(said, done) {
        let begins = found.get(0).map_or(said.len(), |one| one.end());
        done = begins;
        let deep = found["value"].len();
        if found["name"].len() != deep {
            continue;
        }
        let ends = begins + closes(&said[begins..], deep);
        if said[begins..ends].chars().take(LEAST).count() == LEAST {
            held.push(begins..ends);
        }
        done = ends;
    }
    held
}

/// Whether a name says that what is under it is a credential.
fn names_one(name: &str) -> bool {
    shapes().named.is_match(&format!("\"{name}\": \""))
}

/// Where a JSON string ends, its delimiters `deep` backslashes and a quote: a quote within it
/// has more before it, and a backslash of its own a whole number of pairs of them.
fn closes(said: &str, deep: usize) -> usize {
    let mut slashes = 0;
    for (at, one) in said.bytes().enumerate() {
        match one {
            b'\\' => slashes += 1,
            b'"' if slashes % (2 * (deep + 1)) == deep => return at - deep,
            _ => slashes = 0,
        }
    }
    said.len()
}

#[cfg(test)]
mod tests {
    use proptest::prelude::*;
    use serde_json::json;

    use super::*;

    fn striking(values: &[&str], read_by: &[&str]) -> Scrubber {
        let values = values.iter().map(|one| (*one).to_owned()).collect();
        Scrubber::striking(values, &read_by.iter().copied().collect())
    }

    /// REQ-DAEMON-037: what is signed into a URL is not said, however it is.
    #[test]
    fn what_is_signed_into_a_url_is_not_said() {
        for (said, struck) in [
            (
                "fatal: https://me:t0ken@host/a and ssh://git@host/b",
                "fatal: https://[redacted]@host/a and ssh://[redacted]@host/b",
            ),
            (
                "unable to access 'https://host/r.git?private_token=glpat-ABCDEFGHIJKLMNOP/'",
                "unable to access 'https://host/r.git?private_token=[redacted]'",
            ),
            (
                "remote: ghp_ABCDEFGHIJKLMNOP is revoked",
                "remote: [redacted] is revoked",
            ),
            ("git@host:a", "git@host:a"),
        ] {
            assert_eq!(plain(said), struck);
            // Said again of what was said already.
            assert_eq!(plain(struck), struck);
        }
    }

    /// REQ-DAEMON-036: a value that begins another leaves nothing of that one.
    #[test]
    fn the_longer_of_two_values_is_struck_whole() {
        let scrub = striking(&["horse-battery", "horse-battery-staple"], &[]);
        let said = "it is horse-battery-staple, once horse-battery";
        let struck = format!("it is {REDACTED}, once {REDACTED}");
        assert_eq!(scrub.struck(said), struck);
    }

    /// REQ-DAEMON-036: what Python struck out of the same texts, as JSON: a text, and it struck.
    #[test]
    fn every_shape_python_strikes_is_struck() {
        let mut checked = 0;
        for line in include_str!("scrub.jsonl").lines() {
            let [said, struck]: [String; 2] = serde_json::from_str(line).unwrap();
            assert_eq!(plain(&said), struck, "{said}");
            checked += 1;
        }
        assert!(checked >= 1000, "{checked}");
    }

    /// REQ-DAEMON-036: a value is struck to its end, in JSON however deep.
    #[test]
    fn a_value_json_names_is_struck_to_its_end() {
        let mut said = json!({"api_token": "ab\"cd\\", "n": "kept"}).to_string();
        for _ in 0..3 {
            let struck = plain(&said);
            assert!(
                !struck.contains("cd") && struck.contains("kept"),
                "{struck}"
            );
            let mut inner: Value = serde_json::from_str(&struck).unwrap();
            while let Value::String(one) = &inner {
                inner = serde_json::from_str(one).unwrap();
            }
            assert_eq!(inner, json!({"api_token": REDACTED, "n": "kept"}));
            said = json!(said).to_string();
        }
        assert_eq!(plain(r#"{"token": "abc"}"#), r#"{"token": "abc"}"#);
        assert_eq!(
            plain(r#"{"input_tokens": "12345"}"#),
            r#"{"input_tokens": "12345"}"#
        );
        assert_eq!(plain(r#"{"token": "abcd"#), r#"{"token": "[redacted]"#);
    }

    #[test]
    fn a_key_beside_another_script_is_struck() {
        for said in [
            "\u{952e}sk-abcdefghijklmnop\u{662f}",
            "\u{952e}MY_TOKEN=abcdef",
        ] {
            let struck = plain(said);
            assert!(!struck.contains("abcdef"), "{struck}");
        }
    }

    #[test]
    fn what_a_run_is_read_by_is_kept() {
        let scrub = striking(&["one/model-x", "short", "a long secret"], &["one/model-x"]);
        assert_eq!(
            scrub.struck("one/model-x short a long secret"),
            "one/model-x short [redacted]"
        );
    }

    proptest! {
        #![proptest_config(ProptestConfig::with_cases(300))]

        /// REQ-DAEMON-036: no value of an account's survives, as it is or in JSON.
        #[test]
        fn no_value_survives(
            secret in "[!-~\u{e9}\u{4e2d}<&\\\\\"][ -~\u{e9}\\n\\\\\"]{6,20}[!-~\u{4e2d}]",
            around in "[ -~]{0,12}",
            deep in 0..=DEEP,
            ascii in any::<bool>(),
        ) {
            let scrub = striking(&[&secret], &[]);
            let style = if ascii { Style::DEFAULT } else { Style::TEXT };
            let spell = |mut one: String| {
                for _ in 0..deep {
                    one = dumps(&Value::from(one), style);
                }
                one
            };
            let said = spell(format!("{around}{secret}{around}"));
            let struck = scrub.struck(&said);
            for line in secret.lines().filter(|one| one.trim().chars().count() >= ENOUGH) {
                let line = spell(line.trim().to_owned());
                let line = line.trim_matches(['"', '\\']);
                prop_assert!(line.len() < ENOUGH || !struck.contains(line), "{struck}");
            }
        }

        /// REQ-DAEMON-036: no key in a shape a vendor mints survives, whatever is around it.
        #[test]
        fn no_key_survives(
            at in 0..8_usize,
            body in "[A-Za-z0-9]{20,40}",
            before in "([ -/:-@\\[-`{-~\u{4e2d}]|[ -~]{0,9}( |\\\\n|\\\\u4e2d|\\[0;31m))?",
            after in "([ .,;:'\"\\\\)\u{4e2d}][ -~]{0,9})?",
        ) {
            let said = match at {
                0 => format!("sk-{body}"),
                1 => format!("github_pat_{body}"),
                2 => format!("AIza{body}"),
                3 => format!("eyJ{body}.{body}.{body}"),
                4 => format!("Bearer {body}"),
                5 => format!("https://me:{body}@host/x"),
                6 => format!("https://host/x?a=1&sig={body}"),
                _ => format!("\"client_secret\": \"{body}\""),
            };
            // An underscore before one makes it part of a longer word.
            prop_assume!(!before.ends_with('_'));
            let said = format!("{before}{said}{after}");
            let struck = striking(&[], &[]).struck(&said);
            prop_assert!(!struck.contains(&body), "{struck}");
            prop_assert!(struck.contains(REDACTED));
        }

        /// REQ-DAEMON-036: a line of JSON is one still, whatever was struck out of it.
        #[test]
        fn json_stays_json(
            parts in prop::collection::vec(prop_oneof![
                "[ -~\\n\u{e9}]{0,6}",
                Just("TOKEN=abcdef".to_owned()),
                Just("\"api_key\": \"".to_owned()),
                Just("https://a?key=abc".to_owned()),
                Just("\nsk-abcdefghijklmnop".to_owned()),
                Just("nabcdefgh".to_owned()),
                Just("\nabcdefgh".to_owned()),
                Just("//me:".to_owned()),
                Just("@".to_owned()),
            ], 1..8),
        ) {
            let scrub = striking(&["nabcdefgh"], &[]);
            let said = json!({"said": parts.concat(), "token": "abcdefg"}).to_string();
            let struck = scrub.text(&format!("{said}\n"));
            let read: Value = serde_json::from_str(&struck).unwrap();
            prop_assert_eq!(&read["token"], REDACTED);
            prop_assert!(!read["said"].as_str().unwrap().contains("nabcdefgh"));
        }
    }
}
