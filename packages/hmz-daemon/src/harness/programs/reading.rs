//! Files that a driver has read for it as its session's CLI may read them: of the work, wherever
//! that is, and of the CLI's own home where that is on another machine.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use base64::Engine;
use base64::engine::general_purpose::STANDARD;
use serde_json::{Value, json};

use super::homes::{READ, as_text};
use super::{Of, Programs, blocks, broken};
use crate::coganchor::anchor::{Anchor, Start};
use crate::coganchor::failure::errno;
use crate::coganchor::fence::{Access as Reach, Fence};
use crate::coganchor::running::Status;
use crate::envs::paths;
use crate::harness::composing::Place;
use crate::harness::composing::judged::folded;
use crate::harness::composing::paths::{judged, leads, led, opened};
use crate::harness::composing::session::{reads, reads_opened};
use crate::seam::Failure;
use crate::wire::harness::{Access, ErrorKind, HomeOpenParams, Profile, WorkReadParams};
use crate::wire::{Fault, Peer};

/// Writes one file of its machine out, `$2` bytes of it at most, by its path there or in the home
/// there. Neither what is no file nor what may not be read is taken for what is not there.
const READS: &str = r#"case $1 in "~") at=$HOME ;; "~/"*) at=$HOME/${1#"~/"} ;; *) at=$1 ;; esac
[ -e "$at" ] || exit 66
[ -f "$at" ] || exit 65
exec 3< "$at" || exit 77
exec head -c "$2" <&3"#;
/// `EX_NOINPUT`, `EX_DATAERR` and `EX_NOPERM` of sysexits.h, and what a shell ends with whose own
/// redirection failed.
const NOTHING: i32 = 66;
const ODD: i32 = 65;
const DENIED: [i32; 3] = [77, 1, 2];

/// What a machine said of a file.
enum Found {
    Nothing,
    /// A directory, or something else that is no file.
    Odd,
    Denied,
    Bytes(Vec<u8>),
}

fn denied(path: &str) -> Fault {
    let why = format!("The permission of the session keeps {path} from being read.");
    ErrorKind::HarnessSandboxed.fault(why)
}

fn odd(path: &str) -> Fault {
    ErrorKind::InvalidParams.fault(format!("{path} is no file."))
}

fn too_large(path: &str) -> Fault {
    ErrorKind::TooLarge.fault(format!("{path} is longer than {READ} bytes"))
}

/// What the rules of a permission give of a path on a machine that is not this one, as both are
/// written: the deeper of two decides, and of two as deep the later. `at` is the workspace there,
/// and `home` the home there, where that is known.
fn level(rules: &[(String, Access)], path: &str, at: &str, home: Option<&str>) -> Access {
    let whole = |path: &str| {
        let path = match path {
            "." => at.to_owned(),
            path if path.starts_with('/') || path.starts_with('~') => path.to_owned(),
            path => paths::join(at, path),
        };
        let under = paths::under_home(&path);
        let path = match (under, home) {
            (Some(within), Some(home)) => paths::join(home, &within),
            _ => path,
        };
        paths::normal(&path)
    };
    let path = whole(path);
    let over = rules.iter().filter_map(|(root, access)| {
        let root = whole(root);
        let is_over = root == "/" || paths::is_under(&path, &root);
        let deep = root.split('/').filter(|one| !one.is_empty()).count();
        is_over.then_some((deep, *access))
    });
    let deepest = over.reduce(|one, next| if next.0 >= one.0 { next } else { one });
    deepest.map_or(Access::None, |one| one.1)
}

impl Programs {
    /// Reads a file of the work as the CLI may.
    pub(super) async fn works(&self, asked: WorkReadParams, peer: &Peer) -> Result<Value, Fault> {
        let of = self.of(&asked.session_id, peer).await?;
        let path = asked.path;
        if path.is_empty() || path.contains('\0') {
            return Err(ErrorKind::InvalidParams.fault(format!("{path:?} is no path")));
        }
        let at = of.composer.named_there(&path);
        let held = if of.composer.placement.anchor.is_some() {
            self.reads_there(&of, &at).await?
        } else {
            let at = at.clone();
            blocks(move || reads_here(&of, &at)).await?
        };
        let data = match held {
            Found::Nothing => None,
            Found::Odd => return Err(odd(&at)),
            Found::Denied => return Err(denied(&at)),
            Found::Bytes(held) if held.len() as u64 > READ => return Err(too_large(&at)),
            Found::Bytes(held) => Some(STANDARD.encode(held)),
        };
        Ok(json!({ "data": data }))
    }

    /// Reads one of the machine of the work, `at` being as the machine of the CLI names it.
    async fn reads_there(&self, of: &Of, at: &str) -> Result<Found, Fault> {
        let composer = &of.composer;
        let site = &composer.site;
        let home = composer.there.as_deref();
        let root = site.root(home);
        // What is in the mirror here, or in the workspace by another of its names, is in that.
        let names = [composer.mirror(), Some(site.named.clone())];
        let mut within = names.iter().flatten();
        let within = within.find_map(|one| paths::relative(at, &paths::normal(one)));
        let path = within.map_or_else(|| at.to_owned(), |one| paths::join(&root, &one));
        if level(&composer.rules, &path, &root, home) == Access::None {
            return Ok(Found::Denied);
        }
        let exports = site.exports();
        let fence = (!composer.is_free()).then(|| fence(&composer.rules, None));
        self.fetches((composer.target(), &exports), &path, fence)
            .await
    }

    /// What the files a driver asks for hold, in the home of a CLI on another machine.
    pub(super) async fn reads_home(
        &self,
        asked: &HomeOpenParams,
        profile: &Profile,
        of: &Of,
    ) -> Result<BTreeMap<String, Option<String>>, Fault> {
        let composer = &of.composer;
        let outside = profile.outside.iter().flatten();
        let outside: BTreeMap<_, _> = outside.cloned().collect();
        let home = composer.there.as_deref();
        let own = composer.runs.home.clone().unwrap_or_default();
        let is_moved = {
            let usual = home.map(|one| paths::join(one, &profile.home_dir));
            usual.is_some_and(|one| one != own)
        };
        let account = composer.account.as_ref();
        let account = account.and_then(|one| one.directory.clone());
        let creds = profile.creds.iter().flatten();
        let creds: Vec<_> = creds.filter(|one| !one.starts_with("~/")).collect();
        let (target, exports) = match composer.place {
            Place::Apart => (
                composer.harness().unwrap_or_default(),
                [("/workspace", "~")],
            ),
            _ => (composer.target(), composer.site.exports()),
        };
        let mut files = BTreeMap::new();
        for name in asked.reads.iter().flatten() {
            // One of a directory of them as well, which that machine's user may have too.
            let is_signing = creds.iter().any(|one| is_named(name, one));
            let theirs = account.as_ref().filter(|_| is_signing);
            if let Some(theirs) = theirs {
                // The account's own, which is here and is carried there.
                let (theirs, one) = (PathBuf::from(theirs), name.clone());
                let held = blocks(move || bytes(&theirs, &one)).await?;
                files.insert(name.clone(), text(name, held)?);
                continue;
            }
            let at = match outside.get(name).filter(|_| !is_moved) {
                Some(there) => paths::join("~", there),
                None => paths::join(&own, name),
            };
            // One that its CLI has whatever its permission, short of what that keeps by name.
            let mut rules = vec![(own.clone(), Access::Read), (at.clone(), Access::Read)];
            rules.extend(composer.rules.iter().cloned());
            let root = composer.site.root(home);
            if level(&rules, &at, &root, home) == Access::None {
                files.insert(name.clone(), None);
                continue;
            }
            let fence = (!composer.is_free()).then(|| fence(&composer.rules, Some(&rules[..2])));
            let held = self.fetches((target, &exports), &at, fence).await?;
            files.insert(name.clone(), text(name, held)?);
        }
        Ok(files)
    }

    /// Has another machine write a file out, held to this where that is anything.
    async fn fetches(
        &self,
        (target, exports): (&str, &[(&str, &str)]),
        path: &str,
        fence: Option<Fence>,
    ) -> Result<Found, Fault> {
        let is_fenced = fence.is_some();
        let failed = |why: Failure| {
            // Where it can put up no such fence.
            if is_fenced && errno(&why) == Some(libc::EPERM) {
                return ErrorKind::HarnessSandboxed.fault(why.message);
            }
            let why = broken(why).message;
            ErrorKind::HarnessDropped.fault(format!("{target} could not be read: {why}"))
        };
        let session = self.session().await?;
        let anchor = Anchor::open(session, target, exports, None).await;
        let anchor = Arc::new(anchor.map_err(failed)?);
        let most = READ + 1;
        let words = ["/bin/sh", "-c", READS, "humanize", path, &most.to_string()];
        let mut start = Start::new(words, exports[0].0);
        start.fence = fence.map(|one| one.told());
        let ran = async {
            let running = anchor.start(start).await?;
            running.collect(&[], most as usize).await
        };
        let ran = ran.await;
        anchor.close().await;
        let ran = ran.map_err(failed)?;
        Ok(match ran.status {
            Status::Exited(0) => Found::Bytes(ran.stdout),
            Status::Exited(NOTHING) => Found::Nothing,
            Status::Exited(ODD) => Found::Odd,
            Status::Exited(code) if is_fenced && DENIED.contains(&code) => Found::Denied,
            ended => {
                let said = String::from_utf8_lossy(&ran.stderr);
                let said = said.trim().lines().last().unwrap_or_default().to_owned();
                let why = format!("{target} could not be read: {said} ({})", ended.code());
                return Err(ErrorKind::HarnessDropped.fault(why));
            }
        })
    }
}

/// These rules after `first`, as another machine draws them: the later of two for one path
/// decides.
fn fence(rules: &[(String, Access)], first: Option<&[(String, Access)]>) -> Fence {
    let all = first.into_iter().flatten().chain(rules);
    let rules = all.map(|(path, access)| {
        let access = match access {
            Access::None => Reach::None,
            // Nothing is written by what only reads.
            Access::Read | Access::Write => Reach::Read,
        };
        (path.clone(), access)
    });
    Fence {
        rules: rules.collect(),
        online: true,
        hosts: Vec::new(),
    }
}

/// Whether `name`, in a home of another machine, is `root` or in it: by any name that machine may
/// have it by, a Mac as it may be.
fn is_named(name: &str, root: &str) -> bool {
    Path::new(&folded(name)).starts_with(folded(root))
}

/// What a file in the home of an account holds. No link is to be on the way to it from the
/// account's directory: an earlier turn on that account may have left one, to anywhere.
fn bytes(account: &Path, name: &str) -> Result<Found, Fault> {
    use std::io::Read;

    let at = account.join("home").join(name);
    // One that cannot be read is told as one that is not there, as it is here.
    let Ok(Some((file, to))) = opened(&at) else {
        return Ok(Found::Nothing);
    };
    let home = led(account).join("home");
    if judged(&to) != judged(&Path::new(home.at()).join(name)) {
        let why = format!(
            "cannot read the selected sign-in: {} is or is in a link",
            at.display()
        );
        return Err(ErrorKind::HarnessSandboxed.fault(why));
    }
    let mut held = Vec::new();
    let is_file = file.metadata().is_ok_and(|one| one.is_file());
    if !is_file || file.take(READ + 1).read_to_end(&mut held).is_err() {
        return Ok(Found::Nothing);
    }
    Ok(Found::Bytes(held))
}

/// As the files of a home are answered.
fn text(name: &str, held: Found) -> Result<Option<String>, Fault> {
    match held {
        Found::Bytes(held) if held.len() as u64 > READ => Err(too_large(name)),
        Found::Bytes(held) => as_text(name, held).map(Some),
        Found::Nothing | Found::Odd | Found::Denied => Ok(None),
    }
}

/// Reads one of this machine, by where it leads as it is opened.
fn reads_here(of: &Of, at: &str) -> Result<Found, Fault> {
    use std::io::Read;

    let composer = &of.composer;
    let sees = composer.sees(&of.own)?;
    let path = Path::new(at);
    if !reads(sees.as_ref(), &leads(path)) {
        return Ok(Found::Denied);
    }
    composer.refuses("path", at, &[])?;
    let failed = |why: std::io::Error| {
        let why = format!("{at} cannot be read: {why}");
        ErrorKind::HarnessUnrecoverable.fault(why)
    };
    let Some((file, leads)) = opened(path).map_err(failed)? else {
        return Ok(Found::Nothing);
    };
    // As it leads by now.
    if !reads_opened(sees.as_ref(), &file, &leads) {
        return Ok(Found::Denied);
    }
    composer.refuses_opened("path", &file, &leads)?;
    if !file.metadata().map_err(failed)?.is_file() {
        return Ok(Found::Odd);
    }
    let mut held = Vec::new();
    file.take(READ + 1).read_to_end(&mut held).map_err(failed)?;
    Ok(Found::Bytes(held))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A sign-in of another machine is known by any name that may have it there.
    #[test]
    fn a_sign_in_elsewhere_is_known_by_any_name() {
        for (name, is) in [
            ("auth.json", true),
            ("AUTH.json", true),
            ("keys/a", true),
            ("Keys/a", true),
            ("auth.json.bak", false),
            ("keysets", false),
        ] {
            let found = ["auth.json", "keys"].iter().any(|one| is_named(name, one));
            assert_eq!(found, is, "{name}");
        }
    }

    /// REQ-HRNDRV-052: what an earlier turn left in the place of a sign-in is not read through.
    #[test]
    fn a_sign_in_is_read_through_no_link() {
        let at = tempfile::tempdir().unwrap();
        for one in ["own/home", "other/home"] {
            std::fs::create_dir_all(at.path().join(one)).unwrap();
        }
        let own = at.path().join("own");
        std::fs::write(own.join("home/auth.json"), "ours").unwrap();
        std::fs::write(at.path().join("other/home/auth.json"), "theirs").unwrap();
        let read = |name: &str| bytes(&own, name).map(|found| text(name, found).unwrap());
        assert_eq!(read("auth.json").unwrap().as_deref(), Some("ours"));
        assert_eq!(read("none").unwrap(), None);
        std::os::unix::fs::symlink("../../other/home", own.join("home/led")).unwrap();
        std::os::unix::fs::symlink("../../other/home/auth.json", own.join("home/one")).unwrap();
        for name in ["led/auth.json", "one"] {
            assert_eq!(read(name).unwrap_err().kind(), "HarnessSandboxed", "{name}");
        }
        nix::unistd::mkfifo(&own.join("home/pipe"), nix::sys::stat::Mode::S_IRWXU).unwrap();
        assert_eq!(read("pipe").unwrap(), None);
    }

    #[test]
    fn the_deeper_rule_decides_whatever_its_path_is_spelled_as() {
        use Access::{None as Never, Read, Write};
        let rules: Vec<_> = [
            ("/", Read),
            (".", Write),
            ("./.env", Never),
            ("vendor", Never),
            ("~/.ssh", Never),
            ("~/.ssh/known_hosts", Read),
            ("/srv/a", Never),
            ("/srv/a", Read),
        ]
        .map(|(path, access)| (path.to_owned(), access))
        .into();
        for (path, home, want) in [
            ("/etc/hosts", None, Read),
            ("/w/x", None, Write),
            ("/w/.env", None, Never),
            ("/w/x/../.env", None, Never),
            ("/w/vendor/x", None, Never),
            ("~/.ssh/id", None, Never),
            ("/home/a/.ssh/id", Some("/home/a"), Never),
            ("/home/a/.ssh/known_hosts", Some("/home/a"), Read),
            ("/srv/a/x", None, Read),
        ] {
            assert_eq!(level(&rules, path, "/w", home), want, "{path}");
        }
        assert_eq!(level(&rules[1..], "/etc/hosts", "/w", None), Never);
    }
}
