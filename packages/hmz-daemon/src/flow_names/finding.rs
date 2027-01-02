//! The flows on offer in a workspace, and the one a name comes to.

use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};

use crate::wire::pyjson::quoted;
use async_trait::async_trait;
use tokio::task::spawn_blocking;

use super::fetching::Pins;
use super::naming::{AT, LOCAL, called, is_path, keyed, plain, renamed, split};
use super::package::{Kind, Package, read};
use super::refs::Ref;
use crate::catalog::Catalog;
use crate::catalog::archive::opened;
use crate::catalog::git::Named;
use crate::catalog::manifest::{self, Manifest};
use crate::catalog::scan::Skipped;
use crate::catalog::source::{archived, expanded, is_within, name_of};
use crate::catalog::verses::Flowverse;
use crate::flow_ids::fetching::{self, Machine};
use crate::flow_ids::{self, Address, FlowId, Pinned, escaped};
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::flow::{Flows, Found, NamedBy};

/// The entry of a flow named by an id that names none.
const MAIN: &str = "main";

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
    pub catalog: &'a Catalog,
}

impl Place<'_> {
    /// Every place flows come from whose flows are on offer: `own` where the workspace's are.
    fn verses(&self, own: bool) -> Vec<Flowverse> {
        let mut verses = self.catalog.flowverses();
        verses.retain(|one| own || one.name != LOCAL);
        verses
    }

    /// Every entry point on offer. `own` where the workspace's own flows are among them.
    pub fn offers(&self, own: bool) -> Vec<Offer> {
        let verses = self.verses(own).into_iter();
        let each = verses.flat_map(|verse| {
            let offers = self.catalog.offers(&verse).into_iter();
            offers.map(move |one| Offer {
                whose: verse.name.clone(),
                name: one.name,
                about: one.about,
            })
        });
        each.collect()
    }

    /// Everything that looks like a flow where flows are kept and is not taken.
    pub fn skipped(&self, own: bool) -> Vec<(String, Skipped)> {
        let verses = self.verses(own).into_iter();
        let each = verses.flat_map(|verse| {
            let skipped = self.catalog.flows_of(&verse).skipped.into_iter();
            skipped.map(move |one| (verse.name.clone(), one))
        });
        each.collect()
    }

    /// The flow of a name without its key, with what it is offered as.
    fn named(&self, name: &str) -> Option<(Flowverse, PathBuf)> {
        let (whose, id) = split(name).ok()?;
        let places = if name.starts_with(AT) {
            self.catalog.flowverse(whose).into_iter().collect()
        } else {
            self.catalog.nearest()
        };
        let mut found = places.into_iter().filter_map(|verse| {
            let at = self.catalog.within(&verse, id)?;
            Some((verse, at))
        });
        found.next()
    }

    /// The directory a path names a flow by, one relative read from the workspace.
    fn placed(&self, said: &Path) -> Option<PathBuf> {
        let at = self.catalog.workspace.join(said);
        let at = if at.is_file() {
            opened(&self.catalog.places, &at).ok()?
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
        let (_, at) = self.named(name)?;
        fs::canonicalize(&at).ok()
    }

    /// Why a flow that was named is not there, or "" where nothing but a typo would explain it.
    pub fn missing(&self, named: &str, own: bool) -> String {
        let (asked, _) = keyed(named);
        let Ok((whose, flow)) = split(asked) else {
            return String::new();
        };
        let is_outright = asked.starts_with(AT);
        let verses = self.catalog.flowverses();
        let could = |one: &&Flowverse| !one.url.is_empty() && (!is_outright || one.name == whose);
        let places: Vec<&Flowverse> = verses.iter().filter(could).collect();
        let mut hint = String::new();
        if own && !is_outright {
            let mut local = verses.iter().filter(|one| one.name == LOCAL);
            let is_own = local.any(|one| {
                let flows = self.catalog.flows_of(one).flows;
                flows.iter().any(|held| held.1.id == flow)
            });
            if is_own {
                let name = called(LOCAL, named);
                hint = format!("The separate workspace flow is {name}.");
            }
        }
        if let Some(one) = places.iter().find(|one| self.catalog.lists(one, flow)) {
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
            .filter(|one| !one.fetched)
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
        for verse in self.catalog.nearest() {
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
        if let Some((verse, at)) = self.named(&said.place) {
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
        let at = above.find(|at| matches!(read(at), Ok(Kind::Flow(_))));
        at.map(Path::to_owned)
    }

    /// The flow of an id in the place the flow asking is of, or in the directory beside one that
    /// is of none; None where that is where archives are unpacked, which nothing is beside.
    fn beside(&self, asking: &Path, id: &str) -> Option<(Option<String>, PathBuf)> {
        for verse in self.catalog.flowverses() {
            if is_within(asking, &self.catalog.holds(&verse)) {
                let at = self.catalog.within(&verse, id)?;
                return Some((Some(verse.name), fs::canonicalize(&at).ok()?));
            }
        }
        Some((None, self.catalog.beside(asking, id)?))
    }

    /// The entry point a key names, or the one there is where none is named.
    fn picked(
        &self,
        at: &Path,
        verse: Option<&str>,
        key: &str,
        written: &str,
    ) -> Result<Found, Failure> {
        let flow = match read(at) {
            Ok(Kind::Flow(flow)) => flow,
            Ok(Kind::Other(kind)) => return Err(not_a_flow(at, &kind)),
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
            dependencies: flow.dependencies,
            pinned: None,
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

/// The line an entry point is shown with, or "" where its `hmz.toml` gives it none: that of the
/// one there is may be the flow's own.
pub fn about<'a>(flow: &'a Package, entry: &str) -> &'a str {
    match flow.entries.get(entry) {
        Some(own) if !own.is_empty() => own,
        Some(_) if flow.entries.len() == 1 => &flow.description,
        _ => "",
    }
}

/// Finds flows by name: those kept here, and those of a repository once it is fetched.
pub struct Finding {
    pub places: Places,
    pub pins: Pins,
}

impl Finding {
    pub fn new(places: &Places) -> Self {
        Self {
            places: places.clone(),
            pins: Pins::new(places),
        }
    }

    /// Asks of the places flows are kept in, away from whatever waits on nothing.
    async fn asks<T: Send + 'static>(
        &self,
        workspace: &Path,
        what: impl FnOnce(Place<'_>) -> T + Send + 'static,
    ) -> T {
        let catalog = Catalog::new(&self.places, Some(workspace.to_owned()));
        let asked = spawn_blocking(move || what(Place { catalog: &catalog }));
        asked.await.expect("looking for a flow does not panic")
    }
}

impl Finding {
    /// The flow of an id, fetched on this machine, at a commit where one is given; and set up there
    /// where it says how and the user named it, as a flow that calls it is set up where its worker
    /// is. Its entry is `main` where none is named.
    async fn fetched(
        &self,
        workspace: &Path,
        (id, entry): (FlowId, Option<String>),
        by: NamedBy<'_>,
        commit: Option<&str>,
    ) -> Result<Found, Failure> {
        let mut fetched = fetching::fetch(&Machine::Here, &id, commit).await?;
        let at = PathBuf::from(&fetched.at);
        let read = spawn_blocking(move || manifest::read(&at)).await;
        let read = read.map_err(|why| Failure::new("FlowDefinitionError", why.to_string()))?;
        let read = read.map_err(|why| Failure::new("FlowDefinitionError", why))?;
        let setup = match read {
            Manifest::Package(one) if one.kind == "flow" => {
                let is_built = one.format == "1";
                one.exec.and_then(|one| one.setup).filter(|_| is_built)
            }
            other => return Err(not_a_flow(Path::new(&fetched.at), other.kind())),
        };
        let setup = setup.filter(|one| !one.is_empty());
        if let (Some(argv), NamedBy::User) = (&setup, by) {
            fetched = fetching::set_up(&Machine::Here, &fetched, argv).await?;
        }
        let written = escaped(&id.written());
        let key = entry.unwrap_or_else(|| MAIN.to_owned());
        let at = PathBuf::from(&fetched.at);
        let found = self
            .asks(workspace, move |place| {
                place.picked(&at, None, &key, &written)
            })
            .await?;
        Ok(Found {
            named: id.written(),
            pinned: Some(Pinned { fetched, setup }),
            ..found
        })
    }
}

#[async_trait]
impl Flows for Finding {
    async fn find_at(
        &self,
        workspace: &Path,
        named: &str,
        by: NamedBy<'_>,
        commit: Option<&str>,
    ) -> Result<Found, Failure> {
        match flow_ids::read(named) {
            Some(Ok(read)) => self.fetched(workspace, read, by, commit).await,
            _ => self.find(workspace, named, by).await,
        }
    }

    async fn find(&self, workspace: &Path, named: &str, by: NamedBy<'_>) -> Result<Found, Failure> {
        if let Some(read) = flow_ids::read(named) {
            let read = read.map_err(|why| Failure::new("FlowRefError", why))?;
            return self.fetched(workspace, read, by, None).await;
        }
        let from = by.from();
        // As it is said to whoever asks: what is signed into a URL is nobody's to read.
        let written = plain(named);
        let said = match Ref::read(named) {
            Ok(said) => said,
            Err(why) => {
                // A name said as names were before the `@` is told what it is now.
                let (asked, now) = self
                    .asks(workspace, move |place| {
                        let (asked, _) = keyed(&written);
                        let verses = place.catalog.flowverses();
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
        let whose = match by {
            NamedBy::User => Named::ByUser,
            NamedBy::Flow(_) => Named::ByAuthor,
        };
        let checkout = self.pins.pinned(whose, &url, said.rev.as_deref());
        let checkout = checkout.await?;
        let named = named.to_owned();
        self.asks(workspace, move |place| {
            let at = checkout.join(&said.place);
            let manifest = at.join("hmz.toml");
            // A commit says what is there, which it cannot of anything a link of it leads out to.
            let is_there = manifest.is_file() && is_within(&manifest, &checkout)
                || at.is_file() && archived(&name_of(&at));
            let is_there = is_there && is_within(&at, &checkout);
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
            let at = opened(&place.catalog.places, &at);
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
