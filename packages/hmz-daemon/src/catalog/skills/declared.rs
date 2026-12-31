//! The skills a role names in Python source: the texts given to `skills` in the body of a class.
//!
//! The source is read as words alone, and nothing of it is run. One worked out as the flow runs is
//! not seen here, and is fetched when it is.

use std::collections::HashMap;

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

impl Word {
    fn name(&self) -> Option<&str> {
        match self {
            Self::Name(name) => Some(name),
            _ => None,
        }
    }
}

/// One statement's line, however many the source breaks it over.
struct Line {
    indent: usize,
    words: Vec<Word>,
}

/// One Python file of a flow.
pub struct Source {
    /// Where it is, from the flow's directory on, without its ending: `parts/roles`.
    pub module: Vec<String>,
    pub text: String,
}

/// What a class may be known by.
#[derive(Debug, Clone, PartialEq, Eq, Hash)]
enum Known {
    /// A name in one file: of a class there, or of what is imported.
    Here(usize, String),
    /// A name in whatever module is called so, its last name alone being compared.
    In(String, String),
}

/// How long the name of a file may be, and so that of a module.
const LONGEST: usize = 255;

/// What an imported name stands for: of `hmz.flows.Agent`, that it is one of `hmz`, and the last
/// two names.
#[derive(Clone, Copy)]
struct Path<'a> {
    is_ours: bool,
    module: &'a str,
    name: &'a str,
}

impl<'a> Path<'a> {
    fn then(self, name: &'a str) -> Self {
        Self {
            module: self.name,
            name,
            ..self
        }
    }
}

/// The names a role type set its fields by before, which the flow API refuses, and those of now.
const GONE: [(&str, &str); 2] = [("_permission", "permission"), ("_skills", "skills")];

/// What the body of a class sets.
struct Given {
    of: usize,
    what: What,
}

enum What {
    /// A text of its `skills`.
    Skill(String),
    /// A field by one of the names before: in which file, and which of [`GONE`].
    Gone(usize, usize),
}

/// What the role types of a flow say of themselves in its source.
#[derive(Debug, Default, PartialEq)]
pub struct Said {
    /// Every text their skills are given by, in the order they are written.
    pub skills: Vec<String>,
    /// The first file that sets each field by a name no longer read, as a place in what was read,
    /// with that name and the one to write.
    pub gone: Vec<(usize, &'static str, &'static str)>,
}

/// The classes of a flow, and what each is made of.
#[derive(Default)]
struct Classes {
    known: HashMap<Known, usize>,
    /// What each is made of, and what is made of each.
    above: Vec<Vec<usize>>,
    below: Vec<Vec<usize>>,
    /// Those that are made of an agent of the flow API.
    agents: Vec<usize>,
    given: Vec<Given>,
}

/// What a flow says by `skills`, in a role type and in what one is made of: the flow's parameters
/// may have a field of that name as well. With it, what is set there by a name no longer read.
///
/// What a class is made of is told by the names its file imports. A role type of which that cannot
/// be told has its skills fetched as the flow runs, and is refused then.
pub fn said(sources: &[Source]) -> Said {
    let mut classes = Classes::default();
    for (file, source) in sources.iter().enumerate() {
        classes.read(file, source);
    }
    let types = reached(classes.agents, &classes.below);
    let types = types.iter().enumerate().filter(|(_, is_one)| **is_one);
    let roles = reached(types.map(|(at, _)| at).collect(), &classes.above);
    let mut said = Said::default();
    for one in classes.given.into_iter().filter(|one| roles[one.of]) {
        match one.what {
            What::Skill(text) => said.skills.push(text),
            What::Gone(file, which) => {
                let (old, new) = GONE[which];
                if said.gone.iter().all(|one| one.1 != old) {
                    said.gone.push((file, old, new));
                }
            }
        }
    }
    said
}

impl Classes {
    fn at(&mut self, one: Known) -> usize {
        let next = self.above.len();
        let at = *self.known.entry(one).or_insert(next);
        if at == next {
            self.above.push(Vec::new());
            self.below.push(Vec::new());
        }
        at
    }

    fn made(&mut self, one: usize, of: usize) {
        self.above[one].push(of);
        self.below[of].push(one);
    }

    /// Has one be made of what a path leads to.
    fn made_by_path(&mut self, one: usize, path: Path) {
        if path.is_ours {
            if is_agent(path.name) {
                self.agents.push(one);
            }
        } else if path.module.len() <= LONGEST {
            let of = Known::In(path.module.to_owned(), path.name.to_owned());
            let of = self.at(of);
            self.made(one, of);
        }
    }

    /// Reads the classes of one file, and what they give their skills by.
    fn read(&mut self, file: usize, source: &Source) {
        let (name, package) = match source.module.split_last() {
            Some((last, package)) if last == "__init__" => (package.last(), package),
            Some((last, package)) => (Some(last), package),
            None => (None, &[][..]),
        };
        let module = name.cloned().unwrap_or_default();
        // What each name imported stands for.
        let mut imported: HashMap<&str, Path> = HashMap::new();
        // Whether the names of the flow API are all imported, by none being named.
        let mut is_whole = false;
        // The blocks a line stands in: how far each is indented, and the class whose body it is.
        let mut blocks: Vec<(usize, Option<usize>)> = vec![(0, None)];
        let mut opens = None;
        let lines = lines(&source.text);
        for line in &lines {
            while blocks.last().is_some_and(|block| block.0 > line.indent) {
                blocks.pop();
            }
            if blocks.last().is_none_or(|block| block.0 < line.indent) {
                blocks.push((line.indent, opens));
            }
            opens = None;
            if line.words.first().and_then(Word::name) == Some("class") {
                let (head, rest) = parted(&line.words).unwrap_or((&line.words, &[]));
                let name = head.get(1).and_then(Word::name).unwrap_or_default();
                let of = self.at(Known::Here(file, name.to_owned()));
                let shown = self.at(Known::In(module.clone(), name.to_owned()));
                self.made(shown, of);
                for base in bases(head) {
                    if let [base] = base[..] {
                        let next = self.above.len();
                        let at = self.at(Known::Here(file, base.to_owned()));
                        // One the file has said nothing of so far is that of the flow API.
                        if at == next && is_whole && is_agent(base) {
                            self.agents.push(at);
                        }
                        self.made(of, at);
                    } else if let Some(path) = imported.get(base[0]) {
                        let path = base[1..].iter().fold(*path, |path, name| path.then(name));
                        self.made_by_path(of, path);
                    }
                }
                opens = Some(of);
                // What follows on its own line is its body as well.
                self.take(file, of, rest);
                continue;
            }
            is_whole |= is_all_of_ours(&line.words);
            for (name, path) in imports(&line.words, package) {
                let one = self.at(Known::Here(file, name.to_owned()));
                let shown = self.at(Known::In(module.clone(), name.to_owned()));
                self.made(shown, one);
                self.made_by_path(one, path);
                imported.insert(name, path);
            }
            if let Some((_, Some(of))) = blocks.last() {
                self.take(file, *of, &line.words);
            }
        }
    }

    fn take(&mut self, file: usize, of: usize, words: &[Word]) {
        let mut texts = Vec::new();
        given(words, "skills", &mut texts);
        let texts = texts.into_iter().map(What::Skill);
        self.given.extend(texts.map(|what| Given { of, what }));
        for (which, (old, _)) in GONE.iter().enumerate() {
            if given(words, old, &mut Vec::new()) {
                let what = What::Gone(file, which);
                self.given.push(Given { of, what });
            }
        }
    }
}

/// Whether a class of the flow API is an agent: `Agent`, that of one harness, as `CodexAgent`, or
/// `Outworlder`.
fn is_agent(name: &str) -> bool {
    name.ends_with("Agent") || name == "Outworlder"
}

/// Whether a line is `from hmz.flows import *`.
fn is_all_of_ours(words: &[Word]) -> bool {
    let [from, hmz, Word::Mark('.'), flows, import, Word::Mark('*')] = words else {
        return false;
    };
    let names = [from, hmz, flows, import].map(Word::name);
    names == [Some("from"), Some("hmz"), Some("flows"), Some("import")]
}

/// Which of all are reached from some of them, these included.
fn reached(mut from: Vec<usize>, leads: &[Vec<usize>]) -> Vec<bool> {
    let mut is_reached = vec![false; leads.len()];
    while let Some(one) = from.pop() {
        if !std::mem::replace(&mut is_reached[one], true) {
            from.extend(&leads[one]);
        }
    }
    is_reached
}

/// Each name a line imports, and what it stands for, in a file of this package.
fn imports<'a>(words: &'a [Word], package: &'a [String]) -> Vec<(&'a str, Path<'a>)> {
    let (from, rest) = match words.first().and_then(Word::name) {
        Some("import") => (&[][..], &words[1..]),
        Some("from") => {
            let is_import = |word: &Word| word.name() == Some("import");
            let Some(at) = words.iter().position(is_import) else {
                return Vec::new();
            };
            (&words[1..at], &words[at + 1..])
        }
        _ => return Vec::new(),
    };
    let dots = from.iter().take_while(|word| **word == Word::Mark('.'));
    let dots = dots.count();
    let around = match dots {
        0 => &[][..],
        dots => &package[..package.len().saturating_sub(dots - 1)],
    };
    let around = around.last().map(String::as_str);
    let mut from = from.iter().filter_map(Word::name);
    let first = from.next();
    let is_ours = dots == 0 && first == Some("hmz");
    let module = from.next_back().or(first).or(around).unwrap_or_default();
    let mut found = Vec::new();
    for one in rest.split(|word| *word == Word::Mark(',')) {
        let mut names = one.iter().filter_map(Word::name);
        let Some(name) = names.next() else { continue };
        let is_ours = is_ours || dots == 0 && first.is_none() && name == "hmz";
        let whole = Path {
            is_ours,
            module,
            name,
        };
        let mut path = whole;
        let mut called = None;
        while let Some(name) = names.next() {
            if name == "as" {
                called = names.next();
                break;
            }
            path = path.then(name);
        }
        // `import a.b` names `a`.
        found.push(called.map_or((name, whole), |called| (called, path)));
    }
    found
}

/// The bases the head of a class names, each by the names its dots part, without what is said by a
/// keyword.
fn bases(head: &[Word]) -> Vec<Vec<&str>> {
    let mut found = Vec::new();
    let mut base = Vec::new();
    let mut deep = 0;
    // They stand in the first `()` that is in nothing else: type parameters are in `[]`.
    let mut is_in = false;
    let mut is_over = false;
    for word in head.iter().skip(2) {
        let before = deep;
        deep += depth(word);
        match word {
            Word::Mark('(') if before == 0 => is_in = true,
            _ if !is_in || before != 1 => {}
            Word::Mark(',' | ')') => {
                if !base.is_empty() {
                    found.push(std::mem::take(&mut base));
                }
                is_over = false;
            }
            Word::Mark('.') => {}
            Word::Name(name) if !is_over => base.push(name.as_str()),
            // What follows is no more of its name: `Shared[Model]`.
            Word::Mark('[') => is_over = true,
            // No name, but what is made as the flow runs, or a keyword's.
            _ => {
                base.clear();
                is_over = true;
            }
        }
        if is_in && deep == 0 {
            break;
        }
    }
    found
}

/// The head of a class, and what stands after the colon that ends it.
fn parted(words: &[Word]) -> Option<(&[Word], &[Word])> {
    let mut deep = 0;
    let at = words.iter().position(|word| {
        deep += depth(word);
        deep == 0 && *word == Word::Mark(':')
    })?;
    Some((&words[..at], &words[at + 1..]))
}

fn depth(word: &Word) -> i32 {
    match word {
        Word::Mark('(' | '[' | '{') => 1,
        Word::Mark(')' | ']' | '}') => -1,
        _ => 0,
    }
}

/// Takes the texts of each statement of a line that gives this name something, and says whether one
/// does.
fn given(words: &[Word], name: &str, found: &mut Vec<String>) -> bool {
    let mut is_given = false;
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
            let own = part.first().and_then(|word| word.name()) == Some(name);
            own && (part.len() == 1 || part.get(1) == Some(&&Word::Mark(':')))
        };
        if parts.iter().any(named) {
            is_given = true;
            texts(&value, found);
        }
    }
    is_given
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
    use super::{Said, Source};

    fn of(sources: &[(&str, &str)]) -> Said {
        let source = |&(module, text): &(&str, &str)| Source {
            module: module.split('/').map(str::to_owned).collect(),
            text: text.to_owned(),
        };
        super::said(&sources.iter().map(source).collect::<Vec<_>>())
    }

    fn skills(source: &str) -> Vec<String> {
        of(&[("__init__", source)]).skills
    }

    #[test]
    fn a_class_gives_its_own_skills_and_nothing_else_does() {
        let source = r##"
"""skills = ("no://doc",)"""
skills = ("no://module",)
from hmz.flows import Agent
@agent
class Coder(Agent, metaclass=Meta("no:x")):
    '''class X:
        skills = "no://text"
    '''
    other = ("no://other",)
    skills: tuple[str, ...] = (  # "no://comment"
        "https://h/a#x",
        'https://h/' 'b',
        r"git\d#c", b"no://bytes", f"no://{x}",
        "own", *("\x68ttps://h/d",),
    )
    if skills == ("no://compared",):
        skills = "no://inner"

    def run(self):
        skills = "no://method"

    both = skills = \
        "https://h/e"
    skills += "no://added"
class Short(Agent): x = 1; skills = ["https://h/f"]
class After(Agent):
	skills = {"https://h/g": lambda skills="no://default": 1}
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

    /// A `skills` is read where a role type has it, and one of anything else is no skill.
    #[test]
    fn skills_are_read_in_a_role_type_and_what_it_is_made_of() {
        let own = r#"
from hmz.flows import (Agent as Actor, FlowParams, Outworlder)
from hmz import flows
import hmz.flows
import hmz.flows as api, other
from .parts.roles import Coder, Common
from .parts import roles as theirs
from elsewhere import BaseAgent
skills = ("no://module",)
class Coder(Coder, Mixed):
    skills: ClassVar[tuple[str, ...]] = ("a://1",)
    def run(self, skills="no://default"):
        skills = "no://method"
class Mixed: skills = ["a://2"]
class Params(FlowParams):
    skills: str = Field("no://field", description="no://said")
class More(Common): skills = "no://more"
class Site: skills = "no://plain"
class Typed[T: BaseModel](flows.CodexAgent, Shared[T], metaclass=Site): skills = "a://3"
class Who(Outworlder): skills = "a://4"
class Whole(hmz.flows.Agent): skills = "a://5"
class Named(api.Agent): skills = "a://6"
class Theirs(theirs.Coder): skills = "a://7"
class Deep(Actor): skills = "a://8"
class Report(Shared[Actor], made(Actor), of=Actor): skills = "no://report"
class TravelAgent(BaseModel): skills = "no://travel"
class Trip(TravelAgent): skills = "no://trip"
class Weather(BaseAgent): skills = "no://weather"
class Loop(Loop): skills = "no://loop"
"#;
        let roles = r#"
from hmz.flows import Agent, FlowParams
from . import Shared
from ..models import Agent as Model
class Common(FlowParams): skills = "no://common"
class Coder(Agent, Shared):
    skills = "a://9"
class Modelled(Model): skills = "no://modelled"
"#;
        let package = "class Shared: skills = 'a://10'";
        let models = "class Agent(BaseModel): skills = 'no://model'\n\
                      class Common(Agent): skills = 'no://another'\n";
        let expected: Vec<String> = (1..=10).map(|one| format!("a://{one}")).collect();
        let sources = [
            ("__init__", own),
            ("parts/roles", roles),
            ("parts/__init__", package),
            ("models", models),
        ];
        assert_eq!(of(&sources).skills, expected);
    }

    /// Every name of the flow API is one a file has that imports them all, unless it is the file's.
    #[test]
    fn a_role_type_is_told_where_the_whole_flow_api_is_imported() {
        let source = "class TravelAgent: ...\n\
                      from hmz.flows import *\n\
                      class A(Agent): skills = 'a://1'\n\
                      class B(Agent): skills = 'a://2'\n\
                      class C(CodexAgent): skills = 'a://3'\n\
                      class Trip(TravelAgent): skills = 'no://trip'\n\
                      class Params(FlowParams): skills = 'no://params'\n";
        assert_eq!(skills(source), ["a://1", "a://2", "a://3"]);
        let other = source.replace("hmz.flows", "elsewhere.flows");
        assert_eq!(skills(&other), [""; 0]);
    }

    /// REQ-FLOW-040: what a role type sets by a name before is told with the name of now, once for
    /// each, and gives it nothing.
    #[test]
    fn a_name_no_longer_read_is_told_with_the_one_to_write() {
        let base = "class Grants:\n    _permission: Permission\n    _skills = ('no://base',)\n";
        let own = "from hmz.flows import Agent, FlowParams\n\
                   from .base import Grants\n\
                   class Coder(Grants, Agent): ...\n\
                   class Other(Agent): _permission = Permission(); _skills = ('no://own',)\n\
                   class Params(FlowParams): _skills = 'no://params'\n\
                   class Plain: _permission = 1\n";
        let said = of(&[("base", base), ("roles", own)]);
        let gone = vec![(0, "_skills", "skills"), (1, "_permission", "permission")];
        let skills = Vec::new();
        assert_eq!(said, Said { skills, gone });
        assert_eq!(
            of(&[("roles", "class A:\n    _skills = 'no://a'\n")]),
            Said::default()
        );
    }

    /// A flow is anybody's, and what it holds is read in a time that goes by its length alone.
    #[test]
    fn many_classes_of_one_name_are_read_as_fast_as_any() {
        let classes = "class A(A): skills = 'no://one'\n".repeat(50_000);
        let deep = format!(
            "from a{} import b{}\n",
            ".a".repeat(50_000),
            ",b".repeat(50_000)
        );
        let long = "a".repeat(50_000);
        let long = format!("from {long} import b{}\n", ",b".repeat(50_000));
        for source in [classes, deep, long] {
            assert!(skills(&source).is_empty());
        }
    }

    #[test]
    fn what_is_no_python_is_read_to_its_end() {
        for source in [
            "class X:\n  skills = 'a",
            "'''",
            "\\",
            "(((",
            "class",
            "class (",
            "class X(",
            "class X(a, skills = 'a'",
            "from as as",
            "from",
            "from .... import a, as b, c as",
            "import",
            "\"\\",
        ] {
            skills(source);
        }
    }
}
