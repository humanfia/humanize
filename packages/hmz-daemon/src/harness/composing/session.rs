//! What one session's programs and homes are composed by, for as long as it is placed so.

use std::borrow::Cow;
use std::collections::BTreeMap;
use std::fs::File;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};

use serde_json::Value;

use super::account::{environment, projects};
use super::fence::{self, Fence, Machine, rules};
use super::grants::straight;
use super::guard::Guard;
use super::install::{Installed, Own, found, placed};
use super::judged::{Judged, Levels};
use super::paths::{entries, is_of_processes, is_there, judged, led, made, reached, said};
use super::rooms::Lodging;
use super::serving::{Served, served};
use super::wrapping::{Beside, Wrapped};
use super::{Environment, Held, Made, Place};
use crate::accounts::profile::{credentials, directory};
use crate::coganchor::fence as anchor;
use crate::envs::paths;
use crate::harness::added;
use crate::harness::fence::{holds, runtime};
use crate::harness::placing::{Machines, Put};
use crate::harness::programs::OURS;
use crate::harness::site::Site;
use crate::lifecycle::logs;
use crate::places::{Places, rooted};
use crate::seam::agent::Skill;
use crate::seam::reach::Controller;
use crate::seam::spot::Spot;
use crate::store::settings::read;
use crate::wire::Fault;
use crate::wire::harness::{
    Access, Account, ErrorKind, Holder, HolderKind, Needs, Permission, Profile, Runs, Whither,
};

/// Where the system says what each of its processes is.
const PROCESSES: &str = "/proc";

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
    /// Whether that is one that a person added under that name.
    pub is_added: bool,
    pub account: Option<Account>,
    pub placement: Spot,
    pub permission: Permission,
    pub skills: Vec<Skill>,
    /// Where its conversations are kept with those of its run, where they are.
    pub kept: Option<PathBuf>,
    pub memory: Option<PathBuf>,
    /// What puts up a fence here.
    pub sandbox: String,
    pub put: Put,
    /// Whether what a program of this machine opens can be answered from elsewhere.
    pub answers: bool,
    /// This machine, as a fence is drawn by it.
    pub machine: Machine,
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
    /// What that is called in the settings, where a person added it.
    added: Option<String>,
    pub placement: Spot,
    pub rules: Vec<(String, Access)>,
    pub site: Site,
    /// The home of the user of the machine of the work, where its CLI runs there and it said it.
    pub there: Option<String>,
    permission: Permission,
    put: Put,
    places: Places,
    accounts: PathBuf,
    at: PathBuf,
    skills: Vec<Skill>,
    reads: Vec<PathBuf>,
    kept: Option<PathBuf>,
    memory: Option<PathBuf>,
    lodging: Lodging,
    anchor: Option<PathBuf>,
    machine: Machine,
    env: Environment,
    /// The same by its account alone, whatever its placement says: what the hosts it may reach are
    /// named by.
    signed: Environment,
    placed: BTreeMap<String, Option<String>>,
    guard: Guard,
    machines: Arc<Machines>,
    /// Whether what its fence takes away was said.
    is_warned: AtomicBool,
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
            machine,
            machines,
        } = opened;
        let failed = |why: String| ErrorKind::HarnessUnrecoverable.fault(why);
        let site = Site::of(&placement, &put.far.target);
        let of_work = put.found.as_ref().filter(|_| put.place == Place::There);
        let there = of_work.map(|one| one.home.clone());
        let there = there.filter(|one| one.starts_with('/'));
        let (at, cwd) = match put.place {
            Place::Here if placement.anchor.is_none() => {
                (PathBuf::from(&placement.workdir), placement.workdir.clone())
            }
            // One that starts nothing here opens no directory, and says where its work is.
            Place::Here => {
                let workdir = Some(&placement.workdir).filter(|one| one.starts_with('/'));
                let workdir = workdir.cloned();
                (
                    PathBuf::from("/"),
                    workdir.unwrap_or_else(|| "/".to_owned()),
                )
            }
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
        let placed = placed.unwrap_or_default();
        // Where its home is on another machine is not what it is on this one.
        let moved = match placed.get(&profile.home_var) {
            Some(said) => Some(said.clone().unwrap_or_default()),
            None => {
                let given = account.as_ref().and_then(|one| one.env.as_ref());
                given.and_then(|given| given.get(&profile.home_var).cloned())
            }
        };
        let signed = environment(own.clone(), &profile, account.as_ref(), &BTreeMap::new());
        let env = environment(own, &profile, account.as_ref(), &placed);

        let own_machine = places
            .machine
            .canonicalize()
            .map_err(|why| failed(format!("{} is not there: {why}", places.machine.display())))?;
        if let Some(kept) = &kept {
            let made = std::fs::create_dir_all(kept);
            made.map_err(|why| failed(format!("{} cannot be made: {why}", kept.display())))?;
        }
        let lodging = Lodging::new(&own_machine, &skills)?;
        let rules = rules(&permission)?;
        let is_here = put.place.is_here();
        let native = put.place == Place::Here && is_native(settings, &harness);
        let text = |at: &Path| at.to_string_lossy().into_owned();
        let has_none = profile.home_dir.is_empty() && profile.home_var.is_empty();
        // The CLI's own on another machine, as that machine and what the CLI is given say.
        let found = put.found.as_ref().filter(|_| !has_none).map(|found| {
            // A third machine gives its own environment to what runs there, and none of this one's.
            let moved = moved.as_ref().filter(|_| put.place == Place::There);
            let moved = moved.unwrap_or(&found.moved);
            let said = [
                ("HOME".to_owned(), Some(found.home.clone())),
                (profile.home_var.clone(), Some(moved.clone())),
            ];
            text(&directory(&profile, &said.into_iter().collect()))
        });
        let home = match put.place {
            _ if has_none => None,
            Place::Here | Place::Mirror => {
                let said = env.iter();
                let said = said.map(|(name, one)| (name.clone(), Some(one.clone())));
                // One that is not set is so for the CLI, whatever it is for this.
                let none = [("HOME", None), (&*profile.home_var, None)];
                let none = none.map(|(name, one)| (name.to_owned(), one));
                let said: BTreeMap<_, _> = none.into_iter().chain(said).collect();
                Some(text(&directory(&profile, &said)))
            }
            Place::There | Place::Apart => found,
        };
        // Where its run keeps none of them, a CLI of this machine has them in its own home, and its
        // driver goes on from there. One named by a path that is not whole is where each process of
        // the CLI starts, which is said of nowhere.
        let logs = profile.sessions.iter().flatten().chain(&profile.logs);
        let is_kept = is_here && logs.count() > 0;
        let theirs = home
            .clone()
            .filter(|at| is_kept && Path::new(at).is_absolute());
        let runs = Runs {
            whither: match put.place {
                Place::Here | Place::Mirror => Whither::Here,
                Place::There => Whither::There,
                Place::Apart => Whither::Apart,
            },
            cwd,
            home,
            kept: kept.as_deref().map(text).or(theirs),
            given: is_here.then(|| text(&lodging.rooms.given)),
            unpacked: is_here.then(|| text(&lodging.rooms.unpacked)),
            skills: is_here.then(|| text(&lodging.skills)),
            answers: is_here && answers,
            fenced: !fence::holds_nothing(&rules, permission.network) && !native,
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
            places: places.clone(),
            accounts: places.data.join("providers"),
            anchor: crate::coganchor::program::find(settings).ok(),
            machine,
            // As they are named: a link in the way of one is whoever puts the fence up's to judge.
            reads: skills.iter().map(|one| one.at.clone()).collect(),
            skills,
            permission,
            kept,
            memory,
            sandbox,
            program,
            added: is_added.then_some(harness),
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
            signed,
            placed,
            machines,
            is_warned: AtomicBool::new(false),
        })
    }

    /// Where its run keeps its conversations, where it does.
    pub fn kept(&self) -> Option<&Path> {
        self.kept.as_deref()
    }

    fn held(&self) -> Held<'_> {
        Held {
            profile: &self.profile,
            account: self.account.as_ref(),
            places: &self.places,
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
            signed: &self.signed,
            placed: &self.placed,
        }
    }

    /// The directories it has of its own.
    #[cfg(test)]
    pub fn rooms(&self) -> &super::Rooms {
        &self.lodging.rooms
    }

    /// The temporary directory of all that is run for the session.
    pub fn scratch(&self) -> &Path {
        &self.lodging.rooms.scratch
    }

    /// The environment that each of its programs begins with.
    pub fn env(&self) -> &Environment {
        &self.env
    }

    /// Where a person who added its CLI declares that it keeps its state, as the settings say it
    /// now: what they take out of it is closed to the next program. Waits for the machine's files.
    pub fn declared(&self) -> Result<Vec<PathBuf>, Fault> {
        let Some(name) = &self.added else {
            return Ok(Vec::new());
        };
        let all = added::state(&read(&self.places.settings_toml()), name);
        let at = |one: &String| {
            let Some(from) = one.strip_prefix('~') else {
                return Path::new(one).is_absolute().then(|| one.clone());
            };
            let (user, rest) = from.split_once('/').unwrap_or((from, ""));
            if user.is_empty() {
                // Of this one, whose home a fence is drawn by.
                return Some(one.clone());
            }
            let home = rooted(crate::users::named(user)?.home);
            Some(home.join(rest.trim_start_matches('/')).to_str()?.to_owned())
        };
        let mut found = Vec::new();
        for one in &all {
            match at(one) {
                Some(at) => found.push(at),
                // In none that a fence could let be written.
                None => logs(format!("clis.{name}: {one:?} in state names no directory")),
            }
        }
        placed(&found, &self.machine)
    }

    pub fn machine(&self) -> &Machine {
        &self.machine
    }

    /// Where its CLI keeps its state on a machine that is neither this one nor that of the work, by
    /// the directories its driver says and where its own home is there. None elsewhere.
    pub fn state_apart(&self, all: &[String]) -> Result<Option<Vec<PathBuf>>, Fault> {
        if self.place != Place::Apart {
            return Ok(None);
        }
        let home = self.put.found.as_ref().map(|one| Path::new(&one.home));
        let Some(home) = home.filter(|one| one.is_absolute()) else {
            let machine = self.harness().unwrap_or_default();
            let why = format!("{machine} did not say where the home of its user is");
            return Err(ErrorKind::HarnessUnrecoverable.fault(why));
        };
        let own = self.runs.home.iter().map(PathBuf::from);
        let all = all.iter().map(|one| said(one, home)).chain(own);
        let mut found = Vec::new();
        for one in all.filter(|one| one.is_absolute()) {
            if !found.contains(&one) {
                found.push(one);
            }
        }
        Ok(Some(found))
    }

    /// Whether nothing of its permission holds anything, on any machine.
    pub fn is_free(&self) -> bool {
        self.held().is_free()
    }

    /// What holds a session that starts no program for a fence to be put up around.
    pub fn holder_of_none(&self) -> Holder {
        let is_open = fence::holds_nothing(&self.rules, self.permission.network);
        Holder {
            kind: match is_open {
                true => HolderKind::None,
                false => HolderKind::Native,
            },
            backend: None,
            there: None,
            limitations: Vec::new(),
        }
    }

    /// Refuses to start or to make anything for a CLI that was to start nothing here, as its work
    /// is on another machine: no directory of this one is any that its permission speaks of.
    pub fn starts(&self) -> Result<(), Fault> {
        if self.place != Place::Here || self.placement.anchor.is_none() || self.is_free() {
            return Ok(());
        }
        let why = format!(
            "{} was to start nothing on this machine for work on another: nothing here would hold \
             it to its permission",
            self.profile.name
        );
        Err(ErrorKind::HarnessSandboxed.fault(why))
    }

    /// Takes away the directories it has of its own, now that nothing of the session runs.
    pub async fn leaves(&self) {
        self.lodging.leaves().await;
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

    /// Whether what its fence takes away was said.
    pub fn is_warned(&self) -> bool {
        self.is_warned.load(Ordering::Relaxed)
    }

    /// Whether what its fence takes away is still to be said: true once.
    pub fn warns(&self) -> bool {
        !self.is_warned.swap(true, Ordering::Relaxed)
    }

    /// Whether the machine of the work holds anything of it to its permission.
    pub fn is_fenced_there(&self) -> bool {
        // Of a directory that may only be `/`, it is held as of any other.
        let is_all = paths::normal(&self.site.root(self.there.as_deref())) == "/";
        let is_free = self.is_free() || is_all && !holds(&self.permission, Some("/"));
        !is_free && matches!(self.place, Place::Mirror | Place::There)
    }

    /// The fence that the machine of the work is to put up, which draws it on its own paths.
    pub fn fence_there(&self) -> anchor::Fence {
        fence::there(&self.rules, self.permission.network)
    }

    /// Refuses where the machine of the work cannot hold it to its permission there.
    pub async fn is_held_there(
        &self,
        controller: Option<&Arc<dyn Controller>>,
    ) -> Result<(), Fault> {
        let at = &self.placement;
        if !self.is_fenced_there() {
            return Ok(());
        }
        let named = runtime(&at.driver, &at.provider);
        let held = self
            .machines
            .holds(controller, &named, self.target(), self.permission.network);
        held.await.map_err(|why| {
            let kind = ErrorKind::ALL.iter().find(|one| one.as_str() == why.kind);
            let kind = kind.copied().unwrap_or(ErrorKind::HarnessSandboxed);
            kind.fault(why.message)
        })
    }

    /// Its CLI, as it is found here with this `PATH`. For one on the machine of its work too, which
    /// may have it where this one does: held there to reading all that it is made of here.
    pub fn cli(&self, path: Option<&str>) -> Option<Installed> {
        let is_fenced = self.place != Place::Apart;
        is_fenced.then(|| found(&self.program, path)).flatten()
    }

    /// The skills it was opened with, by their names.
    pub fn skills(&self) -> impl Iterator<Item = (&str, Cow<'_, str>)> {
        let all = self.skills.iter();
        all.map(|one| (&*one.name, one.at.to_string_lossy()))
    }

    /// The variables that move the CLI's own directories into those its account is projected to,
    /// on the machine of the work.
    pub fn projects(&self) -> Result<Vec<(String, String)>, Fault> {
        match &self.account {
            Some(one) if self.place == Place::There => {
                straight(one, &self.profile, Some(&self.accounts))?;
                projects(&self.profile, one)
            }
            _ => Ok(Vec::new()),
        }
    }

    /// Refuses a path that is Humanize's own and not this session's, `also` being the homes that
    /// it has open.
    pub fn refuses(&self, what: &str, path: &str, also: &[PathBuf]) -> Result<(), Fault> {
        self.guard.refuses(what, Path::new(path), also)
    }

    /// Refuses a file that was opened where it is one of Humanize's own, under whatever name.
    pub fn refuses_opened(&self, what: &str, file: &File, at: &Path) -> Result<(), Fault> {
        self.guard.refuses_opened(what, file, at)
    }

    /// Refuses a skill that by now leads out of the flow, or the repository, it was found in, or to
    /// what Humanize keeps besides those: each was looked at once, as its epic began, and may be
    /// where a session writes.
    fn led(&self, one: &Skill) -> Result<(), Fault> {
        let root = judged(&one.root);
        if leads_out(one) {
            let why = format!("the skill {} leads out of {}", one.name, one.root.display());
            return Err(ErrorKind::HarnessSandboxed.fault(why));
        }
        // What of Humanize's own a flow or a repository is kept in, that one alone being its own.
        let places = &self.places;
        let brought = [
            places.machine.join("skills"),
            places.machine.join("pinned"),
            places.cache.join("archives"),
            places.flows_dir(),
            places.flowverses_dir(),
            places.programs_dir(),
        ];
        // One of a project, which in the user's home is beside what earlier releases kept.
        let mut above = one.root.ancestors();
        let is_brought = above.any(|at| at.ends_with(".hmz/flows"))
            || brought.iter().any(|at| root.is_granted_by(&led(at)));
        let root = is_brought.then(|| one.root.clone());
        let what = format!("the skill {}", one.name);
        self.guard.refuses(&what, &one.at, root.as_slice())
    }

    /// The same of each that a program here is to read.
    pub fn loads(&self) -> Result<(), Fault> {
        let mut read = self.skills.iter().filter(|_| self.place.is_here());
        read.try_for_each(|one| self.led(one))
    }

    /// What its CLI keeps of its conversations, which is answered from where its run keeps that,
    /// where anything of this machine answers.
    pub fn serves(&self) -> Result<Served, Fault> {
        let (Some(home), Some(kept), true) = (&self.runs.home, &self.kept, self.runs.answers)
        else {
            return Ok(Served::default());
        };
        let refuses = |path: &str| self.refuses("sessions", path, &[]);
        served(&self.profile, Path::new(home), kept, &refuses)
    }

    /// The same of all that a program is to have beside its permission.
    pub fn judges(&self, wants: &Wants, also: &[PathBuf]) -> Result<(), Fault> {
        self.loads()?;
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

    /// The fence a program of it is to be held to, or None for none. What its CLI keeps its state
    /// and its sign-in in is made first where it is not there, as no fence lets be made what it was
    /// not put up around.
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
        self.makes(own, wants.needs, &fence)?;
        // Drawn again, by what is there now.
        settle()
    }

    fn makes(&self, own: &Own, needs: &Needs, fence: &Fence) -> Result<(), Fault> {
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
        let signs = credentials(&self.profile).into_iter().map(|one| one.0);
        // Where its driver says that it writes besides.
        let needed = needs.write.iter().flatten().map(PathBuf::from);
        let state = own.state.iter().chain(&own.declared).cloned();
        let state = state.chain(home).chain(signs).chain(needed);
        let state: Vec<_> = state.collect();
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

    /// Refuses a virtual home for a program that the CLI's own sandbox holds, where the permission
    /// carves anything out of the user's: what is copied into one and put back is judged by the
    /// fence of its program, which this one has none of.
    pub fn holds_home(&self) -> Result<(), Fault> {
        if self.is_free() {
            return Ok(());
        }
        let online = self.permission.network;
        let ruled = Fence::of(
            self.rules.clone(),
            online,
            &self.at,
            Vec::new(),
            &self.machine,
        )?;
        let theirs = self.env.get("HOME").filter(|one| !one.is_empty());
        let theirs = match theirs {
            Some(theirs) => PathBuf::from(theirs),
            None => self.machine.home()?.to_owned(),
        };
        let outside = self.profile.outside.iter().flatten();
        let outside = outside.map(|(_, at)| theirs.join(at));
        let home = self.runs.home.iter().map(PathBuf::from);
        let whole = home
            .chain(outside)
            .flat_map(|one| [led(&one), judged(&one)]);
        let whole: Vec<_> = whole.collect();
        // What nothing grants by the rules a home of its own would hold too.
        let shut = ruled.shut.iter().map(Judged::said);
        let carved = ruled.deny.iter().chain(&ruled.keep).chain(&ruled.read);
        let mut carved = carved.map(String::as_str).chain(shut);
        let within = |cut: &&str| {
            let cut = Path::new(cut);
            let names = [judged(cut), led(cut)];
            (names.iter()).any(|cut| whole.iter().any(|one| cut.is_under(one)))
        };
        match carved.find(within) {
            None => Ok(()),
            Some(cut) => {
                let why = format!(
                    "{} cannot be started in a home of its own under its own sandbox: nothing \
                     would keep from that what the permission keeps of {cut}",
                    self.profile.name
                );
                Err(ErrorKind::HarnessSandboxed.fault(why))
            }
        }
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
    pub fn named_there(&self, path: &str) -> String {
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
    /// nothing holds it to anything here. A skill that none would be started with is not of it.
    pub fn sees(&self, own: &Own) -> Result<Option<Seen>, Fault> {
        if self.is_free() || !self.place.is_here() {
            return Ok(None);
        }
        let made = Made { own, cli: None };
        let skills = self.skills.iter().filter(|one| self.led(one).is_ok());
        let skills: Vec<_> = skills.map(|one| one.at.clone()).collect();
        let held = Held {
            skills: &skills,
            ..self.held()
        };
        Ok(Some(Seen::of(&held.draws(made)?.fence)))
    }
}

/// Whether a skill is by now of something else than the flow, or the repository, it was found in.
fn leads_out(one: &Skill) -> bool {
    !led(&one.at).is_granted_by(&judged(&one.root))
}

/// A fence as what may be read and written here is judged by, its paths judged once for all of it.
///
/// What it grants is so where that leads as well, but for one that leads there by a link the fenced
/// program may have made; and what it carves out is carved out wherever that leads.
#[derive(Debug)]
pub struct Seen {
    levels: Levels,
    /// What it writes, as it says that.
    pub writes: Vec<String>,
}

impl Seen {
    pub fn of(fence: &Fence) -> Self {
        let is_all = fence.write.iter().any(|one| one == "/");
        let is_carved = !(fence.keep.is_empty() && fence.deny.is_empty());
        let machine = Machine::known();
        let own = fence.write.iter().chain([&fence.tmp]);
        let own = own.chain(&fence.temporary).chain(machine.temporary());
        let own = own.filter(|one| !one.is_empty()).map(String::as_str);
        let written = (!is_all).then(|| entries(own));
        let levels = (is_all && is_carved).then(|| fence.levels());
        let leads = |all: &mut dyn Iterator<Item = &String>| -> Vec<Judged> {
            let mut found = Vec::new();
            for one in all.filter(|one| !one.is_empty()) {
                let is = Judged::of(one);
                let to = reached(Path::new(is.at()), written.as_ref()).map(|at| judged(&at));
                found.push(is);
                // Where all may be written, so may a link that leads into what is carved out of it.
                let levels = levels.as_ref();
                let is_kept = |at: &Judged| levels.is_some_and(|all| !all.allows(at, true));
                found.extend(to.filter(|at| !is_kept(at)));
            }
            found
        };
        let carves = |all: &[String]| -> Vec<Judged> {
            let all = all.iter().map(Path::new);
            all.flat_map(|one| [judged(one), led(one)]).collect()
        };
        let levels = Levels::of(
            (carves(&fence.deny), carves(&fence.keep)),
            (
                leads(&mut fence.read.iter()),
                leads(&mut fence.write.iter().chain([&fence.tmp])),
            ),
        );
        Self {
            levels,
            writes: fence.write.clone(),
        }
    }
}

/// What a fence lets be done with a path that has no link left in it, `None` holding nothing.
pub fn level(fence: Option<&Seen>, at: &Path) -> Access {
    let Some(fence) = fence else {
        return Access::Write;
    };
    let at = at.to_str().map(Judged::of);
    at.map_or(Access::None, |at| fence::granted(&fence.levels, &at))
}

/// Whether a fence lets a path be read, as [`level`] says: and nothing of what the system says of
/// its processes, which it grants for a program to read of its own, and which by the same path is
/// another's to whoever reads for it.
pub fn reads(fence: Option<&Seen>, at: &Path) -> bool {
    fence.is_none() || !at.starts_with(PROCESSES) && level(fence, at) != Access::None
}

/// The same of a file that was opened, which is of that wherever it is mounted.
pub fn reads_opened(fence: Option<&Seen>, file: &File, at: &Path) -> bool {
    reads(fence, at) && (fence.is_none() || !is_of_processes(file))
}

#[cfg(test)]
mod tests {
    use std::os::unix::fs::symlink;

    use super::super::judged::told::{VOLUME, tree};
    use super::*;

    /// REQ-HRNDRV-052: a skill is of its flow by any name of it, and by none once it leads elsewhere.
    #[test]
    fn a_skill_is_of_its_flow_by_any_name_of_it() {
        let here = tempfile::tempdir().unwrap();
        let all = ["me/flow/skills/note", "me/Flows", "me/other/note"];
        let (_tree, root, _put) = tree(here.path(), Some(true), &all);
        for (to, link) in [("skills/note", "in"), ("../other/note", "out")] {
            symlink(to, format!("{root}/me/flow/{link}")).unwrap();
        }
        let flow = PathBuf::from(format!("{root}/me/flow"));
        for (at, is_out) in [
            ("me/flow/skills/note", false),
            ("ME/Flow/Skills/NOTE", false),
            ("me/flow/in", false),
            ("me/flow/out", true),
            ("me/other/note", true),
            ("ME/Other/note", true),
            ("me/Flows/note", true),
        ] {
            let plain = format!("{root}/{at}");
            // What a link of it leads to is asked of the disk, which here has no such volume.
            let is_linked = at.ends_with("/out") && !cfg!(target_os = "macos");
            let other = (!is_linked).then(|| format!("{VOLUME}{plain}"));
            for at in [plain].into_iter().chain(other) {
                let one = Skill {
                    name: "note".to_owned(),
                    at: at.clone().into(),
                    root: flow.clone(),
                };
                assert_eq!(leads_out(&one), is_out, "{at}");
            }
        }
    }

    /// A link the CLI may have put in the place of what its fence
    /// grants leads nowhere, and one the user has there where that leads.
    #[test]
    fn a_grant_is_followed_through_no_link_of_the_fenced() {
        // Not in a temporary directory, which any program writes.
        let target = concat!(env!("CARGO_MANIFEST_DIR"), "/../../target");
        let at = tempfile::tempdir_in(target).unwrap();
        let root = at.path().canonicalize().unwrap();
        let said = |name: &str| root.join(name).to_str().unwrap().to_owned();
        for one in ["home", "work", "ssh", "kept"] {
            std::fs::create_dir(root.join(one)).unwrap();
        }
        symlink(root.join("kept"), root.join("home/.x")).unwrap();
        symlink(root.join("ssh"), root.join("work/.y")).unwrap();
        let fence = Seen::of(&Fence {
            write: vec![said("work"), said("work/.y"), said("home/.x")],
            deny: vec![said("ssh")],
            ..Fence::default()
        });
        let level = |name: &str| level(Some(&fence), &root.join(name));
        assert_eq!(level("work/a"), Access::Write);
        assert_eq!(level("kept/a"), Access::Write);
        assert_eq!(level("ssh/id"), Access::None);
        assert_eq!(level("home/a"), Access::None);
        assert_eq!(super::level(None, &root.join("ssh/id")), Access::Write);
    }
}
