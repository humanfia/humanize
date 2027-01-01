//! What of this machine stays with the program a turn starts here while its work is on the
//! target: Humanize's own paths, and the program itself with what runs it and the programs
//! beside it in its package. Everything else it touches belongs to the target, but for the paths
//! and the programs that whoever starts the turn names: a harness is known to them, and not here.

use std::ffi::OsString;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};

use super::ospath::{
    abspath, access, basename, dirname, env_string, expanduser, is_file, join, normpath, realpath,
    which,
};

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

/// A program, found, with what stays here with it.
#[derive(Clone, Debug)]
pub struct Resolved {
    /// The real path of the program to execute.
    pub program: PathBuf,
    /// Its argv, `argv[0]` as found on `PATH`.
    pub argv: Vec<OsString>,
    /// Humanize's own paths, which stay here (sorted, unique).
    pub own: Vec<String>,
    /// The program, what runs it and those beside it in its package, which run here (sorted, unique).
    pub programs: Vec<String>,
    /// The npm package the program is in, whose other programs run here too.
    pub package: Option<Package>,
}

/// An npm package with the command it was started by, which is often a script that starts a native
/// program of its own: one in the package, or in the package for one kind of machine that is
/// installed with it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Package {
    /// The program the package was found by.
    program: String,
    /// The `node_modules` the package is in.
    modules: String,
    scope: Option<String>,
    name: String,
    command: String,
}

impl Package {
    /// The package `program` is in, where that is under `node_modules` and not in the `.bin` that
    /// every package puts its commands in. It is started as `command`.
    pub fn of(program: &str, command: &str) -> Option<Package> {
        let parts: Vec<&str> = dirname(program).split('/').collect();
        let last = parts.iter().rposition(|one| *one == "node_modules")?;
        let (scope, name) = match parts[last + 1..] {
            [".bin", ..] | [] => return None,
            [scope, name, ..] if scope.starts_with('@') => (Some(scope), name),
            [scope] if scope.starts_with('@') => return None,
            [name, ..] => (None, name),
        };
        Some(Package {
            program: program.to_owned(),
            modules: parts[..=last].join("/"),
            scope: scope.map(str::to_owned),
            name: name.to_owned(),
            command: command.to_owned(),
        })
    }

    /// The program the package was found by.
    pub fn program(&self) -> &str {
        &self.program
    }

    /// Whether `path`, by its text alone, is a program that goes by the command's name in the
    /// package, or in a `NAME-*` beside it or right under it.
    pub fn brings(&self, path: &str) -> bool {
        let of_command = basename(path)
            .strip_prefix(&*self.command)
            .is_some_and(|rest| rest.is_empty() || rest.starts_with(['-', '.']));
        of_command && !path.split('/').any(|one| one == "..") && self.holds(path)
    }

    fn holds(&self, path: &str) -> bool {
        if let Some(rest) = below(path, &self.modules) {
            let nested = rest
                .strip_prefix(&*self.within())
                .and_then(|rest| rest.strip_prefix("/node_modules/"));
            return match nested {
                Some(rest) => self.is_kin(rest, false),
                None => self.is_kin(rest, true),
            };
        }
        // pnpm, Bun and npm's linked installs keep each package in a directory of its own in
        // one of theirs, `.pnpm/ID/node_modules/PACKAGE`, where npm's ID has the scope before it.
        let parent = dirname(dirname(&self.modules));
        let scope = self.scope.as_deref();
        let (store, scope) = match scope.filter(|one| basename(parent) == *one) {
            Some(scope) => (dirname(parent), format!("{scope}/")),
            None => (parent, String::new()),
        };
        [".pnpm", ".bun", ".store"].contains(&basename(store))
            && below(path, store)
                .and_then(|rest| rest.strip_prefix(&*scope)?.split_once('/'))
                .and_then(|(_, rest)| rest.strip_prefix("node_modules/"))
                .is_some_and(|rest| self.is_kin(rest, true))
    }

    /// The package's directory within its `node_modules`.
    fn within(&self) -> String {
        match &self.scope {
            Some(scope) => format!("{scope}/{}", self.name),
            None => self.name.clone(),
        }
    }

    /// Whether `rest`, a path within a `node_modules`, is of a `NAME-*`, or of the package itself
    /// where that `counts`, and of no other package within.
    fn is_kin(&self, rest: &str, counts: bool) -> bool {
        let Some(rest) = rest.strip_prefix(&*self.within()) else {
            return false;
        };
        let Some((kind, file)) = rest.split_once('/') else {
            return false;
        };
        (kind.starts_with('-') || (counts && kind.is_empty()))
            && !file.split('/').any(|one| one == "node_modules")
    }
}

/// What of `path` is below the directory `root`, compared exactly.
fn below<'a>(path: &'a str, root: &str) -> Option<&'a str> {
    path.strip_prefix(root)?.strip_prefix('/')
}

/// Finds `argv[0]` on `PATH` and what stays here with it; `"X: not found on PATH"` (`NotFound`)
/// otherwise, and `InvalidInput` for no command at all.
pub fn resolve(argv: &[OsString]) -> io::Result<Resolved> {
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
    programs.extend(beside(&program));
    let package = Package::of(&program, basename(&name));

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
        package,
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

/// Every executable file in the directory of a program that is in an npm package, under
/// `node_modules` and not in the `.bin` that every package puts its commands in: a launcher hands
/// over to a native binary beside it, and that binary is the agent.
fn beside(program: &str) -> Vec<String> {
    if Package::of(program, "").is_none() {
        return Vec::new();
    }
    let directory = dirname(program);
    let entries = fs::read_dir(directory).into_iter().flatten().flatten();
    entries
        .map(|one| join(directory, &one.file_name().to_string_lossy()))
        .filter(|one| is_file(one) && access(one, libc::X_OK))
        .collect()
}
