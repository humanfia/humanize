//! What a table holds: its parts in the order they are written, and where each name is.

use std::cell::RefCell;
use std::rc::Rc;

use serde_json::{Map, Value};

use super::item::{Item, Key, Trivia};
use super::spread::Spread;
use super::{Broken, Res};

/// What a name of a table is.
#[derive(Clone)]
pub enum Got {
    Item(Item),
    /// A table written in more than one place.
    Spread(Spread),
}

#[derive(Default)]
struct Inner {
    /// Where each name is written, the names in the order they were first given. More than one
    /// place is a table written in pieces.
    names: Names,
    parts: Vec<(Option<Key>, Item)>,
    /// Whether it is still being read, which lays nothing out.
    parsed: bool,
    /// The name of each table added, in order.
    tables: Vec<String>,
}

/// Names in the order given, each with where it is.
#[derive(Default, Clone)]
struct Names {
    order: Vec<String>,
    at: std::collections::HashMap<String, Vec<usize>>,
}

impl Names {
    fn set(&mut self, name: &str, at: Vec<usize>) {
        if self.at.insert(name.to_owned(), at).is_none() {
            self.order.push(name.to_owned());
        }
    }

    fn remove(&mut self, name: &str) -> Option<Vec<usize>> {
        let at = self.at.remove(name)?;
        self.order.retain(|one| one != name);
        Some(at)
    }
}

#[derive(Clone)]
pub struct Container(Rc<RefCell<Inner>>);

impl Container {
    pub fn new(parsed: bool) -> Self {
        Self(Rc::new(RefCell::new(Inner {
            parsed,
            ..Inner::default()
        })))
    }

    pub fn copied(&self) -> Self {
        let inner = self.0.borrow();
        let parts = inner.parts.iter();
        Self(Rc::new(RefCell::new(Inner {
            names: inner.names.clone(),
            parts: parts
                .map(|(key, one)| (key.clone(), one.copied()))
                .collect(),
            parsed: inner.parsed,
            tables: inner.tables.clone(),
        })))
    }

    pub fn names(&self) -> Vec<String> {
        self.0.borrow().names.order.clone()
    }

    pub fn is_empty(&self) -> bool {
        self.0.borrow().names.order.is_empty()
    }

    /// Where a name is written: nowhere, in one place, or in pieces.
    pub fn at(&self, name: &str) -> Vec<usize> {
        let inner = self.0.borrow();
        inner.names.at.get(name).cloned().unwrap_or_default()
    }

    pub fn part(&self, at: usize) -> (Option<Key>, Item) {
        self.0.borrow().parts[at].clone()
    }

    pub fn parts(&self) -> Vec<(Option<Key>, Item)> {
        self.0.borrow().parts.clone()
    }

    pub fn put(&self, at: usize, key: Option<Key>, item: Item) {
        self.0.borrow_mut().parts[at] = (key, item);
    }

    fn len(&self) -> usize {
        self.0.borrow().parts.len()
    }

    fn parsed(&self) -> bool {
        self.0.borrow().parsed
    }

    /// The part of each name written in one place.
    pub fn whole(&self) -> Vec<Item> {
        let inner = self.0.borrow();
        let names = inner.names.order.iter().map(|one| &inner.names.at[one]);
        names
            .filter(|at| at.len() == 1)
            .map(|at| inner.parts[at[0]].1.clone())
            .collect()
    }

    /// What was written last that is still there, and where.
    pub fn last_written(&self) -> Option<(usize, Item)> {
        let inner = self.0.borrow();
        let mut parts = inner.parts.iter().enumerate().rev();
        let last = parts.find(|(_, (_, one))| !one.is_null());
        last.map(|(at, (_, one))| (at, one.clone()))
    }

    /// Adds to the space written last. False where that is none.
    pub fn more_space(&self, more: &Item) -> bool {
        use super::item::Kind::Space;
        let mut inner = self.0.borrow_mut();
        let Some((_, last)) = inner.parts.last_mut() else {
            return false;
        };
        let (Space(was), Space(more)) = (&last.kind, &more.kind) else {
            return false;
        };
        *last = Item::space(format!("{was}{more}"));
        true
    }

    /// Ends the reading of it, and of every table in it.
    pub fn read(&self) {
        self.0.borrow_mut().parsed = false;
        for (_, one) in self.parts() {
            if let Some(table) = one.as_table() {
                table.body.read();
            }
            for one in one.as_tables().iter().flat_map(|all| all.borrow().clone()) {
                one.members().expect("a table").read();
            }
        }
    }

    pub fn holds_tables_alone(&self) -> bool {
        let inner = self.0.borrow();
        !inner.names.order.is_empty()
            && inner.names.at.values().all(|at| match at[..] {
                [at] => {
                    let (key, one) = &inner.parts[at];
                    one.is_headed() && key.as_ref().is_some_and(|key| !key.dotted)
                }
                _ => false,
            })
    }

    pub fn value(&self) -> Res<Map<String, Value>> {
        let mut said = Map::new();
        for name in self.names() {
            let value = match self.get(&name)?.expect("one of its names") {
                Got::Item(item) => item.value()?,
                Got::Spread(spread) => Value::Object(spread.value()?),
            };
            said.insert(name, value);
        }
        Ok(said)
    }

    pub fn get(&self, name: &str) -> Res<Option<Got>> {
        let at = self.at(name);
        Ok(match at[..] {
            [] => None,
            [at] => Some(Got::Item(self.part(at).1)),
            _ => Some(Got::Spread(Spread::new(self, &at)?)),
        })
    }

    fn contains(&self, name: &str) -> Res<bool> {
        Ok(self.get(name)?.is_some())
    }

    /// Adds a part under `a.b.c`, which is a table with no header for every key but the last.
    pub fn append_dotted(&self, mut keys: Vec<Key>, item: Item) -> Res<()> {
        if item.is_headed() {
            return Err(Broken);
        }
        let last = keys.pop().expect("more than one key");
        let implied = || {
            let body = Self::new(true);
            Item::table(body, false, Some(true), Trivia::line())
        };
        let mut keys = keys.into_iter().map(|key| Key {
            dotted: true,
            ..key
        });
        let first = keys.next().expect("more than one key");
        let table = implied();
        let mut within = table.clone();
        for key in keys {
            let next = implied();
            within.append(Some(key), next.clone())?;
            within = next;
        }
        within.append(Some(last), item)?;
        self.append(Some(first), table, true)
    }

    /// Adds a part: a value before the tables there are, and a table after everything.
    pub fn append(&self, key: Option<Key>, item: Item, checked: bool) -> Res<()> {
        let parsed = self.parsed();
        let empty = self.0.borrow().parts.is_empty();
        let after_space = self
            .last_written()
            .is_some_and(|(_, last)| last.ends_in_space());
        let dotted = key.as_ref().is_some_and(|one| one.dotted);
        if item.as_table().is_some() {
            if !parsed {
                item.renamed();
            }
            let laid_out = parsed || after_space || !item.trivia.borrow().indent.is_empty();
            if !empty && !laid_out && key.is_some() && !dotted {
                item.trivia.borrow_mut().indent = "\n".to_owned();
            }
        }
        if let Some(all) = item.as_tables()
            && !empty
            && !parsed
        {
            item.renamed();
            if let Some(first) = all.borrow().first()
                && !first.starts_a_line()
                && !after_space
            {
                first.onto_a_line();
            }
        }
        if let Some(key) = &key
            && self.contains(&key.name)?
            && self.joined(key, &item, checked)?
        {
            return Ok(());
        }
        let laid = !empty && !parsed && (!item.is_headed() || dotted);
        if let Some(key) = key.as_ref().filter(|_| laid) {
            let before = self.before_tables();
            if before < self.len() {
                let (_, after) = self.part(before);
                if !after.is_space() && !after.starts_a_line() {
                    after.onto_a_line();
                }
                return self.insert(before, key.clone(), item);
            }
            let (_, last) = self.part(before - 1);
            if let Some(table) = last.as_table()
                && table.is_implied()
                && let Some((_, child)) = table.body.last_written()
                && !child.is_space()
                && last.ends_its_line()
                && !child.ends_its_line()
            {
                let trail = last.trivia.borrow().trail.clone();
                child.trivia.borrow_mut().trail.push_str(&trail);
            }
            if !last.ends_in_space() && !last.ends_its_line() {
                last.end_its_line();
            }
        }
        let name = key.as_ref().map(|one| one.name.clone());
        self.add(key, item)?;
        match name {
            Some(name) if checked => self.check(&name),
            _ => Ok(()),
        }
    }

    /// Joins a part to the one there is of its name. False where it is to be written after it.
    fn joined(&self, key: &Key, item: &Item, checked: bool) -> Res<bool> {
        let at = *self.at(&key.name).last().expect("it is there");
        let (held, current) = self.part(at);
        let held = held.expect("a name has a key");
        if let Some(all) = item.as_tables() {
            current.as_tables().ok_or(Broken)?;
            for one in all.borrow().iter() {
                current.push(one.clone());
            }
            return Ok(true);
        }
        let table = item.as_table().ok_or(Broken)?;
        if let Some(all) = current.as_tables() {
            if table.element {
                current.push(item.clone());
                return Ok(true);
            }
            let last = all.borrow().last().cloned().filter(|_| table.is_implied());
            let last = last.ok_or(Broken)?;
            for (key, one) in table.body.parts() {
                let body = last.members().expect("a table");
                body.append(key, one, true)?;
            }
            return Ok(true);
        }
        let there = current.as_table().ok_or(Broken)?;
        if table.element {
            let all = vec![current.clone(), item.clone()];
            let all = Item::tables(all, self.parsed());
            self.replace(key.clone(), &all)?;
            return Ok(true);
        }
        match (there.is_implied(), table.is_implied()) {
            (true, true) => {
                let latest = self.0.borrow().tables.last() == Some(&held.name);
                if !key.dotted && !held.dotted && latest {
                    for (key, one) in table.body.parts() {
                        current.append(key, one)?;
                    }
                    return Ok(true);
                }
                let before = match key.dotted && !self.parsed() {
                    true => self.before_tables(),
                    false => self.len(),
                };
                if before < self.len() {
                    self.insert(before, key.clone(), item.clone())?;
                } else {
                    self.add(Some(key.clone()), item.clone())?;
                }
                if checked {
                    self.check(&key.name)?;
                }
                return Ok(true);
            }
            (true, false) if held.dotted => return Err(Broken),
            (false, false) => return Err(Broken),
            _ => {}
        }
        there.body.takes(&table.body)?;
        Ok(false)
    }

    /// Refuses what another piece of this table says that this one says too.
    fn takes(&self, more: &Self) -> Res<()> {
        for (key, one) in more.parts() {
            let Some(key) = key else { continue };
            let held = match self.get(&key.name)? {
                None => continue,
                Some(Got::Item(held)) => held,
                Some(Got::Spread(_)) => return Err(Broken),
            };
            if held.is_headed() != one.is_headed() || key.dotted {
                return Err(Broken);
            }
            if let (Some(held), Some(one)) = (held.as_table(), one.as_table()) {
                if !held.is_implied() && !one.is_implied() {
                    return Err(Broken);
                }
                held.body.takes(&one.body)?;
            }
        }
        Ok(())
    }

    /// Refuses a table written in pieces that do not make one.
    fn check(&self, name: &str) -> Res<()> {
        match &self.at(name)[..] {
            [] | [_] => Ok(()),
            at => self.pieces(at),
        }
    }

    pub fn check_all(&self) -> Res<()> {
        self.names().iter().try_for_each(|one| self.check(one))
    }

    fn pieces(&self, at: &[usize]) -> Res<()> {
        let whole = Self::new(true);
        for at in at {
            let (_, piece) = self.part(*at);
            let Some(table) = piece.as_table() else {
                continue;
            };
            for (key, one) in table.body.parts() {
                whole.append(key, one.copied(), true)?;
            }
        }
        whole.check_all()
    }

    /// Where a value goes: after every one there is, and before the first table with a header.
    fn before_tables(&self) -> usize {
        let mut last = 0;
        for (at, (key, one)) in self.parts().iter().enumerate() {
            if one.is_null() || one.is_space() {
                continue;
            }
            if let Some(key) = key
                && one.is_headed()
                && (!key.dotted || one.as_table().is_some_and(|one| one.body.shows_a_header()))
            {
                break;
            }
            last = at + 1;
        }
        last
    }

    fn shows_a_header(&self) -> bool {
        self.parts().iter().any(|(key, one)| match one.as_table() {
            None => one.is_headed(),
            Some(table) => {
                !(key.as_ref().is_some_and(|one| one.dotted) && table.is_implied())
                    || table.body.shows_a_header()
            }
        })
    }

    /// Writes a part after every other, wherever that is.
    pub fn add(&self, key: Option<Key>, item: Item) -> Res<()> {
        let mut inner = self.0.borrow_mut();
        let end = inner.parts.len();
        if let Some(key) = &key {
            let mut at = inner.names.at.get(&key.name).cloned().unwrap_or_default();
            if let Some(last) = at.last()
                && inner.parts[*last].1.as_table().is_none()
            {
                return Err(Broken);
            }
            at.push(end);
            inner.names.set(&key.name, at);
            if item.as_table().is_some() {
                inner.tables.push(key.name.clone());
            }
        }
        inner.parts.push((key, item));
        Ok(())
    }

    fn insert(&self, at: usize, key: Key, item: Item) -> Res<()> {
        if at >= self.len() {
            return Err(Broken);
        }
        if at > 0 {
            let (_, before) = self.part(at - 1);
            if !before.ends_in_space() && !item.is_headed() && !before.ends_its_line() {
                before.end_its_line();
            }
        }
        let mut inner = self.0.borrow_mut();
        for one in inner.names.at.values_mut().flatten() {
            *one += usize::from(*one >= at);
        }
        let mut all = inner.names.at.get(&key.name).cloned().unwrap_or_default();
        all.push(at);
        inner.names.set(&key.name, all);
        inner.parts.insert(at, (Some(key), item));
        Ok(())
    }

    /// Takes a name out, wherever it is written.
    pub fn remove(&self, name: &str) -> Res<()> {
        let mut inner = self.0.borrow_mut();
        for at in inner.names.remove(name).ok_or(Broken)? {
            inner.parts[at] = (None, Item::null());
        }
        Ok(())
    }

    /// Takes one piece of a table out.
    pub fn remove_piece(&self, piece: &Item) {
        let parts = self.parts();
        let mut parts = parts.iter().enumerate();
        let Some((at, (Some(key), _))) = parts.find(|(_, (_, one))| one.same(piece)) else {
            return;
        };
        let mut inner = self.0.borrow_mut();
        inner.parts[at] = (None, Item::null());
        let left = inner.names.at.get_mut(&key.name).expect("it was there");
        left.retain(|one| *one != at);
        if left.is_empty() {
            inner.names.remove(&key.name);
        }
    }

    /// Gives a name another value, or a new name its first.
    pub fn set(&self, name: &str, item: &Item) -> Res<()> {
        if !self.contains(name)? {
            return self.append(Some(Key::new(name)), item.clone(), true);
        }
        let (key, was) = self.part(self.at(name)[0]);
        let key = key.expect("a name has a key");
        let same_form = item.is_headed() == was.is_headed() && !gains_a_header(&key, item);
        let key = if same_form { key } else { Key::new(name) };
        self.replace(key, item)
    }

    /// Puts another part where one is, laid out as that was; or, where one is a table and the
    /// other is none, where one of its form goes.
    fn replace(&self, key: Key, item: &Item) -> Res<()> {
        let places = self.at(&key.name);
        for at in &places[1..] {
            self.put(*at, None, Item::null());
        }
        let at = places[0];
        let (held, was) = self.part(at);
        let held = held.expect("a name has a key");
        let moves = gains_a_header(&held, item) && self.value_after(at);
        self.0.borrow_mut().names.set(&key.name, vec![at]);
        let mut at = Some(at);
        if item.is_headed() != was.is_headed() || moves {
            self.remove(&held.name)?;
            at = at.filter(|_| item.is_headed());
            at = at.and_then(|at| self.table_from(at));
            match at {
                Some(at) => self.insert(at, key, item.clone())?,
                None => self.append(Some(key), item.clone(), true)?,
            }
        } else {
            if item.as_tables().is_none() {
                let was = was.trivia.borrow().clone();
                let mut trivia = item.trivia.borrow_mut();
                trivia.indent = was.indent;
                trivia.trail = was.trail;
                if trivia.comment_ws.is_empty() {
                    trivia.comment_ws = was.comment_ws;
                }
                if trivia.comment.is_empty() {
                    trivia.comment = was.comment;
                }
            }
            self.put(at.expect("it stays"), Some(key), item.clone());
        }
        if !item.same(&was) {
            item.renamed();
        }
        if item.as_table().is_some() {
            let (last, _) = self.last_written().expect("it was just written");
            let at = at.unwrap_or(last);
            let spaced = |one: &super::item::Table| {
                let parts = one.body.parts();
                parts.last().is_some_and(|(_, last)| last.is_space())
            };
            let followed = at < last && self.part(at + 1).1.is_space();
            let apart = at < last || was.as_table().is_some_and(spaced);
            if apart && !followed && !item.ends_in_space() {
                item.append(None, Item::space("\n"))?;
            }
        }
        Ok(())
    }

    /// Whether a value is written after a part, which a header there would make the table's own.
    fn value_after(&self, at: usize) -> bool {
        let parts = self.parts();
        parts[at + 1..].iter().any(|(key, one)| {
            let own = one.is_headed() && key.as_ref().is_none_or(|key| !key.dotted);
            !one.is_null() && !one.is_space() && !own
        })
    }

    /// Where the first table with a header is, from a part on.
    fn table_from(&self, at: usize) -> Option<usize> {
        let parts = self.parts();
        let headed = |(key, one): &(Option<Key>, Item)| {
            one.is_headed() && key.as_ref().is_none_or(|key| !key.dotted)
        };
        parts[at..].iter().position(headed).map(|one| at + one)
    }
}

/// Whether a part of a dotted key is given one with a header in its place.
fn gains_a_header(key: &Key, item: &Item) -> bool {
    key.dotted && item.is_headed() && !item.as_table().is_some_and(|one| one.is_implied())
}
