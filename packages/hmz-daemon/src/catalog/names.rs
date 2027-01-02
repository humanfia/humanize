//! What flowverses and their flows are called.

use std::collections::BTreeSet;
use std::path::Path;
use std::sync::LazyLock;

use percent_encoding::percent_decode_str;
use regex::{Captures, Match, Regex};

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

/// What signs a URL in, with its `@`: up to the last one before the path, as a password may hold
/// one; or, where what follows the `:` is no port, a password with a `/` nobody escaped, before
/// another URL begins.
static SIGNED: LazyLock<Regex> = LazyLock::new(|| {
    let cut = r#"[^/\s@:\[\]]*:\d*[^\d/?#\s'"](?:[^:\s'"]|:+/?[^:/\s'"])*:*"#;
    Regex::new(&format!("//((?:[^/]+|{cut})@)")).expect("a pattern")
});

/// Text without the user and password signed into a URL of it.
pub fn plain(url: &str) -> String {
    // What follows the `//` of an id is a directory, and what follows its `@` a version, which
    // may hold what is shown escaped.
    if crate::flow_ids::read(url).is_some_and(|read| read.is_ok()) {
        return crate::flow_ids::escaped(url);
    }
    SIGNED.replace_all(url, "//***@").into_owned()
}

/// What signs a URL in, where what is read begins with one: none further on is its own.
fn signs(url: &str) -> Option<Match<'_>> {
    let found = SIGNED.captures(url)?;
    let is_first = url.find("//") == Some(found.get(0)?.start());
    found.get(1).filter(|_| is_first)
}

/// A URL, and what is after the first `#` that is not of what signs it in.
pub fn parted(said: &str) -> (&str, Option<&str>) {
    let signed = signs(said).map_or(0, |found| found.end());
    match said[signed..].find('#') {
        Some(at) => (&said[..signed + at], Some(&said[signed + at + 1..])),
        None => (said, None),
    }
}

/// Whether what signs a URL in holds a `/` nobody escaped, by which it is read as another URL.
pub fn is_cut(url: &str) -> bool {
    signs(url).is_some_and(|found| found.as_str().contains('/'))
}

/// What git, and the ssh it started, said, without what signs in to any repository: `instead` is in
/// its place.
///
/// ssh names where it was going by no URL, but as `<user>:<password>@<host>`, each decoded. What
/// signs in to the repositories asked for, `urls`, is known, so it is struck as it is written and
/// as it is decoded; and what is shaped as one, for a repository git's settings led to. A user
/// alone before a host, as `git@` is, is no secret.
pub fn signed_out<'a>(
    said: &str,
    urls: impl IntoIterator<Item = &'a str>,
    instead: &str,
) -> String {
    static SHAPED: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r#"(^|[\s'"])[^\s'"/:@]*:[^\s/]\S*@"#).expect("a pattern"));
    let mut known = BTreeSet::new();
    for url in urls {
        let Some(found) = signs(url) else {
            continue;
        };
        let before = &url[..found.start()];
        // Where a user alone is a token.
        let is_web = before.ends_with("http://") || before.ends_with("https://");
        for one in spelled(found.as_str().trim_end_matches('@')) {
            let password = one.split_once(':').map_or("", |(_, password)| password);
            if is_web || !password.is_empty() {
                known.insert(format!("{one}@"));
            }
            if !password.is_empty() {
                known.insert(format!("{password}@"));
            }
            // A `/` in it ends the host for git: `<user>:<half the password>`.
            if let Some((head, _)) = one.split_once('/')
                && head
                    .split_once(':')
                    .is_some_and(|(_, half)| !half.is_empty())
            {
                known.insert(head.to_owned());
            }
        }
    }
    // The longest first, as one may be the end of another.
    let mut known: Vec<String> = known.into_iter().collect();
    known.sort_by_key(|one| std::cmp::Reverse(one.len()));
    let struck = known
        .iter()
        .fold(said.to_owned(), |said, one| without(&said, one, instead));
    let shown = |line| {
        let line = SIGNED.replace_all(line, |_: &Captures<'_>| format!("//{instead}@"));
        let line = SHAPED.replace_all(&line, |of: &Captures<'_>| format!("{}{instead}@", &of[1]));
        line.into_owned()
    };
    struck.lines().map(shown).collect::<Vec<_>>().join("\n")
}

/// A text with `instead` in place of what signs in, but for an `@` it ends with, wherever that is
/// not a part of a longer word.
fn without(said: &str, signs: &str, instead: &str) -> String {
    let is_word = |one: char| one.is_alphanumeric() || one == '_';
    let (begins, ends) = (signs.starts_with(is_word), !signs.ends_with('@'));
    let (mut kept, mut from) = (String::with_capacity(said.len()), 0);
    for (at, _) in said.match_indices(signs) {
        let after = &said[at + signs.len()..];
        if begins && said[..at].ends_with(is_word) || ends && after.starts_with(is_word) {
            continue;
        }
        kept.push_str(&said[from..at]);
        kept.push_str(instead);
        kept.push_str(if ends { "" } else { "@" });
        from = at + signs.len();
    }
    kept + &said[from..]
}

/// What signs a URL in, as it is written, as git decodes it, and as OpenSSH shows that.
fn spelled(signs: &str) -> [String; 3] {
    let raw: Vec<u8> = percent_decode_str(signs).collect();
    let mut shown = String::new();
    for one in &raw {
        match one {
            b'\\' => shown.push_str("\\\\"),
            b'\t' | b'\n' | 0x20..0x7f => shown.push(char::from(*one)),
            one => shown.push_str(&format!("\\{one:03o}")),
        }
    }
    let decoded = String::from_utf8_lossy(&raw).into_owned();
    [signs.to_owned(), decoded, shown]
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
            ("https://x:t#o@k@h/r", "https://***@h/r"),
            ("https://x:t/ok@h/r@v1", "https://***@v1"),
            ("https://:t/ok@h/r", "https://***@h/r"),
            ("https://x:1/ok@h", "https://x:1/ok@h"),
            ("https://h:/r@v1", "https://h:/r@v1"),
            ("https://h:x,ssh://o/r@v1", "https://h:x,ssh://o/r@v1"),
            ("https://x:t//o:/k@h/r", "https://***@h/r"),
        ] {
            assert_eq!(plain(url), shown);
        }
    }

    #[test]
    fn what_was_said_is_shown_without_what_signs_a_url_in() {
        for (url, said, shown) in [
            // As ssh says it: decoded, and by no URL.
            (
                "ssh://u:tok@h/r",
                "u:tok@h: Permission denied.",
                "***@h: Permission denied.",
            ),
            ("ssh://a%40b:tok@h/r", "a@b:tok@h: no", "***@h: no"),
            (
                "ssh://:tok@h/r",
                "fatal: ':tok@h' is no",
                "fatal: '***@h' is no",
            ),
            ("ssh://a%40b:t%20ok@h/r", "a@b:t ok@h: no", "***@h: no"),
            ("ssh://a%40b:t%40ok@h/r", "a@b:t@ok@h: no", "***@h: no"),
            (
                "ssh://a%40b:t%C3%A9k@h/r",
                "a@b:t\\303\\251k@h: no",
                "***@h: no",
            ),
            ("ssh://a%40b:t%5Ck@h/r", "a@b:t\\\\k@h: no", "***@h: no"),
            // A `/` in it ends the host there.
            (
                "ssh://u:t%2Fok@h/r",
                "no hostname u:t: unknown",
                "no hostname ***: unknown",
            ),
            (
                "https://u:t%20k@h/r",
                "no\n'https://u:t%20k@h/r'",
                "no\n'https://***@h/r'",
            ),
            (
                "https://tok@h/r",
                "no password of tok@h",
                "no password of ***@h",
            ),
            // Of a repository that is not the one asked for, as a setting of git's leads to it.
            (
                "",
                "u:tok@h: Permission denied.",
                "***@h: Permission denied.",
            ),
            ("", "fatal: 'u:t@o/k@h:1' is no", "fatal: '***@h:1' is no"),
            (
                "",
                "fatal: 'https://u:tok@h/r'\nno",
                "fatal: 'https://***@h/r'\nno",
            ),
            // And what signs nothing in stays.
            (
                "ssh://git@h/r",
                "git@h: Permission denied.",
                "git@h: Permission denied.",
            ),
            (
                "ssh://git@h/r",
                "ask me@h.test at 12:30",
                "ask me@h.test at 12:30",
            ),
            (
                "ssh://u:e@h/r",
                "write to me@h, not u:e@h",
                "write to me@h, not ***@h",
            ),
            (
                "https://h/r",
                "git@h:o/r@v1, https://h/r@v1",
                "git@h:o/r@v1, https://h/r@v1",
            ),
        ] {
            assert_eq!(signed_out(said, [url], "***"), shown, "{url}");
        }
    }

    #[test]
    fn a_url_ends_at_the_first_mark_after_what_signs_it_in() {
        assert_eq!(
            parted("https://u:t#k@h/r#x#y"),
            ("https://u:t#k@h/r", Some("x#y"))
        );
        assert_eq!(parted("https://h/r#x@y"), ("https://h/r", Some("x@y")));
        let other = "https://h/r#https://u:t#k@h/r";
        assert_eq!(parted(other), ("https://h/r", Some("https://u:t#k@h/r")));
        assert_eq!(parted("https://h/r"), ("https://h/r", None));
    }

    #[test]
    fn a_text_is_quoted_as_it_reads() {
        assert_eq!(quoted("it's"), "\"it's\"");
        assert_eq!(quoted("a\n\"b'"), "'a\\n\"b\\''");
        assert_eq!(quoted("\u{7f}é"), "'\\x7fé'");
    }
}
