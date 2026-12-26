//! The flows on offer in a workspace, and the one a name comes to.

use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use async_trait::async_trait;
use hmz_wire::pyjson::quoted;
use tokio::task::spawn_blocking;

use super::fetching::Pins;
use super::naming::{AT, LOCAL, USER, called, is_mine, is_path, keyed, plain, renamed, split};
use super::refs::Ref;
use super::shelves::{Manifest, Package, Shelves, Skipped, Verse, expanded, is_archive};
use crate::seam::Failure;
use crate::seam::flow::{Flows, Found};

/// One entry point of a flow there is to run.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Offer {
    /// The flowverse it is of, or `local` or `user`.
    pub whose: String,
    pub name: String,
    pub about: String,
}

/// The flows there are, asked of from one workspace.
#[derive(Clone, Copy)]
pub struct Place<'a> {
    pub shelves: &'a dyn Shelves,
    pub workspace: &'a Path,
}

impl Place<'_> {
    pub fn verses(&self) -> Vec<Verse> {
        self.shelves.verses(self.workspace)
    }

    fn flows(&self, verse: &Verse) -> Vec<(PathBuf, Package)> {
        self.shelves.held(&verse.holds, is_mine(&verse.name)).flows
    }

    /// Every entry point on offer. `own` where the workspace's own flows are among them.
    pub fn offers(&self, own: bool) -> Vec<Offer> {
        let verses = self.verses();
        let asked = verses.iter().filter(|one| own || one.name != LOCAL);
        let each = asked.flat_map(|verse| {
            let flows = self.flows(verse);
            let mut all: Vec<Offer> = flows
                .iter()
                .flat_map(|one| offered(verse, &one.1))
                .collect();
            all.sort_by(|one, other| one.name.cmp(&other.name));
            all
        });
        each.collect()
    }

    /// Everything that looks like a flow where flows are kept and is not taken.
    pub fn skipped(&self, own: bool) -> Vec<(String, Skipped)> {
        let verses = self.verses().into_iter();
        let asked = verses.filter(|one| own || one.name != LOCAL);
        asked
            .flat_map(|verse| {
                let held = self.shelves.held(&verse.holds, is_mine(&verse.name));
                let name = verse.name;
                held.skipped.into_iter().map(move |one| (name.clone(), one))
            })
            .collect()
    }

    /// The places a bare name is looked for in: the user's own flows, then every flowverse.
    fn nearest(&self) -> Vec<Verse> {
        let mut verses = self.verses();
        let user = verses.iter().position(|one| one.name == USER);
        let user = user.map(|at| verses.remove(at));
        verses.retain(|one| one.name != LOCAL);
        user.into_iter().chain(verses).collect()
    }

    /// The flow of an id in a place, each archive of it opened.
    fn within(&self, verse: &Verse, id: &str) -> Option<(PathBuf, Package)> {
        let (at, flow) = self.flows(verse).into_iter().find(|one| one.1.id == id)?;
        Some((self.shelves.opened(&at).ok()?, flow))
    }

    /// The flow of a name without its key, with what it is offered as.
    fn named(&self, name: &str) -> Option<(Verse, PathBuf, Package)> {
        let (whose, id) = split(name).ok()?;
        let places = if name.starts_with(AT) {
            let verses = self.verses().into_iter();
            verses.filter(|one| one.name == whose).collect()
        } else {
            self.nearest()
        };
        let mut found = places.into_iter().filter_map(|verse| {
            let (at, flow) = self.within(&verse, id)?;
            Some((verse, at, flow))
        });
        found.next()
    }

    /// The directory a path names a flow by, one relative read from the workspace.
    fn placed(&self, said: &Path) -> Option<PathBuf> {
        let at = self.workspace.join(said);
        let at = if at.is_file() {
            self.shelves.opened(&at).ok()?
        } else {
            at
        };
        fs::canonicalize(at).ok().filter(|at| at.is_dir())
    }

    /// Where the flow of a name or a path is, or None where nothing answers to it.
    pub fn at(&self, named: &str) -> Option<PathBuf> {
        let (name, _) = keyed(named);
        if is_path(name) {
            return self.placed(&expanded(name));
        }
        let (_, at, _) = self.named(name)?;
        fs::canonicalize(&at).ok()
    }

    /// Why a flow that was named is not there, or "" where nothing but a typo would explain it.
    pub fn missing(&self, named: &str, own: bool) -> String {
        let (asked, _) = keyed(named);
        let Ok((whose, flow)) = split(asked) else {
            return String::new();
        };
        let is_outright = asked.starts_with(AT);
        let verses = self.verses();
        let could = |one: &&Verse| !one.url.is_empty() && (!is_outright || one.name == whose);
        let places: Vec<&Verse> = verses.iter().filter(could).collect();
        let mut hint = String::new();
        if own && !is_outright {
            let mut local = verses.iter().filter(|one| one.name == LOCAL);
            let is_own = local.any(|one| self.flows(one).iter().any(|held| held.1.id == flow));
            if is_own {
                let name = called(LOCAL, named);
                hint = format!("The separate workspace flow is {name}.");
            }
        }
        if let Some(one) = places.iter().find(|one| self.shelves.lists(one, flow)) {
            let install = format!(
                "not installed -- install it from /flow (flowverse {})",
                one.name
            );
            return if hint.is_empty() {
                install
            } else {
                format!("{install}. {hint}")
            };
        }
        if !hint.is_empty() {
            return hint;
        }
        if self.placed(Path::new(asked)).is_some() {
            return format!("a path starts with ./, / or ~, as ./{asked} does");
        }
        let waiting: Vec<&str> = places
            .iter()
            .filter(|one| !one.is_fetched)
            .map(|one| one.name.as_str())
            .collect();
        let which = match waiting.len() {
            0 => return String::new(),
            1 => "flowverse has",
            _ => "flowverses have",
        };
        let waiting = waiting.join(" and ");
        format!("the {waiting} {which} not been fetched yet -- fetch it from /flow")
    }

    /// The offered name a bare name comes to, or the name as it was where nothing does.
    fn meant(&self, name: &str, names: &BTreeSet<&str>) -> String {
        let is_said = name.starts_with(['@', '.', '/', '~']) || name.starts_with("git+");
        if names.contains(name) || is_said || name.contains('#') {
            return name.to_owned();
        }
        let id = name.split(':').next().unwrap_or(name);
        for verse in self.nearest() {
            let whole = called(&verse.name, id);
            let keyed = format!("{whole}:");
            if names
                .iter()
                .any(|one| *one == whole || one.starts_with(&keyed))
            {
                return called(&verse.name, name);
            }
        }
        name.to_owned()
    }

    /// Refuses a flow that is not on offer, as whoever sets one up is told.
    pub fn is_offered(&self, name: &str, own: bool) -> Result<(), String> {
        let offers = self.offers(own);
        let names: BTreeSet<&str> = offers.iter().map(|one| one.name.as_str()).collect();
        let meant = self.meant(name, &names);
        // One of a single entry point is offered bare, and answers to its key as well.
        let bare = meant.rsplit_once(':').map_or("", |one| one.0);
        if names.contains(meant.as_str()) || names.contains(bare) {
            return Ok(());
        }
        let of = format!("{meant}:");
        let keys: Vec<&str> = names
            .iter()
            .filter_map(|one| one.strip_prefix(&of))
            .collect();
        if !keys.is_empty() {
            let (n, all) = (keys.len(), keys.join(", "));
            return Err(format!(
                "{name} has {n} entry points, {all}; name one as {name}:<key>."
            ));
        }
        Err(self.not_offered(name, own))
    }

    pub fn not_offered(&self, name: &str, own: bool) -> String {
        let why = format!("{} is not a flow on offer here", plain(name));
        match self.missing(name, own).as_str() {
            "" => format!("{why}."),
            reason => format!("{why} -- {reason}"),
        }
    }

    /// The flow a ref names, one of a repository aside. `from` is the directory a flow asks from.
    pub fn found(&self, written: &str, said: &Ref, from: Option<&Path>) -> Result<Found, Failure> {
        let asking = from.and_then(|from| self.asking(from));
        if said.place.is_empty() {
            let at = asking.ok_or_else(|| {
                let said = quoted(written);
                let why = format!("{said} is relative to the flow asking, and no flow is asking");
                Failure::new("FlowRefError", why)
            })?;
            return self.picked(&at, None, &said.key, written);
        }
        if is_path(&said.place) {
            let Some(at) = self.placed(&expanded(&said.place)) else {
                let why = format!("{written}: there is no flow at {}", said.place);
                return Err(Failure::new("FlowNotFound", why));
            };
            return self.picked(&at, None, &said.key, written);
        }
        if let Some(asking) = asking.filter(|_| !said.place.starts_with(AT))
            && let Some((verse, at)) = self.beside(&asking, &said.place)
        {
            return self.picked(&at, verse.as_deref(), &said.key, written);
        }
        if let Some((verse, at, _)) = self.named(&said.place) {
            let at = fs::canonicalize(&at).unwrap_or(at);
            return self.picked(&at, Some(&verse.name), &said.key, written);
        }
        let hint = match self.missing(written.trim(), true).as_str() {
            "" => String::new(),
            why => format!(" -- {why}"),
        };
        let place = quoted(&said.place);
        let why = format!("{written}: no flow is called {place}{hint}");
        Err(Failure::new("FlowNotFound", why))
    }

    /// The flow whose directory a directory is in.
    fn asking(&self, from: &Path) -> Option<PathBuf> {
        let from = fs::canonicalize(from).ok()?;
        let mut above = from.ancestors();
        let at = above.find(|at| matches!(self.shelves.read(at), Ok(Manifest::Flow(_))));
        at.map(Path::to_owned)
    }

    /// The flow of an id in the place the flow asking is of, or in the directory beside one that
    /// is of none; None where that is where archives are unpacked, which nothing is beside.
    fn beside(&self, asking: &Path, id: &str) -> Option<(Option<String>, PathBuf)> {
        for verse in self.verses() {
            let root = fs::canonicalize(&verse.holds).unwrap_or(verse.holds.clone());
            if asking.starts_with(&root) {
                let (at, _) = self.within(&verse, id)?;
                return Some((Some(verse.name), fs::canonicalize(&at).ok()?));
            }
        }
        let above = asking.parent()?;
        if above.ends_with("hmz/archives") {
            return None;
        }
        let mut all: Vec<PathBuf> = fs::read_dir(above)
            .ok()?
            .flatten()
            .map(|one| one.path())
            .collect();
        all.sort();
        let is_it = |at: &PathBuf| {
            let name = at.file_name().unwrap_or_default().to_string_lossy();
            !name.starts_with(['.', '_'])
                && matches!(self.shelves.read(at), Ok(Manifest::Flow(flow)) if flow.id == id)
        };
        Some((None, all.into_iter().find(is_it)?))
    }

    /// The entry point a key names, or the one there is where none is named.
    fn picked(
        &self,
        at: &Path,
        verse: Option<&str>,
        key: &str,
        written: &str,
    ) -> Result<Found, Failure> {
        let flow = match self.shelves.read(at) {
            Ok(Manifest::Flow(flow)) => flow,
            Ok(Manifest::Ref { .. }) => return Err(not_a_flow(at, "ref")),
            Ok(Manifest::Other(kind)) => return Err(not_a_flow(at, &kind)),
            Err(why) => return Err(Failure::new("FlowDefinitionError", why)),
        };
        let (id, keys) = (&flow.id, flow.entries.keys());
        let all = keys.map(String::as_str).collect::<Vec<_>>().join(", ");
        let n = flow.entries.len();
        let entry = match flow.entries.get_key_value(key) {
            Some((key, _)) => key.clone(),
            None if !key.is_empty() => {
                let key = quoted(key);
                let why = format!("{written}: {id} has no entry point {key}; it has {all}");
                return Err(Failure::new("FlowNotFound", why));
            }
            None if n == 1 => all,
            None => {
                let why =
                    format!("{written}: {id} has {n} entry points, {all}; name one as {id}:<key>");
                return Err(Failure::new("FlowNotFound", why));
            }
        };
        let name = match verse {
            Some(verse) => called(verse, id),
            None => at.to_string_lossy().into_owned(),
        };
        Ok(Found {
            named: if n == 1 {
                name
            } else {
                format!("{name}:{entry}")
            },
            at: at.to_owned(),
            entry,
            format: flow.format,
            exec: flow.exec,
        })
    }
}

fn not_a_flow(at: &Path, kind: &str) -> Failure {
    let why = format!("{}: its hmz.toml is a {kind}, not a flow", at.display());
    Failure::new("FlowDefinitionError", why)
}

fn is_now(asked: &str, now: &str) -> String {
    let whose = asked.split('/').next().unwrap_or(asked);
    format!("a flow of {whose} is called {now} now")
}

/// What each entry point of a flow is offered as, and the line it says of itself.
fn offered(verse: &Verse, flow: &Package) -> Vec<Offer> {
    let offer = |name: &str, about: &str| Offer {
        whose: verse.name.clone(),
        name: called(&verse.name, name),
        about: about.to_owned(),
    };
    let only = flow.entries.len() == 1;
    let each = flow.entries.iter().map(|(key, about)| {
        if only {
            offer(&flow.id, line(flow, about))
        } else {
            offer(&format!("{}:{key}", flow.id), about)
        }
    });
    each.collect()
}

/// The line the one entry point of a flow says of itself, or else the flow's own.
fn line<'a>(flow: &'a Package, about: &'a str) -> &'a str {
    if about.is_empty() {
        &flow.description
    } else {
        about
    }
}

/// The line an entry point is shown with, or "" where its `hmz.toml` gives it none.
pub fn about<'a>(flow: &'a Package, entry: &str) -> &'a str {
    let own = flow.entries.get(entry).map_or("", String::as_str);
    if flow.entries.len() == 1 {
        line(flow, own)
    } else {
        own
    }
}

/// Finds flows by name: those kept here, and those of a repository once it is fetched.
pub struct Finding {
    pub shelves: Arc<dyn Shelves>,
    pub pins: Pins,
}

impl Finding {
    /// Asks of the places flows are kept in, away from whatever waits on nothing.
    async fn asks<T: Send + 'static>(
        &self,
        workspace: &Path,
        what: impl FnOnce(Place<'_>) -> T + Send + 'static,
    ) -> T {
        let (shelves, workspace) = (self.shelves.clone(), workspace.to_owned());
        let asked = spawn_blocking(move || {
            what(Place {
                shelves: &*shelves,
                workspace: &workspace,
            })
        });
        asked.await.expect("looking for a flow does not panic")
    }
}

/// Whether something is still in a directory once every link to it is followed.
fn is_within(root: &Path, at: &Path) -> bool {
    match (fs::canonicalize(root), fs::canonicalize(at)) {
        (Ok(root), Ok(at)) => at.starts_with(root),
        _ => false,
    }
}

#[async_trait]
impl Flows for Finding {
    async fn find(
        &self,
        workspace: &Path,
        named: &str,
        from: Option<&Path>,
    ) -> Result<Found, Failure> {
        // As it is said to whoever asks: what is signed into a URL is nobody's to read.
        let written = plain(named);
        let said = match Ref::read(named) {
            Ok(said) => said,
            Err(why) => {
                // A name said as names were before the `@` is told what it is now.
                let (asked, now) = self
                    .asks(workspace, move |place| {
                        let (asked, _) = keyed(&written);
                        let verses = place.verses();
                        let now = renamed(asked, verses.iter().map(|one| one.name.as_str()));
                        (asked.to_owned(), now)
                    })
                    .await;
                return Err(if from.is_none() && now != asked {
                    let why = format!("{}: {}", plain(named), is_now(&asked, &now));
                    Failure::new("FlowNotFound", why)
                } else {
                    Failure::new("FlowRefError", why)
                });
            }
        };
        let Some(url) = said.url.clone() else {
            let from = from.map(Path::to_owned);
            return self
                .asks(workspace, move |place| {
                    place.found(&written, &said, from.as_deref())
                })
                .await;
        };
        let checkout = self.pins.pinned(&url, said.rev.as_deref()).await?;
        let named = named.to_owned();
        self.asks(workspace, move |place| {
            let at = checkout.join(&said.place);
            let manifest = at.join("hmz.toml");
            // A commit says what is there, which it cannot of anything a link of it leads out to.
            let is_there = manifest.is_file() && is_within(&checkout, &manifest)
                || at.is_file() && is_archive(&at);
            let is_there = is_there && is_within(&checkout, &at);
            if !is_there {
                let within = if said.place.is_empty() {
                    "its root"
                } else {
                    &said.place
                };
                let why = format!(
                    "{written}: {} has no flow in {within}, which holds no hmz.toml",
                    plain(&url)
                );
                return Err(Failure::new("FlowNotFound", why));
            }
            let at = place.shelves.opened(&at);
            let at = at.map_err(|why| Failure::new("FlowDefinitionError", why))?;
            let found = place.picked(&at, None, &said.key, &written)?;
            Ok(Found { named, ..found })
        })
        .await
    }

    async fn offered(&self, workspace: &Path) -> Vec<(String, String)> {
        let offers = self.asks(workspace, |place| place.offers(true)).await;
        offers
            .into_iter()
            .map(|one| (one.name, one.about))
            .collect()
    }
}
