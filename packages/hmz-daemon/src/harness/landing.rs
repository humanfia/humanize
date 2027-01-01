//! Has the programs of a session composed: where its CLI runs, and what holds it there.

use std::path::Path;
use std::sync::Arc;

use super::composing::Place;
use super::composing::fence::{Machine, holds_nothing, rules};
use super::composing::session::{Composer, Opened};
use super::placing::{self, Asks};
use super::plan::{Plan, Who};
use super::seat::Seat;
use super::session::Talk;
use super::{fence, hooks, kept, said, seat};
use crate::coganchor::fence::chosen;
use crate::seam::Failure;
use crate::seam::agent::Opening;
use crate::seam::spot::Spot;
use crate::store::settings::read;
use crate::wire::harness::{Agent, ErrorKind, GivenSkill, HarnessAt, Permission, Profile, Whither};

/// What a harness that takes hooks to keep a tool from being used says of itself.
const BLOCKS: &str = "blocking-pre-tool-use-hook";

/// What of a session says where its CLI may be put, beside where it was placed.
#[derive(Default)]
pub(super) struct Goes {
    /// Whether it carries on a copy of a conversation that is kept here.
    pub carries: bool,
    /// Where the session it is a fork of runs.
    pub follows: Option<Place>,
}

/// Whether a session placed so is opened again with its CLI here, now that its driver refused it
/// on the machine of the work: only where that was left to its owner.
pub(super) fn is_unserved(composer: &Composer, at: &Spot, why: &Failure) -> bool {
    let asked = at.harness.as_ref();
    composer.runs.whither == Whither::There
        && asked.is_none_or(|one| one.kind == HarnessAt::Auto)
        && why.kind == ErrorKind::UnsupportedOperation.as_str()
}

/// Which of its two machines the CLI of a session runs on.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(super) enum Ran {
    /// That of the work.
    There,
    /// This one.
    Here,
}

impl Ran {
    fn of(place: Place) -> Self {
        match place {
            Place::There => Self::There,
            _ => Self::Here,
        }
    }

    /// As the record of a session says it.
    pub fn as_str(self) -> &'static str {
        match self {
            Self::There => "env",
            Self::Here => "local",
        }
    }
}

/// Which of its two machines the CLI was put on, where that was left to its owner.
pub(super) fn ran(composer: &Composer) -> Option<Ran> {
    composer.is_left().then_some(Ran::of(composer.place))
}

/// Whether a permission that holds something elsewhere holds nothing where the work is all of its
/// machine.
fn is_everywhere(permission: &Permission, workdir: &str) -> bool {
    fence::rooted(workdir) && !fence::holds(permission, Some(workdir))
}

/// Refuses the hooks that are hung by now where they would gate the tools of a CLI that is on the
/// machine of its work.
pub(super) fn gates(plan: &Plan, talk: &Talk, composer: &Composer) -> Result<(), Failure> {
    if composer.place != Place::There {
        return Ok(());
    }
    let able = plan.capabilities();
    let hung = hooks::hung(&talk.opening.hooks, &able);
    placing::ungated(&hung, able.contains(BLOCKS))
        .map_err(|why| placing::refused(&plan.harness, &composer.placement, why))
}

/// The skills a session is opened with, as its driver is told of them.
pub(super) fn given(opening: &Opening) -> Vec<GivenSkill> {
    let skills = opening.skills.iter().map(|one| GivenSkill {
        name: one.name.clone(),
        at: said(&one.at),
    });
    skills.collect()
}

/// What the driver of a route says its harness is, without which nothing is started for it.
pub(super) async fn described(who: &Who, plan: &Plan) -> Result<Profile, Failure> {
    who.profile(plan).await.ok_or_else(|| {
        let harness = &plan.harness;
        let why = format!("The driver of {harness} did not say what its harness is.");
        Failure::new(ErrorKind::HarnessDropped.as_str(), why)
    })
}

impl Seat {
    /// Composes what is started for a session that is placed `at` somewhere.
    pub(super) async fn lands(
        &self,
        talk: &Talk,
        (agent, permission): (&Agent, &Permission),
        at: &Spot,
        (goes, unserved): (&Goes, bool),
    ) -> Result<Arc<Composer>, Failure> {
        let (who, plan) = (&talk.who, &self.plan);
        let harnesses = &who.harnesses;
        let profile = Arc::new(described(who, plan).await?);
        let is_added = plan.command.is_some();
        let command = plan.command.as_ref().and_then(|one| one.first());
        let program = command.unwrap_or(&profile.name).clone();

        let able = plan.capabilities();
        let hung = hooks::hung(&talk.opening.hooks, &able);
        let is_confined = !holds_nothing(&rules(permission)?, permission.network);
        let asks = Asks {
            harness: &plan.harness,
            program: &program,
            profile: &profile,
            placement: at,
            is_held: is_confined && !is_everywhere(permission, &at.workdir),
            is_confined,
            online: permission.network,
            hung: &hung,
            blocks: able.contains(BLOCKS),
            carries: goes.carries,
            follows: goes.follows,
            stays: agent
                .memory_dir
                .as_ref()
                .map(|_| "scopes its own memory to this machine's run directory"),
            unserved,
        };
        let put = match plan.needs_environment() {
            true => {
                asks.lands(&harnesses.machines, harnesses.controller())
                    .await?
            }
            false => placing::Put::nowhere(at),
        };

        let ran = seat::ran_at(at, Some(Ran::of(put.place)));
        let sessions = talk.sessions();
        let homes = harnesses.homes(plan, Some(&profile), sessions, (at, &ran));
        let is_kept = !is_added && homes.is_none();
        let kept = kept(sessions).filter(|_| is_kept);

        let settings = read(&harnesses.places.settings_toml());
        let sandbox = who
            .pinned()?
            .unwrap_or_else(|| chosen(&settings))
            .to_owned();
        let places = harnesses.places.clone();
        let harness = plan.harness.clone();
        let (account, permission) = (agent.account.clone(), permission.clone());
        let skills = talk.opening.skills.clone();
        let kept = kept.map(|one| one.join(&harness));
        let memory = agent
            .memory_dir
            .as_deref()
            .map(|one| Path::new(one).to_owned());
        let answers = harnesses.answers().await;
        let (placement, machines) = (at.clone(), harnesses.machines.clone());
        // It makes the session's own directories, and looks at what is there.
        let composed = tokio::task::spawn_blocking(move || {
            Composer::new(Opened {
                places: &places,
                settings: &settings,
                profile,
                harness,
                program,
                is_added,
                account,
                placement,
                permission,
                skills,
                kept,
                memory,
                sandbox,
                put,
                answers,
                machine: Machine::known(),
                machines,
            })
        });
        let composed = composed.await.map_err(|why| Failure::unanswered(&why))??;
        Ok(Arc::new(composed))
    }
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;

    /// A machine is asked whether it can hold a CLI just where its programs would
    /// be refused if it cannot.
    #[test]
    fn a_permission_holds_a_cli_where_it_holds_its_programs() {
        let is_held = |granular: &[(&str, &str)], workdir: &str| {
            let granular = granular.iter();
            let granular = granular.map(|one| json!({"path": one.0, "access": one.1}));
            let granular: Vec<_> = granular.collect();
            let said = json!({
                "preset": "workspace-write", "network": true, "granular": granular,
            });
            let said: Permission = serde_json::from_value(said).unwrap();
            let is_confined = !holds_nothing(&rules(&said).unwrap(), said.network);
            is_confined && !is_everywhere(&said, workdir)
        };
        let ssh = ("~/.ssh", "none");
        for (granular, workdir, held) in [
            (&[][..], "/work", true),
            (&[], "/", false),
            (&[ssh], "/", true),
            (&[("/", "write")], "/work", false),
            (&[ssh, ("/", "write")], "/work", false),
            (&[("/", "write"), ssh], "/work", true),
        ] {
            assert_eq!(is_held(granular, workdir), held, "{granular:?} {workdir}");
        }
    }
}
