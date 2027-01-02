//! What a CLI is made of on this machine: the programs its fence lets it read, and keeps it from
//! changing where its own state would let it.

use std::collections::BTreeSet;
use std::io::Read;
use std::path::{Path, PathBuf};

use super::Place;
use super::fence::{Fence, Machine};
use super::judged::Judged;
use super::paths::{is_there, judged, led, links, real, said, text};
use crate::accounts::profile::{normal, program_on};
use crate::wire::Fault;
use crate::wire::harness::MirrorProgramsParams;

/// How much of the first line of a script is read.
const LINE: u64 = 256;

/// The program of a CLI, as it is found here.
#[derive(Debug, Clone)]
pub struct Installed {
    /// Where its command is, and what that leads to.
    pub at: PathBuf,
    program: PathBuf,
    /// The command the first line of that names, where it is a script.
    shebang: Vec<String>,
    path: Option<String>,
}

/// What the driver of a CLI says of its own: the directories it keeps its state in, and the
/// programs it runs of its own, for the program that is found and for none. And the directories that
/// a person who added it declared it to keep its state in.
#[derive(Debug, Clone, Default)]
pub struct Own {
    pub state: Vec<PathBuf>,
    pub declared: Vec<PathBuf>,
    pub programs: Vec<PathBuf>,
    pub anywhere: Vec<PathBuf>,
}

fn shebang(program: &Path) -> Vec<String> {
    let mut line = Vec::new();
    let opened = std::fs::File::open(program);
    let read = opened.and_then(|file| file.take(LINE).read_to_end(&mut line));
    let line = line.split(|one| *one == b'\n').next();
    let Some(line) = line
        .and_then(|one| one.strip_prefix(b"#!"))
        .filter(|_| read.is_ok())
    else {
        return Vec::new();
    };
    let words = String::from_utf8_lossy(line);
    words.split_whitespace().map(str::to_owned).collect()
}

/// Whether a file is one that runs.
fn runs(at: &Path) -> bool {
    at.is_file() && nix::unistd::access(at, nix::unistd::AccessFlags::X_OK).is_ok()
}

impl Installed {
    /// The one a program that was found is, `path` being the `PATH` it is started with.
    pub fn of(at: &Path, path: Option<&str>) -> Self {
        let program = real(at);
        Self {
            at: normal(at),
            shebang: shebang(&program),
            program,
            path: path.map(str::to_owned),
        }
    }

    /// What its driver is asked its other programs by.
    pub fn asked(&self) -> MirrorProgramsParams {
        MirrorProgramsParams {
            program: self.program.to_string_lossy().into_owned(),
            shebang: self.shebang.clone(),
        }
    }

    /// Whether another program that was found is one of the CLI's own: itself, one its driver says
    /// it runs, or one of its package.
    pub fn is(&self, other: &Self, own: &Own) -> bool {
        let named = own.programs.iter().map(|one| real(one));
        let mut all = std::iter::once(self.program.clone())
            .chain(named)
            .chain(self.beside().into_iter().map(|one| real(&one)));
        all.any(|one| one == other.program)
    }

    /// Every path the search `#!/usr/bin/env NAME` makes for its interpreter may end at.
    fn interpreters(&self) -> Vec<PathBuf> {
        let by_name = self.shebang.first();
        let by_name = by_name.filter(|one| Path::new(one).file_name() == Some("env".as_ref()));
        let mut words = self.shebang.iter().skip(1);
        let name = words.find(|one| !one.starts_with('-') && !one.contains('='));
        let Some(name) = by_name.and(name) else {
            return Vec::new();
        };
        if name.contains('/') {
            return Path::new(name)
                .is_absolute()
                .then(|| normal(Path::new(name)))
                .into_iter()
                .collect();
        }
        let path = self.path.as_deref().unwrap_or("/bin:/usr/bin");
        let all = std::env::split_paths(path).filter(|one| one.is_absolute());
        all.map(|one| normal(&one.join(name))).collect()
    }

    /// The programs an npm package has beside the one it is started by.
    fn beside(&self) -> Vec<PathBuf> {
        let Some(directory) = self.program.parent() else {
            return Vec::new();
        };
        let names: Vec<_> = directory.iter().collect();
        let last = names.iter().rposition(|one| *one == "node_modules");
        let within = last.and_then(|last| names.get(last + 1));
        if within.is_none_or(|one| *one == ".bin") {
            return Vec::new();
        }
        let all = directory.read_dir().into_iter().flatten().flatten();
        all.map(|one| one.path()).filter(|one| runs(one)).collect()
    }

    /// The programs it is made of, but those in its own state.
    fn programs(&self, own: &Own) -> Vec<PathBuf> {
        let mut all = vec![self.at.clone(), self.program.clone()];
        let named = self.shebang.first().map(|one| normal(Path::new(one)));
        all.extend(named.filter(|one| one.is_absolute()));
        all.extend(self.interpreters());
        all.extend(own.programs.iter().cloned());
        all.extend(self.beside());
        all.retain(|one| !own.state.contains(one));
        all
    }
}

/// Each of these that is there, with where it leads and what it was installed as a part of: the
/// npm package it is in, the prefix whose `bin` it is in, or else the directory it is in. Never the
/// user's home, nor a directory that is in.
fn trees(all: impl IntoIterator<Item = PathBuf>, machine: &Machine) -> Vec<PathBuf> {
    let homes = machine.home.iter().flat_map(|one| [judged(one), led(one)]);
    let homes: Vec<_> = homes.collect();
    let holds_home = |at: &Path| {
        let at = judged(at);
        homes.iter().any(|home| home.is_under(&at))
    };
    let mut found = Vec::new();
    for one in all.into_iter().filter(|one| is_there(one)) {
        let program = real(&one);
        found.push(one);
        if !program.exists() {
            continue;
        }
        found.push(program.clone());
        if program.is_dir() {
            continue;
        }
        let parts: Vec<_> = program.iter().collect();
        if let Some(last) = parts.iter().rposition(|one| *one == "node_modules") {
            let is_scoped = |one: &&std::ffi::OsStr| one.as_encoded_bytes().starts_with(b"@");
            let width = if parts.get(last + 1).is_some_and(is_scoped) {
                2
            } else {
                1
            };
            found.push(parts.iter().take(last + 1 + width).collect());
            continue;
        }
        let Some(mut directory) = program.parent() else {
            continue;
        };
        if let Some(prefix) = directory.parent()
            && directory.file_name() == Some("bin".as_ref())
            && prefix.join("lib").is_dir()
        {
            directory = prefix;
            if !holds_home(prefix) {
                found.extend([prefix.join("bin"), prefix.join("lib")]);
            }
        }
        if !holds_home(directory) {
            found.push(directory.to_owned());
        }
    }
    found
}

/// These, and where each leads.
fn spelled<'a>(all: impl IntoIterator<Item = &'a Path>) -> BTreeSet<PathBuf> {
    let named = all.into_iter().map(normal);
    named.flat_map(|one| [real(&one), one]).collect()
}

/// The same, each as it is judged.
fn all_judged<'a>(
    all: impl IntoIterator<Item = &'a Path>,
    judged: impl Fn(&Path) -> Judged,
) -> Vec<Judged> {
    spelled(all).iter().map(|one| judged(one)).collect()
}

fn reached(path: &Judged, roots: &[Judged]) -> bool {
    roots.iter().any(|root| path.is_under(root))
}

/// What a fence lets a CLI read for it to run at all: what of its programs, and of its state, it
/// does not write already.
pub fn read(
    installed: &Installed,
    own: &Own,
    fence: &Fence,
    machine: &Machine,
) -> Result<Vec<String>, Fault> {
    let written = fence.write.iter().chain([&fence.tmp]);
    let written = written.filter(|one| !one.is_empty()).map(Path::new);
    let written = all_judged(written, judged);
    let free = |one: &PathBuf| !reached(&judged(one), &written);
    let state = own.state.iter().filter(|one| free(one)).cloned();
    let programs = installed.programs(own).into_iter().filter(free);
    let programs = trees(programs, machine).into_iter().filter(free);
    state.chain(programs).map(|one| text(&one)).collect()
}

/// What of a CLI's programs the fence would let it change for its own state alone: that is held to
/// reading. What the rules themselves ask to write is not, where they name it or a directory it is
/// in.
///
/// `owned` is what the fence writes for the CLI whatever its rules. Where it is put up on
/// another machine, that has what its CLI is made of elsewhere, so what might be is held as well,
/// and each path is compared as it is said, as all of that fence is.
pub fn kept(
    installed: Option<&Installed>,
    own: &Own,
    owned: &[String],
    fence: &Fence,
    (place, machine): (Place, &Machine),
) -> Result<Vec<String>, Fault> {
    let (here, judge) = (place.is_here(), place.judge());
    let judged = |one: &Path| judge(&one.to_string_lossy());
    let mut all = match installed {
        Some(one) => {
            let stores = own.programs.iter().filter(|one| !is_there(one));
            let programs = one.programs(own);
            trees(programs, machine)
                .into_iter()
                .chain(stores.cloned())
                .collect()
        }
        None => {
            let stores = own.anywhere.iter().filter(|one| is_there(one));
            stores.cloned().collect::<Vec<_>>()
        }
    };
    if !here {
        all.extend(own.anywhere.iter().cloned());
    }
    let on_the_way: Vec<_> = all.iter().flat_map(|one| links(one)).collect();
    all.extend(on_the_way);

    let roots = all_judged(owned.iter().map(Path::new), judged);
    let asked = all_judged(fence.requested.iter().map(Path::new), judged);
    let mut found = Vec::new();
    for one in spelled(all.iter().map(PathBuf::as_path)) {
        let is = judged(&one);
        let holds_one = roots.iter().any(|root| root.is_under(&is));
        // One yet to be made is only where it lies directly in what the CLI may write.
        let is_held = || {
            let is_in = || one.parent().is_some_and(|one| roots.contains(&judged(one)));
            !here || is_there(&one) || is_in()
        };
        if reached(&is, &roots) && !holds_one && !reached(&is, &asked) && is_held() {
            found.push(text(&one)?);
        }
    }
    Ok(found)
}

/// The directories a driver says, with the user's home where they name it.
pub fn placed(all: &[String], machine: &Machine) -> Result<Vec<PathBuf>, Fault> {
    let mut found = Vec::new();
    for one in all {
        let home = match one.starts_with('~') {
            true => machine.home()?,
            false => Path::new("/"),
        };
        found.push(said(one, home));
    }
    found.retain(|one| one.is_absolute());
    Ok(found)
}

/// The program a CLI's command is here, with this `PATH`.
pub fn found(command: &str, path: Option<&str>) -> Option<Installed> {
    let at = program_on(command, path.unwrap_or_default().as_ref())?;
    Some(Installed::of(&at, path))
}

#[cfg(test)]
mod tests {
    use super::super::judged::told::{VOLUME, tree};
    use super::*;

    /// What a CLI is installed as a part of never holds the home of the user, however that is said.
    #[test]
    fn no_home_is_read_for_what_is_installed_in_it() {
        let here = tempfile::tempdir().unwrap();
        let (_tree, root, _put) = tree(here.path(), Some(true), &["users/me/bin", "users/me/lib"]);
        let program = PathBuf::from(format!("{root}/users/me/bin/acme"));
        std::fs::write(&program, "").unwrap();
        std::os::unix::fs::symlink("users", format!("{root}/link")).unwrap();
        let homes = ["/users/me", "/Users/ME", "/link/me"];
        for home in homes.map(|one| format!("{root}{one}")) {
            // Where a link leads is asked of the disk, which has that volume on a Mac alone.
            let by_volume = cfg!(target_os = "macos") || !home.contains("/link/");
            let by_volume = by_volume.then(|| format!("{VOLUME}{home}"));
            for home in by_volume.into_iter().chain([home]) {
                let mut machine = Machine::known();
                machine.home = Some(home.clone().into());
                let found = trees([program.clone()], &machine);
                assert!(
                    !found.contains(&PathBuf::from(format!("{root}/users/me"))),
                    "{home}"
                );
            }
        }
        let mut machine = Machine::known();
        machine.home = Some(format!("{root}/users/other").into());
        let prefix = PathBuf::from(format!("{root}/users/me/lib"));
        assert!(trees([program], &machine).contains(&prefix));
    }
}
