//! The flow a reference names: a path, read where it is, or an id, fetched on the machine it is to
//! be read on. Nothing else names a flow: no short name, no flowverse, no other place looked in.

use std::path::Path;

use async_trait::async_trait;

use crate::catalog::manifest::Manifest;
use crate::catalog::names::plain;
use crate::flow_ids::fetching::{self, Machine};
use crate::flow_ids::{Address, FlowId, Pinned, escaped};
use crate::flow_refs::{FORMS, FlowRef, GITHUB, parse};
use crate::places::Places;
use crate::plugins::PluginManifest;
use crate::seam::Failure;
use crate::seam::flow::{Flows, Found};

/// The entry of a flow that names none.
pub const MAIN: &str = "main";
/// The public catalogue.
pub const CATALOGUE: &str = "github.com/humanfia/flowverse";

/// Reads a flow reference a person or a client wrote: a path or an id, else `FlowRefError` that
/// gives the forms and, for a name of before, how such a flow is written now.
pub fn read(named: &str) -> Result<FlowRef, Failure> {
    let said = named.trim();
    match parse(said) {
        Ok(FlowRef::Own { .. }) => Err(Failure::new(
            "FlowRefError",
            format!(
                "{}: `:ENTRY` alone names another entry of the package whose code loads it; a flow \
                 is started by a path (`./DIR`, `../DIR`, `/DIR`, `~/DIR`) or an id \
                 (`github.com/OWNER/REPO[/DIR][@VERSION]`, `HOST/REPO[//DIR][@VERSION]`), either \
                 with `:ENTRY` after it",
                plain(&escaped(said))
            ),
        )),
        Ok(read) => Ok(read),
        Err(why) => {
            // What signs in to a host is never shown; the forms and how a flow is written now
            // are no URL of anybody's, and are shown as they are.
            let parts: Vec<String> = why.0.split(FORMS).map(|one| plain(&escaped(one))).collect();
            let mut why = parts.join(FORMS);
            // Whatever part of it is wrong, the forms are given.
            if parts.len() == 1 {
                why = format!("{why}; {FORMS}");
            }
            if let Some(now) = now_written(said) {
                why = format!("{why}; {now}");
            }
            Err(Failure::new("FlowRefError", why))
        }
    }
}

/// How a flow named as earlier releases named one is written now, or None for any other text.
pub fn now_written(said: &str) -> Option<&'static str> {
    if said.starts_with("git+") || said.contains("://") {
        return Some(
            "a repository is named by its id now: HOST/REPO//DIR@VERSION, or \
             github.com/OWNER/REPO/DIR@VERSION on GitHub",
        );
    }
    if said.starts_with('@') {
        return Some(
            "a flow of a flowverse is named by its id now: `hmz flow list` shows those of the \
             catalogue",
        );
    }
    let is_word = !said.is_empty()
        && said
            .chars()
            .all(|one| one.is_alphanumeric() || matches!(one, '_' | '-' | '.' | ':'));
    is_word
        .then_some("a flow has no short name now: `hmz flow list` shows the ids of the catalogue")
}

/// The entry a package's manifest has by that key, or why it is no flow to run.
fn picked(
    named: &str,
    at: &str,
    manifest: Manifest,
    entry: Option<&str>,
) -> Result<Found, Failure> {
    let flow: PluginManifest = match manifest {
        Manifest::Package(one) if one.kind == "flow" => *one,
        Manifest::Ref(one) => {
            let names = if one.id.is_empty() { &one.url } else { &one.id };
            let why = format!(
                "{}: its hmz.toml is a ref to {}, which is followed nowhere",
                plain(&escaped(named)),
                plain(&escaped(names))
            );
            return Err(Failure::new("FlowDefinitionError", why));
        }
        other => {
            let why = format!(
                "{}: its hmz.toml is a {}, not a flow",
                plain(&escaped(named)),
                other.kind()
            );
            return Err(Failure::new("FlowDefinitionError", why));
        }
    };
    let entries: Vec<(String, String, String)> = flow
        .entry_points()
        .into_iter()
        .map(|one| (one.key, one.name, one.description))
        .collect();
    let key = entry.unwrap_or(MAIN).to_owned();
    let own = entries.iter().find(|one| one.0 == key);
    // A package of format 1 may declare no entries: its worker says which it has.
    if own.is_none() && !entries.is_empty() {
        let all: Vec<&str> = entries.iter().map(|one| one.0.as_str()).collect();
        let why = format!(
            "{}: it has no entry {}; its hmz.toml has {}",
            escaped(named),
            escaped(&key),
            all.join(", ")
        );
        return Err(Failure::new("FlowNotFound", why));
    }
    let (name, description) = match own {
        Some((_, name, line)) if !name.is_empty() || !line.is_empty() => {
            (pick(name, &flow.name), pick(line, &flow.description))
        }
        _ => (flow.name.clone(), flow.description.clone()),
    };
    Ok(Found {
        named: named.to_owned(),
        at: at.into(),
        entry: key,
        name,
        description,
        entries,
        format: flow.format,
        exec: flow.exec.as_ref().map(|one| one.command.clone()),
        dependencies: flow.dependencies,
        setup: flow
            .exec
            .and_then(|one| one.setup)
            .filter(|one| !one.is_empty()),
        ..Found::default()
    })
}

fn pick(own: &str, or: &str) -> String {
    if own.is_empty() { or } else { own }.to_owned()
}

/// The id without its version: what the `ref` of its flows is of.
pub fn place_of(id: &FlowId) -> String {
    FlowId {
        version: None,
        ..id.clone()
    }
    .to_string()
}

/// Finds flows by a path or an id.
pub struct Finding {
    pub places: Places,
}

impl Finding {
    pub fn new(places: &Places) -> Self {
        Self {
            places: places.clone(),
        }
    }

    async fn path(
        &self,
        (from, named): (&Path, &str),
        (path, entry): (&str, Option<&str>),
        on: &Machine,
    ) -> Result<Found, Failure> {
        let from = from.to_string_lossy();
        let at = match fetching::located(on, &from, path).await {
            Ok(at) => at,
            Err(why) => return Err(near_a_colon(why, (&from, path, entry), on)),
        };
        let manifest = fetching::declared(on, &at).await?;
        let found = picked(named, &at, manifest, entry)?;
        Ok(Found {
            place: at,
            far: matches!(on, Machine::There(_)),
            ..found
        })
    }

    async fn id(
        &self,
        (from, named): (&Path, &str),
        (id, entry): (&FlowId, Option<&str>),
        on: &Machine,
        commit: Option<&str>,
    ) -> Result<Found, Failure> {
        let fetched = match fetching::fetch(on, id, commit).await {
            Ok(fetched) => fetched,
            Err(why) => return Err(near_an_id(why, from, named, id, on)),
        };
        let manifest = fetching::declared(on, &fetched.at).await?;
        let found = picked(named, &fetched.at, manifest, entry)?;
        let setup = found.setup.clone().filter(|_| found.format == "1");
        let fetched = match &setup {
            Some(argv) => fetching::set_up(on, &fetched, argv).await?,
            None => fetched,
        };
        Ok(Found {
            at: fetched.at.clone().into(),
            place: place_of(id),
            far: matches!(on, Machine::There(_)),
            pinned: Some(Pinned { fetched, setup }),
            ..found
        })
    }

    /// What the catalogue kept on this machine says of an id, fetching nothing.
    async fn listed(&self, named: &str, id: &FlowId, entry: Option<&str>) -> Found {
        let place = place_of(id);
        let mut found = Found {
            named: named.to_owned(),
            entry: entry.unwrap_or(MAIN).to_owned(),
            name: place.clone(),
            place: place.clone(),
            ..Found::default()
        };
        let Ok(FlowRef::Id { id: catalogue, .. }) = parse(CATALOGUE) else {
            return found;
        };
        let Ok(Some(kept)) = fetching::kept(&Machine::Here, &catalogue).await else {
            return found;
        };
        let refs = crate::catalog::listing::read(Path::new(&kept.at));
        let refs = tokio::task::spawn_blocking(refs).await.ok();
        let Some(Ok((flows, _))) = refs else {
            return found;
        };
        let same = |one: &crate::catalog::listing::Listed| match parse(&one.id) {
            Ok(FlowRef::Id { id: listed, .. }) => place_of(&listed) == place,
            _ => false,
        };
        if let Some(one) = flows.iter().find(|one| same(one)) {
            found.description = one.description.clone();
        }
        found
    }
}

/// A path not found, where a directory of that name with the colon is there: `./x:y/` is the form
/// to write for it.
fn near_a_colon(
    why: Failure,
    (from, path, entry): (&str, &str, Option<&str>),
    on: &Machine,
) -> Failure {
    let (Some(entry), Machine::Here) = (entry, on) else {
        return why;
    };
    let whole = format!("{path}:{entry}");
    if Path::new(from).join(&whole).is_dir() {
        let message = format!(
            "{}; a directory whose name holds `:` is written with `/` after it, as {}/",
            why.message,
            escaped(&whole)
        );
        return Failure { message, ..why };
    }
    why
}

/// An id not found, where what was written may have meant something else.
fn near_an_id(why: Failure, from: &Path, named: &str, id: &FlowId, on: &Machine) -> Failure {
    if why.kind != "FlowNotFound" {
        return why;
    }
    let said = named.trim();
    let mut more = Vec::new();
    let text = said.split(':').next().unwrap_or(said);
    if matches!(on, Machine::Here) && from.join(text).is_dir() {
        more.push(format!(
            "a directory here is named by a path, as ./{}",
            escaped(text)
        ));
    }
    if id.host != GITHUB && id.directory.is_none() && id.repository.contains('/') {
        more.push(format!(
            "on a host other than {GITHUB}, `//` goes between the repository and the directory of \
             the flow, as HOST/REPO//DIR"
        ));
    }
    let within = id.within();
    for browsed in ["tree/", "blob/"] {
        let Some(rest) = within.strip_prefix(browsed) else {
            continue;
        };
        let (version, directory) = rest.split_once('/').unwrap_or((rest, ""));
        let meant = FlowId {
            directory: Some(directory.to_owned()).filter(|one| !one.is_empty()),
            version: Some(version.to_owned()),
            ..id.clone()
        };
        more.push(format!(
            "an address out of a browser is written as the id {}",
            escaped(&meant.to_string())
        ));
    }
    if more.is_empty() {
        return why;
    }
    let message = format!("{}; {}", why.message, more.join("; "));
    Failure { message, ..why }
}

#[async_trait]
impl Flows for Finding {
    async fn find(
        &self,
        from: &Path,
        named: &str,
        on: &Machine,
        commit: Option<&str>,
    ) -> Result<Found, Failure> {
        match read(named)? {
            FlowRef::Path { path, entry } => {
                self.path((from, named), (&path, entry.as_deref()), on)
                    .await
            }
            FlowRef::Id { id, entry } => {
                let entry = entry.as_deref();
                self.id((from, named), (&id, entry), on, commit).await
            }
            FlowRef::Own { .. } => unreachable!("read refuses it"),
        }
    }

    async fn look(&self, from: &Path, named: &str, on: &Machine) -> Result<Found, Failure> {
        match read(named)? {
            FlowRef::Path { path, entry } => {
                self.path((from, named), (&path, entry.as_deref()), on)
                    .await
            }
            FlowRef::Id { id, entry } => {
                let entry = entry.as_deref();
                let kept = fetching::kept(on, &id).await.ok().flatten();
                let Some(kept) = kept else {
                    return Ok(self.listed(named, &id, entry).await);
                };
                let manifest = fetching::declared(on, &kept.at).await?;
                let found = picked(named, &kept.at, manifest, entry)?;
                Ok(Found {
                    place: place_of(&id),
                    ..found
                })
            }
            FlowRef::Own { .. } => unreachable!("read refuses it"),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn names_of_before_are_refused_saying_how_they_are_written_now() {
        for (said, now) in [
            ("goal", "no short name"),
            ("goal:main", "no short name"),
            ("@official/goal", "flowverse"),
            ("@local/x", "flowverse"),
            ("git+https://github.com/o/r#goal", "its id now"),
        ] {
            let why = read(said).unwrap_err();
            assert_eq!(why.kind, "FlowRefError", "{said}");
            assert!(why.message.contains(now), "{said}: {}", why.message);
            assert!(
                why.message.contains("github.com/OWNER/REPO"),
                "{}",
                why.message
            );
        }
        let why = read(":main").unwrap_err();
        assert_eq!(why.kind, "FlowRefError");
        assert!(matches!(read("./a"), Ok(FlowRef::Path { .. })));
        assert!(matches!(
            read("github.com/o/r/d@v1"),
            Ok(FlowRef::Id { .. })
        ));
    }

    #[test]
    fn the_place_of_an_id_is_the_id_without_its_version() {
        let Ok(FlowRef::Id { id, .. }) = parse("github.com/o/r/d@v1") else {
            panic!()
        };
        assert_eq!(place_of(&id), "github.com/o/r/d");
        let Ok(FlowRef::Id { id, .. }) = parse("git.test/t/r//d/e@main") else {
            panic!()
        };
        assert_eq!(place_of(&id), "git.test/t/r//d/e");
    }

    #[test]
    fn an_entry_left_out_is_main_and_one_not_there_lists_those_there() {
        let manifest = crate::catalog::manifest::loads(
            "format = \"0\"\ntype = \"flow\"\nname = \"x\"\n[entries.main]\nfunction = \"a:b\"\n\
             [entries.other]\nfunction = \"a:c\"\n",
        )
        .unwrap();
        let found = picked("./x", "/x", manifest.clone(), None).unwrap();
        assert_eq!(found.entry, "main");
        let why = picked("./x", "/x", manifest, Some("gone")).unwrap_err();
        assert_eq!(why.kind, "FlowNotFound");
        assert!(why.message.contains("main, other"), "{}", why.message);
    }

    #[test]
    fn a_ref_is_no_flow_and_is_followed_nowhere() {
        let manifest = crate::catalog::manifest::loads(
            "format = \"0\"\ntype = \"ref\"\n[ref]\nof = \"flow\"\nid = \"github.com/o/r/d\"\n",
        )
        .unwrap();
        let why = picked("./x", "/x", manifest, None).unwrap_err();
        assert_eq!(why.kind, "FlowDefinitionError");
        assert!(why.message.contains("github.com/o/r/d"), "{}", why.message);
    }
}
