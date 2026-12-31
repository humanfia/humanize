//! What one session's programs and homes are composed by, for as long as it is placed so.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use serde_json::Value;

use super::account::{environment, projects};
use super::fence::{Fence, Machine, rules};
use super::guard::Guard;
use super::install::{Installed, Own, found};
use super::paths::{entries, is_there, made, real};
use super::rooms::Lodging;
use super::wrapping::{Beside, Wrapped};
use super::{Environment, Held, Made, Place};
use crate::accounts::profile::directory;
use crate::envs::paths;
use crate::harness::fence::{holds, runtime};
use crate::harness::placing::{Machines, Put};
use crate::harness::programs::OURS;
use crate::harness::site::Site;
use crate::places::Places;
use crate::seam::reach::Controller;
use crate::wire::Fault;
use crate::wire::harness::{
    Access, Account, ErrorKind, GivenSkill, Needs, Permission, Placement, Profile, Runs, Whither,
};

/// What a name ends with that is a file's, which is not to be made as a directory.
const FILES: [&str; 20] = [
    "json", "jsonc", "json5", "jsonl", "toml", "yaml", "yml", "ini", "cfg", "conf", "env", "lock",
    "db", "sqlite", "sqlite3", "log", "txt", "md", "key", "pem",
];

/// What a session is opened with that its programs are composed by.
pub struct Opened<'a> {
    pub places: &'a Places,
    pub settings: &'a Value,
    pub profile: Arc<Profile>,
    /// What its CLI is called, and the command it is.
    pub harness: String,
    pub program: String,
    pub account: Option<Account>,
    pub placement: Placement,
    pub permission: Permission,
    pub skills: Vec<GivenSkill>,
    /// Where its conversations are kept with those of its run, where they are.
    pub kept: Option<PathBuf>,
    pub memory: Option<PathBuf>,
    /// What puts up a fence here.
    pub sandbox: String,
    pub put: Put,
    /// Whether what a program of this machine opens can be answered from elsewhere.
    pub answers: bool,
    pub machines: Arc<Machines>,
}

/// Where the settings have the CLI of a harness held by its own sandbox: `sandbox.native`.
pub fn is_native(settings: &Value, harness: &str) -> bool {
    let named = settings["sandbox"]["native"].as_array();
    named.is_some_and(|all| all.iter().any(|one| one == harness))
}

pub struct Composer {
    pub runs: Runs,
    pub profile: Arc<Profile>,
    pub account: Option<Account>,
    pub place: Place,
    pub sandbox: String,
    /// Its CLI's command.
    pub program: String,
    pub placement: Placement,
    pub rules: Vec<(String, Access)>,
    pub site: Site,
    /// The home of the user of the CLI's machine, where that is another and said it.
    pub there: Option<String>,
    permission: Permission,
    put: Put,
    accounts: PathBuf,
    at: PathBuf,
    skills: Vec<GivenSkill>,
    reads: Vec<PathBuf>,
    kept: Option<PathBuf>,
    memory: Option<PathBuf>,
    lodging: Lodging,
    anchor: Option<PathBuf>,
    machine: Machine,
    env: Environment,
    guard: Guard,
    machines: Arc<Machines>,
}

/// What one program of it is started with, before who holds it.
pub struct Wants<'a> {
    pub needs: &'a Needs,
    pub answered: &'a [(String, String)],
    /// The program that was found, for one that runs here.
    pub installed: Option<&'a Installed>,
    pub native: bool,
}

impl Composer {
    /// Makes the directories it has of its own. Waits for the machine's files.
    pub fn new(opened: Opened) -> Result<Self, Fault> {
        let Opened {
            places,
            settings,
            profile,
            harness,
            program,
            account,
            placement,
            permission,
            skills,
            kept,
            memory,
            sandbox,
            put,
            answers,
            machines,
        } = opened;
        let failed = |why: String| ErrorKind::HarnessUnrecoverable.fault(why);
        let site = Site::of(&placement, &put.far.target);
        let there = put.found.as_ref().map(|one| one.home.clone());
        let there = there.filter(|one| one.starts_with('/'));
        let (at, cwd) = match put.place {
            Place::Here if placement.anchor.is_none() => {
                (PathBuf::from(&placement.workdir), placement.workdir.clone())
            }
            // One whose CLI starts nothing works in no directory.
            Place::Here => (PathBuf::from("/"), "/".to_owned()),
            Place::Mirror => {
                let workspace = placement.anchor.as_ref();
                let workspace = workspace.and_then(|one| one.workspace.as_ref());
                let mirror = put.far.shadow.as_ref().or(workspace);
                let mirror = mirror.ok_or_else(|| {
                    let why = "There is no directory here to mirror the session's work in.";
                    failed(why.to_owned())
                })?;
                let within = Path::new(mirror).join(&site.within);
                // Drawn around the whole mirror, as the machine of the work has the workspace.
                (
                    PathBuf::from(mirror),
                    within.to_string_lossy().trim_end_matches('/').to_owned(),
                )
            }
            Place::There => (
                PathBuf::from(site.root(there.as_deref())),
                site.there(there.as_deref()),
            ),
            Place::Apart => (PathBuf::from(&site.named), site.at()),
        };

        let own = std::env::vars_os().filter_map(|(name, value)| {
            Some((name.into_string().ok()?, value.into_string().ok()?))
        });
        let own: Environment = own.filter(|one| !OURS.contains(&one.0.as_str())).collect();
        let placed = placement
            .harness
            .as_ref()
            .and_then(|one| one.env_vars.clone());
        let env = environment(own, &profile, account.as_ref(), &placed.unwrap_or_default());

        let machine = places
            .machine
            .canonicalize()
            .map_err(|why| failed(format!("{} is not there: {why}", places.machine.display())))?;
        if let Some(kept) = &kept {
            let made = std::fs::create_dir_all(kept);
            made.map_err(|why| failed(format!("{} cannot be made: {why}", kept.display())))?;
        }
        let lodging = Lodging::new(&machine, &skills)?;
        let rules = rules(&permission)?;
        let is_here = put.place.is_here();
        let native = put.place == Place::Here && is_native(settings, &harness);
        let text = |at: &Path| at.to_string_lossy().into_owned();
        let has_none = profile.home_dir.is_empty() && profile.home_var.is_empty();
        let home = match (put.place, &put.found) {
            _ if has_none => None,
            (Place::Here | Place::Mirror, _) => {
                let said = env.iter();
                let said = said.map(|(name, one)| (name.clone(), Some(one.clone())));
                // One that is not set is so for the CLI, whatever it is for this.
                let none = [("HOME", None), (&*profile.home_var, None)];
                let none = none.map(|(name, one)| (name.to_owned(), one));
                let said: BTreeMap<_, _> = none.into_iter().chain(said).collect();
                Some(text(&directory(&profile, &said)))
            }
            (Place::There, Some(found)) => {
                let moved = env.get(&profile.home_var).unwrap_or(&found.moved);
                let said = [
                    ("HOME".to_owned(), Some(found.home.clone())),
                    (profile.home_var.clone(), Some(moved.clone())),
                ];
                Some(text(&directory(&profile, &said.into_iter().collect())))
            }
            _ => None,
        };
        let runs = Runs {
            whither: match put.place {
                Place::Here | Place::Mirror => Whither::Here,
                Place::There => Whither::There,
                Place::Apart => Whither::Apart,
            },
            cwd,
            home,
            kept: kept.as_deref().map(text),
            given: is_here.then(|| text(&lodging.rooms.given)),
            unpacked: is_here.then(|| text(&lodging.rooms.unpacked)),
            skills: is_here.then(|| text(&lodging.skills)),
            answers: is_here && answers,
            fenced: !super::fence::holds_nothing(&rules, permission.network) && !native,
            native,
            tools: ["coganchor", "internal", "tools"]
                .map(str::to_owned)
                .to_vec(),
            hook: ["coganchor", "internal", "hook"]
                .map(str::to_owned)
                .to_vec(),
        };

        let rooms = &lodging.rooms;
        let mut own = vec![rooms.scratch.clone()];
        own.extend(rooms.given.parent().map(Path::to_owned));
        own.extend(kept.iter().chain(&memory).cloned());
        let theirs = account.as_ref().and_then(|one| one.directory.as_ref());
        own.extend(theirs.map(PathBuf::from));
        if put.place.is_here() && at.parent().is_some() {
            own.push(at.clone());
        }
        Ok(Self {
            guard: Guard::new(places, own),
            accounts: places.data.join("providers"),
            anchor: crate::coganchor::program::find(settings).ok(),
            machine: Machine::known(),
            reads: skills.iter().map(|one| real(one.at.as_ref())).collect(),
            skills,
            permission,
            kept,
            memory,
            sandbox,
            program,
            place: put.place,
            runs,
            profile,
            account,
            placement,
            rules,
            site,
            there,
            put,
            at,
            lodging,
            env,
            machines,
        })
    }

    fn held(&self) -> Held<'_> {
        Held {
            profile: &self.profile,
            account: self.account.as_ref(),
            accounts: &self.accounts,
            rules: &self.rules,
            online: self.permission.network,
            place: self.place,
            at: self.at.clone(),
            skills: &self.reads,
            kept: self.kept.clone(),
            memory: self.memory.clone(),
            rooms: &self.lodging.rooms,
            anchor: self.anchor.as_deref(),
            machine: &self.machine,
            env: &self.env,
        }
    }

    /// The environment that each of its programs begins with.
    pub fn env(&self) -> &Environment {
        &self.env
    }

    pub fn machine(&self) -> &Machine {
        &self.machine
    }

    /// Whether nothing of its permission holds anything, on any machine.
    pub fn is_free(&self) -> bool {
        self.held().is_free()
    }

    /// The way to the machine of its work.
    pub fn target(&self) -> &str {
        &self.put.far.target
    }

    /// Whether where its CLI runs was left to be decided here.
    pub fn is_left(&self) -> bool {
        self.put.is_left
    }

    /// Where the work is mirrored here, where it is.
    pub fn mirror(&self) -> Option<String> {
        let is_mirrored = self.place == Place::Mirror;
        is_mirrored.then(|| self.at.to_string_lossy().into_owned())
    }

    /// The way to the machine its CLI is on, where that is neither this nor the one of its work.
    pub fn harness(&self) -> Option<&str> {
        self.put.far.harness.as_deref()
    }

    /// Refuses where the machine of the work cannot hold it to its permission there.
    pub async fn is_held_there(
        &self,
        controller: Option<&Arc<dyn Controller>>,
    ) -> Result<(), Fault> {
        let at = &self.placement;
        let root = self.site.root(self.there.as_deref());
        // Of a directory that may only be `/`, it is held as of any other.
        let is_all = paths::normal(&root) == "/";
        let is_free = self.is_free() || is_all && !holds(&self.permission, Some("/"));
        if is_free || !matches!(self.place, Place::Mirror | Place::There) {
            return Ok(());
        }
        let named = runtime(&at.driver, &at.provider);
        let held = self
            .machines
            .holds(controller, &named, self.target(), self.permission.network);
        held.await.map_err(|why| {
            let kind = ErrorKind::ALL
                .into_iter()
                .find(|one| one.as_str() == why.kind);
            let kind = kind.copied().unwrap_or(ErrorKind::HarnessSandboxed);
            kind.fault(why.message)
        })
    }

    /// Its CLI, as it is found here with this `PATH`.
    pub fn cli(&self, path: Option<&str>) -> Option<Installed> {
        let is_here = self.place.is_here();
        is_here.then(|| found(&self.program, path)).flatten()
    }

    /// The skills it was opened with, by their names.
    pub fn skills(&self) -> impl Iterator<Item = (&str, &str)> {
        self.skills.iter().map(|one| (&*one.name, &*one.at))
    }

    /// The variables that move the CLI's own directories into those its account is projected to,
    /// on the machine of the work.
    pub fn projects(&self) -> Result<Vec<(String, String)>, Fault> {
        match &self.account {
            Some(one) if self.place == Place::There => projects(&self.profile, one),
            _ => Ok(Vec::new()),
        }
    }

    /// Refuses a path that is Humanize's own and not this session's, `also` being the homes that
    /// it has open.
    pub fn refuses(&self, what: &str, path: &str, also: &[PathBuf]) -> Result<(), Fault> {
        self.guard.refuses(what, Path::new(path), also)
    }

    /// The same of all that a program is to have beside its permission.
    pub fn judges(&self, wants: &Wants, also: &[PathBuf]) -> Result<(), Fault> {
        let needs = wants.needs;
        let read = needs.read.iter().flatten().map(|one| ("needs.read", one));
        let written = needs.write.iter().flatten();
        let written = written.map(|one| ("needs.write", one));
        let answered = wants.answered.iter().flat_map(|(from, to)| [from, to]);
        let answered = answered.map(|one| ("answered", one));
        for (what, path) in read.chain(written).chain(answered) {
            if !Path::new(path).is_absolute() || path.contains('\0') {
                let why = format!("{what}: {path:?} is no absolute path");
                return Err(ErrorKind::InvalidParams.fault(why));
            }
            self.refuses(what, path, also)?;
        }
        Ok(())
    }

    /// The fence a program of it is to be held to, or None for none. What it is to write that is
    /// not there is made first, as no fence lets be made what it was not put up around.
    pub fn draws(
        &self,
        own: &Own,
        wants: &Wants,
        path: Option<&str>,
    ) -> Result<Option<Fence>, Fault> {
        let cli = self.cli(path);
        let made = Made {
            own,
            cli: cli.as_ref(),
        };
        // What else a driver may have started is no program of the harness's, and is let read
        // nothing for being started.
        let is_own = |one: &&Installed| cli.as_ref().is_some_and(|cli| cli.is(one, own));
        let program = wants.installed.filter(is_own);
        let held = self.held();
        let settle = || held.settles(made, wants.needs, program, wants.native);
        let Some(fence) = settle()? else {
            return Ok(None);
        };
        if !self.place.is_here() {
            return Ok(Some(fence));
        }
        self.makes(own, &fence)?;
        // Drawn again, by what is there now.
        settle()
    }

    fn makes(&self, own: &Own, fence: &Fence) -> Result<(), Fault> {
        let written = fence.write.iter().map(String::as_str);
        let written = match fence.write.iter().any(|one| one == "/") {
            true => None,
            false => Some(entries(written)),
        };
        let is_directory = |one: &Path| {
            let after = one.extension().and_then(|one| one.to_str());
            let is_hidden = one.file_name().is_some_and(|name| {
                let name = name.to_string_lossy();
                FILES.iter().any(|end| name == format!(".{end}"))
            });
            !is_hidden && !after.is_some_and(|after| FILES.contains(&after))
        };
        let home = self.runs.home.iter().map(PathBuf::from);
        let state: Vec<_> = own.state.iter().cloned().chain(home).collect();
        for one in state
            .iter()
            .filter(|one| !is_there(one) && is_directory(one))
        {
            // One that cannot be is not let be written, as it is not there.
            let _ = made(one, written.as_ref());
        }
        for one in fence.keep.iter().map(Path::new) {
            let is_store = own.programs.iter().any(|store| store == one);
            if is_store && !is_there(one) {
                // Left to be made by the CLI, it could be made of anything.
                made(one, written.as_ref()).map_err(|why| {
                    let why = format!("{} cannot be made: {why}", one.display());
                    ErrorKind::HarnessSandboxed.fault(why)
                })?;
            }
        }
        Ok(())
    }

    /// What the controller is told of a program.
    pub fn wraps(
        &self,
        own: &Own,
        wants: &Wants,
        fence: Option<Fence>,
        (home, cwd): (Option<Value>, &str),
    ) -> Result<Wrapped, Fault> {
        let made = Made { own, cli: None };
        let beside = Beside {
            fence,
            answered: wants.answered,
            home,
            cwd,
        };
        self.held()
            .wraps(beside, &self.put.far, made, &self.sandbox)
    }

    /// A path of the machine its CLI is on, as said by one from the directory it works in.
    pub fn from_there(&self, path: &str) -> String {
        paths::normal(&paths::join(&self.runs.cwd, path))
    }

    /// A directory of that machine by the name that whoever starts a program in it is to be told:
    /// here itself, or in the workspace as the machine of the work has it.
    pub fn starts_in(&self, cwd: &str) -> Result<String, Fault> {
        if self.place == Place::Here {
            return Ok(cwd.to_owned());
        }
        let root = match self.place {
            Place::Mirror => self.at.to_string_lossy().into_owned(),
            _ => self.site.root(self.there.as_deref()),
        };
        let within = [&root, &self.site.named]
            .into_iter()
            .find_map(|root| paths::relative(cwd, &paths::normal(root)));
        let within = within.ok_or_else(|| {
            let why = format!("{cwd} is not in the workspace of the session");
            ErrorKind::InvalidParams.fault(why)
        })?;
        Ok(paths::join(&self.site.named, &within))
    }

    /// The fence of the session itself, as what of it may be read here is judged by. None where
    /// nothing holds it to anything here.
    pub fn sees(&self, own: &Own) -> Result<Option<Fence>, Fault> {
        if self.is_free() || !self.place.is_here() {
            return Ok(None);
        }
        let made = Made { own, cli: None };
        Ok(Some(self.held().draws(made)?.fence))
    }
}

/// Whether a fence lets a path be read that a file was opened by, `None` holding nothing: `real`
/// is where that led.
pub fn reads(fence: Option<&Fence>, at: &Path) -> bool {
    let Some(fence) = fence else {
        return true;
    };
    let leads = |all: &[String]| -> Vec<String> {
        let all = all.iter().map(|one| real(Path::new(one)));
        all.map(|one| one.to_string_lossy().into_owned()).collect()
    };
    let led = Fence {
        read: leads(&fence.read),
        write: leads(&fence.write),
        keep: leads(&fence.keep),
        deny: leads(&fence.deny),
        ..Fence::default()
    };
    at.to_str().is_some_and(|at| led.level(at) != Access::None)
}
