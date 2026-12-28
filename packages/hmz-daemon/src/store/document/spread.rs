//! A table written in more than one place, read and changed as the one it is.

use std::cell::RefCell;
use std::collections::HashMap;

use serde_json::{Map, Value};

use super::item::Item;
use super::made::New;
use super::table::{Container, Got};
use super::{Broken, Res};

#[derive(Clone)]
pub struct Spread {
    /// The table it is in.
    of: Container,
    /// The pieces' parts together, each the piece's own.
    whole: Container,
    pieces: RefCell<Vec<Item>>,
    /// Which pieces each name is written in.
    within: RefCell<HashMap<String, Vec<usize>>>,
    names: RefCell<Vec<String>>,
}

impl Spread {
    pub fn new(of: &Container, at: &[usize]) -> Res<Self> {
        let said = Self {
            of: of.clone(),
            whole: Container::new(true),
            pieces: RefCell::default(),
            within: RefCell::default(),
            names: RefCell::default(),
        };
        for at in at {
            let (_, piece) = of.part(*at);
            let Some(table) = piece.as_table() else {
                continue;
            };
            let number = said.pieces.borrow().len();
            for (key, one) in table.body.parts() {
                let name = key.as_ref().map(|one| one.name.clone());
                if !said.merges(name.as_deref(), &one) {
                    said.whole.add(key, one)?;
                }
                let Some(name) = name else { continue };
                let mut within = said.within.borrow_mut();
                let within = within.entry(name.clone()).or_default();
                if !within.contains(&number) {
                    within.push(number);
                }
                said.named(&name);
            }
            said.pieces.borrow_mut().push(piece.clone());
        }
        said.whole.check_all()?;
        Ok(said)
    }

    fn named(&self, name: &str) {
        let mut names = self.names.borrow_mut();
        if !names.iter().any(|one| one == name) {
            names.push(name.to_owned());
        }
    }

    /// Reads an array of tables written in more than one piece as one.
    fn merges(&self, name: Option<&str>, item: &Item) -> bool {
        let (Some(name), Some(more)) = (name, item.as_tables()) else {
            return false;
        };
        let [at] = self.whole.at(name)[..] else {
            return false;
        };
        let (key, held) = self.whole.part(at);
        let Some(all) = held.as_tables() else {
            return false;
        };
        let all = [&all.borrow()[..], &more.borrow()[..]].concat();
        self.whole.put(at, key, Item::tables(all, true));
        true
    }

    pub fn names(&self) -> Vec<String> {
        self.names.borrow().clone()
    }

    pub fn value(&self) -> Res<Map<String, Value>> {
        self.whole.value()
    }

    pub fn get(&self, name: &str) -> Res<Option<Got>> {
        self.whole.get(name)
    }

    fn piece(&self, number: usize) -> Res<Item> {
        self.pieces.borrow().get(number).cloned().ok_or(Broken)
    }

    pub fn set(&self, name: &str, new: &New) -> Res<()> {
        let headed = new.item(false)?.is_headed();
        let within = self.within.borrow().get(name).cloned();
        if let Some(mut within) = within {
            while within.len() > 1 {
                let piece = self.piece(within.pop().expect("more than one"))?;
                self.takes_out(&piece);
            }
            let first = within[0];
            self.within.borrow_mut().insert(name.to_owned(), within);
            let first = self.piece(first)?;
            let body = first.members().expect("a table");
            let was = match body.get(name)?.ok_or(Broken)? {
                Got::Item(item) => item.is_headed(),
                Got::Spread(_) => true,
            };
            if was && !headed {
                body.remove(name)?;
                self.within.borrow_mut().remove(name);
                return self.set(name, new);
            }
            new.put(&first, name)?;
        } else if self.pieces.borrow().is_empty() {
            self.of.set(name, &new.item(false)?)?;
        } else {
            new.put(&self.takes(headed)?, name)?;
        }
        self.whole.set(name, &new.item(false)?)?;
        self.named(name);
        Ok(())
    }

    /// The piece a new name is written in: for a value one that has any, or else a header.
    fn takes(&self, headed: bool) -> Res<Item> {
        let pieces = self.pieces.borrow();
        if headed {
            return Ok(pieces[0].clone());
        }
        for one in &*pieces {
            let body = one.members().expect("a table");
            for name in body.names() {
                if let Some(Got::Item(item)) = body.get(&name)?
                    && !item.is_headed()
                {
                    return Ok(one.clone());
                }
            }
        }
        let own = |one: &&Item| !one.as_table().is_some_and(|one| one.is_implied());
        Ok(pieces.iter().find(own).unwrap_or(&pieces[0]).clone())
    }

    fn takes_out(&self, piece: &Item) {
        self.pieces.borrow_mut().retain(|one| !one.same(piece));
        self.of.remove_piece(piece);
    }

    pub fn remove(&self, name: &str) -> Res<()> {
        let within = self.within.borrow().get(name).cloned().ok_or(Broken)?;
        for number in within.into_iter().rev() {
            let piece = self.piece(number)?;
            let body = piece.members().expect("a table");
            body.remove(name)?;
            if body.is_empty() && self.pieces.borrow().len() > 1 {
                self.takes_out(&piece);
            }
        }
        self.within.borrow_mut().remove(name);
        self.whole.remove(name)?;
        self.names.borrow_mut().retain(|one| one != name);
        Ok(())
    }
}
