//! Which files a CLI logs a conversation to, as its profile names them.

use base64::Engine;
use base64::engine::general_purpose::URL_SAFE_NO_PAD;
use regex::Regex;

use crate::wire::harness::Profile;

/// What a file of lines ends with, which is copied as it grows. Any other is written in place.
const LINES: &str = ".jsonl";

pub fn is_lines(path: &str) -> bool {
    path.ends_with(LINES)
}

/// The patterns of what one conversation is logged to under the CLI's home, its name written in as
/// the CLI spells it on disk. A name that could not be one part of a path is logged to nothing.
pub fn logged(profile: &Profile, conversation: &str) -> Vec<String> {
    let spelled = match profile.encodes {
        Some(true) => URL_SAFE_NO_PAD.encode(conversation),
        _ => conversation.to_owned(),
    };
    if matches!(&*spelled, "" | "." | "..") || spelled.contains(['/', '\0', '\n']) {
        return Vec::new();
    }
    let mut literal = String::new();
    for one in spelled.chars() {
        match one {
            '*' | '?' | '[' | '\\' => literal.extend(['[', one, ']']),
            one => literal.push(one),
        }
    }
    // `find` takes a name it is given first for a word of its own where that begins like one.
    let is_plain =
        |one: &str| one.starts_with(|one: char| one.is_ascii_alphanumeric() || one == '.');
    // `find -path` lets a `*` cross a `/`, so a `**/` is a `*` that may be nothing, and names what
    // it finds under `.` as `./` and the rest.
    let named = |glob: &String| {
        let pattern = glob.replace("**/", "*").replace("{ident}", &literal);
        match root(&pattern) {
            root if is_plain(root) => pattern,
            _ => format!("./{pattern}"),
        }
    };
    profile.logs.iter().map(named).collect()
}

/// The directory a pattern is under, up to its first part that is one; "" for the home itself.
pub fn root(pattern: &str) -> &str {
    let wild = pattern.find(['*', '?', '[']).unwrap_or(pattern.len());
    pattern[..wild].rsplit_once('/').map_or("", |one| one.0)
}

/// The directories under the CLI's home that it logs conversations under, a file for each or more.
pub fn roots(profile: &Profile) -> Vec<String> {
    let logs = profile.logs.iter().map(|one| one.replace("{ident}", "*"));
    let all = logs.map(|one| root(&one).to_owned());
    let mut all: Vec<_> = all.filter(|one| !matches!(&**one, "" | ".")).collect();
    all.sort();
    all.dedup();
    all
}

/// What tells whether a path is of a pattern, as `find -path` reads one, whatever that found.
pub fn matching(pattern: &str) -> Option<Regex> {
    let mut said = String::from(r"(?s)\A");
    let mut rest = pattern;
    while let Some(one) = rest.chars().next() {
        rest = &rest[one.len_utf8()..];
        match one {
            '*' => said.push_str(".*"),
            '?' => said.push('.'),
            '[' => {
                let negated = rest.starts_with(['!', '^']);
                let from = usize::from(negated);
                // One that comes first is of the set, not its end.
                let first = rest[from..].chars().next()?;
                let after = from + first.len_utf8();
                let end = after + rest[after..].find(']')?;
                said.push_str(if negated { "[^" } else { "[" });
                for one in rest[from..end].chars() {
                    match one {
                        '-' => said.push('-'),
                        one => said.push_str(&regex::escape(&one.to_string())),
                    }
                }
                said.push(']');
                rest = &rest[end + 1..];
            }
            one => said.push_str(&regex::escape(&one.to_string())),
        }
    }
    said.push_str(r"\z");
    Regex::new(&said).ok()
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;

    fn profile(encodes: bool, logs: &[&str]) -> Profile {
        serde_json::from_value(json!({
            "name": "x", "aliases": ["x"], "home_var": "", "home_dir": ".x", "logs": logs,
            "efforts": [], "encodes": encodes,
        }))
        .unwrap()
    }

    #[test]
    fn a_conversation_is_looked_for_by_its_name_alone() {
        let of = profile(
            false,
            &[
                "projects/*/{ident}.jsonl",
                "a/**/r-*{ident}.db",
                "{ident}.x",
            ],
        );
        assert_eq!(
            logged(&of, "a*b\\"),
            [
                "projects/*/a[*]b[\\].jsonl",
                "a/*r-*a[*]b[\\].db",
                "./a[*]b[\\].x"
            ]
        );
        for none in ["", ".", "..", "a/b", "../a", "a\0", "a\nb"] {
            assert_eq!(logged(&of, none), [""; 0], "{none:?}");
        }
        assert_eq!(logged(&profile(true, &["{ident}/a"]), "a/b?"), ["YS9iPw/a"]);
        let named = profile(false, &["{ident}/a", "b/{ident}/c"]);
        assert_eq!(roots(&named), ["b"]);
        for odd in ["-delete", "(", "!"] {
            assert_eq!(logged(&named, odd)[..1], [format!("./{odd}/a")]);
        }
        assert_eq!(roots(&of), ["a", "projects"]);
    }

    #[test]
    fn a_path_is_told_by_a_pattern() {
        for (pattern, path, is) in [
            ("projects/*/a[*]b.jsonl", "projects/x/a*b.jsonl", true),
            ("projects/*/a[*]b.jsonl", "projects/x/aab.jsonl", false),
            ("projects/*/a.jsonl", "projects/x/y/a.jsonl", true),
            ("projects/*/a.jsonl", "projects/x/a.jsonl.old", false),
            ("a/*r-*.db", "a/r-1.db", true),
            ("a/*r-*.db", "a/\u{e9}/r-1.db", true),
            ("a[\\]b", "a\\b", true),
            ("a.b", "axb", false),
            ("[!a]b", "ab", false),
            ("[]]b", "]b", true),
            ("a?", "ab", true),
        ] {
            let found = matching(pattern).unwrap().is_match(path);
            assert_eq!(found, is, "{pattern} {path}");
        }
    }
}
