//! Whether an assistant can be held to its permission where it is to work, known before anything
//! is opened for it.

use std::path::Path;
use std::sync::Arc;

use hmz_wire::harness::Permission;

use super::Place;
use super::placing::absolute;
use super::talk::Chat;
use crate::harness::fence;
use crate::seam::Failure;
use crate::seam::agent::{Admission, AgentDriver};
use crate::seam::env::Placement;

/// Whether an assistant works on the machine it is put on, and its permission holds something of
/// it there.
fn needs_fence(
    driver: &Arc<dyn AgentDriver>,
    permission: &Permission,
    workdir: Option<&str>,
) -> bool {
    driver.needs_environment() && fence::holds(permission, workdir)
}

fn fenceless(driver: &Arc<dyn AgentDriver>, runtime: &str) -> Failure {
    Failure::refused(400, fence::fenceless(driver.harness(), runtime))
}

impl Chat {
    /// Refuses an assistant nothing could hold to a permission where it is to work: `env`, or
    /// `here` where that is "", or a worktree `made` of either.
    pub(super) async fn held(
        &self,
        driver: &Arc<dyn AgentDriver>,
        permission: &Permission,
        env: &str,
        here: &Path,
        made: bool,
    ) -> Result<(), Failure> {
        let mut asked = Admission {
            permission: permission.clone(),
            dirs: Vec::new(),
            elsewhere: false,
            // Asked for beside this, of the permission as it is drawn there.
            fenceless: false,
            probe: true,
        };
        let mut there = None;
        let at = if env.is_empty() {
            Some(here.to_owned())
        } else {
            let Ok(place) = Place::read(&self.places, env) else {
                // Refused as it is opened, in the words that refuse it.
                return Ok(());
            };
            let at = place.here();
            asked.elsewhere = at.is_none();
            if at.is_none() && place.rooted(&self.places) {
                asked.dirs.push("/".into());
            }
            there = at.is_none().then_some(place);
            at
        };
        if let Some(at) = at.filter(|_| !made) {
            asked.dirs.push(absolute(&at));
        }
        let own = match driver.check(&asked).await {
            Ok(routes) => routes.into_iter().next(),
            // Only opening a session of it says.
            Err(why) if why.kind == "UnsupportedOperation" => None,
            Err(why) => return Err(why),
        };
        match own.map(|one| one.said).transpose()? {
            Some(said) if !said.unheld.is_empty() => {
                return Err(Failure::refused(400, said.unheld));
            }
            _ => {}
        }
        let Some(there) = there else { return Ok(()) };
        // One in a worktree works in no directory known yet, but never in `/`.
        let workdir = (!made).then(|| there.workdir());
        if needs_fence(driver, permission, workdir)
            && there.unfenced(&self.places, &*self.parts.envs).await == Some(true)
        {
            return Err(fenceless(driver, &there.runtime()));
        }
        Ok(())
    }

    /// Refuses a permission on the machine the chat works on now, where its runtime says that one
    /// cannot fence.
    pub(super) fn held_on(
        driver: &Arc<dyn AgentDriver>,
        permission: &Permission,
        at: &Placement,
    ) -> Result<(), Failure> {
        let (wire, workdir) = (&at.wire, Some(at.wire.workdir.as_str()));
        if wire.unfenced == Some(true) && needs_fence(driver, permission, workdir) {
            return Err(fenceless(
                driver,
                &fence::runtime(&wire.driver, &wire.provider),
            ));
        }
        Ok(())
    }
}
