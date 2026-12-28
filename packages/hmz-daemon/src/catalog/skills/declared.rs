//! The skills a role names in Python source: the texts given to `_skills` in the body of a class.
//!
//! The source is read as words alone, and nothing of it is run. One worked out as the flow runs is
//! not seen here, and is fetched when it is.

/// What a line of Python is made of, as far as is needed to tell the texts a name is given.
#[derive(Debug, Clone, PartialEq)]
enum Word {
    Name(String),
    /// A text, or None for one that is none as written: bytes, or one with values put in.
    Text(Option<String>),
    /// The one sign an assignment is.
    Is,
    Mark(char),
}

/// One statement's line, however many the source breaks it over.
struct Line {
    indent: usize,
    words: Vec<Word>,
}

/// Every text given to a `_skills` that stands in the body of a class itself.
pub fn skills(source: &str) -> Vec<String> {
    let mut found = Vec::new();
    // The blocks a line stands in: how far each is indented, and whether it is a class's.
    let mut blocks = vec![(0, false)];
    let mut opens = false;
    for line in lines(source) {
        while blocks.last().is_some_and(|block| block.0 > line.indent) {
            blocks.pop();
        }
        if blocks.last().is_none_or(|block| block.0 < line.indent) {
            blocks.push((line.indent, opens));
        }
        let class = line.words.first() == Some(&Word::Name("class".to_owned()));
        let body = blocks.last().is_some_and(|block| block.1);
        opens = class;
        if class {
            // What follows on its own line is its body as well.
            if let Some(rest) = after_head(&line.words) {
                given(rest, &mut found);
            }
        } else if body {
            given(&line.words, &mut found);
        }
    }
    found
}

/// What stands after the colon that ends the head of a class.
fn after_head(words: &[Word]) -> Option<&[Word]> {
    let mut deep = 0;
    let at = words.iter().position(|word| {
        deep += depth(word);
        deep == 0 && *word == Word::Mark(':')
    })?;
    Some(&words[at + 1..])
}

fn depth(word: &Word) -> i32 {
    match word {
        Word::Mark('(' | '[' | '{') => 1,
        Word::Mark(')' | ']' | '}') => -1,
        _ => 0,
    }
}

/// Takes the texts of each statement of a line that gives `_skills` something.
fn given(words: &[Word], found: &mut Vec<String>) {
    for statement in words.split(|word| *word == Word::Mark(';')) {
        let mut parts: Vec<Vec<&Word>> = vec![Vec::new()];
        let mut deep = 0;
        for word in statement {
            deep += depth(word);
            if deep == 0 && *word == Word::Is {
                parts.push(Vec::new());
            } else {
                parts.last_mut().expect("one at least").push(word);
            }
        }
        let value = parts.pop().expect("one at least");
        let named = |part: &Vec<&Word>| {
            let own = part.first() == Some(&&Word::Name("_skills".to_owned()));
            own && (part.len() == 1 || part.get(1) == Some(&&Word::Mark(':')))
        };
        if parts.iter().any(named) {
            texts(&value, found);
        }
    }
}

/// The texts of a value, those written side by side being one.
fn texts(value: &[&Word], found: &mut Vec<String>) {
    let mut whole: Option<Option<String>> = None;
    for word in value.iter().copied().chain([&Word::Mark(',')]) {
        if let Word::Text(text) = word {
            whole = Some(match (whole.take(), text) {
                (None, text) => text.clone(),
                (Some(Some(before)), Some(text)) => Some(before + text),
                _ => None,
            });
        } else if let Some(Some(text)) = whole.take() {
            found.push(text);
        }
    }
}

fn lines(source: &str) -> Vec<Line> {
    let all: Vec<char> = source.chars().collect();
    let mut lines = Vec::new();
    let mut at = 0;
    while at < all.len() {
        let mut indent = 0;
        while let Some(blank @ (' ' | '\t' | '\x0c')) = all.get(at) {
            indent = match blank {
                ' ' => indent + 1,
                '\t' => (indent / 8 + 1) * 8,
                _ => 0,
            };
            at += 1;
        }
        let mut words = Vec::new();
        at = line(&all, at, &mut words);
        if !words.is_empty() {
            lines.push(Line { indent, words });
        }
    }
    lines
}

/// Reads the words of one line, and says where the next one starts.
fn line(all: &[char], mut at: usize, words: &mut Vec<Word>) -> usize {
    let mut deep = 0;
    while let Some(&one) = all.get(at) {
        match one {
            '\n' if deep <= 0 => return at + 1,
            '\\' if all.get(at + 1) == Some(&'\n') => at += 2,
            '#' => {
                while all.get(at).is_some_and(|one| *one != '\n') {
                    at += 1;
                }
            }
            '"' | '\'' => at = text(all, at, "", words),
            one if one.is_alphabetic() || one == '_' => {
                let from = at;
                while all
                    .get(at)
                    .is_some_and(|one| one.is_alphanumeric() || *one == '_')
                {
                    at += 1;
                }
                let name: String = all[from..at].iter().collect();
                let quoted = matches!(all.get(at), Some('"' | '\''));
                if quoted && name.len() <= 2 && name.chars().all(|one| "rRbBuUfFtT".contains(one)) {
                    at = text(all, at, &name.to_lowercase(), words);
                } else {
                    words.push(Word::Name(name));
                }
            }
            '=' if all.get(at + 1) == Some(&'=') => {
                words.push(Word::Mark('='));
                at += 2;
            }
            // `<=`, `:=`, `+=` and the like are no assignment to what stands before them.
            one if !one.is_whitespace() && one != '=' && all.get(at + 1) == Some(&'=') => {
                deep += depth(&Word::Mark(one));
                words.push(Word::Mark(one));
                let two = !matches!(one, '(' | '[' | '{' | ')' | ']' | '}' | ',' | ';' | '.');
                at += if two { 2 } else { 1 };
            }
            '=' => {
                words.push(Word::Is);
                at += 1;
            }
            one => {
                if !one.is_whitespace() {
                    let mark = Word::Mark(one);
                    deep += depth(&mark);
                    words.push(mark);
                }
                at += 1;
            }
        }
    }
    at
}

/// Reads one text that starts with the quote at `at`, and says where it ends.
fn text(all: &[char], at: usize, kind: &str, words: &mut Vec<Word>) -> usize {
    let quote = all[at];
    let long = all.get(at + 1) == Some(&quote) && all.get(at + 2) == Some(&quote);
    let count = if long { 3 } else { 1 };
    let raw = kind.contains('r');
    let mut said = String::new();
    let mut here = at + count;
    while let Some(&one) = all.get(here) {
        if one == quote && (0..count).all(|more| all.get(here + more) == Some(&quote)) {
            here += count;
            break;
        }
        if one == '\n' && !long {
            // It never ends, so that the line is no Python: it is left at that.
            break;
        }
        here += 1;
        if one != '\\' {
            said.push(one);
        } else if raw {
            said.push(one);
            said.extend(all.get(here));
            here += 1;
        } else {
            here = escaped(all, here, &mut said);
        }
    }
    let plain = !kind.contains(['b', 'f', 't']);
    words.push(Word::Text(plain.then_some(said)));
    here
}

/// Reads what follows a backslash, and says where it ends.
fn escaped(all: &[char], at: usize, said: &mut String) -> usize {
    let Some(&one) = all.get(at) else { return at };
    let coded = |from: usize, most: usize, radix: u32| {
        let digits = all[from..]
            .iter()
            .take(most)
            .take_while(|one| one.is_digit(radix));
        let digits: String = digits.collect();
        let one = u32::from_str_radix(&digits, radix)
            .ok()
            .and_then(char::from_u32);
        (one, from + digits.len())
    };
    let plain = match one {
        '\n' => return at + 1,
        'n' => '\n',
        't' => '\t',
        'r' => '\r',
        '\\' | '\'' | '"' => one,
        'x' | 'u' | 'U' | '0'..='7' => {
            let (one, end) = match one {
                'x' => coded(at + 1, 2, 16),
                'u' => coded(at + 1, 4, 16),
                'U' => coded(at + 1, 8, 16),
                _ => coded(at, 3, 8),
            };
            said.extend(one);
            return end;
        }
        _ => {
            said.push('\\');
            one
        }
    };
    said.push(plain);
    at + 1
}

#[cfg(test)]
mod tests {
    use super::skills;

    #[test]
    fn a_class_gives_its_own_skills_and_nothing_else_does() {
        let source = r##"
"""_skills = ("no://doc",)"""
_skills = ("no://module",)
@agent
class Coder(Agent, metaclass=Meta("no:x")):
    '''class X:
        _skills = "no://text"
    '''
    other = ("no://other",)
    _skills: tuple[str, ...] = (  # "no://comment"
        "https://h/a#x",
        'https://h/' 'b',
        r"git\d#c", b"no://bytes", f"no://{x}",
        "own", *("\x68ttps://h/d",),
    )
    if _skills == ("no://compared",):
        _skills = "no://inner"

    def run(self):
        _skills = "no://method"

    both = _skills = \
        "https://h/e"
    _skills += "no://added"
class Short(Agent): x = 1; _skills = ["https://h/f"]
class After:
	_skills = {"https://h/g": lambda _skills="no://default": 1}
"##;
        assert_eq!(
            skills(source),
            [
                "https://h/a#x",
                "https://h/b",
                "git\\d#c",
                "own",
                "https://h/d",
                "https://h/e",
                "https://h/f",
                "https://h/g",
                "no://default",
            ]
        );
    }

    #[test]
    fn what_is_no_python_is_read_to_its_end() {
        for source in [
            "class X:\n  _skills = 'a",
            "'''",
            "\\",
            "(((",
            "class",
            "\"\\",
        ] {
            skills(source);
        }
    }
}
