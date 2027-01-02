//! What one line typed in a chat is: words to the assistant, a command, a flow, or the harness's.

use crate::wire::harness::{How, NativeCommand, Sigil};

/// The `/` commands every frontend keeps for hmz in a chat, sorted.
pub const RESERVED: &[&str] = &[
    "btw", "chat", "clear", "epics", "exit", "flow", "prefer", "quit", "resume", "settings",
];

#[derive(Debug, Clone, PartialEq)]
pub enum Kind {
    /// A command of hmz's own.
    Reserved,
    /// A flow to start.
    Flow,
    /// The harness's own input, served as its entry says.
    Native(NativeCommand),
    /// Input the chat cannot take, and why.
    Refused(String),
    /// Words said to the assistant.
    Prose,
}

#[derive(Debug, Clone, PartialEq)]
pub struct Resolved {
    pub kind: Kind,
    /// The command, flow or native name, where there is one.
    pub name: String,
    /// What follows it.
    pub rest: String,
}

/// Reads one stripped line against the harness's catalogue, the names a flow has here, and what
/// the chat prefers for a `$` name that is both a native skill and a flow.
///
/// Until the catalogue is all the harness `listed`, a `/` name not in it yet is said to the
/// harness, which may list it later, rather than refused.
pub fn resolve(
    line: &str,
    catalog: &[NativeCommand],
    flows: &[&str],
    prefer: &str,
    listed: bool,
) -> Resolved {
    let is = |kind, name: &str, rest: &str| Resolved {
        kind,
        name: name.to_owned(),
        rest: rest.to_owned(),
    };
    let sigil = match line.chars().next() {
        Some('/') => Sigil::Slash,
        Some('$') => Sigil::Dollar,
        Some('!') => Sigil::Bang,
        Some('@') => Sigil::At,
        _ => return is(Kind::Prose, "", ""),
    };
    let body = &line[1..];
    let (name, rest) = body.split_once(' ').unwrap_or((body, ""));
    let rest = rest.trim();
    let of = |one: &&NativeCommand| one.sigil == sigil;
    match sigil {
        Sigil::Slash if RESERVED.contains(&name) => return is(Kind::Reserved, name, rest),
        Sigil::Bang | Sigil::At => {
            // One may be named by more characters, as `!!` is.
            let of = catalog.iter().filter(of);
            let of = of.filter_map(|one| Some((one, body.strip_prefix(&*one.name)?)));
            return match of.max_by_key(|(one, _)| one.name.len()) {
                None => is(Kind::Prose, "", ""),
                Some((entry, rest)) => {
                    let kind = match entry.how {
                        How::Refuse => Kind::Refused(entry.about.clone()),
                        _ => Kind::Native(entry.clone()),
                    };
                    is(kind, &entry.name, rest)
                }
            };
        }
        _ => {}
    }
    let entry = catalog.iter().filter(of).find(|one| one.name == name);
    if sigil == Sigil::Dollar {
        // A path or an id is a flow, whatever the harness has: the frontend starts it.
        let reference = crate::flow_refs::parse(name);
        if matches!(
            reference,
            Ok(crate::flow_refs::FlowRef::Path { .. } | crate::flow_refs::FlowRef::Id { .. })
        ) {
            return is(Kind::Flow, name, rest);
        }
        let flow = flows.contains(&name);
        return match entry {
            Some(entry) if !flow || prefer == "native" => {
                is(Kind::Native(entry.clone()), name, rest)
            }
            _ if flow => is(Kind::Flow, name, rest),
            _ => is(Kind::Prose, "", ""),
        };
    }
    match entry {
        Some(entry) if entry.how == How::Refuse => {
            let why = "is served only by the harness's own interactive interface";
            is(Kind::Refused(format!("/{name} {why}")), name, rest)
        }
        Some(entry) => is(Kind::Native(entry.clone()), name, rest),
        None if listed && catalog.iter().any(|one| of(&one)) => is(
            Kind::Refused(format!("no such command: /{name}")),
            name,
            rest,
        ),
        None => is(Kind::Prose, "", ""),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// After `$`, a path or an id is a flow; anything else is the harness's, or words, a price
    /// among them.
    #[test]
    fn a_path_or_an_id_after_a_dollar_is_a_flow() {
        let skill = NativeCommand {
            sigil: Sigil::Dollar,
            name: "review".to_owned(),
            about: String::new(),
            how: How::Call,
        };
        for line in [
            "$./flows/x go",
            "$github.com/o/r/d@v1 go",
            "$/srv/x:main go",
        ] {
            assert_eq!(
                resolve(line, std::slice::from_ref(&skill), &[], "native", true).kind,
                Kind::Flow,
                "{line}"
            );
        }
        let read = resolve(
            "$review now",
            std::slice::from_ref(&skill),
            &[],
            "native",
            true,
        );
        assert!(matches!(read.kind, Kind::Native(_)));
        assert_eq!(
            resolve("$3.20/M is the price", &[skill], &[], "native", true).kind,
            Kind::Prose
        );
    }

    #[test]
    fn a_line_is_what_its_first_character_and_the_catalogue_say() {
        let entry = |sigil, name: &str, how| NativeCommand {
            sigil,
            name: name.into(),
            about: "about it".into(),
            how,
        };
        let catalog = [
            entry(Sigil::Slash, "compact", How::Call),
            entry(Sigil::Slash, "login", How::Refuse),
            entry(Sigil::Dollar, "both", How::Pass),
            entry(Sigil::Bang, "", How::Emulate),
        ];
        let read =
            |line, prefer, listed| resolve(line, &catalog, &["both", "mine"], prefer, listed).kind;
        let native = |at: usize| Kind::Native(catalog[at].clone());
        assert_eq!(read("hello /compact", "native", true), Kind::Prose);
        assert_eq!(read("/clear all", "native", true), Kind::Reserved);
        assert_eq!(read("/compact now", "native", true), native(0));
        let shown = "/login is served only by the harness's own interactive interface";
        assert_eq!(read("/login", "native", true), Kind::Refused(shown.into()));
        let none = Kind::Refused("no such command: /nope".into());
        assert_eq!(read("/nope", "native", true), none);
        assert_eq!(read("/nope", "native", false), Kind::Prose);
        assert_eq!(read("$both x", "native", true), native(2));
        assert_eq!(read("$both x", "flow", true), Kind::Flow);
        assert_eq!(read("$mine x", "native", true), Kind::Flow);
        assert_eq!(read("$HOME is", "native", true), Kind::Prose);
        assert_eq!(read("!ls -l", "native", true), native(3));
        assert_eq!(read("@file", "native", true), Kind::Prose);
        let said = resolve("!ls -l", &catalog, &[], "native", true);
        assert_eq!((said.name.as_str(), said.rest.as_str()), ("", "ls -l"));
        let said = resolve("$mine the diff ", &catalog, &["mine"], "native", true);
        assert_eq!(
            (said.name.as_str(), said.rest.as_str()),
            ("mine", "the diff")
        );
        assert_eq!(read("", "native", true), Kind::Prose);
        assert_eq!(resolve("/nope", &[], &[], "native", true).kind, Kind::Prose);
        // The longer of two names is the one meant.
        let both = ["", "!"].map(|name| entry(Sigil::Bang, name, How::Call));
        for (line, at, rest) in [("!ls !!", 0, "ls !!"), ("!!ls", 1, "ls"), ("!!", 1, "")] {
            let said = resolve(line, &both, &[], "native", true);
            assert_eq!(said.kind, Kind::Native(both[at].clone()), "{line}");
            assert_eq!((&said.name, &*said.rest), (&both[at].name, rest), "{line}");
        }
        // In the harness's words, of what it serves itself alone.
        let shell = [entry(Sigil::Bang, "", How::Refuse)];
        let said = resolve("!ls", &shell, &[], "native", true).kind;
        assert_eq!(said, Kind::Refused("about it".into()));
    }
}
