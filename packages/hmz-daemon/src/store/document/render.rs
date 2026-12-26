//! The text of a document.

use super::item::{Item, Key, Kind, Part, Trivia};
use super::table::Container;

pub fn document(body: &Container) -> String {
    let mut out = String::new();
    for (key, one) in body.parts() {
        match (&key, &one.kind) {
            (Some(key), Kind::Table(_)) => {
                parted(&mut out, &one);
                out += &table(key, &one, None);
            }
            (Some(key), Kind::Tables { .. }) => {
                parted(&mut out, &one);
                out += &tables(&key.text, &one);
            }
            _ => line(&mut out, key.as_ref(), &one, None),
        }
    }
    out
}

/// Ends the line a table would otherwise begin on.
fn parted(out: &mut String, next: &Item) {
    let said = out.trim_matches(' ');
    if !said.is_empty() && !said.ends_with('\n') && !next.starts_a_line() {
        out.push('\n');
    }
}

fn under(prefix: Option<&str>, key: &Key) -> String {
    match prefix {
        Some(prefix) => format!("{prefix}.{}", key.text),
        None => key.text.clone(),
    }
}

fn header(out: &mut String, name: &str, trivia: &Trivia, element: bool) {
    let (open, close) = if element { ("[[", "]]") } else { ("[", "]") };
    let Trivia {
        indent,
        comment_ws,
        comment,
        trail,
    } = trivia;
    *out += &format!("{indent}{open}{name}{close}{comment_ws}{comment}{trail}");
}

fn table(key: &Key, item: &Item, prefix: Option<&str>) -> String {
    let own = item.as_table().expect("a table");
    let shown = own.shown.borrow().clone();
    let name = shown.unwrap_or_else(|| under(prefix, key));
    let parts = own.body.parts();
    let trivia = item.trivia.borrow();
    let valued = parts.iter().any(|(key, one)| match one.kind {
        Kind::Table(_) => key.as_ref().is_some_and(|key| key.dotted),
        Kind::Tables { .. } | Kind::Space(_) | Kind::Null => false,
        _ => true,
    });
    let mut out = String::new();
    if !own.is_implied() || valued && !key.dotted {
        header(&mut out, &name, &trivia, own.element);
        if !trivia.trail.contains('\n') && !own.body.is_empty() {
            out.push('\n');
        }
    } else if trivia.indent == "\n" {
        out.push('\n');
    }
    for (child, one) in parts {
        match (&child, &one.kind) {
            (Some(child), Kind::Table(within)) => {
                parted(&mut out, &one);
                let bare = within.is_implied() && child.dotted && !key.dotted;
                out += &table(child, &one, (!bare).then_some(&name));
            }
            (Some(child), Kind::Tables { .. }) => {
                parted(&mut out, &one);
                out += &tables(&under(Some(&name), child), &one);
            }
            _ => {
                let prefix = key.dotted.then_some(name.as_str());
                line(&mut out, child.as_ref(), &one, prefix);
            }
        }
    }
    out
}

fn tables(name: &str, item: &Item) -> String {
    let mut out = String::new();
    for one in item
        .as_tables()
        .expect("an array of tables")
        .borrow()
        .iter()
    {
        header(&mut out, name, &one.trivia.borrow(), true);
        let own = one.as_table().expect("a table");
        for (key, one) in own.body.parts() {
            match (&key, &one.kind) {
                (Some(key), Kind::Table(within)) => {
                    let bare = within.is_implied() && key.dotted;
                    out += &table(key, &one, (!bare).then_some(name));
                }
                (Some(key), Kind::Tables { .. }) => {
                    out += &tables(&under(Some(name), key), &one);
                }
                _ => line(&mut out, key.as_ref(), &one, None),
            }
        }
    }
    out
}

fn line(out: &mut String, key: Option<&Key>, item: &Item, prefix: Option<&str>) {
    let Some(key) = key else {
        *out += &written(item);
        return;
    };
    let name = under(prefix, key);
    let said = written(item);
    let Trivia {
        indent,
        comment_ws,
        comment,
        trail,
    } = &*item.trivia.borrow();
    *out += &format!(
        "{indent}{name}{}{said}{comment_ws}{comment}{trail}",
        key.sep
    );
}

/// A part as it is written, without what is around it.
fn written(item: &Item) -> String {
    match &item.kind {
        Kind::Null => String::new(),
        Kind::Space(text) => text.clone(),
        Kind::Comment => {
            let trivia = item.trivia.borrow();
            format!("{}{}{}", trivia.indent, trivia.comment, trivia.trail)
        }
        Kind::Plain { raw, .. } => raw.clone(),
        Kind::Array(parts) => {
            let parts = parts.iter().map(|one| match one {
                Part::Text(text) => text.clone(),
                Part::Value(item) => written(item),
            });
            format!("[{}]", parts.collect::<String>())
        }
        Kind::Inline { body, new } => inline(body, *new),
        Kind::Table(table) => document(&table.body),
        Kind::Tables { all, .. } => all.borrow().iter().map(written).collect(),
    }
}

/// A table on one line. The commas in it are parts of their own, so where one of its values was
/// taken out or put in there may be one too many, or one too few.
fn inline(body: &Container, new: bool) -> String {
    let parts = body.parts();
    let comma = |one: &Item| matches!(&one.kind, Kind::Space(text) if text.contains(','));
    let bare = |one: &Item| written(one).replacen(',', "", 1);
    let commas = parts.iter().any(|(key, one)| key.is_none() && comma(one));
    let last_value = parts.iter().rposition(|(key, _)| key.is_some());
    let last_gone = parts.iter().rposition(|(_, one)| one.is_null());
    let mut out = "{".to_owned();
    let (mut any, mut pending, mut needed) = (false, false, false);
    let mut ended = out.len();
    for (at, (key, one)) in parts.iter().enumerate() {
        let Some(key) = key else {
            if comma(one) {
                let nothing_after = last_gone.is_some_and(|gone| gone > at)
                    && last_value.is_none_or(|last| last <= at);
                if !any || nothing_after || pending {
                    out += &bare(one);
                    continue;
                }
                pending = true;
            }
            let said = written(one);
            if at == parts.len() - 1 {
                if new {
                    out.truncate(out.trim_end_matches([',', ' ']).len());
                } else if !commas || said.contains(',') {
                    out.truncate(out.trim_end_matches(',').len());
                }
            }
            needed &= !said.contains(',');
            out += &said;
            continue;
        };
        if commas && needed {
            out.insert(ended, ',');
        }
        let trivia = one.trivia.borrow();
        let said = match &one.kind {
            Kind::Table(_) if key.dotted => dotted(key, one).join(", "),
            _ => {
                let dot = if key.dotted { "." } else { "" };
                format!("{}{dot}{}{}", key.text, key.sep, written(one))
            }
        };
        out += &format!("{}{said}", trivia.indent);
        ended = out.len();
        out += &format!("{}{}", trivia.comment, trivia.trail.replace('\n', ""));
        (any, pending, needed) = (true, false, commas);
        if !commas && last_value.is_some_and(|last| at < last) {
            out += if new { ", " } else { "," };
        }
    }
    out.push('}');
    out
}

fn dotted(key: &Key, item: &Item) -> Vec<String> {
    let prefix = format!("{}.{}", key.text, key.sep);
    let mut out = Vec::new();
    for (key, one) in item.members().expect("a table").parts() {
        let Some(key) = key else { continue };
        if one.as_table().is_some() {
            out.extend(
                dotted(&key, &one)
                    .iter()
                    .map(|one| format!("{prefix}{one}")),
            );
            continue;
        }
        let Trivia {
            indent,
            comment_ws,
            comment,
            trail,
        } = &*one.trivia.borrow();
        let (trail, said) = (trail.replace('\n', ""), written(&one));
        let Key { text, sep, .. } = &key;
        out.push(format!(
            "{prefix}{indent}{text}{sep}{said}{comment_ws}{comment}{trail}"
        ));
    }
    out
}
