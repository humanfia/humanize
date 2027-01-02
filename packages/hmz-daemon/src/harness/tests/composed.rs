//! What composes the programs of a test's session: the machine it is on, and the session.

use std::fs;
use std::path::PathBuf;
use std::sync::Arc;

use serde_json::{Value, json};

use crate::harness::composing::Place;
use crate::harness::composing::fence::Machine;
use crate::harness::composing::session::{Composer, Opened};
use crate::harness::placing::{Found, Put};
use crate::places::Places;
use crate::seam::spot::Spot;
use crate::wire::harness::{Permission, Profile};

/// The directories of a machine of its own, away from those every fence lets be written.
pub(in crate::harness) struct World {
    at: tempfile::TempDir,
    pub places: Places,
    pub settings: Value,
    pub profile: Profile,
}

impl World {
    /// One whose harness says this of itself besides.
    pub fn new(also: Value) -> Self {
        let under = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../target");
        fs::create_dir_all(&under).unwrap();
        let under = under.canonicalize().unwrap();
        let at = tempfile::Builder::new().prefix("w-").tempdir_in(under);
        let at = at.unwrap();
        for one in ["work", "home/.x", "data/hmz/providers/x"] {
            fs::create_dir_all(at.path().join(one)).unwrap();
        }
        let mut said = json!({
            "name": "x", "aliases": ["x"], "home_var": "X_HOME", "home_dir": ".x", "logs": [],
            "efforts": [],
        });
        let also = also.as_object().unwrap().clone();
        said.as_object_mut().unwrap().extend(also);
        Self {
            places: Places::under(at.path()),
            settings: Value::Null,
            profile: serde_json::from_value(said).unwrap(),
            at,
        }
    }

    /// Has the settings declare where a CLI added as this harness keeps its state.
    pub fn declares(&self, state: &[&str]) {
        let at = self.places.settings_toml();
        fs::create_dir_all(at.parent().unwrap()).unwrap();
        fs::write(
            at,
            format!("[clis.x]\ncommand = [\"x\"]\nstate = {state:?}\n"),
        )
        .unwrap();
    }

    /// A path of it.
    pub fn at(&self, name: &str) -> String {
        self.at.path().join(name).to_str().unwrap().to_owned()
    }

    /// What composes for a session that works in `work`, held to a permission.
    pub fn composes(&self, permission: Value, changes: impl FnOnce(&mut Opened)) -> Arc<Composer> {
        let permission: Permission = serde_json::from_value(permission).unwrap();
        let own = json!({
            "kind": "auto", "env_vars": {"HOME": self.at("home"), "X_HOME": null},
        });
        let placed = json!({
            "driver": "local", "provider": "", "workdir": self.at("work"), "anchor": null,
            "harness": own,
        });
        let mut opened = Opened {
            places: &self.places,
            settings: &self.settings,
            profile: Arc::new(self.profile.clone()),
            harness: "x".to_owned(),
            program: "x".to_owned(),
            is_added: false,
            account: None,
            placement: serde_json::from_value(placed.clone()).unwrap(),
            permission,
            skills: Vec::new(),
            kept: None,
            memory: None,
            sandbox: "auto".to_owned(),
            put: Put::nowhere(&serde_json::from_value(placed).unwrap()),
            answers: true,
            machine: Machine::known(),
            machines: Arc::default(),
        };
        changes(&mut opened);
        Arc::new(Composer::new(opened).unwrap())
    }
}

/// Everything, everywhere.
pub(in crate::harness) fn free() -> Value {
    json!({"preset": "danger-full-access", "network": true})
}

/// Has the session work on another machine, with its CLI `place`d there or here.
pub(in crate::harness) fn elsewhere(opened: &mut Opened, target: &str, place: Place) {
    let workdir = opened.placement.workdir.clone();
    let placed = json!({
        "driver": "ssh", "provider": "lab", "workdir": workdir,
        "anchor": {"target": target, "workspace": workdir}, "harness": {"kind": "auto"},
    });
    opened.placement = serde_json::from_value::<Spot>(placed).unwrap();
    opened.put.place = place;
    opened.put.is_left = true;
    opened.put.far.target = target.to_owned();
    opened.put.far.workspace = Some(workdir);
    opened.put.found = (place == Place::There).then(|| Found {
        home: "/home/there".to_owned(),
        moved: String::new(),
    });
}
