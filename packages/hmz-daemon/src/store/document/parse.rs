//! Reading a document, each part with what is around it.
//!
//! What `tomlkit` reads is read, which is TOML 1.1; a carriage return is none of it, whoever reads
//! the file having made each line end in a newline alone.

use std::ops::Range;

use serde_json::{Value, json};

use super::item::{Item, Key, Kind, Part, Trivia};
use super::table::Container;
use super::{Broken, Res, as_literal, literal};

/// How deep an array, a table on one line and a dotted key may go.
const DEEPEST: usize = 100;

pub fn parse(text: &str) -> Res<Container> {
    read(text).map(|(body, _)| body)
}

/// Where the numbers are that no `i64` or `f64` holds, in order, and what each is.
pub fn wide(text: &str) -> Res<Vec<(Range<usize>, String)>> {
    read(text).map(|(_, wide)| wide)
}

fn read(text: &str) -> Res<(Container, Vec<(Range<usize>, String)>)> {
    let mut parser = Parser {
        text,
        at: 0,
        mark: 0,
        arrays: Vec::new(),
        depth: 0,
        wide: Vec::new(),
    };
    let body = Container::new(true);
    while !parser.ended() && parser.now() != '[' {
        match parser.part()? {
            None => break,
            Some((keys, one)) => put(&body, keys, one, true)?,
        }
        parser.mark = parser.at;
    }
    while !parser.ended() {
        let (key, mut one) = parser.table(&[])?;
        if one.as_table().is_some_and(|one| one.element) {
            one = parser.array_of(one, std::slice::from_ref(&key))?;
        }
        body.append(Some(key), one, true)?;
    }
    body.read();
    Ok((body, parser.wide))
}

/// Adds a part just read, joining the space it may be to the space before it.
fn put(body: &Container, mut keys: Vec<Key>, one: Item, checked: bool) -> Res<()> {
    match keys.len() {
        0 if body.more_space(&one) => Ok(()),
        0 | 1 => body.append(keys.pop(), one, checked),
        _ => body.append_dotted(keys, one),
    }
}

fn names(keys: &[Key]) -> Vec<&str> {
    keys.iter().map(|one| one.name.as_str()).collect()
}

fn is_child(parent: &[Key], child: &[Key]) -> bool {
    child.len() > parent.len() && names(parent) == names(&child[..parent.len()])
}

struct Parser<'a> {
    text: &'a str,
    at: usize,
    /// Where what is taken next began.
    mark: usize,
    /// The arrays of tables being read, outermost first.
    arrays: Vec<Vec<String>>,
    depth: usize,
    wide: Vec<(Range<usize>, String)>,
}

impl<'a> Parser<'a> {
    fn ended(&self) -> bool {
        self.at >= self.text.len()
    }

    /// The character here, or a zero past the end, which no document may hold.
    fn now(&self) -> char {
        self.text[self.at..].chars().next().unwrap_or('\0')
    }

    /// Goes on one character. False where there is none after it.
    fn next(&mut self) -> bool {
        self.at = (self.at + self.now().len_utf8()).min(self.text.len());
        !self.ended()
    }

    /// Goes on one character that is not the last.
    fn must(&mut self) -> Res<()> {
        self.next().then_some(()).ok_or(Broken)
    }

    fn skip(&mut self, one: impl Fn(char) -> bool) {
        while !self.ended() && one(self.now()) {
            self.next();
        }
    }

    fn spaces(&mut self) {
        self.skip(|one| one == ' ' || one == '\t');
    }

    fn taken(&self) -> &'a str {
        &self.text[self.mark..self.at]
    }

    /// The next part, with the keys it is under; None where a table begins.
    fn part(&mut self) -> Res<Option<(Vec<Key>, Item)>> {
        self.mark = self.at;
        self.spaces();
        if self.now() == '\n' {
            self.next();
        } else if self.now() == '#' {
            let indent = self.taken().to_owned();
            let trivia = Trivia {
                indent,
                ..self.rest(true)?
            };
            return Ok(Some((Vec::new(), Item::new(Kind::Comment, trivia))));
        } else if self.now() == '[' {
            return Ok(None);
        } else if !self.ended() {
            self.at = self.mark;
            return self.pair(true).map(Some);
        }
        Ok(Some((Vec::new(), Item::space(self.taken()))))
    }

    /// What ends a line: the comment there may be, and the space after it.
    fn rest(&mut self, whole: bool) -> Res<Trivia> {
        let mut said = Trivia::default();
        if self.ended() {
            return Ok(said);
        }
        self.mark = self.at;
        self.spaces();
        if self.now() == '#' {
            said.comment_ws = self.taken().to_owned();
            self.mark = self.at;
            self.skip(|one| one == '\t' || !one.is_ascii_control());
            if !self.ended() && self.now() != '\n' {
                return Err(Broken);
            }
            said.comment = self.taken().to_owned();
            self.mark = self.at;
        } else if !self.ended() && self.now() != '\n' {
            return Err(Broken);
        }
        if whole {
            self.spaces();
            if self.now() == '\n' {
                self.next();
            }
            said.trail = self.taken().to_owned();
        }
        Ok(said)
    }

    /// `key = value`, and where `whole` what ends its line.
    fn pair(&mut self, whole: bool) -> Res<(Vec<Key>, Item)> {
        self.mark = self.at;
        self.spaces();
        let indent = self.taken().to_owned();
        let mut keys = self.keys()?;
        self.mark = self.at;
        self.spaces();
        if self.now() != '=' {
            return Err(Broken);
        }
        self.next();
        self.spaces();
        keys.last_mut().expect("at least one").sep = self.taken().to_owned();
        let value = self.value()?;
        let rest = match whole {
            true => self.rest(true)?,
            false => Trivia::default(),
        };
        let mut trivia = value.trivia.borrow_mut();
        trivia.indent = indent;
        if trivia.comment_ws.is_empty() {
            trivia.comment_ws = rest.comment_ws;
        }
        trivia.comment = rest.comment;
        trivia.trail = rest.trail;
        drop(trivia);
        Ok((keys, value))
    }

    fn keys(&mut self) -> Res<Vec<Key>> {
        let mut keys = vec![self.key()?];
        while self.now() == '.' {
            if keys.len() == DEEPEST {
                return Err(Broken);
            }
            self.next();
            keys.push(self.key()?);
        }
        Ok(keys)
    }

    fn key(&mut self) -> Res<Key> {
        let start = self.at;
        self.spaces();
        let name = if matches!(self.now(), '"' | '\'') {
            let quote = self.now();
            let opens = self.at;
            let name = self.string()?;
            if self.text[opens..].starts_with(&quote.to_string().repeat(3)) {
                return Err(Broken);
            }
            self.spaces();
            name
        } else {
            self.skip(|one| one.is_ascii_alphanumeric() || "-_ \t".contains(one));
            let name = self.text[start..self.at].trim();
            if name.is_empty() || name.contains([' ', '\t']) {
                return Err(Broken);
            }
            name.to_owned()
        };
        Ok(Key {
            name,
            text: self.text[start..self.at].to_owned(),
            sep: String::new(),
            dotted: false,
        })
    }

    fn value(&mut self) -> Res<Item> {
        let start = self.at;
        let value = match self.now() {
            '"' | '\'' => json!(self.string()?),
            't' => self.word("true", true)?,
            'f' => self.word("false", false)?,
            '[' => return self.nested(Self::array),
            '{' => return self.nested(Self::inline),
            _ => {
                let stops = |one: char| !" \t\n#,]}".contains(one);
                self.skip(stops);
                let raw = &self.text[start..self.at];
                if let Some(said) = number(raw) {
                    if let Some(whole) = as_literal(&said)
                        && !(raw.ends_with("inf") || raw.ends_with("nan"))
                    {
                        self.wide.push((start..self.at, whole.to_owned()));
                    }
                    said
                } else {
                    return self.moment(raw);
                }
            }
        };
        let raw = self.text[start..self.at].to_owned();
        Ok(Item::new(Kind::Plain { raw, value }, Trivia::line()))
    }

    fn word(&mut self, word: &str, value: bool) -> Res<Value> {
        let rest = self.text[self.at..].strip_prefix(word).ok_or(Broken)?;
        self.at = self.text.len() - rest.len();
        Ok(json!(value))
    }

    /// A date, a time, or both, which a space may be between.
    fn moment(&mut self, raw: &str) -> Res<Item> {
        let mut raw = raw.to_owned();
        let mut trivia = Trivia::line();
        if raw.len() == 10 && raw.as_bytes()[4] == b'-' {
            let start = self.at;
            self.skip(|one| !"\t\n#,]}".contains(one));
            let more = &self.text[start..self.at];
            let time = more.trim_end();
            more[time.len()..].clone_into(&mut trivia.comment_ws);
            raw += time;
        }
        let value = literal(super::moment::read(&raw).ok_or(Broken)?);
        Ok(Item::new(Kind::Plain { raw, value }, trivia))
    }

    fn nested(&mut self, read: fn(&mut Self) -> Res<Item>) -> Res<Item> {
        self.depth += 1;
        if self.depth > DEEPEST {
            return Err(Broken);
        }
        let item = read(self);
        self.depth -= 1;
        item
    }

    fn array(&mut self) -> Res<Item> {
        self.must()?;
        let mut parts = Vec::new();
        let mut valued = false;
        loop {
            let start = self.at;
            self.skip(|one| " \t\n".contains(one));
            if self.now() == '#' {
                self.rest(false)?;
            }
            if self.at > start {
                parts.push(Part::Text(self.text[start..self.at].to_owned()));
                continue;
            }
            match self.now() {
                ']' => {
                    self.next();
                    return Ok(Item::new(Kind::Array(parts), Trivia::line()));
                }
                ',' if valued => {
                    self.must()?;
                    parts.push(Part::Text(",".to_owned()));
                    valued = false;
                }
                _ if valued => return Err(Broken),
                _ => {
                    parts.push(Part::Value(self.value()?));
                    valued = true;
                }
            }
        }
    }

    fn inline(&mut self) -> Res<Item> {
        self.must()?;
        let body = Container::new(true);
        let mut valued = false;
        loop {
            let start = self.at;
            self.skip(|one| " \t\n".contains(one));
            if self.at > start {
                body.append(None, Item::space(&self.text[start..self.at]), true)?;
            }
            match self.now() {
                '#' => {
                    let comment = Item::new(Kind::Comment, self.rest(false)?);
                    body.append(None, comment, true)?;
                }
                '}' => {
                    self.next();
                    let kind = Kind::Inline { body, new: false };
                    return Ok(Item::new(kind, Trivia::line()));
                }
                ',' if valued => {
                    body.append(None, Item::space(","), true)?;
                    self.must()?;
                    valued = false;
                }
                _ if valued => return Err(Broken),
                _ => {
                    let (mut keys, value) = self.pair(false)?;
                    match keys.len() {
                        1 => body.append(keys.pop(), value, true)?,
                        _ => body.append_dotted(keys, value)?,
                    }
                    valued = true;
                }
            }
        }
    }

    /// The table a header begins, with those below it: under the first key past its parent's.
    fn table(&mut self, parent: &[Key]) -> Res<(Key, Item)> {
        let indent = self.taken().to_owned();
        self.must()?;
        let element = self.now() == '[';
        if element {
            self.must()?;
        }
        let full = self.keys()?;
        for _ in 0..=usize::from(element) {
            if self.now() != ']' {
                return Err(Broken);
            }
            self.next();
        }
        let rest = self.rest(true)?;
        let own = Trivia { indent, ..rest };
        let shown: Vec<&str> = full.iter().map(|one| one.text.as_str()).collect();
        let shown = shown.join(".");
        let made = |element: bool| {
            let body = Container::new(true);
            let table = Item::table(body, element, Some(false), own.clone());
            let held = table.as_table().expect("a table");
            held.shown.replace(Some(shown.clone()));
            table
        };
        let keys = &full[parent.len()..];
        let (key, mut result, table) = match keys {
            [] => (full.last().expect("a key").clone(), None, made(element)),
            [key] => (key.clone(), None, made(element)),
            [key, between @ .., last] => {
                let outer = Trivia {
                    indent: String::new(),
                    ..own.clone()
                };
                let within = [key.name.clone()];
                let is_element = element && self.arrays.iter().any(|one| *one == within);
                let top = Item::table(Container::new(true), is_element, Some(true), outer);
                let mut under = top.clone();
                for key in between {
                    let body = Container::new(true);
                    let next = Item::table(body, false, Some(true), own.clone());
                    let held = under.members().expect("a table");
                    held.append(Some(key.clone()), next.clone(), false)?;
                    under = next;
                }
                let table = made(element);
                let child = match element {
                    true => Item::tables(vec![table.clone()], true),
                    false => table.clone(),
                };
                let held = under.members().expect("a table");
                held.append(Some(last.clone()), child, false)?;
                (key.clone(), Some(top), table)
            }
        };
        self.filled(&table, &full)?;
        let own = names(&full);
        if result.is_none() {
            let latest = self.arrays.last();
            let begun = latest.is_some_and(|one| one.iter().eq(own.iter()));
            result = Some(match element && !begun {
                true => self.array_of(table, &full)?,
                false => table,
            });
        }
        Ok((key, result.expect("made")))
    }

    /// Reads what is under a header, the tables below it with it.
    fn filled(&mut self, table: &Item, full: &[Key]) -> Res<()> {
        let body = table.members().expect("a table");
        while !self.ended() {
            if let Some((keys, one)) = self.part()? {
                put(body, keys, one, false)?;
                continue;
            }
            while !self.ended() && is_child(full, &self.header()?.1) {
                let (key, one) = self.table(full)?;
                body.append(Some(key), one, false)?;
            }
            break;
        }
        body.check_all()
    }

    /// The header here, which is gone back to: whether it is of an array, and its keys.
    fn header(&mut self) -> Res<(bool, Vec<Key>)> {
        let (at, mark) = (self.at, self.mark);
        if self.now() != '[' {
            return Err(Broken);
        }
        self.next();
        let element = self.now() == '[';
        if element {
            self.next();
        }
        let keys = self.keys()?;
        (self.at, self.mark) = (at, mark);
        Ok((element, keys))
    }

    /// The array of tables a first one begins, with each under the same header right after it.
    fn array_of(&mut self, first: Item, full: &[Key]) -> Res<Item> {
        let own: Vec<String> = full.iter().map(|one| one.name.clone()).collect();
        let mut all = vec![first];
        self.arrays.push(own.clone());
        while !self.ended() {
            let (element, next) = self.header()?;
            if !element || names(&next) != own {
                break;
            }
            all.push(self.table(full)?.1);
        }
        self.arrays.pop();
        Ok(Item::tables(all, true))
    }

    /// The text of a string of any of the four forms, whose quotes are gone past.
    fn string(&mut self) -> Res<String> {
        let quote = self.now();
        self.must()?;
        let mut long = false;
        if self.now() == quote {
            if !self.next() || self.now() != quote {
                return Ok(String::new());
            }
            self.must()?;
            long = true;
            if self.now() == '\n' {
                self.must()?;
            }
        }
        let mut said = String::new();
        loop {
            if self.ended() {
                return Err(Broken);
            }
            let one = self.now();
            if one == quote {
                if !long {
                    self.next();
                    return Ok(said);
                }
                let start = self.at;
                self.skip(|one| one == quote);
                match self.at - start {
                    more @ 0..=2 => said.extend(std::iter::repeat_n(quote, more)),
                    more @ 3..=5 => {
                        said.extend(std::iter::repeat_n(quote, more - 3));
                        return Ok(said);
                    }
                    _ => return Err(Broken),
                }
            } else if one == '\\' && quote == '"' {
                self.must()?;
                said.extend(self.escape(long)?);
            } else if one.is_ascii_control() && one != '\t' && !(long && one == '\n') {
                return Err(Broken);
            } else {
                said.push(one);
                self.next();
            }
        }
    }

    /// What follows a backslash. Nothing for one that ends its line, with the space after it.
    fn escape(&mut self, long: bool) -> Res<Option<char>> {
        let one = self.now();
        if long && " \t\n".contains(one) {
            let start = self.at;
            self.skip(|one| " \t\n".contains(one));
            let ends = self.text[start..self.at].contains('\n') && !self.ended();
            return ends.then_some(None).ok_or(Broken);
        }
        let digits = match one {
            'b' | 't' | 'n' | 'f' | 'r' | 'e' | '"' | '\\' => {
                self.must()?;
                return Ok(Some(match one {
                    'b' => '\u{8}',
                    't' => '\t',
                    'n' => '\n',
                    'f' => '\u{c}',
                    'r' => '\r',
                    'e' => '\u{1b}',
                    other => other,
                }));
            }
            'x' => 2,
            'u' => 4,
            'U' => 8,
            _ => return Err(Broken),
        };
        self.next();
        let said = self.text.get(self.at..self.at + digits).ok_or(Broken)?;
        if !said.bytes().all(|one| one.is_ascii_hexdigit()) {
            return Err(Broken);
        }
        self.at += digits;
        let code = u32::from_str_radix(said, 16).map_err(|_| Broken)?;
        char::from_u32(code).map(Some).ok_or(Broken)
    }
}

/// A number as it is written, or None for what is none.
fn number(raw: &str) -> Option<Value> {
    let (sign, digits) = match raw.strip_prefix(['+', '-']) {
        Some(digits) => (&raw[..1], digits),
        None => ("", raw),
    };
    let sign = if sign == "-" { "-" } else { "" };
    let signed = digits.len() < raw.len();
    let based = digits.starts_with("0x") || digits.starts_with("0o") || digits.starts_with("0b");
    let (base, body) = match digits.get(..2) {
        Some("0x") => (16, &digits[2..]),
        Some("0o") => (8, &digits[2..]),
        Some("0b") => (2, &digits[2..]),
        _ => (10, digits),
    };
    let zeros = !based
        && digits.len() > 1
        && digits.starts_with('0')
        && !digits.starts_with("0.")
        && !digits.starts_with("0e");
    if zeros || signed && based || digits.starts_with('.') {
        return None;
    }
    let bytes = body.as_bytes();
    let digit = |at: usize| {
        bytes
            .get(at)
            .is_some_and(|one| (*one as char).is_digit(base))
    };
    let apart =
        (0..bytes.len()).all(|at| bytes[at] != b'_' || at > 0 && digit(at - 1) && digit(at + 1));
    if !apart {
        return None;
    }
    let clean = body.replace('_', "").to_lowercase();
    if !clean.is_empty() && clean.chars().all(|one| one.is_digit(base)) {
        let held = i64::from_str_radix(&format!("{sign}{clean}"), base);
        let past = |_| match u128::from_str_radix(&clean, base) {
            Ok(whole) => literal(format!("{sign}{whole}")),
            Err(_) if based => literal(format!("{}{clean}", &digits[..2])),
            Err(_) => literal(format!("{sign}{clean}")),
        };
        return Some(held.map_or_else(past, Value::from));
    }
    if based {
        return None;
    }
    if clean == "inf" || clean == "nan" {
        let sign = if clean == "nan" { "" } else { sign };
        return Some(literal(format!("{sign}{clean}")));
    }
    let whole = clean.split('e').next().unwrap_or("");
    let floats = clean.contains(['.', 'e']) && !whole.ends_with('.') && !clean.ends_with('.');
    let plain = clean
        .chars()
        .all(|one| one.is_ascii_digit() || ".e+-".contains(one));
    let said: f64 = format!("{sign}{clean}")
        .parse()
        .ok()
        .filter(|_| floats && plain)?;
    Some(match said.is_infinite() {
        true => literal(format!("{sign}inf")),
        false => json!(said),
    })
}
