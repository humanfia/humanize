//! The programs of the app's release, put where a pipe is to be opened: on this machine, and on
//! that of an `ssh` which is a stand-in, and has a home of its own.
#![cfg(target_os = "macos")]
#![allow(dead_code)]

use std::collections::HashMap;
use std::ffi::OsString;
use std::fs;
use std::io::Read;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::{Mutex, MutexGuard, Once, PoisonError};
use std::time::Instant;

use sha2::{Digest, Sha256};

#[path = "../src/child.rs"]
mod child;
#[path = "../src/hmz.rs"]
mod hmz;
#[path = "../src/programs.rs"]
mod programs;
#[path = "../src/shell_env.rs"]
mod shell_env;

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
exec /usr/bin/env -i HOME="$host" SHELL=/bin/sh PATH="$host/../bin" /bin/sh -c "$told"
"#;

/// Leaves the archive the test has where it is told to.
const CURL: &str = r#"#!/bin/sh
while [ $# -gt 1 ]; do [ "$1" != -o ] || at=$2; shift; done
printf '%s\n' "$1" >> "$HOME/../asked"
exec cp "$HOME/../archive" "$at"
"#;

/// What the script takes, but for what fetches.
const TOOLS: [&str; 21] = [
    "cat", "chmod", "cp", "cut", "env", "getconf", "gzip", "head", "id", "ls", "mkdir", "mktemp",
    "mv", "ps", "readlink", "rm", "sed", "sh", "tail", "tar", "uname",
];

/// A machine: its home, the programs on its `PATH`, and the archive that can be had.
struct World {
    at: tempfile::TempDir,
    release: Release,
}

impl World {
    fn new(fetches: bool) -> World {
        static SSH_FIRST: Once = Once::new();
        SSH_FIRST.call_once(|| {
            let bin = tempfile::tempdir().unwrap().keep();
            program(&bin.join("ssh"), SSH);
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
                if real.exists() {
                    std::os::unix::fs::symlink(real, bin.join(tool)).unwrap();
                    break;
                }
            }
        }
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
            set("SHELL", "/bin/sh".into()),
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

    /// Opens a pipe at `place`, as the app does: what `hmz-connector stdio` says first, and
    /// each state the page was told.
    fn opens(
        &self,
        place: &Place,
        release: Option<&Release>,
        answer: Option<bool>,
    ) -> (Result<String, String>, Vec<(String, String)>) {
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
            version: VERSION,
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
            kid.take_stdout().unwrap().read_to_string(&mut said).unwrap();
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
    std::os::unix::fs::symlink("/bin/sleep", world.at.path().join("bin/sleep")).unwrap();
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
