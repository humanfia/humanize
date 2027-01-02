//! What a program of a session is held to and started with, wherever the session is placed: the
//! parameters of `turns.start` that Humanize's own drivers of the same harnesses come to with an
//! engine of theirs, which `tests/composed` keeps and this is held to: to no more than those.
//!
//! - `fence` is what a program may reach, by the rules of the session's permission;
//! - `install`, `hosts` and `grants` say what a CLI cannot run without, each by what its driver
//!   says of it: its programs and its state, its model and its sign-in, its account's files;
//! - `account` is whom it is signed in as, and `wrapping` says all of that to the controller;
//! - `serving` has the files of its conversations be those of its run;
//! - `paths` is where paths lead, which every judgement here is of.

pub mod account;
#[cfg(test)]
mod alike;
mod clearing;
pub mod fence;
pub mod grants;
pub mod guard;
mod hosts;
pub mod install;
#[allow(
    dead_code,
    reason = "one text with the controller's, which takes more of it"
)]
pub(crate) mod judged;
pub mod paths;
pub mod rooms;
pub mod serving;
pub mod session;
#[cfg(test)]
mod tests;
pub mod wrapping;

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use crate::accounts::profile::{credentials, directory};
use crate::places::Places;
use crate::wire::Fault;
use crate::wire::harness::{Access, Account, ErrorKind, Needs, Profile};
use fence::{Fence, Machine};
use install::{Installed, Own};
use judged::Judged;
use paths::text;

pub type Environment = BTreeMap<String, String>;

/// Where the CLI of a session runs, by where its work is.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Place {
    /// Both are here.
    Here,
    /// It is here, in a mirror of work on another machine, which runs its commands there.
    Mirror,
    /// Both are on another machine.
    There,
    /// It is on a machine of its own, neither this nor that of the work.
    Apart,
}

impl Place {
    /// Whether this machine runs it.
    pub fn is_here(self) -> bool {
        matches!(self, Self::Here | Self::Mirror)
    }

    /// What tells a path of its programs: this machine knows nothing of one of another.
    fn judge(self) -> fn(&str) -> Judged {
        match self.is_here() {
            true => Judged::of,
            false => Judged::elsewhere,
        }
    }
}

/// The directories of this machine that a session has of its own.
#[derive(Debug, Clone, Default)]
pub struct Rooms {
    /// What its driver writes for its CLI to read.
    pub given: PathBuf,
    /// What its CLI unpacks to load.
    pub unpacked: PathBuf,
    /// Where whoever answers its CLI's reads of credentials keeps the copies it answers with.
    pub staged: PathBuf,
    /// The temporary directory of all it starts.
    pub scratch: PathBuf,
}

/// What of a session decides what its programs are held to.
pub struct Held<'a> {
    pub profile: &'a Profile,
    pub account: Option<&'a Account>,
    /// Where Humanize keeps all it keeps to itself on this machine, and every account.
    pub places: &'a Places,
    pub accounts: &'a Path,
    /// Its permission, and whether that leaves it the network.
    pub rules: &'a [(String, Access)],
    pub online: bool,
    pub place: Place,
    /// Where it works on the machine its CLI is on, which for a mirror is here.
    pub at: PathBuf,
    /// The skills it was opened with.
    pub skills: &'a [PathBuf],
    /// The directory of the run's that its conversations are kept in, and that of the role's
    /// memory.
    pub kept: Option<PathBuf>,
    pub memory: Option<PathBuf>,
    pub rooms: &'a Rooms,
    /// The controller's own program, which answers what is started here from within its fence.
    pub anchor: Option<&'a Path>,
    pub machine: &'a Machine,
    /// The environment that its account and its placement come to, and its account alone.
    pub env: &'a Environment,
    pub signed: &'a Environment,
    /// What its placement sets, and what it is started without.
    pub placed: &'a BTreeMap<String, Option<String>>,
}

/// The programs a CLI is made of here, for a fence to be drawn by.
#[derive(Clone, Copy)]
pub struct Made<'a> {
    pub own: &'a Own,
    /// The CLI its driver is of, where this machine has it.
    pub cli: Option<&'a Installed>,
}

/// A fence as it is drawn, before what one program needs besides.
#[derive(Debug, Clone)]
pub struct Drawn {
    pub fence: Fence,
    /// What its rules alone let be written.
    ruled: Vec<String>,
}

impl Held<'_> {
    /// Whether nothing of its permission holds anything, on any machine.
    pub fn is_free(&self) -> bool {
        fence::holds_nothing(self.rules, self.online)
    }

    /// The fence of its permission with what its CLI needs whatever that is, before what else one
    /// program needs. Nothing is made for it.
    pub fn draws(&self, made: Made) -> Result<Drawn, Fault> {
        let (profile, machine) = (self.profile, self.machine);
        let rules = self.rules.to_vec();
        // A variable of its placement is the flow's to say, and opens no host.
        let hosts = hosts::reached(profile, self.signed);
        let there = machine.elsewhere();
        let drawn_on = match self.place.is_here() {
            true => machine,
            false => &there,
        };
        let mut fence = Fence::of(rules, self.online, &self.at, hosts, drawn_on)?;
        let (reads, writes) = self.needed(made.own)?;
        let ruled = fence.write.clone();
        let on = (self.place, machine);
        let kept = install::kept(made.cli, made.own, &writes, &fence, on)?;
        fence.grants(&reads, &writes);
        fence.keeps(&kept);
        fence.tmp = text(&self.rooms.scratch)?;
        if self.place.is_here() {
            fence.stage = text(&self.rooms.staged)?;
            // By where they are for this process, whatever the program is told they are.
            fence.private = guard::stores(self.places)?;
        }
        Ok(Drawn { fence, ruled })
    }

    /// What its CLI reads and writes whatever its permission: its state, its sign-in, and what
    /// Humanize keeps for this session.
    fn needed(&self, own: &Own) -> Result<(Vec<String>, Vec<String>), Fault> {
        let profile = self.profile;
        let mut writes = Vec::new();
        for one in own.state.iter().chain(&own.declared) {
            writes.push(text(one)?);
        }
        // One of no home that is known would be read as all of the user's.
        if !(profile.home_dir.is_empty() && profile.home_var.is_empty()) {
            let is_told = |name: &str| self.env.get(name).is_some_and(|one| !one.is_empty());
            if !is_told("HOME") && !is_told(&profile.home_var) {
                self.machine.home()?;
            }
            let said = |name: &str| (name.to_owned(), self.env.get(name).cloned());
            let said = [said("HOME"), said(&profile.home_var)]
                .into_iter()
                .collect();
            writes.push(text(&directory(profile, &said))?);
        }
        if profile
            .creds
            .iter()
            .flatten()
            .any(|one| one.starts_with('~'))
        {
            self.machine.home()?;
        }
        let judge = self.place.judge();
        let roots: Vec<_> = writes.iter().map(|one| judge(one)).collect();
        for (one, _) in credentials(profile) {
            let one = text(&one)?;
            // One named beside the directory it is in could not be put in place of anew.
            let is = judge(&one);
            if !roots.iter().any(|root| is.is_under(root)) {
                writes.push(one);
            }
        }
        let mut reads = Vec::new();
        for one in self.skills {
            reads.push(text(one)?);
        }
        if self.place.is_here() {
            // A machine of its own has none of these.
            reads.push(text(&self.rooms.given)?);
            let rooms = [&self.rooms.unpacked, &self.rooms.staged];
            for one in rooms.into_iter().chain(&self.kept).chain(&self.memory) {
                writes.push(text(one)?);
            }
            if let Some(account) = self.account {
                let (read, written) = grants::of(account, profile, self.accounts)?;
                reads.extend(read);
                writes.extend(written);
            }
        }
        if cfg!(target_os = "macos") {
            // Where a CLI keeps its sign-in there, which it renews by itself.
            writes.push(text(&self.machine.home()?.join("Library/Keychains"))?);
        }
        Ok((reads, writes))
    }

    /// What one program of it is let past the fence besides: what its driver says that it needs,
    /// and what it is made of.
    pub fn widens(
        &self,
        fence: &mut Fence,
        needs: &Needs,
        program: Option<&Installed>,
        made: Made,
    ) -> Result<(), Fault> {
        let listed = |all: &Option<Vec<String>>| all.clone().unwrap_or_default();
        fence.grants(&listed(&needs.read), &[]);
        // One that lets all of this machine be written has those already, but for what is carved
        // out of it: where another machine draws its rules anew, they would let through there what
        // its rules do not.
        let is_all = fence.write.iter().any(|one| one == "/");
        let mut writes = listed(&needs.write);
        // What the CLI is made of stays as it is there too, as in the state that is known of it: in
        // all that is said, what the rules let be written already among it.
        let on = (self.place, self.machine);
        let kept = install::kept(made.cli, made.own, &writes, fence, on)?;
        if is_all {
            let judge = self.place.judge();
            let levels = fence.levels_by(judge);
            writes.retain(|one| fence::granted(&levels, &judge(one)) != Access::Write);
        }
        fence.grants(&[], &writes);
        fence.keeps(&kept);
        fence.reaches(
            &listed(&needs.hosts),
            needs.listen.as_deref().unwrap_or_default(),
        );
        if let Some(program) = program.filter(|_| self.place.is_here()) {
            let read = install::read(program, made.own, fence, self.machine)?;
            fence.grants(&read, &[]);
        }
        Ok(())
    }

    /// Refuses what no fence could hold, wherever it is put up.
    pub fn holds(&self) -> Result<(), Fault> {
        if self.place != Place::Apart || self.is_free() {
            return Ok(());
        }
        let why = "a fence cannot hold a harness that runs on another machine than its work";
        Err(ErrorKind::HarnessSandboxed.fault(why))
    }

    /// The fence of a program, or None where nothing holds it: its permission holds nothing, or
    /// the CLI's own sandbox does instead.
    pub fn settles(
        &self,
        made: Made,
        needs: &Needs,
        program: Option<&Installed>,
        native: bool,
    ) -> Result<Option<Fence>, Fault> {
        self.holds()?;
        if let Some(account) = self.account {
            // Whatever holds it, it is signed in by those.
            grants::straight(account, self.profile, Some(self.accounts))?;
        }
        if native || self.is_free() {
            return Ok(None);
        }
        let Drawn {
            mut fence, ruled, ..
        } = self.draws(made)?;
        // One that holds nothing here may still hold something of the machine of the work, which
        // draws it anew: but for one of all that machine has.
        let is_all = self.place == Place::There
            && self.at.parent().is_none()
            && fence::is_open_at_root(self.rules, self.online);
        if (self.place == Place::Here || is_all) && fence.is_open() {
            return Ok(None);
        }
        self.widens(&mut fence, needs, program, made)?;
        if self.place == Place::There {
            // What its rules come to is that machine's to say, beside what its CLI writes there.
            fence.read.clear();
            fence.write.retain(|one| !ruled.contains(one));
        }
        Ok(Some(fence))
    }
}
