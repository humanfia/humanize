//! Putting coganchor on a target.
//!
//! The target is asked its `uname -sm` once; the binary built for that OS and architecture is
//! found beside this one -- `<shelf>/<os>-<arch>/coganchor`, where this one is
//! `<shelf>/<its os>-<its arch>/coganchor`, as the wheel's `bin/` directory lays them out -- and
//! piped down the road into `<cache>/coganchor-<digest16>`,
//! written aside and renamed, mode 0700, unless a file of that name is already there; files of
//! that pattern untouched for 14 days are swept.
//!
//! What makes that cheap: a binary is named by its digest, so a machine that already holds it is
//! only touched, and this process asks each machine once.

use std::collections::HashMap;
use std::ffi::OsString;
use std::fs;
use std::io;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

use sha2::{Digest, Sha256};

use crate::transport::Road;
use crate::transport::target::EXEC;

/// The directory of builds, one `<os>-<arch>/coganchor` per platform, where it is not the one
/// this program sits in ([`shelve`]).
static SHELF: Mutex<Option<PathBuf>> = Mutex::new(None);

/// How many hex digits of a binary's SHA-256 name it on a target. `transport._DIGEST`.
pub const DIGEST: usize = 16;

/// How many days a binary nothing has touched is kept on a target. `transport._KEPT_FOR`.
pub const KEPT_DAYS: u32 = 14;

/// Each target's `<os>-<arch>`, by its spelling, asked once per process.
static PROBED: Mutex<Option<HashMap<String, String>>> = Mutex::new(None);

/// Where each target holds each binary, by `(spelling, digest)`: a road walked twice is not
/// paid for twice. `transport._PUSHED`.
static PUSHED: Mutex<Option<HashMap<(String, String), String>>> = Mutex::new(None);

/// Each local build's digest, by path, size and modification time.
type Versions = HashMap<(PathBuf, u64, i64), String>;
static DIGESTS: Mutex<Option<Versions>> = Mutex::new(None);

/// Where coganchor is on the target behind `road`, shipping it there first if need be.
///
/// The path is the far side's own, `$HOME` already expanded there, so it can be run as one
/// word down any road. For a `local` target, and an `exec://` one with no prefix, whose
/// commands run here as they are, it is this very program.
pub fn installed(road: &Road) -> io::Result<String> {
    if road.target.scheme == "local" || (road.target.scheme == EXEC && road.prefix()?.is_empty()) {
        return Ok(myself()?.to_string_lossy().into_owned());
    }
    let described = road.target.describe();
    let platform = platform(road)?;
    let binary = build(&platform)?;
    let digest = digest(&binary)?;
    let key = (described.clone(), digest.clone());
    if let Some(path) = PUSHED
        .lock()
        .unwrap()
        .get_or_insert_with(HashMap::new)
        .get(&key)
    {
        return Ok(path.clone());
    }
    let carried = fs::read(&binary)?;
    // What is sent is what is named, even for a build replaced since it was digested.
    let digest = hex::encode(Sha256::digest(&carried))[..DIGEST].to_owned();
    let key = (described.clone(), digest.clone());
    let script = installing(&road.cache(), &digest, carried.len() as u64, road.owned());
    let argv: Vec<OsString> = ["/bin/sh", "-c", &script, "coganchor"]
        .into_iter()
        .map(OsString::from)
        .collect();
    let result = road.run(&argv, &carried, None)?;
    let said = String::from_utf8_lossy(&result.stdout);
    // A cache named outright (a container's `/tmp/hmz`) is where the binary is, spelled
    // as every later command on that road will spell it; only one under `$HOME` needs the
    // target's own expansion of it, which is what the script prints last.
    let cache = road.cache();
    let path = if cache.starts_with('/') {
        format!("{}/coganchor-{digest}", cache.trim_end_matches('/'))
    } else {
        said.lines().last().unwrap_or("").trim().to_owned()
    };
    if !result.status.success() || !path.starts_with('/') {
        return Err(io::Error::other(format!(
            "could not install coganchor on {described}: {}",
            String::from_utf8_lossy(&result.stderr).trim()
        )));
    }
    PUSHED
        .lock()
        .unwrap()
        .get_or_insert_with(HashMap::new)
        .insert(key, path.clone());
    Ok(path)
}

/// The command line running `coganchor <args>` on the target behind `road`.
pub fn command(road: &Road, args: &[OsString]) -> io::Result<Vec<OsString>> {
    let mut argv = vec![OsString::from(installed(road)?)];
    argv.extend(args.iter().cloned());
    // A local road has no prefix: this is `[current_exe, ...args]` there.
    road.try_line(&argv)
}

/// Forgets what this process shipped to the machine behind `road`, for one that has been
/// replaced: a container made again under an old name holds nothing. Every spelling of that
/// machine is forgotten, whoever it named as using it. Port of `Road.forget`.
pub fn forget(road: &Road) {
    let named = machine(&road.target.describe());
    if let Some(pushed) = PUSHED.lock().unwrap().as_mut() {
        pushed.retain(|(spelled, _), _| machine(spelled) != named);
    }
    if let Some(probed) = PROBED.lock().unwrap().as_mut() {
        probed.retain(|spelled, _| machine(spelled) != named);
    }
}

/// The machine a spelling names: a docker target without the options that say who uses it,
/// and an `exec://` target by its name alone, whatever reaches it.
fn machine(spelled: &str) -> String {
    match crate::transport::Target::parse(spelled) {
        Ok(mut target) if target.scheme == "docker" || target.scheme == EXEC => {
            target.options.clear();
            target.describe()
        }
        _ => spelled.to_owned(),
    }
}

/// The target's `<os>-<arch>`, asked with `uname -sm` once per target per process.
pub fn platform(road: &Road) -> io::Result<String> {
    let described = road.target.describe();
    if let Some(known) = PROBED
        .lock()
        .unwrap()
        .get_or_insert_with(HashMap::new)
        .get(&described)
    {
        return Ok(known.clone());
    }
    // Through the shell, which finds `uname` on its PATH: a road such as `srun` may run the
    // program it is handed without looking it up.
    let probe = ["/bin/sh", "-c", "exec uname -sm"].map(OsString::from);
    let result = road.run(&probe, b"", None)?;
    let said = String::from_utf8_lossy(&result.stdout);
    let words: Vec<&str> = said.split_whitespace().collect();
    let found = match (result.status.success(), words.as_slice()) {
        (true, [system, machine]) => named(system, machine),
        _ => None,
    };
    let Some(found) = found else {
        return Err(io::Error::other(format!(
            "could not tell what {described} is: `uname -sm` said {:?}{}",
            said.trim(),
            match String::from_utf8_lossy(&result.stderr).trim() {
                "" => String::new(),
                error => format!(" ({error})"),
            }
        )));
    };
    PROBED
        .lock()
        .unwrap()
        .get_or_insert_with(HashMap::new)
        .insert(described, found.clone());
    Ok(found)
}

/// The directory under `bin/` holding the build for a machine, as `uname -sm` names it:
/// `linux` or `darwin`, then `x86_64` or `aarch64`.
pub fn named(system: &str, machine: &str) -> Option<String> {
    let os = system.trim().to_lowercase();
    let arch = match machine.trim().to_lowercase().as_str() {
        "x86_64" | "amd64" => "x86_64",
        "aarch64" | "arm64" => "aarch64",
        _ => return None,
    };
    matches!(os.as_str(), "linux" | "darwin").then(|| format!("{os}-{arch}"))
}

/// This machine's `<os>-<arch>`.
pub fn here() -> Option<String> {
    let uts = nix::sys::utsname::uname().ok()?;
    named(
        &uts.sysname().to_string_lossy(),
        &uts.machine().to_string_lossy(),
    )
}

/// Makes `dir` the directory of builds for this process, in place of the one this program sits
/// in: for a program embedding coganchor, and for tests.
pub fn shelve(dir: impl Into<PathBuf>) {
    *SHELF.lock().unwrap() = Some(dir.into());
}

/// The directory of builds: the one [`shelve`] named, else the one this program sits in where
/// it is `<shelf>/<os>-<arch>/coganchor`, as the wheel lays its builds out.
fn shelf() -> Option<PathBuf> {
    if let Some(named) = SHELF.lock().unwrap().clone() {
        return Some(named);
    }
    let me = myself().ok()?;
    let platform = me.parent()?;
    let named = platform.file_name()?.to_str()?;
    (me.file_name()? == "coganchor" && named.contains('-'))
        .then(|| platform.parent())?
        .map(Path::to_path_buf)
}

/// The local build of coganchor for `platform`: `<shelf>/<platform>/coganchor` where that is
/// a file, else this very program where it was built for that platform.
pub fn build(platform: &str) -> io::Result<PathBuf> {
    let listed = shelf().map(|dir| dir.join(platform).join("coganchor"));
    if let Some(path) = &listed
        && path.is_file()
    {
        return Ok(path.clone());
    }
    if here().as_deref() == Some(platform) {
        return myself();
    }
    Err(io::Error::new(
        io::ErrorKind::NotFound,
        match listed {
            Some(path) => format!(
                "no coganchor built for {platform}: {} is not a file",
                path.display()
            ),
            None => format!("no coganchor built for {platform}: no builds are beside this one"),
        },
    ))
}

/// This program, as this program runs it again.
///
/// Linux can append ` (deleted)` to the path of a program whose directory entry it has let go
/// of: one replaced or removed on disk while it runs, and one whose entry a network file system
/// dropped, the file still there under its name. In the second case the path is still this
/// program's, and is what names it ([`kept`]). Otherwise, as ever, `/proc/self/exe`, which still
/// opens and runs what is running, where the path is no file.
pub(crate) fn myself() -> io::Result<PathBuf> {
    let said = std::env::current_exe()?;
    let running = Path::new("/proc/self/exe");
    Ok(match kept(&said, running) {
        Some(kept) => kept,
        None if running.exists() => running.to_owned(),
        None => said,
    })
}

/// This program, by the path the kernel says it has: the path that still names it, as
/// [`myself`] keeps it, and otherwise, as ever, the kernel's path as it is.
pub(crate) fn my_path() -> io::Result<PathBuf> {
    let said = std::env::current_exe()?;
    Ok(kept(&said, Path::new("/proc/self/exe")).unwrap_or(said))
}

/// The path that still names a running program whose path the kernel gives as `said`: `said`
/// where it is a file; else, where it ends in ` (deleted)`, the path without that ending where
/// that is still the very file `running` opens, told by device and inode; else None.
fn kept(said: &Path, running: &Path) -> Option<PathBuf> {
    use std::os::unix::ffi::OsStrExt;

    if said.exists() {
        return Some(said.to_owned());
    }
    let kept = PathBuf::from(std::ffi::OsStr::from_bytes(
        said.as_os_str().as_bytes().strip_suffix(b" (deleted)")?,
    ));
    let (named, opened) = (fs::metadata(&kept).ok()?, fs::metadata(running).ok()?);
    ((named.dev(), named.ino()) == (opened.dev(), opened.ino())).then_some(kept)
}

/// The digest in a build's file name when running from a target's cache.
pub(crate) fn shipped_digest(path: &Path) -> Option<&str> {
    path.file_name()
        .and_then(|name| name.to_str())
        .and_then(|name| name.strip_prefix("coganchor-"))
        .filter(|digest| {
            digest.len() == DIGEST
                && digest
                    .bytes()
                    .all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
        })
}

/// What names the build this program is, as a shared anchor and `attach anchor` compare it:
/// `<digest16>` where it runs as the `coganchor-<digest16>` a controller shipped, else the
/// first [`DIGEST`] hex digits of the SHA-256 of its path, size and modification time -- a
/// build not shipped (a controller's own, on its own machine) is told apart from another
/// without reading it whole.
pub fn own() -> io::Result<String> {
    if let Some(digest) = shipped_digest(&my_path().or_else(|_| myself())?) {
        return Ok(digest.to_owned());
    }
    let path = myself()?;
    let found = fs::metadata(&path)?;
    let said = format!(
        "{}\0{}\0{}.{}",
        path.display(),
        found.size(),
        found.mtime(),
        found.mtime_nsec()
    );
    Ok(hex::encode(Sha256::digest(said.as_bytes()))[..DIGEST].to_owned())
}

/// The first [`DIGEST`] hex digits of a file's SHA-256, worked out once per version of it.
pub fn digest(path: &Path) -> io::Result<String> {
    let found = fs::metadata(path)?;
    let key = (
        path.to_owned(),
        found.size(),
        found.mtime_nsec() + found.mtime() * 1_000_000_000,
    );
    if let Some(known) = DIGESTS
        .lock()
        .unwrap()
        .get_or_insert_with(HashMap::new)
        .get(&key)
    {
        return Ok(known.clone());
    }
    let digest = hex::encode(Sha256::digest(fs::read(path)?))[..DIGEST].to_owned();
    DIGESTS
        .lock()
        .unwrap()
        .get_or_insert_with(HashMap::new)
        .insert(key, digest.clone());
    Ok(digest)
}

/// The `sh` script that installs the binary arriving on its input, run on the far side, which
/// prints where it is. Port of `_installing` and `python_command`'s `owned` checks.
///
/// `cache` is spelled as that machine's shell reads it, `$HOME` and all. Where `owned`, the
/// cache has to be a directory of the far side's user's alone before anything goes in it:
/// made with mode 0700, so that no inherited default ACL widens it, and refused where it is
/// somebody else's, or its group or anybody else may write it, rather than tightened. That
/// is asked of `find`, which such a machine needs, and a `find` that cannot say is a refusal
/// of its own. One case is left: a cache another user could write at some time may keep what
/// they put there, which the checks below cannot always tell from this user's own. Such a
/// cache should be replaced by an empty directory of this user's, 0700, before anybody else
/// has access.
///
/// A name is only a promise, as `_INSTALL_SOURCE` has it: what arrived and what is already
/// there are both checked against `size` and `digest` before they are believed (the digest
/// with `sha256sum` or `shasum` where that machine has one), so a stream cut short or a file
/// somebody else left under the name is never what runs -- in a cache nobody else could ever
/// write, as above. A binary already there that checks
/// out is only touched, so the sweep counts it as used, and its input left unread -- with
/// `touch -c -h`, which sets the time by name, where a plain `touch`, and uutils' with `-c`
/// alone, opens the file for writing and Linux refuses to run a file anybody has open so
/// (`Text file busy`); otherwise
/// it is written to a file of its own that `mktemp` makes beside it, `<file>.hmz-XXXXXX`
/// (a fleet coming up installs on one machine by the hundred), created exclusively under a
/// name nobody can know beforehand -- the install stops where none can be made --
/// and moved into place, so whoever runs it finds the whole binary or none.
/// If the destination is a directory or a link to one, the installer removes the staged
/// file and stops with an error before `mv` can put the file inside that directory.
/// Then every `coganchor-*` nothing has touched in [`KEPT_DAYS`] days goes.
pub fn installing(cache: &str, digest: &str, size: u64, owned: bool) -> String {
    let mut script = String::from("umask 077; ");
    script += &format!("d=\"{cache}\"; ");
    if owned {
        script += "mkdir -p -m 700 \"$d\" && [ -d \"$d\" ] && [ ! -L \"$d\" ] && \
                   [ -O \"$d\" ] || \
                   { echo \"coganchor: $d is not a directory this user owns\" >&2; exit 1; }; \
                   w=$(find \"$d\" -prune \\( -perm -020 -o -perm -002 \\) -print) || \
                   { echo \"coganchor: cannot tell who may write $d: find failed\" >&2; \
                     exit 1; }; \
                   [ -z \"$w\" ] || \
                   { echo \"coganchor: $d may be written by others than this user\" >&2; \
                     exit 1; }; \
                   chmod 700 \"$d\" || exit 1; ";
    } else {
        script += "mkdir -p \"$d\" || exit 1; ";
    }
    script += &format!("f=\"$d/coganchor-{digest}\"; ");
    script += &format!(
        "summed() {{ \
           if command -v sha256sum >/dev/null 2>&1; then s=$(sha256sum < \"$1\"); \
           elif command -v shasum >/dev/null 2>&1; then s=$(shasum -a 256 < \"$1\"); \
           else return 0; fi; \
           case \"$s\" in {digest}*) return 0 ;; esac; return 1; }}; \
         whole() {{ [ -f \"$1\" ] && [ ! -L \"$1\" ] && [ -O \"$1\" ] && \
           [ \"$(wc -c < \"$1\" | tr -d ' ')\" = {size} ] && summed \"$1\"; }}; "
    );
    script += &format!(
        "if whole \"$f\" && [ -x \"$f\" ] && touch -c -h \"$f\"; then :; else \
           t=$(mktemp \"$f.hmz-XXXXXX\") || \
           {{ echo \"coganchor: cannot make a file to install into in $d\" >&2; exit 1; }}; \
           fail() {{ rm -f \"$t\"; echo \"coganchor: $1\" >&2; exit 1; }}; \
           cat > \"$t\" && whole \"$t\" && chmod 700 \"$t\" || \
             fail \"what arrived at $f is not coganchor-{digest}\"; \
           [ ! -d \"$f\" ] || fail \"$f is a directory\"; \
           mv -f \"$t\" \"$f\" || fail \"cannot install coganchor at $f\"; \
         fi; "
    );
    script += &format!(
        "find \"$d\" -maxdepth 1 -type f -name 'coganchor-*' -mtime +{KEPT_DAYS} \
         -exec rm -f {{}} \\; 2>/dev/null; "
    );
    script += "printf '%s\\n' \"$f\"";
    script
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;
    use std::os::unix::fs::PermissionsExt;
    use std::process::{Command, Output, Stdio};

    #[test]
    fn platforms_are_named_as_binary_named_names_them() {
        assert_eq!(named("Linux", "x86_64").as_deref(), Some("linux-x86_64"));
        assert_eq!(named("Darwin", "arm64").as_deref(), Some("darwin-aarch64"));
        assert_eq!(named("Darwin", "x86_64").as_deref(), Some("darwin-x86_64"));
        assert_eq!(named(" linux ", "AMD64").as_deref(), Some("linux-x86_64"));
        assert_eq!(named("Linux", "aarch64").as_deref(), Some("linux-aarch64"));
        assert_eq!(named("FreeBSD", "amd64"), None);
        assert_eq!(named("Linux", "riscv64"), None);
        assert!(here().is_some());
    }

    #[test]
    fn this_machine_is_its_own_build() {
        assert_eq!(build(&here().unwrap()).unwrap(), myself().unwrap());
    }

    /// A build written anew at the path of another is not taken for that one.
    #[test]
    fn a_build_is_named_by_what_it_holds_now() {
        let dir = tempfile::tempdir().unwrap();
        let at = dir.path().join("coganchor");
        for (built, seconds) in [(&b"built"[..], 1), (b"again", 2), (b"longer now", 2)] {
            fs::write(&at, built).unwrap();
            let when = std::time::UNIX_EPOCH + std::time::Duration::from_secs(seconds);
            let file = fs::File::options().write(true).open(&at).unwrap();
            file.set_modified(when).unwrap();
            let named = &hex::encode(Sha256::digest(built))[..DIGEST];
            assert_eq!(digest(&at).unwrap(), named);
            assert_eq!(digest(&at).unwrap(), named);
        }
    }

    #[test]
    fn a_program_read_as_deleted_keeps_its_path_while_that_is_still_it() {
        let dir = tempfile::tempdir().unwrap();
        let (it, other) = (dir.path().join("coganchor"), dir.path().join("other"));
        fs::write(&it, b"running").unwrap();
        fs::write(&other, b"another").unwrap();
        // What opens the running program, as `/proc/self/exe` does: a link to it.
        let opens = dir.path().join("exe");
        std::os::unix::fs::symlink(&it, &opens).unwrap();
        let deleted = |path: &Path| PathBuf::from(format!("{} (deleted)", path.display()));
        // A path that is a file: that path.
        assert_eq!(kept(&it, &opens), Some(it.clone()));
        // A path read as deleted, the same file still under it: that path without the ending.
        assert_eq!(kept(&deleted(&it), &opens), Some(it.clone()));
        // Another file under the name, none, or nothing that opens the program: nothing kept.
        assert_eq!(kept(&deleted(&other), &opens), None);
        assert_eq!(kept(&deleted(&dir.path().join("gone")), &opens), None);
        assert_eq!(kept(&deleted(&it), &dir.path().join("nowhere")), None);
    }

    /// Runs the installer here, against `cache`, for a binary that is `meant`, fed `input`.
    fn install(cache: &Path, meant: &[u8], input: &[u8], owned: bool) -> Output {
        let digest = &hex::encode(Sha256::digest(meant))[..DIGEST];
        let script = installing(cache.to_str().unwrap(), digest, meant.len() as u64, owned);
        let mut child = Command::new("/bin/sh")
            .args(["-c", &script, "coganchor"])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        let _ = child.stdin.take().unwrap().write_all(input);
        child.wait_with_output().unwrap()
    }

    #[test]
    fn installs_once_and_then_touches() {
        let dir = tempfile::tempdir().unwrap();
        let cache = dir.path().join("c");
        let output = install(&cache, b"first", b"first", true);
        assert!(output.status.success());
        let path = String::from_utf8(output.stdout).unwrap().trim().to_owned();
        let digest = &hex::encode(Sha256::digest(b"first"))[..DIGEST];
        assert_eq!(
            path,
            cache.join(format!("coganchor-{digest}")).to_str().unwrap()
        );
        assert_eq!(fs::read(&path).unwrap(), b"first");
        assert_eq!(fs::metadata(&path).unwrap().mode() & 0o777, 0o700);
        assert_eq!(fs::metadata(&cache).unwrap().mode() & 0o777, 0o700);
        // There already: kept as it is, its input unread.
        let output = install(&cache, b"first", b"", false);
        assert!(output.status.success());
        assert_eq!(String::from_utf8(output.stdout).unwrap().trim(), path);
        assert_eq!(fs::read(&path).unwrap(), b"first");
        assert_eq!(fs::read_dir(&cache).unwrap().count(), 1);
    }

    #[test]
    fn what_does_not_check_out_is_not_believed() {
        let dir = tempfile::tempdir().unwrap();
        let cache = dir.path().join("c");
        // Cut short on the way: refused, and nothing left behind.
        let output = install(&cache, b"the whole binary", b"the whole", false);
        assert!(!output.status.success());
        assert!(String::from_utf8_lossy(&output.stderr).contains("is not coganchor-"));
        assert_eq!(fs::read_dir(&cache).unwrap().count(), 0);
        // Something else under its name: replaced.
        let digest = &hex::encode(Sha256::digest(b"the whole binary"))[..DIGEST];
        let named = cache.join(format!("coganchor-{digest}"));
        fs::write(&named, b"an impostor here").unwrap();
        fs::set_permissions(&named, fs::Permissions::from_mode(0o700)).unwrap();
        let output = install(&cache, b"the whole binary", b"the whole binary", false);
        assert!(output.status.success());
        assert_eq!(fs::read(&named).unwrap(), b"the whole binary");
    }

    #[test]
    fn refuses_a_directory_at_the_binary_path() {
        let cache = tempfile::tempdir().unwrap();
        let binary = b"binary";
        let digest = &hex::encode(Sha256::digest(binary))[..DIGEST];
        let named = cache.path().join(format!("coganchor-{digest}"));
        fs::create_dir(&named).unwrap();

        let output = install(cache.path(), binary, binary, false);
        assert_eq!(output.status.code(), Some(1));
        assert!(output.stdout.is_empty());
        assert_eq!(fs::read_dir(cache.path()).unwrap().count(), 1);
        assert_eq!(fs::read_dir(&named).unwrap().count(), 0);
    }

    #[test]
    fn a_cache_somebody_linked_or_others_may_write_is_refused() {
        let dir = tempfile::tempdir().unwrap();
        let real = dir.path().join("real");
        fs::create_dir(&real).unwrap();
        let link = dir.path().join("link");
        std::os::unix::fs::symlink(&real, &link).unwrap();
        let output = install(&link, b"x", b"x", true);
        assert!(!output.status.success());
        assert!(String::from_utf8_lossy(&output.stderr).contains("is not a directory"));
        assert_eq!(fs::read_dir(&real).unwrap().count(), 0);
        // This user's own, but its group may write it.
        fs::set_permissions(&real, fs::Permissions::from_mode(0o770)).unwrap();
        let output = install(&real, b"x", b"x", true);
        assert!(!output.status.success());
        assert_eq!(fs::read_dir(&real).unwrap().count(), 0);
        assert_eq!(fs::metadata(&real).unwrap().mode() & 0o777, 0o770);
    }
}
