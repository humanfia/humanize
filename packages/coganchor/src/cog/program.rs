//! What of this machine stays with the program a turn starts here while its work is on the
//! target: Humanize's own paths, and the program itself with what runs it and what its package
//! brings. Everything else it touches belongs to the target, but for the paths and the programs
//! that whoever starts the turn names: a harness is known to them, and not here.

use std::collections::{BTreeSet, VecDeque};
use std::ffi::OsString;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};

use super::ospath::{
    abspath, access, basename, dirname, env_string, expanduser, is_file, join, normpath, realpath,
    which,
};
use crate::proto::path_within;

/// Humanize's own of each user, never mirrored: its configuration, data, state and cache where
/// the XDG specification puts them by default (the providers a turn may run as among them), and
/// what releases up to 0.3.0 kept instead: their home and their cache. Wherever one of
/// [`XDG_HOMES`] moves one of the four, it is kept there too.
pub const OWN: &[&str] = &[
    "~/.hmz",
    "~/.cache/humanize",
    "~/.cache/hmz",
    "~/.config/hmz",
    "~/.local/share/hmz",
    "~/.local/state/hmz",
];

/// The variables that move those four, each a directory that Humanize's own is `hmz` in.
pub const XDG_HOMES: &[&str] = &[
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_STATE_HOME",
    "XDG_CACHE_HOME",
];

/// How many names are looked at for the programs of a package, those of its kin among them.
const LOOKS: usize = 20_000;

/// A program, found, with what stays here with it.
#[derive(Clone, Debug)]
pub struct Resolved {
    /// The real path of the program to execute.
    pub program: PathBuf,
    /// Its argv, `argv[0]` as found on `PATH`.
    pub argv: Vec<OsString>,
    /// Humanize's own paths, which stay here (sorted, unique).
    pub own: Vec<String>,
    /// The program, what runs it and its package's programs, which run here (sorted, unique).
    pub programs: Vec<String>,
}

/// Finds `argv[0]` on `PATH` and what stays here with it, `work` being where the work is or is
/// mirrored; `"X: not found on PATH"` (`NotFound`) otherwise, and `InvalidInput` for no command
/// at all.
pub fn resolve(argv: &[OsString], work: &[&str]) -> io::Result<Resolved> {
    let Some(first) = argv.first() else {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "no agent command given",
        ));
    };
    let name = first.to_string_lossy().into_owned();
    let is_path = name.contains('/');
    let found = if is_path {
        Path::new(first).exists().then(|| name.clone())
    } else {
        which(&name).filter(|one| Path::new(one).exists())
    };
    let Some(found) = found else {
        return Err(io::Error::new(
            io::ErrorKind::NotFound,
            format!("{name}: not found on PATH"),
        ));
    };
    let located = abspath(&found);
    let program = realpath(&located);

    let mut own: Vec<String> = OWN.iter().map(|one| normpath(&expanduser(one))).collect();
    // A relative value is ignored, as the XDG specification has it.
    own.extend(
        XDG_HOMES
            .iter()
            .filter_map(|one| env_string(one))
            .filter(|moved| moved.starts_with('/'))
            .map(|moved| normpath(&format!("{}/hmz", moved.trim_end_matches('/')))),
    );
    // Work helpers such as ripgrep go to the target.
    let mut programs = vec![located, program.clone()];
    let shebang = shebang(&program);
    if let Some(first) = shebang.first() {
        programs.push(first.clone());
        programs.extend(interpreter(&shebang));
    }
    if let Some(package) = Package::of(&program) {
        programs.extend(package.beside);
        programs.extend(packaged(&package.at, basename(&name), &program, work));
    }

    // A path is kept as it was given, bytes and all; a name is what `PATH` found it as.
    let mut argv_out = vec![if is_path {
        first.clone()
    } else {
        OsString::from(found)
    }];
    argv_out.extend(argv[1..].iter().cloned());
    for all in [&mut own, &mut programs] {
        all.retain(|one| !one.is_empty());
        all.sort();
        all.dedup();
    }
    Ok(Resolved {
        program: PathBuf::from(program),
        argv: argv_out,
        own,
        programs,
    })
}

/// The command a script's first line names as its interpreter, split on white space: at most 256
/// bytes of the first line are read.
fn shebang(program: &str) -> Vec<String> {
    let Some(bytes) = read_head(program) else {
        return Vec::new();
    };
    let line = match bytes.iter().position(|&b| b == b'\n') {
        Some(at) => &bytes[..=at],
        None => &bytes[..],
    };
    let Some(rest) = line.strip_prefix(b"#!") else {
        return Vec::new();
    };
    String::from_utf8_lossy(rest)
        .split_whitespace()
        .map(str::to_owned)
        .collect()
}

/// The first 256 bytes of a file.
fn read_head(program: &str) -> Option<Vec<u8>> {
    use std::io::Read;
    let handle = fs::File::open(program).ok()?;
    let mut bytes = Vec::with_capacity(256);
    handle.take(256).read_to_end(&mut bytes).ok()?;
    Some(bytes)
}

/// Every path an `#!/usr/bin/env NAME` line could reach its interpreter at.
///
/// `env` runs here and then searches `PATH`, one `execve` per directory; a candidate not
/// kept here would be sent to the target, where the name resolves and the agent itself ends
/// up running. So the whole search is claimed: a candidate kept here fails here with the
/// `ENOENT` that makes `env` try the next one. Nothing for a line naming the interpreter
/// directly, which is already kept by its own path.
fn interpreter(shebang: &[String]) -> Vec<String> {
    if shebang.is_empty() || basename(&shebang[0]) != "env" {
        return Vec::new();
    }
    // `env -S "node --flag"` carries the whole command in one word, and `env NAME=VALUE
    // prog` sets variables before naming one.
    let name = shebang[1..]
        .iter()
        .flat_map(|word| word.split_whitespace())
        .find(|word| !word.starts_with('-') && !word.contains('='))
        .unwrap_or("");
    if name.is_empty() {
        return Vec::new();
    }
    if name.contains('/') {
        return vec![abspath(name), realpath(name)];
    }
    let path = env_string("PATH").unwrap_or_else(|| "/bin:/usr/bin".to_owned());
    let mut found: Vec<String> = path
        .split(':')
        .filter(|one| !one.is_empty())
        .map(|directory| join(directory, name))
        .collect();
    if let Some(resolved) = which(name) {
        found.push(abspath(&resolved));
        found.push(realpath(&resolved));
    }
    found
}

/// The npm package a program is in.
struct Package {
    /// Its directory, `<modules>/<name>` or `<modules>/@<scope>/<name>`.
    at: String,
    /// Every executable file in the directory of the program itself: a launcher hands over to a
    /// native binary beside it, and that binary is the agent.
    beside: Vec<String>,
}

impl Package {
    /// The one a program is in, where that is under `node_modules` and not in the `.bin` that
    /// every package puts its commands in.
    fn of(program: &str) -> Option<Self> {
        let directory = dirname(program);
        let parts: Vec<&str> = directory.split('/').collect();
        let last = parts.iter().rposition(|one| *one == "node_modules")?;
        let within = &parts[last + 1..];
        if within.first().is_none_or(|one| *one == ".bin") {
            return None;
        }
        let width = if within[0].starts_with('@') { 2 } else { 1 };
        let at = parts.iter().take(last + 1 + width);
        Some(Self {
            at: at.copied().collect::<Vec<_>>().join("/"),
            beside: names(directory)
                .into_iter()
                .map(|one| join(directory, &one))
                .filter(|one| runs(one))
                .collect(),
        })
    }
}

/// The names in a directory, in their order; none of one that cannot be read.
fn names(directory: &str) -> Vec<String> {
    let entries = fs::read_dir(directory).into_iter().flatten().flatten();
    let names = entries.map(|one| one.file_name().to_string_lossy().into_owned());
    let mut names: Vec<String> = names.collect();
    names.sort();
    names
}

/// Whether a path leads to a file that runs.
fn runs(path: &str) -> bool {
    is_file(path) && access(path, libc::X_OK)
}

/// The programs of the package at `package` that go by the name of the `command` it was started
/// by, and those of its kin: what a launcher starts in its place may be anywhere in the package,
/// or in one for this kind of machine, `<package>-<kind>` of the same scope, installed beside the
/// package or under it.
///
/// Only files that are in those, whatever a link there leads to; and nothing that is in `work`,
/// whose author may write there, unless the program is itself.
fn packaged(package: &str, command: &str, program: &str, work: &[&str]) -> Vec<String> {
    let real_work: Vec<String> = work.iter().map(|one| realpath(one)).collect();
    let is_work = |path: &str| {
        let work = work.iter().copied();
        let mut work = work.chain(real_work.iter().map(String::as_str));
        work.any(|one| path_within(path, one, false).is_some())
    };
    let may = |at: &String| is_work(program) || !(is_work(at) || is_work(&realpath(at)));
    let (holder, name) = (dirname(package), basename(package));
    let scope = Some(basename(holder)).filter(|one| one.starts_with('@'));
    let nested = join(package, "node_modules");
    let nested = scope.map_or(nested.clone(), |scope| join(&nested, scope));
    let mut roots = vec![package.to_owned()];
    for holder in [holder, &*nested] {
        let kin = names(holder).into_iter();
        let kin = kin.filter(|one| {
            one.strip_prefix(name)
                .is_some_and(|one| one.starts_with('-'))
        });
        roots.extend(kin.map(|one| join(holder, &one)));
    }
    let is_its = |one: &str| {
        let rest = one.strip_prefix(command);
        rest.is_some_and(|rest| rest.is_empty() || rest.starts_with(['-', '.']))
    };

    let (mut found, mut looked) = (Vec::new(), 0);
    let mut seen = BTreeSet::new();
    for root in roots.into_iter().filter(may) {
        let real = realpath(&root);
        if !seen.insert(real.clone()) {
            continue;
        }
        let mut todo = VecDeque::from([real.clone()]);
        while let Some(directory) = todo.pop_front() {
            for name in names(&directory) {
                looked += 1;
                if looked > LOOKS {
                    return found;
                }
                let at = join(&directory, &name);
                let Ok(kind) = fs::symlink_metadata(&at).map(|one| one.file_type()) else {
                    continue;
                };
                if !may(&at) {
                    // The work may be in the package too.
                    continue;
                }
                if kind.is_dir() {
                    // Other packages are, each in one of its own.
                    if name != "node_modules" {
                        todo.push_back(at);
                    }
                } else if is_its(&name)
                    && runs(&at)
                    && path_within(&realpath(&at), &real, false).is_some()
                {
                    // By the name it is found by from the package too, which a link may be.
                    let below = at.strip_prefix(&*real).unwrap_or_default();
                    found.push(format!("{root}{below}"));
                    found.push(at);
                }
            }
        }
    }
    found
}
