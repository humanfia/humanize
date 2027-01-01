//! What holds a command that a person runs beside a session: the permission of that, as its owner
//! draws it, and nothing of what the CLI of the session needs besides. No driver is asked for it.

use std::path::Path;

use serde_json::{Map, Value, json};

use super::composing::Place;
use super::composing::fence::{Fence, Machine, holds_nothing, rules};
use super::composing::guard::stores;
use super::composing::paths::text;
use super::composing::session::Composer;
use super::session::Talk;
use crate::coganchor::fence::chosen;
use crate::places::Places;
use crate::seam::Failure;
use crate::store::settings::read;
use crate::wire::Fault;
use crate::wire::harness::{ErrorKind, Permission, Placement};

/// What holds a command beside a session of an agent whose run pinned what fences it, or "".
struct Beside<'a> {
    places: &'a Places,
    permission: &'a Permission,
    /// Where the session works.
    at: &'a Placement,
    /// What composes its programs, where its owner starts them.
    composer: Option<&'a Composer>,
    pinned: &'a str,
}

impl Beside<'_> {
    /// As the controller takes it, or None where the permission holds nothing where it works.
    /// Waits for the machine's files.
    fn held(&self) -> Result<Option<Map<String, Value>>, Fault> {
        let online = self.permission.network;
        let rules = rules(self.permission)?;
        if holds_nothing(&rules, online) {
            return Ok(None);
        }
        if self.at.anchor.is_some() {
            // What they come to there is not what they come to on this machine.
            let there = self.composer.filter(|one| one.place == Place::There);
            if there.is_some_and(|one| !one.is_fenced_there()) {
                return Ok(None);
            }
            let why = "it works on another machine, where nothing here can hold it";
            return Err(ErrorKind::HarnessSandboxed.fault(why));
        }
        let at = Path::new(&self.at.workdir);
        let mut fence = Fence::of(rules, online, at, Vec::new(), &Machine::known())?;
        if fence.is_open() {
            return Ok(None);
        }
        fence.private = stores(self.places)?;
        if let Some(composer) = self.composer {
            fence.tmp = text(composer.scratch())?;
        }
        let settings = read(&self.places.settings_toml());
        let sandbox = match self.pinned {
            "" => chosen(&settings),
            pinned => pinned,
        };
        let policy = ("policy".to_owned(), fence.told());
        let sandbox = ("sandbox".to_owned(), json!(sandbox));
        Ok(Some(Map::from_iter([policy, sandbox])))
    }
}

impl Talk {
    /// What holds a command beside it, as it is placed now.
    pub(super) async fn holds_beside(&self) -> Result<Option<Map<String, Value>>, Failure> {
        let (who, composer) = (self.who.clone(), self.current().composer());
        let (permission, at) = (self.opening.permission.clone(), self.placement().wire);
        let held = tokio::task::spawn_blocking(move || {
            let beside = Beside {
                places: &who.harnesses.places,
                permission: &permission,
                at: &at,
                composer: composer.as_deref(),
                pinned: &who.how.fence,
            };
            beside.held()
        });
        let held = held.await.map_err(|why| Failure::unanswered(&why))?;
        Ok(held?)
    }
}
