//! One part of a document: a value, a table, a comment or the space between them.

use std::cell::RefCell;
use std::rc::Rc;

use serde_json::Value;

use super::Res;
use super::table::Container;

/// What is around a part: its indent, the comment after it and what ends its line.
#[derive(Debug, Clone, Default)]
pub struct Trivia {
    pub indent: String,
    pub comment_ws: String,
    pub comment: String,
    pub trail: String,
}

impl Trivia {
    /// Of a part nobody laid out.
    pub fn line() -> Self {
        Self {
            trail: "\n".to_owned(),
            ..Self::default()
        }
    }
}

#[derive(Debug, Clone)]
pub struct Key {
    pub name: String,
    /// As it is written, quotes and the space around it with it.
    pub text: String,
    /// What is between it and its value.
    pub sep: String,
    /// Whether it is one of the parts before the last of `a.b.c = 1`.
    pub dotted: bool,
}

impl Key {
    pub fn new(name: &str) -> Self {
        let bare = |one: char| one.is_ascii_alphanumeric() || one == '-' || one == '_';
        let text = if !name.is_empty() && name.chars().all(bare) {
            name.to_owned()
        } else {
            format!("\"{}\"", super::made::escaped(name))
        };
        Self {
            name: name.to_owned(),
            text,
            sep: " = ".to_owned(),
            dotted: false,
        }
    }
}

/// One element of an array as it is written, or what is between two.
pub enum Part {
    Text(String),
    Value(Item),
}

pub struct Table {
    pub body: Container,
    /// Whether it is one of an array of tables.
    pub element: bool,
    /// Whether it is there for its tables alone, with no header of its own; None where that is
    /// told from what it holds.
    pub implied: Option<bool>,
    /// What its header says, where that was read.
    pub shown: RefCell<Option<String>>,
}

pub enum Kind {
    /// Where something was taken out.
    Null,
    Space(String),
    Comment,
    Plain {
        raw: String,
        value: Value,
    },
    Array(Vec<Part>),
    Inline {
        body: Container,
        /// Whether it is laid out as a new one is.
        new: bool,
    },
    Table(Table),
    Tables {
        all: RefCell<Vec<Item>>,
        parsed: bool,
    },
}

pub struct Held {
    pub trivia: RefCell<Trivia>,
    pub kind: Kind,
}

/// A part, which more than one container may hold: a table written in pieces is read as one of
/// the pieces themselves.
#[derive(Clone)]
pub struct Item(Rc<Held>);

impl std::ops::Deref for Item {
    type Target = Held;

    fn deref(&self) -> &Held {
        &self.0
    }
}

impl Item {
    pub fn new(kind: Kind, trivia: Trivia) -> Self {
        Self(Rc::new(Held {
            trivia: RefCell::new(trivia),
            kind,
        }))
    }

    pub fn null() -> Self {
        Self::new(Kind::Null, Trivia::default())
    }

    pub fn space(text: impl Into<String>) -> Self {
        Self::new(Kind::Space(text.into()), Trivia::default())
    }

    pub fn table(body: Container, element: bool, implied: Option<bool>, trivia: Trivia) -> Self {
        let shown = RefCell::new(None);
        let table = Table {
            body,
            element,
            implied,
            shown,
        };
        Self::new(Kind::Table(table), trivia)
    }

    /// An array of tables, each after the last as one read or one written is.
    pub fn tables(all: Vec<Self>, parsed: bool) -> Self {
        let kind = Kind::Tables {
            all: RefCell::default(),
            parsed,
        };
        let made = Self::new(kind, Trivia::default());
        for one in all {
            made.push(one);
        }
        made
    }

    pub fn same(&self, other: &Self) -> bool {
        Rc::ptr_eq(&self.0, &other.0)
    }

    pub fn as_table(&self) -> Option<&Table> {
        match &self.kind {
            Kind::Table(table) => Some(table),
            _ => None,
        }
    }

    pub fn as_tables(&self) -> Option<&RefCell<Vec<Self>>> {
        match &self.kind {
            Kind::Tables { all, .. } => Some(all),
            _ => None,
        }
    }

    /// What it holds by name, where it is a table of either form.
    pub fn members(&self) -> Option<&Container> {
        match &self.kind {
            Kind::Table(table) => Some(&table.body),
            Kind::Inline { body, .. } => Some(body),
            _ => None,
        }
    }

    /// Whether it is written under a header: a table, or an array of them.
    pub fn is_headed(&self) -> bool {
        matches!(self.kind, Kind::Table(_) | Kind::Tables { .. })
    }

    pub fn is_space(&self) -> bool {
        matches!(self.kind, Kind::Space(_))
    }

    pub fn is_null(&self) -> bool {
        matches!(self.kind, Kind::Null)
    }

    pub fn ends_its_line(&self) -> bool {
        self.trivia.borrow().trail.contains('\n')
    }

    pub fn starts_a_line(&self) -> bool {
        self.trivia.borrow().indent.contains('\n')
    }

    pub fn onto_a_line(&self) {
        self.trivia.borrow_mut().indent.insert(0, '\n');
    }

    pub fn end_its_line(&self) {
        self.trivia.borrow_mut().trail.push('\n');
    }

    /// Whether what is written last in it is a space.
    pub fn ends_in_space(&self) -> bool {
        match &self.kind {
            Kind::Space(_) => true,
            Kind::Table(table) => {
                let last = table.body.last_written();
                last.is_some_and(|(_, last)| last.ends_in_space())
            }
            Kind::Tables { all, .. } => all.borrow().last().is_some_and(Self::ends_in_space),
            _ => false,
        }
    }

    /// Adds one more table to an array of them.
    pub fn push(&self, table: Self) {
        let Kind::Tables { all, parsed } = &self.kind else {
            unreachable!("only an array of tables is added to");
        };
        let mut all = all.borrow_mut();
        // One right after a header with nothing under it is not set apart from it.
        let body = |one: &Self| one.members().is_some_and(|one| !one.is_empty());
        if !parsed && all.last().is_some_and(body) && !table.starts_a_line() {
            table.onto_a_line();
        }
        all.push(table);
    }

    /// Has the header of each table in it say where it is, not what was read.
    pub fn renamed(&self) {
        match &self.kind {
            Kind::Table(table) => {
                table.shown.replace(None);
                for one in table.body.whole() {
                    one.renamed();
                }
            }
            Kind::Tables { all, .. } => all.borrow().iter().for_each(Self::renamed),
            _ => {}
        }
    }

    /// Adds a part to the table it is.
    pub fn append(&self, key: Option<Key>, item: Self) -> Res<()> {
        let table = self.as_table().expect("a table");
        let name = key.as_ref().map(|one| one.name.clone());
        table.body.append(key, item.clone(), true)?;
        let Some(name) = name else {
            self.indents(&item);
            return Ok(());
        };
        if let [at] = table.body.at(&name)[..] {
            let (_, held) = table.body.part(at);
            self.indents(&held);
        }
        Ok(())
    }

    /// Indents a part as this table is.
    pub fn indents(&self, item: &Self) {
        let own = self.trivia.borrow().indent.clone();
        let from = own.trim_start_matches(|one| one != ' ');
        let spaces = from.len() - from.trim_start_matches(' ').len();
        if spaces == 0 || item.is_space() {
            return;
        }
        let mut trivia = item.trivia.borrow_mut();
        let at = trivia.indent.find(' ').unwrap_or(trivia.indent.len());
        trivia.indent.insert_str(at, &from[..spaces]);
    }

    /// One like it that shares nothing with it.
    pub fn copied(&self) -> Self {
        let kind = match &self.kind {
            Kind::Null => Kind::Null,
            Kind::Space(text) => Kind::Space(text.clone()),
            Kind::Comment => Kind::Comment,
            Kind::Plain { raw, value } => Kind::Plain {
                raw: raw.clone(),
                value: value.clone(),
            },
            // Never changed in place, so what is in it may be shared.
            Kind::Array(parts) => Kind::Array(
                parts
                    .iter()
                    .map(|one| match one {
                        Part::Text(text) => Part::Text(text.clone()),
                        Part::Value(item) => Part::Value(item.clone()),
                    })
                    .collect(),
            ),
            Kind::Inline { body, new } => Kind::Inline {
                body: body.copied(),
                new: *new,
            },
            Kind::Table(table) => Kind::Table(Table {
                body: table.body.copied(),
                element: table.element,
                implied: table.implied,
                shown: table.shown.clone(),
            }),
            Kind::Tables { all, parsed } => Kind::Tables {
                all: RefCell::new(all.borrow().iter().map(Self::copied).collect()),
                parsed: *parsed,
            },
        };
        Self::new(kind, self.trivia.borrow().clone())
    }

    pub fn value(&self) -> Res<Value> {
        Ok(match &self.kind {
            Kind::Null | Kind::Space(_) | Kind::Comment => Value::Null,
            Kind::Plain { value, .. } => value.clone(),
            Kind::Array(parts) => {
                let values = parts.iter().filter_map(|one| match one {
                    Part::Text(_) => None,
                    Part::Value(item) => Some(item.value()),
                });
                Value::Array(values.collect::<Res<_>>()?)
            }
            Kind::Inline { body, .. } => Value::Object(body.value()?),
            Kind::Table(table) => Value::Object(table.body.value()?),
            Kind::Tables { all, .. } => {
                Value::Array(all.borrow().iter().map(Self::value).collect::<Res<_>>()?)
            }
        })
    }
}

impl Table {
    pub fn is_implied(&self) -> bool {
        self.implied
            .unwrap_or_else(|| self.body.holds_tables_alone())
    }
}
