//! The drivers of a release fetched from a repository and an archive of a test's own, as its tag
//! has them.

use std::collections::BTreeSet;
use std::fs;
use std::io::{Read, Write};
use std::net::TcpListener;
use std::os::unix::fs::{PermissionsExt, symlink};
use std::process::Command;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant, SystemTime};

use flate2::Compression;
use flate2::write::GzEncoder;
use tar::{Builder, EntryType, Header};

use super::*;
use crate::catalog::git::tests::Repository;

const MANIFEST: &str = "format = \"0\"\ntype = \"env-driver\"\nid = \"box\"\nname = \"Box\"\n\
                        driver.object = \"box_driver:Box\"\n";
/// What there is of the drivers at the tag of a release.
const KEPT: [(&str, &str); 4] = [
    ("_kit/hmz/drivers/__main__.py", "import sys\n"),
    ("_kit/requirements.lock", "x==1\n"),
    ("box/box_driver/__init__.py", "Box = 1\r\n"),
    ("box/hmz.toml", MANIFEST),
];
/// What there is beside them, and is not fetched.
const LEFT: [(&str, &str); 3] = [
    ("packages/hmz-drivers/pyproject.toml", "[project]\n"),
    ("packages/hmz-drivers/tests/box/hmz.toml", MANIFEST),
    ("packages/other/big", "none of it\n"),
];
const PROGRAM: &str = "box/box_driver/__init__.py";

struct Home {
    root: tempfile::TempDir,
    places: Places,
    repository: Repository,
}

impl Home {
    fn new() -> Self {
        let root = tempfile::tempdir().unwrap();
        let repository = Repository::new(&root.path().join("humanize"));
        // What the repository would have made of a file as it is checked out is not made of it.
        repository.write(".gitattributes", "*.lock text eol=crlf\n*.toml ident\n");
        for (name, text) in LEFT {
            repository.write(name, text);
        }
        repository.git(&["config", "uploadpack.allowFilter", "true"]);
        let places = Places::under(root.path());
        Self {
            root,
            places,
            repository,
        }
    }

    /// A release of a version, whose archive is where the port says.
    fn releases(&self, version: &str, port: u16) -> Release {
        for (name, text) in KEPT {
            self.repository.write(&format!("{WITHIN}/{name}"), text);
        }
        let sources = self.repository.0.join(WITHIN);
        fs::write(sources.join("box/version"), version).unwrap();
        fs::set_permissions(sources.join(PROGRAM), fs::Permissions::from_mode(0o755)).unwrap();
        self.repository.commit();
        self.repository.git(&["tag", &format!("v{version}")]);
        let files = tree::files(&sources, &tree::is_left).unwrap();
        Release {
            version: version.to_owned(),
            digest: tree::digest(&sources, files).unwrap(),
            repository: self.repository.url(),
            archive: format!("http://127.0.0.1:{port}/tar.gz/refs/tags/"),
        }
    }

    fn fetches(&self, release: &Release) -> Result<PathBuf, String> {
        brings(release.clone(), &self.places)
    }

    /// The names of all that is where drivers are kept.
    fn kept(&self) -> BTreeSet<String> {
        let all = fs::read_dir(kept(&self.places)).into_iter().flatten();
        let all = all.map(|one| one.unwrap().file_name().into_string().unwrap());
        all.collect()
    }
}

/// Holds what is at a place to be the drivers of the tag, and nothing else.
fn is_whole(at: &Path, version: &str) {
    let mut names = tree::files(at, &|_| false).unwrap();
    names.sort();
    let mut wanted: Vec<_> = KEPT.map(|(name, _)| name).into();
    wanted.push("box/version");
    assert_eq!(names, wanted);
    for (name, text) in KEPT {
        assert_eq!(fs::read_to_string(at.join(name)).unwrap(), text, "{name}");
        let mode = at.join(name).metadata().unwrap().permissions().mode();
        assert_eq!(mode & 0o100 != 0, name == PROGRAM, "{name}");
    }
    assert_eq!(fs::read_to_string(at.join("box/version")).unwrap(), version);
}

/// A server of one archive on this machine: which port it is at, and what it was asked for.
fn serves(status: &'static str, body: Vec<u8>) -> (u16, Arc<Mutex<Vec<String>>>) {
    let listens = TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listens.local_addr().unwrap().port();
    let asked: Arc<Mutex<Vec<String>>> = Arc::default();
    let told = asked.clone();
    thread::spawn(move || {
        for one in listens.incoming() {
            let mut one = one.unwrap();
            let mut said = Vec::new();
            let mut some = [0; 1024];
            while !said.ends_with(b"\r\n\r\n") {
                match one.read(&mut some) {
                    Ok(many) if many > 0 => said.extend_from_slice(&some[..many]),
                    _ => break,
                }
            }
            let said = String::from_utf8_lossy(&said).into_owned();
            let path = said.split(' ').nth(1).unwrap_or("").to_owned();
            told.lock().unwrap().push(path);
            let head = format!(
                "HTTP/1.1 {status}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                body.len()
            );
            let _ = one.write_all(head.as_bytes());
            let _ = one.write_all(&body);
        }
    });
    (port, asked)
}

/// An archive as the repository's host makes one, and what `adds` puts in it.
fn archive(version: &str, adds: impl FnOnce(&mut Builder<GzEncoder<Vec<u8>>>)) -> Vec<u8> {
    let mut made = Builder::new(GzEncoder::new(Vec::new(), Compression::fast()));
    adds(&mut made);
    let top = format!("humanize-{version}");
    for (name, text) in KEPT.iter().chain([&("box/version", version)]) {
        let mode = if *name == PROGRAM { 0o775 } else { 0o664 };
        member(&mut made, &format!("{top}/{WITHIN}/{name}"), text, mode);
    }
    for (name, text) in LEFT {
        member(&mut made, &format!("{top}/{name}"), text, 0o664);
    }
    made.into_inner().unwrap().finish().unwrap()
}

fn member(to: &mut Builder<GzEncoder<Vec<u8>>>, name: &str, text: &str, mode: u32) {
    let mut head = Header::new_gnu();
    head.set_size(text.len() as u64);
    head.set_mode(mode);
    // Written as it is: a builder refuses some of what one from elsewhere may hold.
    head.as_mut_bytes()[..name.len()].copy_from_slice(name.as_bytes());
    head.set_cksum();
    to.append(&head, text.as_bytes()).unwrap();
}

fn links(to: &mut Builder<GzEncoder<Vec<u8>>>, name: &str, leads: &str) {
    let mut head = Header::new_gnu();
    head.set_entry_type(EntryType::Symlink);
    head.set_size(0);
    to.append_link(&mut head, name, leads).unwrap();
}

/// REQ-DAEMON-085: the drivers are those of the tag, byte for byte, and nothing is left beside them.
#[test]
fn req_daemon_085_the_drivers_are_fetched_from_the_tag() {
    let home = Home::new();
    let release = home.releases("1.2.3", 9);
    // What is there now is no part of the release.
    let later = format!("{WITHIN}/box/hmz.toml");
    home.repository.write(&later, "later");
    home.repository.commit();
    let at = home.fetches(&release).unwrap();
    assert_eq!(at, home.places.data.join("drivers/1.2.3"));
    is_whole(&at, "1.2.3");
    assert_eq!(home.kept(), ["1.2.3".to_owned()].into());

    // REQ-DAEMON-085 (Fetched already): the repository is asked nothing.
    fs::remove_dir_all(&home.repository.0).unwrap();
    assert_eq!(home.fetches(&release).unwrap(), at);
}

/// REQ-DAEMON-085 (Two at once): processes that fetch at the same time find one that is whole.
#[test]
fn req_daemon_085_two_at_once_find_one_that_is_whole() {
    let home = Home::new();
    let release = home.releases("1.2.3", 9);
    thread::scope(|all| {
        for _ in 0..4 {
            all.spawn(|| fetching::fetched(&release, &home.places).unwrap());
        }
    });
    is_whole(&release.at(&home.places), "1.2.3");
    assert_eq!(home.kept(), ["1.2.3".to_owned()].into());
}

/// REQ-DAEMON-085 (Killed half way): what one that was killed left is taken for nothing, and goes
/// once it is old.
#[test]
fn req_daemon_085_what_is_half_fetched_is_not_taken() {
    let home = Home::new();
    let release = home.releases("1.2.3", 9);
    let left = |name: &str, old: u64| {
        let at = kept(&home.places).join(name);
        fs::create_dir_all(at.join("drivers/box")).unwrap();
        let since = SystemTime::now() - Duration::from_secs(old);
        fs::File::open(&at).unwrap().set_modified(since).unwrap();
    };
    left(".1.2.3.old", 3600);
    left(".1.2.3.new", 1);
    is_whole(&home.fetches(&release).unwrap(), "1.2.3");
    let kept = [".1.2.3.new", "1.2.3"].map(str::to_owned);
    assert_eq!(home.kept(), kept.into());
}

/// REQ-DAEMON-086: a tag that was moved names other drivers than those released: none is put in
/// place, and no archive is asked for in their stead.
#[test]
fn req_daemon_086_drivers_that_are_not_the_releases_are_refused() {
    let (port, asked) = serves("200 OK", archive("1.2.3", |_| {}));
    for changes in [
        &(|at: &Path| fs::write(at.join("box/version"), "1.2.4").unwrap()) as &dyn Fn(&Path),
        &|at| fs::write(at.join("box/more"), "").unwrap(),
        &|at| fs::remove_file(at.join("box/version")).unwrap(),
        &|at| {
            let mode = fs::Permissions::from_mode(0o755);
            fs::set_permissions(at.join("box/version"), mode).unwrap();
        },
        &|at| {
            fs::remove_file(at.join("box/version")).unwrap();
            symlink("/etc/passwd", at.join("box/version")).unwrap();
        },
    ] {
        let home = Home::new();
        let release = home.releases("1.2.3", port);
        changes(&home.repository.0.join(WITHIN));
        home.repository.commit();
        home.repository.git(&["tag", "--force", "v1.2.3"]);
        let why = home.fetches(&release).unwrap_err();
        let says = "the drivers fetched are not those of the release";
        assert!(why.contains(says) && why.contains(&release.digest), "{why}");
        assert_eq!(home.kept(), BTreeSet::new());
    }
    assert_eq!(*asked.lock().unwrap(), Vec::<String>::new());
}

/// REQ-DAEMON-087: where git cannot, they come out of the archive of the tag, checked alike.
#[test]
fn req_daemon_087_the_drivers_come_out_of_an_archive_where_git_cannot() {
    let body = archive("1.2.3", |made| {
        links(made, "humanize-1.2.3/CLAUDE.md", "AGENTS.md");
        links(made, "humanize-1.2.3/packages/hmz-drivers/tests/x", "/etc");
    });
    let (port, asked) = serves("200 OK", body);
    let home = Home::new();
    let mut release = home.releases("1.2.3", port);
    release.repository = "file:///nonexistent/humanize".to_owned();
    is_whole(&home.fetches(&release).unwrap(), "1.2.3");
    assert_eq!(home.kept(), ["1.2.3".to_owned()].into());
    assert_eq!(*asked.lock().unwrap(), ["/tar.gz/refs/tags/v1.2.3"]);

    let home = Home::new();
    let mut release = home.releases("1.2.3", port);
    release.repository = "file:///nonexistent/humanize".to_owned();
    release.digest = "0".repeat(64);
    let why = home.fetches(&release).unwrap_err();
    assert!(why.contains("are not those of the release"), "{why}");
    assert_eq!(home.kept(), BTreeSet::new());
}

/// REQ-DAEMON-087: nothing in an archive is written anywhere but among the drivers.
#[test]
fn req_daemon_087_an_archive_writes_nowhere_else() {
    let within = format!("humanize-1.2.3/{WITHIN}");
    for (name, link) in [
        (format!("{within}/../../../../out"), None),
        (format!("{within}/box/../../../../../out"), None),
        (format!("{within}//out"), None),
        (format!("{within}/box/version"), None),
        (format!("{within}/box/link"), Some("/etc")),
    ] {
        let body = archive("1.2.3", |made| match link {
            Some(leads) => links(made, &name, leads),
            None => member(made, &name, "out", 0o644),
        });
        let (port, _) = serves("200 OK", body);
        let home = Home::new();
        let mut release = home.releases("1.2.3", port);
        release.repository = "file:///nonexistent/humanize".to_owned();
        let why = home.fetches(&release).unwrap_err();
        assert!(why.contains("as an archive"), "{name}: {why}");
        assert_eq!(home.kept(), BTreeSet::new(), "{name}");
        assert!(!home.root.path().join("out").exists());
        assert!(!home.places.data.join("out").exists());
    }
}

/// REQ-DAEMON-088: why neither way could is said, and kept for a while: a call asks many times.
#[test]
fn req_daemon_088_why_they_could_not_be_fetched_is_said_and_kept() {
    let (port, asked) = serves("404 Not Found", Vec::new());
    let home = Home::new();
    let mut release = home.releases("1.2.3", port);
    release.repository = "file:///nonexistent/humanize".to_owned();
    let why = home.fetches(&release).unwrap_err();
    assert!(why.contains("Humanize's own drivers of 1.2.3"), "{why}");
    assert!(why.contains("/nonexistent/humanize"), "{why}");
    assert!(why.contains("404"), "{why}");
    release.repository = home.repository.url();
    assert_eq!(home.fetches(&release).unwrap_err(), why);
    assert_eq!(asked.lock().unwrap().len(), 1);
}

/// REQ-DAEMON-088 (The network is back): what failed a while ago is tried again, and so is what is
/// brought by another thing since.
#[test]
fn req_daemon_088_what_failed_a_while_ago_is_tried_again() {
    static BRINGS: Joined<u8> = Joined::new(Duration::from_millis(300));
    static TRIED: AtomicUsize = AtomicUsize::new(0);
    let root = tempfile::tempdir().unwrap();
    let asks = |by: u8, well: bool| {
        let at = root.path().join("x");
        let there = || at.exists().then_some(());
        let makes = at.clone();
        BRINGS.on(&at, &by, there, move || {
            TRIED.fetch_add(1, Ordering::SeqCst);
            match well {
                true => fs::write(&makes, "").map_err(|why| why.to_string()),
                false => Err("no".to_owned()),
            }
        })
    };
    let tried = || TRIED.load(Ordering::SeqCst);
    assert_eq!(asks(0, false), Err("no".to_owned()));
    assert_eq!((asks(0, true), tried()), (Err("no".to_owned()), 1));
    assert_eq!((asks(1, false), tried()), (Err("no".to_owned()), 2));
    thread::sleep(Duration::from_millis(400));
    assert_eq!((asks(1, true), tried()), (Ok(()), 3));
    assert_eq!((asks(1, true), tried()), (Ok(()), 3));
}

/// All who ask while it is brought wait for the one who brings it, but for one given up.
#[test]
fn whoever_asks_meanwhile_waits_for_the_same() {
    use crate::catalog::program::during;
    use tokio_util::sync::CancellationToken;

    static BRINGS: Joined<()> = Joined::new(Duration::from_secs(60));
    static TRIED: AtomicUsize = AtomicUsize::new(0);
    let root = tempfile::tempdir().unwrap();
    let asks = || {
        let at = root.path().join("x");
        let makes = at.clone();
        BRINGS.on(
            &at,
            &(),
            || at.exists().then_some(()),
            move || {
                TRIED.fetch_add(1, Ordering::SeqCst);
                thread::sleep(Duration::from_millis(500));
                fs::write(&makes, "").map_err(|why| why.to_string())
            },
        )
    };
    let given_up = CancellationToken::new();
    thread::scope(|all| {
        let first = all.spawn(|| during(given_up.clone(), asks));
        thread::sleep(Duration::from_millis(100));
        let others = [(); 3].map(|()| all.spawn(asks));
        given_up.cancel();
        let since = Instant::now();
        assert!(first.join().unwrap().is_err());
        assert!(since.elapsed() < Duration::from_millis(300));
        assert!(others.into_iter().all(|one| one.join().unwrap().is_ok()));
    });
    assert_eq!(TRIED.load(Ordering::SeqCst), 1);
}

/// REQ-DAEMON-090: what is fetched leaves the release before it, and none of any before that but one
/// that a process runs.
#[test]
fn req_daemon_090_the_release_before_the_last_goes_unless_it_is_run() {
    for is_run in [false, true] {
        let home = Home::new();
        let mut held = None;
        // By when each was fetched, and not by its number.
        for (version, left) in [
            ("1.10.0", &["1.10.0"][..]),
            ("1.9.0", &["1.10.0", "1.9.0"]),
            ("2.0.0", &["1.9.0", "2.0.0"]),
        ] {
            let release = home.releases(version, 9);
            // As another process does: this one holds what it brings, for as long as it is there.
            fetching::fetched(&release, &home.places).unwrap();
            let at = release.at(&home.places);
            if is_run && version == "1.10.0" {
                let runner = fs::File::open(&at).unwrap();
                runner.lock_shared().unwrap();
                held = Some(runner);
            }
            clearing::clears(&home.places, &at);
            let mut left: BTreeSet<String> = left.iter().map(|&one| one.to_owned()).collect();
            if is_run {
                left.insert("1.10.0".to_owned());
            }
            assert_eq!(home.kept(), left);
            thread::sleep(Duration::from_millis(20));
        }
        drop(held);
    }
}

/// REQ-DAEMON-090 (A runner of an earlier release): what a process has found is held while it runs.
#[test]
fn req_daemon_090_a_process_holds_what_it_runs() {
    let home = Home::new();
    let release = home.releases("1.2.3", 9);
    let at = home.fetches(&release).unwrap();
    let other = fs::File::open(&at).unwrap();
    assert!(other.try_lock().is_err());
}

/// REQ-DAEMON-092: an environment goes with the last drivers that have its lock file.
#[test]
fn req_daemon_092_an_environment_goes_with_the_last_that_have_its_lock_file() {
    let home = Home::new();
    let python = home.places.data.join("python");
    let locks = |version: &str, lock: &str| {
        let at = kept(&home.places).join(version).join(KIT);
        fs::create_dir_all(&at).unwrap();
        fs::write(at.join("requirements.lock"), lock).unwrap();
        fs::create_dir_all(python.join(lock)).unwrap();
        let sum = crate::plugins::python::sum(lock.as_bytes());
        fs::write(python.join(lock).join(".hmz-lock"), sum).unwrap();
        thread::sleep(Duration::from_millis(20));
        kept(&home.places).join(version)
    };
    let left = || -> BTreeSet<String> {
        let all = fs::read_dir(&python).unwrap();
        all.map(|one| one.unwrap().file_name().into_string().unwrap())
            .collect()
    };
    // A and C have one lock file, and B another.
    locks("a", "one");
    locks("b", "two");
    let c = locks("c", "one");
    clearing::clears(&home.places, &c);
    assert_eq!(home.kept(), ["b", "c"].map(str::to_owned).into());
    assert_eq!(left(), ["one", "two"].map(str::to_owned).into());
    let d = locks("d", "one");
    clearing::clears(&home.places, &d);
    assert_eq!(left(), ["one".to_owned()].into());
}

/// Fetches in a process that [`req_daemon_085_no_sign_in_is_handed_on`] starts, and does nothing by
/// itself.
#[test]
fn a_process_with_a_sign_in() {
    if std::env::var_os("GH_TOKEN").is_none_or(|one| one != "secret") {
        return;
    }
    let home = Home::new();
    home.fetches(&home.releases("1.2.3", 9)).unwrap();
}

/// REQ-DAEMON-085 (No sign-in handed on): the git that fetches has none of what signs in by itself.
#[test]
fn req_daemon_085_no_sign_in_is_handed_on() {
    let root = tempfile::tempdir().unwrap();
    let (said, git) = (root.path().join("said"), root.path().join("git"));
    let path = std::env::var_os("PATH").unwrap();
    let real = std::env::split_paths(&path)
        .map(|one| one.join("git"))
        .find(|one| one.is_file())
        .unwrap();
    // Its environment is asked of a git of the daemon's alone: the test's own runs the same name.
    let text = format!(
        "#!/bin/sh\ncase \"$*\" in *' clone '*|*' checkout '*) env >> '{}' ;; esac\nexec '{}' \"$@\"\n",
        said.display(),
        real.display()
    );
    fs::write(&git, text).unwrap();
    fs::set_permissions(&git, fs::Permissions::from_mode(0o755)).unwrap();
    let mut first = vec![root.path().to_owned()];
    first.extend(std::env::split_paths(&path));
    let mut again = Command::new(std::env::current_exe().unwrap());
    again
        .args(["--exact", "plugins::own::tests::a_process_with_a_sign_in"])
        .env("PATH", std::env::join_paths(first).unwrap());
    let secrets = [
        "GIT_ASKPASS",
        "SSH_ASKPASS",
        "GH_TOKEN",
        "GITHUB_TOKEN",
        "GH_ENTERPRISE_TOKEN",
        "GITHUB_ENTERPRISE_TOKEN",
    ];
    for one in secrets {
        again.env(one, "secret");
    }
    let ran = again.output().unwrap();
    let out = String::from_utf8_lossy(&ran.stdout);
    assert!(ran.status.success(), "{out}");
    let said = fs::read_to_string(said).unwrap();
    assert!(said.contains("GIT_TERMINAL_PROMPT=0"), "{said}");
    for one in secrets {
        assert!(!said.contains(&format!("{one}=")), "{one}: {said}");
    }
}

/// REQ-DAEMON-086: what the drivers are known by says every name, mode and byte of what is fetched,
/// and nothing of what is not.
#[test]
fn a_digest_is_of_what_is_fetched_alone() {
    let home = Home::new();
    let release = home.releases("1.2.3", 9);
    let sources = home.repository.0.join(WITHIN);
    let without = |one: &str| tree::is_left(one) || tree::is_litter(one);
    let says = || tree::digest(&sources, tree::files(&sources, &without).unwrap()).unwrap();
    assert_eq!(says(), release.digest);
    // A test, what a run leaves, and what an editor does.
    for name in [
        "tests/more.py",
        "box/box_driver/__pycache__/x.cpython-313.pyc",
        "box/.swp",
    ] {
        fs::create_dir_all(sources.join(name).parent().unwrap()).unwrap();
        fs::write(sources.join(name), "x").unwrap();
        assert_eq!(says(), release.digest, "{name}");
    }
    // The same files in another order, and one named as two others are said.
    let mut files = tree::files(&sources, &without).unwrap();
    files.reverse();
    assert_eq!(tree::digest(&sources, files).unwrap(), release.digest);
    fs::rename(sources.join("box/version"), sources.join("box/versio")).unwrap();
    assert_ne!(says(), release.digest);
}

/// What this was built with is said of the drivers in its sources, whatever a run left there.
#[test]
fn what_this_was_built_with_is_of_the_drivers_in_the_sources() {
    let sources = Path::new(env!("CARGO_MANIFEST_DIR")).join("../hmz-drivers");
    assert_eq!(built::DIGEST.len(), 64);
    let of = |kind: Kind| -> BTreeSet<String> {
        let all = built::MANIFESTS.iter().map(|(at, said)| (at, loads(said)));
        let all = all.filter_map(|(at, said)| match said.unwrap() {
            Manifest::Package(one) if one.kind == kind.as_str() => {
                assert_eq!(one.id.replace('-', "_"), **at);
                Some(one.id)
            }
            _ => None,
        });
        all.collect()
    };
    let there = |kind: Kind| -> BTreeSet<String> {
        let (all, _) = scan::own(&sources, kind.as_str());
        let id = |one: scan::Found| match one.manifest {
            Manifest::Package(one) => Some(one.id),
            _ => None,
        };
        all.into_iter().filter_map(id).collect()
    };
    for kind in [Kind::Env, Kind::Harness] {
        assert!(of(kind).is_subset(&there(kind)), "{:?}", of(kind));
    }
    assert!(of(Kind::Env).contains("local") && of(Kind::Harness).contains("claude"));
}
