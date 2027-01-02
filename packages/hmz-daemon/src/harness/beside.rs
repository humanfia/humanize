//! What holds a command that a person runs beside a session: the permission of that, as its owner
//! draws it, or has the machine of the work draw it, and nothing of what the CLI of the session needs
//! besides. No driver is asked for it.

use std::path::Path;

use serde_json::{Map, json};

use super::composing::fence::{Fence, Machine, holds_nothing, is_open_at_root, rules, there};
use super::composing::guard::stores;
use super::composing::paths::text;
use super::composing::session::Composer;
use super::session::Talk;
use super::site::Site;
use crate::coganchor::fence::chosen;
use crate::envs::paths;
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::agent::{Confined, ConfinedThere};
use crate::seam::spot::Spot;
use crate::store::settings::read;
use crate::wire::Fault;
use crate::wire::harness::Permission;

/// What holds a command beside a session of an agent whose run pinned what fences it, or "".
struct Beside<'a> {
    places: &'a Places,
    permission: &'a Permission,
    /// Where the session works.
    at: &'a Spot,
    /// What composes its programs, once it is known where they run.
    composer: Option<&'a Composer>,
    pinned: &'a str,
}

impl Beside<'_> {
    /// None where the permission holds nothing where it works. Waits for the machine's files.
    fn held(&self) -> Result<Option<Confined>, Fault> {
        let online = self.permission.network;
        let rules = rules(self.permission)?;
        if holds_nothing(&rules, online) {
            return Ok(None);
        }
        if let Some(anchor) = &self.at.anchor {
            // That machine alone knows what they come to there.
            let site = Site::of(self.at, &anchor.target);
            let real = site.there(None);
            if paths::normal(&real) == "/" && is_open_at_root(&rules, online) {
                return Ok(None);
            }
            return Ok(Some(Confined::There(ConfinedThere {
                target: anchor.target.clone(),
                named: site.at(),
                real,
                fence: there(&rules, online).told(),
                sandbox: (!self.pinned.is_empty()).then(|| self.pinned.to_owned()),
            })));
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
        Ok(Some(Confined::Here(Map::from_iter([policy, sandbox]))))
    }
}

impl Talk {
    /// What holds a command beside it, as it is placed now.
    pub(super) async fn holds_beside(&self) -> Result<Option<Confined>, Failure> {
        let (who, composer) = (self.who.clone(), self.current().composer());
        let (permission, at) = (self.opening.permission.clone(), self.placement().spot);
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
