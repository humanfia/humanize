//! What flowverses and their flows are called.

use std::path::Path;
use std::sync::LazyLock;

use regex::Regex;

/// Humanize's own flowverse: always listed, fetched or not, its flows said by their bare ids.
pub const OFFICIAL: &str = "official";
/// The flows of a workspace, and the user's: listed as flowverses are, and never fetched.
pub const LOCAL: &str = "local";
pub const USER: &str = "user";
/// The two in the order a list of flows gives them.
pub const MINE: [&str; 2] = [LOCAL, USER];

/// Whether a flowverse may be called this: one directory name, which leads nowhere else.
pub fn is_name(said: &str) -> bool {
    static NAMED: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"\A[A-Za-z0-9][A-Za-z0-9._-]*\z").expect("a pattern"));
    NAMED.is_match(said)
}

/// Refuses what no flowverse may be called.
pub fn check_name(said: &str) -> Result<(), String> {
    if is_name(said) {
        return Ok(());
    }
    Err(format!(
        "{} is not a flowverse name: letters, digits, dot, dash and underscore, starting with a \
         letter or a digit",
        quoted(said)
    ))
}

/// A flow as `-f` takes it: `review` of `official`, `@theirs/review` of another flowverse.
pub fn called(verse: &str, flow: &str) -> String {
    if verse == OFFICIAL {
        return flow.to_owned();
    }
    format!("@{verse}/{flow}")
}

/// Text without the user and password signed into a URL of it, up to the last `@` before its
/// path: a password may hold one.
pub fn plain(url: &str) -> String {
    static SIGNED: LazyLock<Regex> = LazyLock::new(|| Regex::new("//[^/]+@").expect("a pattern"));
    SIGNED.replace_all(url, "//***@").into_owned()
}

/// A path as a person writes one: `~/x` under the home directory.
pub fn tilded(at: &Path) -> String {
    let home = crate::places::home().filter(|home| home.is_absolute());
    match home.as_deref().and_then(|home| at.strip_prefix(home).ok()) {
        Some(rest) if !rest.as_os_str().is_empty() => format!("~/{}", rest.display()),
        _ => at.display().to_string(),
    }
}

/// A text within the quotes a message puts around what was written: `'x'`, or `"x'"`.
pub fn quoted(said: &str) -> String {
    let quote = if said.contains('\'') && !said.contains('"') {
        '"'
    } else {
        '\''
    };
    let mut out = String::with_capacity(said.len() + 2);
    out.push(quote);
    for one in said.chars() {
        match one {
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            one if one == quote => out.extend(['\\', one]),
            one if (one as u32) < 0x20 || (0x7f..0xa1).contains(&(one as u32)) => {
                out.push_str(&format!("\\x{:02x}", one as u32));
            }
            one => out.push(one),
        }
    }
    out.push(quote);
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_flow_of_another_flowverse_is_said_after_its_name() {
        assert_eq!(called(OFFICIAL, "review"), "review");
        assert_eq!(called("theirs", "review:main"), "@theirs/review:main");
    }

    #[test]
    fn a_name_is_one_directory() {
        for said in ["a", "9.x_y-z", "Theirs"] {
            check_name(said).unwrap();
        }
        for said in ["", ".a", "a/b", "..", "-a", "a\n"] {
            let why = check_name(said).unwrap_err();
            assert!(why.contains("is not a flowverse name"), "{why}");
        }
    }

    #[test]
    fn a_url_is_shown_without_what_signs_it() {
        for (url, shown) in [
            ("https://x:tok@h/r", "https://***@h/r"),
            ("git+https://h/r@v1", "git+https://h/r@v1"),
            ("ssh://git@h/r", "ssh://***@h/r"),
            ("/a/b@c", "/a/b@c"),
        ] {
            assert_eq!(plain(url), shown);
        }
    }

    #[test]
    fn a_text_is_quoted_as_it_reads() {
        assert_eq!(quoted("it's"), "\"it's\"");
        assert_eq!(quoted("a\n\"b'"), "'a\\n\"b\\''");
        assert_eq!(quoted("\u{7f}é"), "'\\x7fé'");
    }
}
