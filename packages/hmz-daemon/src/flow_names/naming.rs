//! What a flow is called: `[@<flowverse>/]<id>[:<key>]`, put together and taken apart.

use std::sync::LazyLock;

use hmz_wire::pyjson::quoted;
use regex::Regex;

/// Humanize's own flowverse, whose flows are said bare.
pub const OFFICIAL: &str = "official";
/// The flows of a workspace, and those of whoever runs Humanize.
pub const LOCAL: &str = "local";
pub const USER: &str = "user";
/// What a name of a flowverse other than Humanize's own starts with.
pub const AT: char = '@';

/// Whether flows of a place are somebody's own, rather than installed out of a flowverse.
pub fn is_mine(verse: &str) -> bool {
    [LOCAL, USER].contains(&verse)
}

/// Whether a flowverse may be called that: one directory name, hidden or not climbing out.
pub fn is_verse(name: &str) -> bool {
    static NAMED: LazyLock<Regex> =
        LazyLock::new(|| Regex::new("^[A-Za-z0-9][A-Za-z0-9._-]*$").expect("a pattern"));
    NAMED.is_match(name)
}

/// Whether an entry point may be called that.
pub fn is_key(name: &str) -> bool {
    static KEY: LazyLock<Regex> =
        LazyLock::new(|| Regex::new("^[A-Za-z0-9_][A-Za-z0-9_.-]*$").expect("a pattern"));
    KEY.is_match(name)
}

/// Whether a word is a Python identifier, which each role of a flow is.
pub fn is_identifier(word: &str) -> bool {
    static WORD: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"^[\p{XID_Start}_]\p{XID_Continue}*$").expect("a pattern"));
    WORD.is_match(word)
}

/// Whether Python takes a character for a space, which four separators are to it alone.
pub fn is_space(one: char) -> bool {
    one.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&one)
}

/// Text without the spaces around it, as Python has them.
pub fn stripped(said: &str) -> &str {
    said.trim_matches(is_space)
}

/// Whether what names a flow is a path to one: `./x`, `/x` or `~/x`.
pub fn is_path(said: &str) -> bool {
    said.starts_with(['.', '/', '~'])
}

/// Whether a flow is named by where it is, a path or a repository, rather than as offered.
pub fn is_placed(flow: &str) -> bool {
    let said = stripped(flow);
    is_path(said) || said.starts_with("git+") || said.contains('#')
}

/// What a flow is called, given its flowverse and what that flowverse calls it.
pub fn called(verse: &str, flow: &str) -> String {
    if verse == OFFICIAL {
        flow.to_owned()
    } else {
        format!("{AT}{verse}/{flow}")
    }
}

/// A flow's name without its `:<key>`, as its flowverse and what that one calls it.
pub fn split(name: &str) -> Result<(&str, &str), String> {
    let (verse, flow) = match name.strip_prefix(AT) {
        Some(rest) => rest.split_once('/').unwrap_or((rest, "")),
        None => (OFFICIAL, name),
    };
    if !is_verse(verse) || flow.is_empty() || flow.starts_with('.') || flow.contains('/') {
        let name = shown(name);
        return Err(format!(
            "{name} is not a flow's name, [@<flowverse>/]<flow>"
        ));
    }
    Ok((verse, flow))
}

/// A name and the entry point after its last colon, "" for none: a colon that a path follows
/// is the name's own.
pub fn keyed(name: &str) -> (&str, &str) {
    match name.rsplit_once(':') {
        Some((flow, key)) if !key.contains('/') => (flow, key),
        _ => (name, ""),
    }
}

/// What a flow said as names were before the `@` is called now, or the name as it was.
pub fn renamed<'a>(name: &str, mut verses: impl Iterator<Item = &'a str>) -> String {
    let (head, key) = keyed(name);
    let Some((whose, flow)) = head.split_once('/') else {
        return name.to_owned();
    };
    if flow.is_empty() || flow.contains('/') || !verses.any(|one| one == whose) {
        return name.to_owned();
    }
    let now = called(whose, flow);
    if key.is_empty() {
        now
    } else {
        format!("{now}:{key}")
    }
}

/// Text without the user and password signed into a URL of it, up to the last `@` before its
/// path: a password may hold one.
pub fn plain(url: &str) -> String {
    static SIGNED: LazyLock<Regex> = LazyLock::new(|| Regex::new("//[^/]+@").expect("a pattern"));
    SIGNED.replace_all(url, "//***@").into_owned()
}

/// What somebody wrote, as a message quotes it: as Python does, and as [`plain`] text. A message
/// is never struck whole, for its own words hold an `@` too.
pub fn shown(written: &str) -> String {
    plain(&quoted(written))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_name_is_made_and_taken_apart_the_same_way() {
        for (verse, flow) in [(OFFICIAL, "goal"), ("theirs", "review"), (LOCAL, "x_1")] {
            assert_eq!(split(&called(verse, flow)), Ok((verse, flow)));
        }
        assert_eq!(called(USER, "goal"), "@user/goal");
    }
}
