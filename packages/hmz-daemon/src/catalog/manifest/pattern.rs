//! Whether a text is a regular expression as Python writes them.
//!
//! What matches one is a driver's own process; here only what no reader could take is refused, so
//! that a look-ahead, which not every engine has, is let through.

/// Why a pattern is none, or None where nothing is wrong with it to be seen.
pub fn problem(said: &str) -> Option<String> {
    let all: Vec<char> = said.chars().collect();
    let mut open = Vec::new();
    let mut at = 0;
    // Whether what stands before may be repeated, and whether it is already.
    let (mut one, mut repeated) = (false, false);
    while let Some(&here) = all.get(at) {
        match here {
            '\\' if at + 1 == all.len() => {
                return Some(format!("bad escape (end of pattern) at position {at}"));
            }
            '\\' => {
                at += 1;
                (one, repeated) = (true, false);
            }
            '[' => {
                let Some(end) = set_end(&all, at) else {
                    return Some(format!("unterminated character set at position {at}"));
                };
                at = end;
                (one, repeated) = (true, false);
            }
            '(' => {
                open.push(at);
                if all.get(at + 1) == Some(&'?') {
                    at += 1;
                }
                (one, repeated) = (false, false);
            }
            ')' => {
                if open.pop().is_none() {
                    return Some(format!("unbalanced parenthesis at position {at}"));
                }
                (one, repeated) = (true, false);
            }
            '*' | '+' | '?' if repeated && here != '*' => {
                // A lazy or a possessive repetition, whose mark ends it.
                repeated = false;
                one = true;
            }
            '*' | '+' | '?' if repeated => {
                return Some(format!("multiple repeat at position {at}"));
            }
            '*' | '+' | '?' if !one => {
                return Some(format!("nothing to repeat at position {at}"));
            }
            '*' | '+' | '?' => repeated = true,
            '|' | '^' | '$' => (one, repeated) = (false, false),
            _ => (one, repeated) = (true, false),
        }
        at += 1;
    }
    let at = open.last()?;
    Some(format!(
        "missing ), unterminated subpattern at position {at}"
    ))
}

/// Where a set that starts at `at` ends: a `]` that is not the first of what it holds.
fn set_end(all: &[char], at: usize) -> Option<usize> {
    let mut here = at + 1;
    if all.get(here) == Some(&'^') {
        here += 1;
    }
    if all.get(here) == Some(&']') {
        here += 1;
    }
    loop {
        match all.get(here)? {
            '\\' => here += 2,
            ']' => return Some(here),
            _ => here += 1,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::problem;

    #[test]
    fn what_no_reader_could_take_is_refused_saying_where() {
        for (said, why) in [
            ("(", "missing ), unterminated subpattern at position 0"),
            ("a)", "unbalanced parenthesis at position 1"),
            ("[a", "unterminated character set at position 0"),
            ("a\\", "bad escape (end of pattern) at position 1"),
            ("*a", "nothing to repeat at position 0"),
            ("a**", "multiple repeat at position 2"),
        ] {
            assert_eq!(problem(said).as_deref(), Some(why), "{said}");
        }
        for said in ["", "[]a]+", "(?!x)a+?", "(?P<u>.+)@(?P=u)", "\\d{2,3}"] {
            assert_eq!(problem(said), None, "{said}");
        }
    }
}
