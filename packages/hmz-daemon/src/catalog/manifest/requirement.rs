//! What a Python package may depend on (PEP 508) and which Pythons it runs on (PEP 440).

use std::str::FromStr;
use std::sync::LazyLock;

use pep440_rs::{Version, VersionSpecifier};
use regex::Regex;

/// Refuses what is no PEP 508 requirement, and one of a file of this machine.
pub fn check(said: &str) -> Result<(), String> {
    // Without what signs its URL, also where what is wrong with it repeats it.
    let plain = crate::catalog::names::plain(said);
    let shown = super::quoted(&plain);
    let url = requirement(said).map_err(|why| {
        let why = why.replace(said, &plain);
        format!("{shown} is no PEP 508 requirement: {why}")
    })?;
    let Some(url) = url else { return Ok(()) };
    let (scheme, rest) = url.split_once(':').unwrap_or(("", &url));
    let host = rest.strip_prefix("//").map(|rest| {
        let end = rest.find(['/', '?', '#']).unwrap_or(rest.len());
        &rest[..end]
    });
    if scheme.is_empty() || host.is_none_or(str::is_empty) || scheme.ends_with("file") {
        return Err(format!("{shown} refers to a local dependency"));
    }
    Ok(())
}

/// Reads a PEP 440 version specifier, "" for any version.
pub fn specifiers(said: &str) -> Result<Vec<VersionSpecifier>, String> {
    let parts = said.split(',').map(str::trim).filter(|one| !one.is_empty());
    parts
        .map(|one| VersionSpecifier::from_str(one).map_err(|why| why.to_string()))
        .collect()
}

/// Whether a package whose `requires-python` says this runs on a version of Python.
pub fn runs_on(said: &str, python: &str) -> bool {
    let (Ok(all), Ok(python)) = (specifiers(said), Version::from_str(python)) else {
        return false;
    };
    all.iter().all(|one| one.contains(&python))
}

/// A word stands at a word's edge; what follows it is the pattern's to say.
struct Rule {
    word: bool,
    pattern: LazyLock<Regex>,
}

macro_rules! rule {
    ($name:ident, $word:literal, $pattern:expr) => {
        static $name: Rule = Rule {
            word: $word,
            pattern: LazyLock::new(|| Regex::new($pattern).expect("a pattern")),
        };
    };
}

rule!(OPEN, false, r"\A\(");
rule!(CLOSE, false, r"\A\)");
rule!(OPEN_BRACKET, false, r"\A\[");
rule!(CLOSE_BRACKET, false, r"\A\]");
rule!(SEMICOLON, false, r"\A;");
rule!(COMMA, false, r"\A,");
rule!(QUOTED, false, r#"\A(?:'[^']*'|"[^"]*")"#);
rule!(COMPARED, false, r"\A(?:===|==|~=|!=|<=|>=|<|>)");
rule!(JOINED, true, r"\A(?:or|and)\b");
rule!(IN, true, r"\Ain\b");
rule!(NOT, true, r"\Anot\b");
rule!(
    VARIABLE,
    true,
    r"(?x)\A(?:python_version|python_full_version|os[._]name|sys[._]platform
    |platform_(?:release|system)|platform[._](?:version|machine|python_implementation)
    |python_implementation|implementation_(?:name|version)|extras?|dependency_groups)\b"
);
rule!(AT, false, r"\A@");
rule!(URL, false, r"\A[^\x20\t]+");
rule!(NAME, true, r"\A[a-zA-Z0-9](?:[a-zA-Z0-9._-]*[a-zA-Z0-9_])?");
rule!(WILD, false, r"\A\.\*");
rule!(LOCAL, false, r"\A\+[a-z0-9]+(?:[-_.][a-z0-9]+)*");
rule!(BLANK, false, r"\A[\x20\t]+");
rule!(
    SPECIFIER,
    false,
    r"(?xi)\A(?:
    ===\s*[^\s;)]*
    |(?:==|!=)\s*v?(?:[0-9]+!)?[0-9]+(?:\.[0-9]+)*(?:\.\*
        |(?:[-_.]?(?:alpha|beta|preview|pre|a|b|c|rc)[-_.]?[0-9]*)?
         (?:-[0-9]+|[-_.]?(?:post|rev|r)[-_.]?[0-9]*)?
         (?:[-_.]?dev[-_.]?[0-9]*)?(?:\+[a-z0-9]+(?:[-_.][a-z0-9]+)*)?)?
    |~=\s*v?(?:[0-9]+!)?[0-9]+(?:\.[0-9]+)+
        (?:[-_.]?(?:alpha|beta|preview|pre|a|b|c|rc)[-_.]?[0-9]*)?
        (?:-[0-9]+|[-_.]?(?:post|rev|r)[-_.]?[0-9]*)?(?:[-_.]?dev[-_.]?[0-9]*)?
    |(?:<=|>=|<|>)\s*v?(?:[0-9]+!)?[0-9]+(?:\.[0-9]+)*
        (?:[-_.]?(?:alpha|beta|preview|pre|a|b|c|rc)[-_.]?[0-9]*)?
        (?:-[0-9]+|[-_.]?(?:post|rev|r)[-_.]?[0-9]*)?(?:[-_.]?dev[-_.]?[0-9]*)?
    )"
);

struct Reading<'a> {
    said: &'a str,
    at: usize,
}

/// The URL a requirement names its package by, or None for one of an index.
fn requirement(said: &str) -> Result<Option<String>, String> {
    let mut read = Reading { said, at: 0 };
    read.blank();
    read.expect(&NAME, "package name at the start of dependency specifier")?;
    read.blank();
    read.extras()?;
    read.blank();
    let mut url = None;
    if read.take(&AT).is_some() {
        read.blank();
        let from = read.at;
        url = Some(read.expect(&URL, "URL after @")?.to_owned());
        if !read.ended() {
            read.expect(&BLANK, "whitespace after URL")?;
        }
        if !read.ended() {
            read.marker(from, "semicolon (after URL and whitespace)")?;
        }
    } else {
        let from = read.at;
        let versions = read.versions()?;
        read.blank();
        if !read.ended() {
            read.marker(
                from,
                if versions {
                    "comma (within version specifier), semicolon (after version specifier)"
                } else {
                    "semicolon (after name with no version specifier)"
                },
            )?;
        }
    }
    if !read.ended() {
        return read.wrong("Expected end of dependency specifier", read.at, read.at);
    }
    Ok(url)
}

impl<'a> Reading<'a> {
    fn seen(&self, rule: &Rule) -> Option<&'a str> {
        let before = self.said[..self.at].chars().next_back();
        if rule.word && before.is_some_and(|one| one.is_alphanumeric() || one == '_') {
            return None;
        }
        Some(rule.pattern.find(&self.said[self.at..])?.as_str())
    }

    fn take(&mut self, rule: &Rule) -> Option<&'a str> {
        let seen = self.seen(rule)?;
        self.at += seen.len();
        Some(seen)
    }

    fn blank(&mut self) {
        self.take(&BLANK);
    }

    fn ended(&self) -> bool {
        self.at == self.said.len()
    }

    fn expect(&mut self, rule: &Rule, what: &str) -> Result<&'a str, String> {
        match self.take(rule) {
            Some(seen) => Ok(seen),
            None => self.wrong(&format!("Expected {what}"), self.at, self.at),
        }
    }

    /// What is wrong, over what was said and a mark under where.
    fn wrong<T>(&self, why: &str, from: usize, to: usize) -> Result<T, String> {
        let count = |to: usize| self.said[..to].chars().count();
        let mark = " ".repeat(count(from)) + &"~".repeat(count(to) - count(from)) + "^";
        Err(format!("{why}\n    {}\n    {mark}", self.said))
    }

    /// What stands between an opening mark and its closing one, or without either.
    fn within<T>(
        &mut self,
        (open, close): (&Rule, &Rule),
        said: &str,
        read: impl FnOnce(&mut Self) -> Result<T, String>,
    ) -> Result<T, String> {
        let from = self.at;
        let opened = self.take(open).is_some();
        self.blank();
        let held = read(self)?;
        self.blank();
        if opened && self.take(close).is_none() {
            return self.wrong(&format!("Expected matching {said}"), from, self.at);
        }
        Ok(held)
    }

    fn extras(&mut self) -> Result<(), String> {
        if self.seen(&OPEN_BRACKET).is_none() {
            return Ok(());
        }
        let said = "RIGHT_BRACKET for LEFT_BRACKET, after extras";
        self.within((&OPEN_BRACKET, &CLOSE_BRACKET), said, |read| {
            if read.take(&NAME).is_none() {
                return Ok(());
            }
            loop {
                read.blank();
                if read.seen(&NAME).is_some() {
                    return read.wrong("Expected comma between extra names", read.at, read.at);
                }
                if read.take(&COMMA).is_none() {
                    return Ok(());
                }
                read.blank();
                read.expect(&NAME, "extra name after comma")?;
            }
        })
    }

    /// Whether any version is asked for.
    fn versions(&mut self) -> Result<bool, String> {
        let said = "RIGHT_PARENTHESIS for LEFT_PARENTHESIS, after version specifier";
        self.within((&OPEN, &CLOSE), said, |read| {
            let mut any = false;
            loop {
                let from = read.at;
                let Some(one) = read.take(&SPECIFIER) else {
                    return Ok(any);
                };
                any = true;
                if read.seen(&WILD).is_some() {
                    let fixed =
                        one.starts_with("!=") || one.starts_with("==") && !one.starts_with("===");
                    let why = if fixed {
                        ".* suffix cannot be used with pre-release, post-release, dev or local \
                         versions"
                    } else {
                        ".* suffix can only be used with `==` or `!=` operators"
                    };
                    return read.wrong(why, from, read.at + 1);
                }
                if read.seen(&LOCAL).is_some() {
                    let why = "Local version label can only be used with `==` or `!=` operators";
                    return read.wrong(why, from, read.at);
                }
                read.blank();
                if read.take(&COMMA).is_none() {
                    return Ok(any);
                }
                read.blank();
            }
        })
    }

    fn marker(&mut self, from: usize, what: &str) -> Result<(), String> {
        if self.take(&SEMICOLON).is_none() {
            return self.wrong(&format!("Expected {what} or end"), from, self.at);
        }
        self.conditions()?;
        self.blank();
        Ok(())
    }

    fn conditions(&mut self) -> Result<(), String> {
        loop {
            self.blank();
            if self.seen(&OPEN).is_some() {
                let said = "RIGHT_PARENTHESIS for LEFT_PARENTHESIS, after marker expression";
                self.within((&OPEN, &CLOSE), said, Self::conditions)?;
            } else {
                self.condition()?;
            }
            self.blank();
            if self.take(&JOINED).is_none() {
                return Ok(());
            }
        }
    }

    fn condition(&mut self) -> Result<(), String> {
        self.side()?;
        self.blank();
        if self.take(&IN).is_none() && self.take(&COMPARED).is_none() {
            if self.take(&NOT).is_none() {
                let why = "Expected marker operator, one of <=, <, !=, ==, >=, >, ~=, ===, in, \
                           not in";
                return self.wrong(why, self.at, self.at);
            }
            self.expect(&BLANK, "whitespace after 'not'")?;
            self.expect(&IN, "'in' after 'not'")?;
        }
        self.blank();
        self.side()
    }

    fn side(&mut self) -> Result<(), String> {
        if self.take(&VARIABLE).is_some() {
            return Ok(());
        }
        let from = self.at;
        match self.take(&QUOTED) {
            None => self.wrong(
                "Expected a marker variable or quoted string",
                self.at,
                self.at,
            ),
            // One whose closing quote is escaped never closes.
            Some(one) if ends_escaped(&one[1..one.len() - 1]) => {
                self.wrong("Invalid quoted string", from, self.at)
            }
            Some(_) => Ok(()),
        }
    }
}

fn ends_escaped(said: &str) -> bool {
    (said.len() - said.trim_end_matches('\\').len()) % 2 == 1
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_requirement_is_one_of_an_index_or_a_url() {
        for said in [
            "requests",
            " requests ",
            "a.b_c-d[x, y] >= 1.0 , < 2 ; python_version < '3' and (os_name == \"nt\" or extra in 'x')",
            "a (>=1)",
            "a @ https://h/x.whl ; sys_platform not in 'win32'",
            "a[]==1.*",
            "a===whatever-1",
        ] {
            check(said).unwrap_or_else(|why| panic!("{said:?}: {why}"));
        }
        for said in ["a @ file:///x", "a @ ./x", "a @ git+file://h/x", "a@x:y"] {
            let why = check(said).unwrap_err();
            assert!(why.ends_with("refers to a local dependency"), "{why}");
        }
        assert_eq!(
            check("x@").unwrap_err(),
            "'x@' is no PEP 508 requirement: Expected URL after @\n    x@\n      ^"
        );
    }

    #[test]
    fn a_python_is_one_its_specifier_holds() {
        assert!(runs_on(">=3.12", "3.12.1"));
        assert!(runs_on("", "3.13.0"));
        assert!(runs_on(">=3.13", "3.14.0rc1"));
        assert!(!runs_on(">=3.12,<3.13,", "3.13.0"));
        assert!(!runs_on("==3.11.*", "3.12.0"));
        specifiers("zz").unwrap_err();
    }
}
