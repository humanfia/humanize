//! Shipping coganchor down a road, against a fake `ssh` that runs what it is handed here, and
//! down `exec://` prefixes that are scripts of the test's own.
//!
//! The fake stands in for the far side as `hmz/tests/integration/doubles_anchor.py`'s does: it
//! skips ssh's options and the destination and runs the one command string with `/bin/sh`,
//! with `HOME` pointed at a directory of the test's own.

use std::ffi::OsString;
use std::fs;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;
use std::time::{Duration, SystemTime};

use coganchor::transport::{Road, Target, ship};

#[path = "common/alone.rs"]
mod alone;
mod common;

/// The scratch world every test here shares: the fake `ssh` first on `PATH`, `$HOME` for the
/// far side, and a directory of builds. Set up once, as the environment is the process's.
struct World {
    root: PathBuf,
    home: PathBuf,
    calls: PathBuf,
    build: PathBuf,
}

fn world() -> &'static World {
    static WORLD: OnceLock<World> = OnceLock::new();
    WORLD.get_or_init(|| {
        let root = tempfile::tempdir().unwrap().keep();
        let bin = root.join("bin");
        let home = root.join("home");
        let platform = ship::here().unwrap();
        let builds = root.join("builds");
        let build = builds.join(&platform).join("coganchor");
        fs::create_dir_all(&bin).unwrap();
        fs::create_dir_all(&home).unwrap();
        fs::create_dir_all(build.parent().unwrap()).unwrap();
        let calls = root.join("calls");
        let ssh = bin.join("ssh");
        common::write_executable(
            &ssh,
            "#!/bin/sh\n\
             echo \"$*\" >> \"$FAKE_CALLS\"\n\
             while [ $# -gt 0 ]; do\n\
               case \"$1\" in\n\
                 -o|-p|-F) shift 2 ;;\n\
                 -*) shift ;;\n\
                 *) shift; break ;;\n\
               esac\n\
             done\n\
             unset XDG_CACHE_HOME\n\
             HOME=\"$FAKE_HOME\" exec /bin/sh -c \"$1\"\n",
        );
        // Shipped and never run.
        common::write_executable(&build, "#!/bin/sh\nexit 1\n");
        let path = std::env::var("PATH").unwrap_or_default();
        // SAFETY: set once, before any test here reads the environment or starts a process.
        unsafe {
            std::env::set_var("PATH", format!("{}:{path}", bin.display()));
            std::env::set_var("FAKE_HOME", &home);
            std::env::set_var("FAKE_CALLS", &calls);
            std::env::remove_var("HUMANIZE_COGANCHOR");
        }
        ship::shelve(&builds);
        coganchor::transport::road::unshared();
        World {
            root,
            home,
            calls,
            build,
        }
    })
}

/// How many times the fake `ssh` has been run to `me@far` (the other test goes elsewhere).
fn calls() -> usize {
    fs::read_to_string(&world().calls).map_or(0, |said| {
        said.lines()
            .filter(|line| line.contains(" me@far "))
            .count()
    })
}

fn mtime(path: &str) -> SystemTime {
    fs::metadata(path).unwrap().modified().unwrap()
}

fn age(path: &Path, days: u64) {
    let then = SystemTime::now() - Duration::from_secs(days * 24 * 3600);
    fs::File::options()
        .append(true)
        .open(path)
        .unwrap()
        .set_modified(then)
        .unwrap();
}

#[test]
fn installs_once_and_reuses_it() {
    let world = world();
    let road = Road::to(&Target::parse("ssh://me@far:2222?F=/dev/null").unwrap());
    let before = calls();

    let path = ship::installed(&road).unwrap();
    let digest = ship::digest(&world.build).unwrap();
    let cache = world.home.join(".cache/hmz");
    assert_eq!(
        path,
        cache.join(format!("coganchor-{digest}")).to_str().unwrap()
    );
    assert_eq!(fs::read(&path).unwrap(), fs::read(&world.build).unwrap());
    assert_eq!(fs::metadata(&path).unwrap().mode() & 0o777, 0o700);
    // One probe, one install.
    assert_eq!(calls() - before, 2);

    // Asked again by this process: nothing crosses.
    assert_eq!(ship::installed(&road).unwrap(), path);
    assert_eq!(calls() - before, 2);

    // Asked by a process that has not been there: found, touched and not rewritten; and a
    // binary nobody has touched for weeks swept.
    let inode = fs::metadata(&path).unwrap().ino();
    age(Path::new(&path), 3);
    let stale = cache.join("coganchor-0000000000000000");
    fs::write(&stale, b"old").unwrap();
    age(&stale, 20);
    let fresh = cache.join("coganchor-1111111111111111");
    fs::write(&fresh, b"recent").unwrap();
    ship::forget(&road);
    assert_eq!(ship::installed(&road).unwrap(), path);
    assert_eq!(calls() - before, 4);
    assert_eq!(fs::metadata(&path).unwrap().ino(), inode);
    assert!(mtime(&path) > SystemTime::now() - Duration::from_secs(3600));
    assert!(!stale.exists());
    assert!(fresh.exists());
    let left: Vec<String> = fs::read_dir(&cache)
        .unwrap()
        .map(|entry| entry.unwrap().file_name().into_string().unwrap())
        .collect();
    assert_eq!(left.len(), 2, "{left:?}");

    // And the line that runs it there.
    let line = ship::command(
        &road,
        &[OsString::from("anchor"), OsString::from("--stdio")],
    )
    .unwrap();
    let last = line.last().unwrap().to_str().unwrap();
    assert_eq!(last, format!("exec {path} anchor --stdio"));
    assert_eq!(
        line[..5],
        ["ssh", "-o", "ControlPath=none", "-F", "/dev/null"]
    );
    let calls = fs::read_to_string(&world.calls).unwrap();
    assert!(calls.lines().all(|call| !call.starts_with("-G ")));
    let _ = &world.root;
}

/// Writes an executable `#!/bin/sh` script at `path`.
fn script(path: &Path, body: &str) {
    common::write_executable(path, &format!("#!/bin/sh\n{body}"));
}

/// How many lines a prefix script has logged to `log`.
fn logged(log: &Path) -> usize {
    fs::read_to_string(log).map_or(0, |said| said.lines().count())
}

#[test]
fn an_exec_prefix_is_probed_shipped_to_and_reused() {
    let world = world();
    let far = world.root.join("exec-home");
    fs::create_dir_all(&far).unwrap();
    // A prefix of somebody else's: it runs the words it is handed, under a home of its own.
    let prefix = world.root.join("prefix.sh");
    let log = world.root.join("prefix.log");
    script(
        &prefix,
        &format!(
            "echo \"$1\" >> '{}'\nunset XDG_CACHE_HOME\nexec env HOME='{}' \"$@\"\n",
            log.display(),
            far.display()
        ),
    );
    let spelled = format!("exec://far?argv={}", prefix.display());
    let road = Road::to(&Target::parse(&spelled).unwrap());

    let path = ship::installed(&road).unwrap();
    let digest = ship::digest(&world.build).unwrap();
    let cache = far.join(".cache/hmz");
    assert_eq!(
        path,
        cache.join(format!("coganchor-{digest}")).to_str().unwrap()
    );
    assert_eq!(fs::read(&path).unwrap(), fs::read(&world.build).unwrap());
    // One probe, one install, and nothing more when asked again.
    assert_eq!(logged(&log), 2);
    assert_eq!(ship::installed(&road).unwrap(), path);
    assert_eq!(logged(&log), 2);

    // Forgotten by its name, whatever reaches it: found there again, not rewritten.
    let inode = fs::metadata(&path).unwrap().ino();
    ship::forget(&Road::to(&Target::parse("exec://far").unwrap()));
    assert_eq!(ship::installed(&road).unwrap(), path);
    assert_eq!(logged(&log), 4);
    assert_eq!(fs::metadata(&path).unwrap().ino(), inode);

    let line = ship::command(&road, &[OsString::from("anchor")]).unwrap();
    let expected: Vec<OsString> = vec![
        prefix.clone().into_os_string(),
        OsString::from(&path),
        OsString::from("anchor"),
    ];
    assert_eq!(line, expected);
}

/// A machine nothing was built for is named as such, and nothing is put there.
#[test]
fn a_machine_there_is_no_build_for_is_sent_nothing() {
    let world = world();
    let far = world.root.join("other-home");
    fs::create_dir_all(&far).unwrap();
    let prefix = world.root.join("other.sh");
    let log = world.root.join("other.log");
    let (said, platform) = [
        ("Linux aarch64", "linux-aarch64"),
        ("Darwin arm64", "darwin-aarch64"),
    ]
    .into_iter()
    .find(|one| Some(one.1) != ship::here().as_deref())
    .unwrap();
    script(
        &prefix,
        &format!(
            "echo asked >> '{}'\ncase \"$*\" in *uname*) echo {said}; exit;; esac\n\
             unset XDG_CACHE_HOME\nexec env HOME='{}' \"$@\"\n",
            log.display(),
            far.display()
        ),
    );
    let spelled = format!("exec://other?argv={}", prefix.display());
    let road = Road::to(&Target::parse(&spelled).unwrap());

    let why = ship::installed(&road).unwrap_err().to_string();

    let named = format!("no coganchor built for {platform}");
    assert!(why.contains(&named), "{why}");
    assert_eq!(logged(&log), 1);
    assert_eq!(fs::read_dir(&far).unwrap().count(), 0);
}

/// A machine of another platform is sent the build of that one, and not this machine's.
#[test]
fn a_machine_is_sent_the_build_of_its_own_platform() {
    let world = world();
    let far = world.root.join("another-home");
    fs::create_dir_all(&far).unwrap();
    // Neither of those that there is to be no build for.
    let (said, platform) = [
        ("Darwin x86_64", "darwin-x86_64"),
        ("Linux x86_64", "linux-x86_64"),
    ]
    .into_iter()
    .find(|one| Some(one.1) != ship::here().as_deref())
    .unwrap();
    let shelf = world.build.parent().unwrap().parent().unwrap();
    let build = shelf.join(platform).join("coganchor");
    fs::create_dir_all(build.parent().unwrap()).unwrap();
    fs::write(&build, "#!/bin/sh\nexit 2\n").unwrap();
    let prefix = world.root.join("another.sh");
    script(
        &prefix,
        &format!(
            "case \"$*\" in *uname*) echo {said}; exit;; esac\n\
             unset XDG_CACHE_HOME\nexec env HOME='{}' \"$@\"\n",
            far.display()
        ),
    );
    let spelled = format!("exec://another?argv={}", prefix.display());
    let road = Road::to(&Target::parse(&spelled).unwrap());

    let path = ship::installed(&road).unwrap();

    assert_eq!(fs::read(&path).unwrap(), fs::read(&build).unwrap());
    let digest = ship::digest(&build).unwrap();
    assert!(path.ends_with(&format!("coganchor-{digest}")), "{path}");
}

/// An install that the far side ends badly is said, with what it wrote, and asked for again.
#[test]
fn an_install_that_fails_over_there_is_said_as_such() {
    let world = world();
    let far = world.root.join("full-home");
    fs::create_dir_all(&far).unwrap();
    let prefix = world.root.join("full.sh");
    let is_full = world.root.join("is-full");
    fs::write(&is_full, "").unwrap();
    script(
        &prefix,
        &format!(
            "case \"$*\" in *uname*) ;; *) if [ -e '{}' ]; then\n\
             cat > /dev/null; echo '/kept/there'; echo 'no space left' >&2; exit 3; fi;; esac\n\
             unset XDG_CACHE_HOME\nexec env HOME='{}' \"$@\"\n",
            is_full.display(),
            far.display()
        ),
    );
    let spelled = format!("exec://full?argv={}", prefix.display());
    let road = Road::to(&Target::parse(&spelled).unwrap());

    let why = ship::installed(&road).unwrap_err().to_string();

    assert!(why.contains("could not install coganchor on"), "{why}");
    assert!(why.ends_with(": no space left"), "{why}");
    fs::remove_file(&is_full).unwrap();
    ship::installed(&road).unwrap();
}

#[test]
fn an_exec_prefix_may_quote_and_name_its_cache() {
    let world = world();
    let far = world.root.join("quoting-home");
    let cache = world.root.join("named cache");
    fs::create_dir_all(&far).unwrap();
    // A prefix that hands what follows it to a shell, as ssh does.
    let prefix = world.root.join("quoting.sh");
    script(
        &prefix,
        &format!(
            "unset XDG_CACHE_HOME\nexec env HOME='{}' /bin/sh -c \"$1\"\n",
            far.display()
        ),
    );
    let spelled = format!(
        "exec://quoting?argv={}&quote=1&cache={}",
        prefix.display(),
        cache.display().to_string().replace(' ', "%20")
    );
    let road = Road::to(&Target::parse(&spelled).unwrap());
    let path = ship::installed(&road).unwrap();
    let digest = ship::digest(&world.build).unwrap();
    assert_eq!(
        path,
        cache.join(format!("coganchor-{digest}")).to_str().unwrap()
    );
    assert_eq!(fs::read(&path).unwrap(), fs::read(&world.build).unwrap());
    assert!(!far.join(".cache").exists());
}

#[test]
fn an_exec_target_with_no_prefix_is_this_machine() {
    let road = Road::to(&Target::parse("exec://here").unwrap());
    let me = std::env::current_exe().unwrap();
    assert_eq!(ship::installed(&road).unwrap(), me.to_str().unwrap());
}
