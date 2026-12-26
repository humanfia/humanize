//! The `workspace` and `slot` of a call, as this daemon knows them.

use std::collections::VecDeque;
use std::ffi::{OsStr, OsString};
use std::path::{Path, PathBuf};

use super::Ask;
use crate::places::Places;
use crate::rpc::RpcError;

/// Does what waits for the disk, or for a file's lock, beside what else the daemon does.
pub async fn aside<T: Send + 'static>(
    does: impl FnOnce() -> T + Send + 'static,
) -> Result<T, RpcError> {
    let done = tokio::task::spawn_blocking(does).await;
    done.map_err(|why| RpcError::internal(why.to_string()))
}

/// A path as it was said, `~` and `~<user>` expanded. None where there is no such home.
pub fn expanded(said: &str) -> Option<PathBuf> {
    // Spelled as a path is: with no `.` in it, and one `/` between two names.
    let plain = |at: PathBuf| at.components().collect::<PathBuf>();
    let Some(from) = said.strip_prefix('~') else {
        return Some(plain(PathBuf::from(said)));
    };
    let (user, rest) = from.split_once('/').unwrap_or((from, ""));
    let home = if user.is_empty() {
        crate::places::home()?
    } else {
        crate::places::rooted(nix::unistd::User::from_name(user).ok()??.dir)
    };
    Some(plain(home.join(rest.trim_start_matches('/'))))
}

/// A path as it was said, `~` expanded: refused where it is not absolute.
pub fn absolute(said: &str) -> Result<PathBuf, RpcError> {
    let at = expanded(said)
        .ok_or_else(|| RpcError::bad_request("Could not determine home directory."))?;
    if at.is_absolute() {
        return Ok(at);
    }
    let why = format!("Say the workspace as a whole path, not {said}.");
    Err(RpcError::bad_request(why))
}

/// A path with every link followed, as far as it is there: what is not there is kept as it was
/// said, but for the `..` in it.
pub fn resolved(at: &Path) -> String {
    let whole = at.canonicalize().unwrap_or_else(|_| followed(at));
    whole.to_string_lossy().into_owned()
}

/// The most links followed in one path, past which they are taken to go round.
const LINKS: usize = 40;

fn followed(at: &Path) -> PathBuf {
    let mut left: VecDeque<OsString> = std::env::current_dir()
        .unwrap_or_default()
        .join(at)
        .iter()
        .map(ToOwned::to_owned)
        .collect();
    let (mut there, mut links) = (PathBuf::from("/"), 0);
    while let Some(name) = left.pop_front() {
        if name == ".." {
            there.pop();
            continue;
        }
        if name == "." {
            continue;
        }
        let next = there.join(&name);
        match next.read_link() {
            Ok(to) if links < LINKS => {
                links += 1;
                for one in to.iter().rev() {
                    left.push_front(one.to_owned());
                }
            }
            _ => there = next,
        }
    }
    there
}

/// The `workspace` a call names. `gone` where one no longer there may still be named, as the
/// workspace of a host already held may.
pub fn named(ask: &Ask, gone: bool) -> Result<String, RpcError> {
    place(&ask.app.places, ask.text("workspace"), gone)
}

/// The workspace of a name, whole. `gone` as it is said of [`named`].
pub fn place(places: &Places, said: &str, gone: bool) -> Result<String, RpcError> {
    let at = absolute(said)?;
    if !gone && !at.is_dir() {
        if !owned_folderless(places, Path::new(&resolved(&at))) {
            let why = format!("There is no directory {}.", at.display());
            return Err(RpcError::not_found(why));
        }
        // Whoever cleans this machine took it: a folderless workspace is made again.
        crate::places::make_private_dir(&at).map_err(|why| RpcError::new(503, why.to_string()))?;
    }
    Ok(resolved(&at))
}

/// The directory of folderless workspaces, all of them this release's.
fn nofolder(places: &Places) -> PathBuf {
    Path::new(&resolved(&places.state)).join("nofolder")
}

/// Whether a whole path is a folderless workspace this release made.
fn owned_folderless(places: &Places, at: &Path) -> bool {
    let root = nofolder(places);
    at.parent() == Some(root.as_path()) && !root.is_symlink()
}

/// Whether a whole path is a folderless workspace, an earlier release's among them: nobody's
/// folder to pick.
pub fn folderless(places: &Places, at: &Path) -> bool {
    let temporary = PathBuf::from(resolved(&std::env::temp_dir()));
    let of = nix::unistd::getuid();
    let earlier = temporary.join(format!("humanize-{of}")).join("nofolder");
    let holds = |root: &Path| at.parent() == Some(root);
    let named = at.file_name().and_then(OsStr::to_str);
    let named = named.and_then(|name| name.strip_prefix("hmz-"));
    owned_folderless(places, at)
        || holds(&earlier)
        || holds(&temporary)
            && named.is_some_and(|made| {
                let plain = |one: u8| matches!(one, b'a'..=b'z' | b'0'..=b'9' | b'_');
                // `hmz-<date>` is somebody's own.
                let dated = made.bytes().all(|one| one.is_ascii_digit());
                made.len() == 8 && made.bytes().all(plain) && !dated
            })
}

/// The slot a call names; `chat:` and `exec:` alone too where `new`, for a new one.
pub fn slot(said: Option<&str>, new: bool) -> Result<String, RpcError> {
    let said = said.unwrap_or("");
    let held = said.split_once(':').is_some_and(|(kind, name)| {
        matches!(kind, "chat" | "ai" | "exec")
            && (1..=32).contains(&name.len())
            && name
                .bytes()
                .all(|one| matches!(one, b'0'..=b'9' | b'a'..=b'f'))
    });
    if said.is_empty() || held || new && matches!(said, "chat:" | "exec:") {
        return Ok(said.to_owned());
    }
    Err(RpcError::bad_request(format!("{said} is not a slot.")))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn what_is_not_there_is_resolved_as_far_as_it_is() {
        let root = tempfile::tempdir().unwrap();
        let root = root.path().canonicalize().unwrap();
        std::fs::create_dir_all(root.join("real/in")).unwrap();
        std::os::unix::fs::symlink("real/in", root.join("link")).unwrap();
        std::os::unix::fs::symlink("round", root.join("round")).unwrap();
        std::os::unix::fs::symlink("./real/./in", root.join("dotted")).unwrap();
        let at = |said: &str| resolved(&root.join(said));
        let whole = |said: &str| root.join(said).to_string_lossy().into_owned();
        assert_eq!(at("link"), whole("real/in"));
        assert_eq!(at("link/none"), whole("real/in/none"));
        assert_eq!(at("dotted/gone"), whole("real/in/gone"));
        assert_eq!(at("dotted/../gone"), whole("real/gone"));
        assert_eq!(at("link/../none/../other"), whole("real/other"));
        assert_eq!(at("none/./a/../b"), whole("none/b"));
        assert_eq!(at("round/x"), whole("round/x"));
    }

    #[test]
    fn a_path_is_spelled_plainly() {
        let said = |one: &str| absolute(one).unwrap().display().to_string();
        assert_eq!(said("/a//b/./c/"), "/a/b/c");
        assert_eq!(said("/a/../b"), "/a/../b");
        assert!(
            absolute("a/b")
                .unwrap_err()
                .message
                .contains("whole path, not a/b.")
        );
        assert!(absolute("~no-such-user-here/x").is_err());
        assert_eq!(
            said("~root"),
            nix::unistd::User::from_name("root")
                .unwrap()
                .unwrap()
                .dir
                .display()
                .to_string()
        );
    }

    #[test]
    fn folderless_workspaces_are_told_by_where_they_are() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        let made = places.nofolder().unwrap();
        assert!(folderless(&places, Path::new(&made)));
        let temporary = PathBuf::from(resolved(&std::env::temp_dir()));
        assert!(folderless(&places, &temporary.join("hmz-abc_1234")));
        for one in ["hmz-20260101", "hmz-abc", "other"] {
            assert!(!folderless(&places, &temporary.join(one)), "{one}");
        }
        // As 0.3 made them, by the user they were made for.
        let of = nix::unistd::getuid().as_raw();
        let earlier = temporary.join(format!("humanize-{of}/nofolder"));
        assert!(folderless(&places, &earlier.join("tmp1")));
        for one in [
            earlier.clone(),
            earlier.join("tmp1/deeper"),
            temporary.join(format!("humanize-{}/nofolder/tmp1", of + 1)),
        ] {
            assert!(!folderless(&places, &one), "{}", one.display());
        }
    }
}
