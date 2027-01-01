//! Where a session works and how that is reached: what of it a harness driver is told, and what it
//! is not.

use std::collections::BTreeMap;

use crate::wire::harness::{HarnessAt, PlacedHarness, Placement};

/// The env driver of this machine.
const HERE: &str = "local";
/// What a machine with no name of its own is told as, where its env driver is called `local` too.
const ELSEWHERE: &str = "elsewhere";

/// Where a session works, as the machine of it resolved it.
#[derive(Debug, Clone, PartialEq, Eq)]
#[cfg_attr(test, derive(serde::Deserialize))]
#[cfg_attr(test, serde(deny_unknown_fields))]
pub struct Spot {
    /// The env driver's id.
    pub driver: String,
    /// Which of its machines, or "".
    pub provider: String,
    /// Absolute, or `~` or `~/...` on that machine.
    pub workdir: String,
    /// How that machine is reached, None for this one.
    pub anchor: Option<Anchor>,
    /// The environment role of the flow.
    pub env: Option<String>,
    pub harness: Option<Runtime>,
    /// Whether the machine's runtime declares that it cannot fence; None, it declares nothing.
    pub unfenced: Option<bool>,
    /// With `uid`, the machine's identity across routes.
    pub machine_id: Option<String>,
    pub uid: Option<u64>,
}

/// What coganchor is given of a machine. It has one of `workspace` and `remote_path`, never both.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
#[cfg_attr(test, derive(serde::Deserialize))]
#[cfg_attr(test, serde(deny_unknown_fields, default))]
pub struct Anchor {
    /// A coganchor target.
    pub target: String,
    /// The directory there, mirrored here.
    pub workspace: Option<String>,
    /// The directory there, where its home is not known.
    pub remote_path: Option<String>,
    /// Where the mirror is kept here.
    pub shadow: Option<String>,
    /// Directories put ahead of the target's PATH for a CLI that runs there.
    pub target_paths: Option<Vec<String>>,
}

/// Where the harness of a session was asked to run.
#[derive(Debug, Clone, PartialEq, Eq)]
#[cfg_attr(test, derive(serde::Deserialize))]
#[cfg_attr(test, serde(deny_unknown_fields))]
pub struct Runtime {
    pub kind: HarnessAt,
    pub on: Option<Box<Spot>>,
    /// Set in the CLI's environment; None unsets.
    pub env_vars: Option<BTreeMap<String, Option<String>>>,
}

impl Spot {
    /// A directory of this machine.
    pub fn here(workdir: impl Into<String>) -> Self {
        Self {
            driver: HERE.to_owned(),
            provider: String::new(),
            workdir: workdir.into(),
            anchor: None,
            env: None,
            harness: None,
            unfenced: None,
            machine_id: None,
            uid: None,
        }
    }

    /// What a harness driver is told of it: nothing of how its machine is reached, and a machine
    /// that an env driver brought and that is this one as this one, which is all that tells the
    /// two apart: one that is elsewhere has a name, also where it is reached by a package of
    /// somebody's that is called as this one's env driver is.
    pub fn told(&self) -> Placement {
        let (driver, provider) = match self.anchor {
            Some(_) if self.driver == HERE && self.provider.is_empty() => {
                (self.driver.clone(), ELSEWHERE.to_owned())
            }
            Some(_) => (self.driver.clone(), self.provider.clone()),
            None => (HERE.to_owned(), String::new()),
        };
        Placement {
            driver,
            provider,
            workdir: self.workdir.clone(),
            env: self.env.clone(),
            harness: self.harness.as_ref().map(|one| PlacedHarness {
                kind: one.kind,
                on: one.on.as_ref().map(|on| Box::new(on.told())),
                env_vars: one.env_vars.clone(),
            }),
            unfenced: self.unfenced,
            machine_id: self.machine_id.clone(),
            uid: self.uid,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A machine that an env driver brought and that is this one is told as this one, as nothing
    /// else tells it from one that is elsewhere; and one that is elsewhere as it is called.
    #[test]
    fn a_driver_is_told_whether_a_machine_is_this_one() {
        let sandbox = |anchor| Spot {
            driver: "bwrap".into(),
            provider: "one".into(),
            anchor,
            machine_id: Some("m".into()),
            uid: Some(1),
            ..Spot::here("/work")
        };
        let told = sandbox(None).told();
        assert_eq!((&*told.driver, &*told.provider), ("local", ""));
        assert_eq!(
            told,
            Spot {
                machine_id: Some("m".into()),
                uid: Some(1),
                ..Spot::here("/work")
            }
            .told()
        );

        let on = |one: Spot| Runtime {
            kind: HarnessAt::Env,
            on: Some(Box::new(one)),
            env_vars: None,
        };
        let mut far = sandbox(Some(Anchor {
            target: "ssh://box".into(),
            shadow: Some("/mirror".into()),
            ..Anchor::default()
        }));
        far.harness = Some(on(far.clone()));
        let told = far.told();
        assert_eq!((&*told.driver, &*told.provider), ("bwrap", "one"));
        let said = serde_json::to_string(&told).unwrap();
        for unsaid in ["ssh://box", "/mirror", "anchor"] {
            assert!(!said.contains(unsaid), "{said}");
        }

        // By a package that is called as the env driver of this one is.
        far.driver = "local".into();
        for (provider, named) in [("", "elsewhere"), ("box", "box")] {
            far.provider = provider.into();
            let told = far.told();
            assert_eq!((&*told.driver, &*told.provider), ("local", named));
        }
    }
}
