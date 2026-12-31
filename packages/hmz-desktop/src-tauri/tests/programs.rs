//! The programs of the app's release, put where a pipe is to be opened: on this machine, and on
//! that of an `ssh` which is a stand-in, and has a home of its own.
#![cfg(target_os = "macos")]
#![allow(dead_code)]

use std::collections::HashMap;
use std::ffi::OsString;
use std::fs;
use std::io::{BufRead, BufReader, Read};
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::{Mutex, MutexGuard, Once, PoisonError};
use std::time::{Duration, Instant, SystemTime};

use sha2::{Digest, Sha256};

#[path = "../src/child.rs"]
mod child;
#[path = "../src/hmz.rs"]
mod hmz;
#[path = "../src/install.rs"]
mod install;
#[path = "../src/programs.rs"]
mod programs;
#[path = "../src/shell_env.rs"]
mod shell_env;
#[path = "../src/wsl.rs"]
mod wsl;

#[path = "../src/pipes"]
mod pipes {
    pub mod place;
    pub mod route;
    pub mod stdio;

    use tokio::io::{AsyncRead, AsyncWrite};

    pub trait Io: AsyncRead + AsyncWrite + Unpin + Send {}
    impl<T: AsyncRead + AsyncWrite + Unpin + Send> Io for T {}
    pub type Stream = Box<dyn Io>;
}

use pipes::place::Place;
use pipes::route::Route;
use pipes::stdio::{Kids, Reached};
use programs::{Carrier, Machine, Release};

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

const VERSION: &str = "9.9.9";

/// Every program of a release.
const MEMBERS: [&str; 6] = [
    "hmz-daemon",
    "hmz-connector",
    "bin/linux-x86_64/coganchor",
    "bin/linux-aarch64/coganchor",
    "bin/darwin-x86_64/coganchor",
    "bin/darwin-aarch64/coganchor",
];

/// Where `ssh` leads: its host is a directory, which is the home there, and beside it is the
/// `PATH` there.
const SSH: &str = r#"#!/bin/sh
for told; do host=$there there=$told; done
if [ -e "$host/../lasts" ]; then
  # As `sshd` does, for as long as anything there may write to the session.
  /usr/bin/env -i HOME="$host" SHELL="$host/../bin/login" PATH="$host/../bin" /bin/sh -c "$told" | cat
  exit
fi
exec /usr/bin/env -i HOME="$host" SHELL="$host/../bin/login" PATH="$host/../bin" /bin/sh -c "$told"
"#;

/// Where `wsl.exe` leads: its distribution is a directory, as the host of `SSH` is, and the
/// default one is named beside it. What it says of itself is in UTF-16.
const WSL: &str = r#"#!/bin/sh
there=$(cat "${0%/*}/default" 2>/dev/null)
while [ "$1" != --exec ]; do
  [ "$1" != -d ] || { there=$2; shift; }
  shift
done
shift
[ -d "$there" ] || { printf 'N\0o\0n\0e\0.\0\r\0\n\0'; exit 255; }
exec /usr/bin/env -i HOME="$there" SHELL="$there/../bin/login" PATH="$there/../bin" TMPDIR="$there/../tmp" "$@"
"#;

/// The login shell of each machine, run as `login -lc COMMAND`: it reads the user's profile, and not
/// that of the machine these tests run on. A Mac's puts `/usr/bin` first, with a `curl` that asks
/// GitHub.
const LOGIN: &str = r#"#!/bin/sh
[ "$1" = -lc ] || exit 2
[ ! -f "$HOME/.profile" ] || . "$HOME/.profile"
eval "$2"
"#;

/// Held while a pipe is opened on the user's own machine, but by the test of several at once.
static ALONE: Mutex<()> = Mutex::new(());

/// Held by a test of the default distribution, with where `wsl.exe` is.
static DEFAULT: Mutex<Option<PathBuf>> = Mutex::new(None);

/// Leaves the archive the test has where it is told to.
const CURL: &str = r#"#!/bin/sh
while [ $# -gt 1 ]; do [ "$1" != -o ] || at=$2; shift; done
printf '%s\n' "$1" >> "$HOME/../asked"
exec cp "$HOME/../archive" "$at"
"#;

/// What the script takes, but for what fetches.
const TOOLS: [&str; 23] = [
    "cat", "chmod", "cp", "cut", "env", "getconf", "gzip", "head", "id", "ls", "mkdir", "mktemp",
    "mv", "ps", "readlink", "rm", "sed", "sh", "sleep", "tail", "tar", "true", "uname",
];

/// A machine: its home, the programs on its `PATH`, and the archive that can be had.
struct World {
    at: tempfile::TempDir,
    release: Release,
    /// Whether it is opened with another one.
    along: bool,
}

impl World {
    fn new(fetches: bool) -> World {
        static SSH_FIRST: Once = Once::new();
        SSH_FIRST.call_once(|| {
            let bin = tempfile::tempdir().unwrap().keep();
            program(&bin.join("ssh"), SSH);
            program(&bin.join("wsl.exe"), WSL);
            *lock(&DEFAULT) = Some(bin.clone());
            let path = std::env::var("PATH").unwrap();
            // SAFETY: before any thread of these tests reads it.
            unsafe { std::env::set_var("PATH", format!("{}:{path}", bin.display())) };
        });
        let at = tempfile::tempdir().unwrap();
        let (home, bin) = (at.path().join("home of o'neil"), at.path().join("bin"));
        fs::create_dir_all(&home).unwrap();
        fs::create_dir_all(&bin).unwrap();
        for tool in TOOLS.iter().chain(&["sha256sum", "shasum", "perl"]) {
            for dir in ["/usr/bin", "/bin", "/usr/sbin", "/sbin"] {
                let real = Path::new(dir).join(tool);
                if !real.exists() {
                    continue;
                }
                if *tool == "shasum" {
                    // By its own path: a Mac's may look beside itself for that of a version of
                    // Perl.
                    let runs = format!("#!/bin/sh\nexec {} \"$@\"\n", real.display());
                    program(&bin.join(tool), &runs);
                } else {
                    std::os::unix::fs::symlink(real, bin.join(tool)).unwrap();
                }
                break;
            }
        }
        program(&bin.join("login"), LOGIN);
        if fetches {
            program(&bin.join("curl"), CURL);
        }
        let made = at.path().join("made");
        for one in MEMBERS {
            let name = Path::new(one).file_name().unwrap().to_str().unwrap();
            let says = match name {
                "hmz-connector" => format!(
                    "#!/bin/sh\n[ \"$1\" = stdio ] && {{ echo \"$*\"; exec cat; }}\necho hmz-connector {VERSION}\n"
                ),
                _ => format!("#!/bin/sh\necho {name} {VERSION} 1\n"),
            };
            program(&made.join(one), &says);
        }
        let archive = at.path().join("archive");
        let packed = Command::new("tar")
            .arg("-czf")
            .arg(&archive)
            .arg("-C")
            .arg(&made)
            .args(MEMBERS)
            .status()
            .unwrap();
        assert!(packed.success());
        let sum = Sha256::digest(fs::read(&archive).unwrap());
        let sum: String = sum.iter().map(|b| format!("{b:02x}")).collect();
        let builds = [
            "linux-x86_64",
            "linux-aarch64",
            "darwin-x86_64",
            "darwin-aarch64",
        ];
        let sha256 = builds.map(|build| (build.to_owned(), sum.clone()));
        World {
            at,
            along: false,
            release: Release {
                version: VERSION.into(),
                sha256: HashMap::from(sha256),
            },
        }
    }

    fn home(&self) -> PathBuf {
        self.at.path().join("home of o'neil")
    }

    fn here(&self) -> Place {
        let set = |name: &str, value: OsString| (OsString::from(name), value);
        Place::Here(HashMap::from([
            set("HOME", self.home().into()),
            set("PATH", self.at.path().join("bin").into()),
            set("SHELL", self.at.path().join("bin/login").into()),
        ]))
    }

    fn there(&self) -> Place {
        let host: String =
            url::form_urlencoded::byte_serialize(self.home().to_str().unwrap().as_bytes())
                .collect();
        let host = host.replace('+', "%20");
        match Route::parse(&format!("ssh://{host}")).unwrap() {
            Route::Ssh(ssh) => Place::Ssh(ssh),
            other => panic!("{other:?}"),
        }
    }

    /// It as a distribution of WSL.
    fn wsl(&self) -> Place {
        Place::Wsl(Some(self.home().to_str().unwrap().to_owned()))
    }

    /// What the app does with the default distribution of WSL as it starts, which is this one.
    fn readied(&self, release: Option<&Release>) -> (Result<bool, install::Failed>, Vec<String>) {
        let at = lock(&DEFAULT);
        let default = at.as_ref().unwrap().join("default");
        fs::write(&default, self.home().to_str().unwrap()).unwrap();
        let told = Mutex::new(Vec::new());
        let fetches = |_: &str, _: Instant, _: &dyn Fn(usize)| Err("not fetched".to_owned());
        let tell = |step: &str| lock(&told).push(step.to_owned());
        let ready = install::ready(VERSION, release, false, &fetches, &tell);
        fs::remove_file(default).unwrap();
        (ready, told.into_inner().unwrap())
    }

    /// The archive, with one byte of it another.
    fn spoils(&self) {
        let archive = self.at.path().join("archive");
        let mut bytes = fs::read(&archive).unwrap();
        let middle = bytes.len() / 2;
        bytes[middle] ^= 1;
        fs::write(archive, bytes).unwrap();
    }

    fn programs(&self) -> PathBuf {
        self.home().join(".local/share/hmz/programs")
    }

    /// The releases there, and anything else in the directory of programs.
    fn held(&self) -> Vec<String> {
        let Ok(every) = fs::read_dir(self.programs()) else {
            return Vec::new();
        };
        let named = every.map(|one| one.unwrap().file_name().into_string().unwrap());
        let mut named: Vec<_> = named.collect();
        named.sort();
        named
    }

    fn whole(&self) {
        assert_eq!(self.held(), [VERSION]);
        for one in MEMBERS {
            let at = self.programs().join(VERSION).join(one);
            let mode = fs::metadata(&at).unwrap().permissions().mode();
            assert_eq!(mode & 0o777, 0o755, "{one}");
        }
    }

    /// Starts what carries a pipe at `place`, where the programs are.
    fn reaches(&self, kids: &Kids, place: &Place) -> Result<std::sync::Arc<child::Child>, String> {
        let reached = Reached {
            machine: Machine {
                kids,
                place,
                name: "box",
            },
            host: "box",
            version: VERSION,
            release: None,
            fetches: &|_, _: Instant, _| Err("not fetched".to_owned()),
            say: &|_, _| {},
            asked: None,
        };
        reached.opened(None)
    }

    /// Opens a pipe at `place`, as the app does: what `hmz-connector stdio` says first, and
    /// each state the page was told.
    fn opens(
        &self,
        place: &Place,
        release: Option<&Release>,
        answer: Option<bool>,
    ) -> (Result<String, String>, Vec<(String, String)>) {
        let _alone = (answer.is_none() && !self.along).then(|| lock(&ALONE));
        let told = Mutex::new(Vec::new());
        let kids = Kids::new();
        let route = format!("ssh://{}", self.at.path().display());
        let asked = || answer.unwrap();
        let opened = Reached {
            machine: Machine {
                kids: &kids,
                place,
                name: &route,
            },
            host: "box",
            version: &self.release.version,
            release,
            fetches: &|url, _: Instant, told| {
                assert!(url.starts_with("https://github.com/humanfia/humanize/releases/download/v9.9.9/hmz-daemon-9.9.9-"), "{url}");
                told(50);
                Ok(fs::read(self.at.path().join("archive")).unwrap())
            },
            say: &|state, detail| lock(&told).push((state.to_owned(), detail.to_owned())),
            asked: answer.is_some().then_some(&asked),
        }
        .opened(None)
        .map(|kid| {
            drop(kid.take_stdin());
            let mut said = String::new();
            // Its first line: what a login profile left holds it open.
            let mut out = BufReader::new(kid.take_stdout().unwrap());
            out.read_line(&mut said).unwrap();
            kid.wait().unwrap();
            said.trim().to_owned()
        });
        (opened, told.into_inner().unwrap())
    }
}

fn program(at: &Path, says: &str) {
    fs::create_dir_all(at.parent().unwrap()).unwrap();
    fs::write(at, says).unwrap();
    fs::set_permissions(at, PermissionsExt::from_mode(0o755)).unwrap();
}

/// An `hmz-connector` of another release, among the programs of that machine.
fn earlier(world: &World) {
    for one in ["hmz-daemon", "hmz-connector"] {
        let says = format!("#!/bin/sh\n[ \"$1\" = stdio ] && echo of 0.6.0 || echo {one} 0.6.0\n");
        program(&world.programs().join("0.6.0").join(one), &says);
    }
}

/// REQ-DESKTOP-003: this machine has none, and nobody is asked.
#[test]
fn req_desktop_003_the_programs_of_the_release_are_put_on_this_machine() {
    let world = World::new(true);
    let (opened, told) = world.opens(&world.here(), Some(&world.release), None);
    assert_eq!(opened.unwrap(), "stdio");
    world.whole();
    let told: Vec<_> = told.iter().map(|(_, detail)| detail.as_str()).collect();
    assert_eq!(told, ["Fetching hmz 9.9.9", "Unpacking hmz 9.9.9", ""]);

    // They are there now, and nothing is fetched again.
    let (opened, told) = world.opens(&world.here(), Some(&world.release), None);
    assert_eq!((opened.unwrap().as_str(), told), ("stdio", Vec::new()));
    let asked = fs::read_to_string(world.at.path().join("asked")).unwrap();
    assert_eq!(asked.lines().count(), 1, "{asked}");
}

/// REQ-DESKTOP-003, REQ-SDK-021: the release that the user's `hmz-daemon` is of stays on another
/// machine; on this one no link alone keeps a release.
#[test]
fn req_desktop_003_what_a_link_leads_to_stays_on_another_machine() {
    for here in [true, false] {
        let world = World::new(true);
        // Linux, where a daemon keeps its record in a directory of the login's.
        let profile = "export XDG_RUNTIME_DIR=\"$HOME\"\n";
        fs::write(world.home().join(".profile"), profile).unwrap();
        for (days, one) in [(3, "0.5.1"), (2, "0.5.2"), (1, "0.5.3")] {
            let at = world.programs().join(one);
            program(&at.join("hmz-daemon"), "#!/bin/sh\n");
            let then = SystemTime::now() - Duration::from_secs(days * 86400);
            fs::File::open(at).unwrap().set_modified(then).unwrap();
        }
        let link = world.home().join(".local/bin/hmz-daemon");
        fs::create_dir_all(link.parent().unwrap()).unwrap();
        std::os::unix::fs::symlink(world.programs().join("0.5.1/hmz-daemon"), &link).unwrap();
        let (place, answer) = match here {
            true => (world.here(), None),
            false => (world.there(), Some(true)),
        };
        let (opened, _) = world.opens(&place, Some(&world.release), answer);
        assert_eq!(opened.unwrap(), "stdio");
        let stays: &[&str] = match here {
            true => &["0.5.3", VERSION],
            false => &["0.5.1", "0.5.3", VERSION],
        };
        assert_eq!(world.held(), stays, "here: {here}");
    }
}

/// REQ-DESKTOP-003: a machine that can fetch none is sent them, once the user agreed.
#[test]
fn req_desktop_003_a_host_that_cannot_fetch_them_is_sent_them() {
    let world = World::new(false);
    let (opened, told) = world.opens(&world.there(), Some(&world.release), Some(true));
    assert_eq!(opened.unwrap(), "stdio");
    world.whole();
    assert_eq!(
        told[0],
        ("asking".into(), "hmz is not installed on box.".into())
    );
    let details: Vec<_> = told.iter().map(|(_, detail)| detail.as_str()).collect();
    assert!(details.contains(&"Fetching hmz 9.9.9: 50%"), "{details:?}");
    assert!(details.contains(&"Sending hmz 9.9.9: 100%"), "{details:?}");
}

/// REQ-DESKTOP-003: the user declines.
#[test]
fn req_desktop_003_nothing_is_written_on_a_host_whose_user_declines() {
    let world = World::new(true);
    let (opened, told) = world.opens(&world.there(), Some(&world.release), Some(false));
    assert_eq!(opened.unwrap_err(), "hmz is not installed on box.");
    assert_eq!(told.len(), 1, "{told:?}");
    assert_eq!(fs::read_dir(world.home()).unwrap().count(), 0);
}

/// REQ-DESKTOP-003: what another release has there stays, and carries the pipe on a no.
#[test]
fn req_desktop_003_what_another_release_put_there_stays() {
    let world = World::new(true);
    earlier(&world);
    let asks = world.opens(&world.there(), Some(&world.release), Some(false));
    assert_eq!(asks.0.unwrap(), "of 0.6.0");
    assert_eq!(
        asks.1,
        [(
            "asking".into(),
            "hmz 0.6.0 is there, and not hmz 9.9.9.".into()
        )]
    );
    assert_eq!(world.held(), ["0.6.0"]);
    // This machine is the user's own.
    let (opened, _) = world.opens(&world.here(), Some(&world.release), None);
    assert_eq!(opened.unwrap(), "stdio");
    assert_eq!(world.held(), ["0.6.0", VERSION]);
}

/// REQ-DESKTOP-004: one byte changed, whoever fetched it.
#[test]
fn req_desktop_004_an_archive_that_is_not_the_release_s_is_not_unpacked() {
    for fetches in [true, false] {
        let world = World::new(fetches);
        world.spoils();
        let (opened, _) = world.opens(&world.there(), Some(&world.release), Some(true));
        let why = opened.unwrap_err();
        assert!(
            why.contains("is not the archive this app was released with"),
            "{why}"
        );
        assert_eq!(world.held(), Vec::<String>::new());
    }
    // What was there before still carries the pipe, and why it is not the app's is said.
    let world = World::new(true);
    world.spoils();
    earlier(&world);
    let (opened, told) = world.opens(&world.here(), Some(&world.release), None);
    assert_eq!(opened.unwrap(), "of 0.6.0");
    let (_, last) = told.last().unwrap();
    assert!(
        last.starts_with("hmz 0.6.0 is there: hmz 9.9.9 could not be put there: "),
        "{last}"
    );
    assert_eq!(world.held(), ["0.6.0"]);
}

/// REQ-DESKTOP-003: an app of no release puts nothing anywhere.
#[test]
fn req_desktop_003_an_app_of_no_release_puts_nothing_anywhere() {
    let world = World::new(true);
    let (opened, told) = world.opens(&world.here(), None, None);
    assert_eq!(opened.unwrap_err(), "hmz is not installed on box.");
    assert_eq!((told, world.held()), (Vec::new(), Vec::new()));
    assert_eq!(Release::of("0.0.0"), None);
}

/// REQ-DESKTOP-003: closing the page stops what fetches them too, and leaves nothing half done.
#[test]
fn req_desktop_003_what_fetches_them_ends_with_the_pipe() {
    let world = World::new(true);
    let (pid, there) = (world.at.path().join("pid"), world.here());
    program(
        &world.at.path().join("bin/curl"),
        "#!/bin/sh\necho $$ > \"$HOME/../pid.new\"\nmv \"$HOME/../pid.new\" \"$HOME/../pid\"\nexec sleep 60\n",
    );
    let kids = Kids::new();
    let machine = Machine {
        kids: &kids,
        place: &there,
        name: "this machine",
    };
    let found = machine.probe(VERSION).unwrap();
    let begun = Instant::now();
    std::thread::scope(|scope| {
        let put = scope.spawn(|| {
            let sent = |_: &str, _: Instant, _: &dyn Fn(usize)| Err("not sent".to_owned());
            machine.provision(&world.release, &found, &sent, &|_| {})
        });
        while !pid.exists() {
            assert!(begun.elapsed().as_secs() < 30);
            std::thread::sleep(std::time::Duration::from_millis(20));
        }
        kids.end();
        assert!(put.join().unwrap().is_err());
    });
    assert!(begun.elapsed().as_secs() < 30);
    let pid = fs::read_to_string(pid).unwrap();
    let gone = || {
        let lives = Command::new("/bin/sh")
            .args(["-c", "kill -0 \"$0\" 2>/dev/null", pid.trim()])
            .status();
        !lives.unwrap().success()
    };
    for _ in 0..100 {
        if gone() {
            break;
        }
        std::thread::sleep(std::time::Duration::from_millis(20));
    }
    assert!(gone());
    assert_eq!(world.held(), Vec::<String>::new());
}

/// REQ-DESKTOP-003 (WSL with neither Python nor uv): as the app starts, and as it opens a pipe.
#[test]
fn req_desktop_003_the_programs_of_the_release_are_put_in_wsl() {
    let world = World::new(true);
    let (ready, told) = world.readied(Some(&world.release));
    assert_eq!(ready, Ok(true));
    assert_eq!(told, ["Fetching hmz 9.9.9", "Unpacking hmz 9.9.9"]);
    world.whole();
    assert_eq!(world.readied(Some(&world.release)), (Ok(true), Vec::new()));

    let world = World::new(false);
    let (opened, _) = world.opens(&world.wsl(), Some(&world.release), None);
    assert_eq!(opened.unwrap(), "stdio");
    world.whole();
}

/// What runs as a daemon in the test after it, which is this program by another name.
#[test]
#[ignore = "run by another test"]
fn a_daemon() {
    std::thread::sleep(std::time::Duration::from_secs(60));
}

/// REQ-DESKTOP-003 (Epics that another version runs).
#[test]
fn req_desktop_003_a_daemon_in_wsl_of_another_release_goes_on() {
    let world = World::new(true);
    earlier(&world);
    let of = world.programs().join("0.5.0/hmz-daemon");
    program(&of, "");
    fs::remove_file(&of).unwrap();
    fs::copy(std::env::current_exe().unwrap(), &of).unwrap();
    // The older of the two: that its daemon runs is all that keeps it.
    let then = SystemTime::now() - Duration::from_secs(86400);
    let older = fs::File::open(of.parent().unwrap()).unwrap();
    older.set_modified(then).unwrap();
    let mut daemon = Command::new(&of)
        .args(["--exact", "--ignored", "a_daemon"])
        .stdout(std::process::Stdio::null())
        .spawn()
        .unwrap();
    // SAFETY: it answers a number.
    let uid = unsafe { libc::getuid() };
    let machine = world.at.path().join(format!("tmp/hmz-{uid}"));
    fs::create_dir_all(&machine).unwrap();
    fs::set_permissions(&machine, PermissionsExt::from_mode(0o700)).unwrap();
    let record = format!("{{\n  \"pid\": {}\n}}\n", daemon.id());
    fs::write(machine.join("daemon.json"), record).unwrap();

    let ready = world.readied(Some(&world.release)).0;
    let goes_on = daemon.try_wait().unwrap().is_none();
    daemon.kill().unwrap();
    daemon.wait().unwrap();
    assert_eq!(ready, Ok(true));
    assert!(goes_on);
    assert_eq!(world.held(), ["0.5.0", "0.6.0", VERSION]);
}

/// REQ-DESKTOP-004 (One byte changed): in WSL, where the app says so, and whether what is there
/// can be used instead.
#[test]
fn req_desktop_004_an_install_in_wsl_that_fails_is_said() {
    for has in [false, true] {
        let world = World::new(true);
        world.spoils();
        if has {
            earlier(&world);
        }
        let failed = world.readied(Some(&world.release)).0.unwrap_err();
        assert!(
            failed
                .said
                .contains("is not the archive this app was released with"),
            "{failed:?}"
        );
        assert_eq!(failed.keep, has);
        assert_eq!(world.held(), if has { vec!["0.6.0"] } else { vec![] });
    }
}

/// What `wsl.exe` says of itself reaches the user as it was said.
#[test]
fn a_distribution_that_is_not_there_is_said() {
    let world = World::new(true);
    let nowhere = Place::Wsl(Some("nowhere".into()));
    let (opened, _) = world.opens(&nowhere, Some(&world.release), None);
    let why = opened.unwrap_err();
    assert!(why.ends_with("could not be reached: None."), "{why:?}");
}

/// REQ-DESKTOP-003: a login profile that leaves something running, which holds what the script
/// writes to, is waited for by nobody, and what it started goes on.
#[test]
fn req_desktop_003_what_a_profile_leaves_running_is_not_waited_for() {
    let world = World::new(true);
    let pids = world.at.path().join("pids");
    let leaves = "(sleep 60 >/dev/null 2>&1 & echo $! >>\"$HOME/../pids\")\n";
    fs::write(world.home().join(".profile"), leaves).unwrap();
    let begun = Instant::now();
    for place in [world.here(), world.there(), world.wsl()] {
        let (opened, _) = world.opens(&place, Some(&world.release), Some(true));
        assert_eq!(opened.unwrap(), "stdio");
    }
    let took = begun.elapsed().as_secs();
    let pids = fs::read_to_string(pids).unwrap();
    for pid in pids.lines() {
        let ended = Command::new("kill").arg(pid).status().unwrap();
        assert!(ended.success(), "{pid} was ended");
    }
    assert!(took < 30, "{took} s");
}

/// A download ends with whoever waits for it, and where nothing of it comes.
#[test]
fn a_download_that_nobody_waits_for_or_that_stalls_ends() {
    use std::sync::atomic::{AtomicBool, Ordering};
    use std::time::Duration;

    struct Stalls(bool);
    impl Read for Stalls {
        fn read(&mut self, into: &mut [u8]) -> std::io::Result<usize> {
            let first = std::mem::take(&mut self.0);
            std::thread::sleep(Duration::from_secs(if first { 0 } else { 60 }));
            into[0] = b'x';
            Ok(1)
        }
    }
    let over = AtomicBool::new(false);
    for waits in [true, false] {
        let begun = Instant::now();
        let silence = Duration::from_secs(if waits { 1 } else { 60 });
        let mut came = 0;
        let ended = programs::received(
            Stalls(true),
            &|| over.load(Ordering::SeqCst),
            silence,
            &mut |piece| {
                came += piece.len();
                over.store(!waits, Ordering::SeqCst);
            },
        );
        let why = ended.unwrap_err();
        let said = if waits {
            "nothing came for 1 s"
        } else {
            "nobody waits"
        };
        assert!(why.contains(said), "{why}");
        assert_eq!(came, 1);
        assert!(begun.elapsed().as_secs() < 20);
    }
    let whole = programs::received(
        &b"whole"[..],
        &|| false,
        Duration::from_secs(9),
        &mut |_| (),
    );
    assert_eq!(whole, Ok(()));
}

/// An `hmz` of a version that Python writes so, with nothing of its programs there, which writes
/// down what it is asked. One of 0.5 would carry a pipe.
fn alone(world: &World, says: &str) {
    let says = format!(
        "#!/bin/sh\necho \"$*\" >>\"$HOME/../hmz-asked\"\n\
         case $* in --version) echo hmz {says} ;; 'connector stdio'*) echo of it ;; esac\n"
    );
    program(&world.at.path().join("bin/hmz"), &says);
}

/// What that `hmz` was asked: its version, and nothing else.
fn asked_its_version(world: &World) {
    let asked = fs::read_to_string(world.at.path().join("hmz-asked")).unwrap();
    assert!(asked.lines().all(|one| one == "--version"), "{asked}");
}

/// REQ-DESKTOP-003, INV-DESKTOP-002: an `hmz` alone, of whichever release, is asked about, and
/// carries no pipe where the user would not have the programs; a beta too, whose version Python
/// writes in a way of its own.
#[test]
fn req_desktop_003_a_host_with_an_hmz_alone_is_given_the_programs() {
    let detail = |of: &str| {
        (
            "asking".to_owned(),
            format!("hmz {of} is there, and has no hmz-connector."),
        )
    };
    for (tag, says) in [
        (VERSION, VERSION),
        ("9.9.9-beta.2", "9.9.9b2"),
        ("9.9.9-alpha.1", "9.9.9a1"),
        ("0.5.1", "0.5.1"),
    ] {
        let world = World::new(true);
        alone(&world, says);
        // A no is not kept: with nothing to go on with, the next pipe asks again.
        for _ in 0..2 {
            let (opened, told) = world.opens(&world.there(), Some(&world.release), Some(false));
            let why = format!("hmz {tag} on box has no hmz-connector, which a connection needs.");
            assert_eq!(opened.unwrap_err(), why);
            assert_eq!((told, world.held()), (vec![detail(tag)], Vec::new()));
        }
        let (opened, told) = world.opens(&world.there(), Some(&world.release), Some(true));
        assert_eq!(opened.unwrap(), "stdio");
        assert_eq!(told[0], detail(tag));
        world.whole();
        asked_its_version(&world);
    }
}

/// REQ-DESKTOP-003: where the programs cannot be put beside an `hmz` alone, nothing carries a pipe,
/// and why is said; nor does anything for an app of no release, which has none to put there.
#[test]
fn req_desktop_003_an_hmz_alone_carries_nothing() {
    let world = World::new(true);
    world.spoils();
    alone(&world, "0.5.1");
    let (opened, _) = world.opens(&world.there(), Some(&world.release), Some(true));
    let why = opened.unwrap_err();
    assert!(
        why.contains("is not the archive this app was released with"),
        "{why}"
    );
    let (opened, told) = world.opens(&world.there(), None, Some(true));
    assert_eq!(
        opened.unwrap_err(),
        "hmz 0.5.1 on box has no hmz-connector, which a connection needs."
    );
    assert_eq!((told, world.held()), (Vec::new(), Vec::new()));
    asked_its_version(&world);
}

/// REQ-DESKTOP-003: on this machine and in WSL nobody is asked.
#[test]
fn req_desktop_003_an_hmz_alone_on_the_user_s_own_machine_is_joined_unasked() {
    for in_wsl in [false, true] {
        let world = World::new(true);
        alone(&world, "0.5.1");
        let place = if in_wsl { world.wsl() } else { world.here() };
        let (opened, told) = world.opens(&place, Some(&world.release), None);
        assert_eq!(opened.unwrap(), "stdio");
        assert!(told.iter().all(|(state, _)| state != "asking"), "{told:?}");
        world.whole();
        asked_its_version(&world);
    }
}

/// REQ-DESKTOP-003: a pipe ends with the `hmz-connector` on the host, though what a login profile
/// left there holds the session open, and with it `ssh`; why it ended is what that said last.
#[test]
fn a_pipe_over_ssh_ends_with_its_carrier() {
    let world = World::new(true);
    fs::write(world.at.path().join("lasts"), "").unwrap();
    let leaves = "(sleep 60 >/dev/null 2>&1 & echo $! >>\"$HOME/../pids\")\n";
    fs::write(world.home().join(".profile"), leaves).unwrap();
    let runtime = tokio::runtime::Builder::new_current_thread();
    let runtime = { runtime }.enable_all().build().unwrap();
    let mut took = Vec::new();
    for (does, hears, why) in [
        (
            "echo '{\"hmz\":\"stdio/1\"}'; read one; echo \"$one\"; echo it stopped >&2; exit 3",
            "hi\n",
            "it stopped",
        ),
        ("echo no daemon >&2; exit 1", "", "no daemon"),
    ] {
        let says = format!(
            "#!/bin/sh\n[ \"$1\" = stdio ] || {{ echo hmz-connector {VERSION}; exit; }}\n{does}\n"
        );
        program(&world.programs().join(VERSION).join("hmz-connector"), &says);
        let begun = Instant::now();
        let (kids, place, said) = (Kids::new(), world.there(), pipes::stdio::Said::default());
        let heard = runtime.block_on(async {
            use tokio::io::{AsyncReadExt, AsyncWriteExt};
            let kid = world.reaches(&kids, &place).unwrap();
            let mut pipe = pipes::stdio::carried(&kid, &said, Some(place), None).unwrap();
            pipe.write_all(b"hi\n").await.unwrap();
            let mut heard = String::new();
            pipe.read_to_string(&mut heard).await.unwrap();
            heard
        });
        assert_eq!((heard.as_str(), lock(&said).as_str()), (hears, why));
        took.push(begun.elapsed().as_secs());
        kids.end();
    }
    let pids = fs::read_to_string(world.at.path().join("pids")).unwrap();
    for pid in pids.lines() {
        let _ = Command::new("kill").arg(pid).status().unwrap();
    }
    assert!(took.iter().all(|took| *took < 15), "{took:?} s");
}

/// REQ-DESKTOP-003: several pipes to this machine at once, of which one puts them there: the
/// others are said to wait for that.
#[test]
fn req_desktop_003_a_pipe_that_waits_for_another_says_so() {
    let _alone = lock(&ALONE);
    let mut world = World::new(true);
    world.along = true;
    let world = world;
    let begun = world.at.path().join("begun");
    let slow = CURL.replace(
        "exec cp",
        ": >\"$HOME/../begun\"\nwhile [ ! -e \"$HOME/../go\" ]; do sleep 0.1; done\nexec cp",
    );
    program(&world.at.path().join("bin/curl"), &slow);
    std::thread::scope(|scope| {
        let one = scope.spawn(|| world.opens(&world.here(), Some(&world.release), None));
        let since = Instant::now();
        while !begun.exists() {
            assert!(since.elapsed().as_secs() < 30, "nothing is fetched");
            std::thread::sleep(std::time::Duration::from_millis(20));
        }
        let other = scope.spawn(|| world.opens(&world.here(), Some(&world.release), None));
        std::thread::sleep(std::time::Duration::from_secs(2));
        fs::write(world.at.path().join("go"), "").unwrap();
        assert_eq!(one.join().unwrap().0.unwrap(), "stdio");
        let (opened, told) = other.join().unwrap();
        assert_eq!(opened.unwrap(), "stdio");
        assert_eq!(told[0], ("installing".into(), "hmz 9.9.9".into()));
        assert_eq!(told.last().unwrap(), &("connecting".into(), String::new()));
    });
}

/// REQ-DESKTOP-003: what is there of the release before it is asked about is found by itself.
#[test]
fn req_desktop_003_a_probe_changes_nothing() {
    let world = World::new(true);
    let (kids, place) = (Kids::new(), world.there());
    let machine = Machine {
        kids: &kids,
        place: &place,
        name: "box",
    };
    assert_eq!(machine.probe(VERSION).unwrap().carrier, Carrier::None);
    assert_eq!(fs::read_dir(world.home()).unwrap().count(), 0);
}

/// REQ-DESKTOP-003: the app and the SDK run one script, byte for byte; and what `wsl.exe` is
/// handed with it is short enough for Windows to start.
#[test]
fn req_desktop_003_the_script_is_the_sdk_s() {
    let sdk =
        Path::new(env!("CARGO_MANIFEST_DIR")).join("../../hmz-sdk-python/src/hmz/sdk/programs.sh");
    assert_eq!(programs::script::SCRIPT, fs::read_to_string(sdk).unwrap());
    let url = format!("https://github.com/{}", "x".repeat(200));
    // And what `ssh` is, for a server that takes no command of 9000 characters.
    let place = programs::script::asks("place", &[&"t".repeat(40), VERSION, &"f".repeat(64)]);
    assert!(programs::script::told(&place).len() < 9000);
    let argv = programs::script::asks("fetch", &[&"t".repeat(64), &"9".repeat(60), &url]);
    let long = |line: &str| line.len() + line.matches(['"', '\\']).count();
    assert!(long(&programs::script::told(&argv)) < 30_000);
    assert!(argv.iter().map(|one| long(one) + 3).sum::<usize>() < 30_000);
}
