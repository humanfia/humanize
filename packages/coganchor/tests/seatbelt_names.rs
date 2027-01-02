//! What a Seatbelt profile holds by whatever name it is said, or asked for, a Mac having more than
//! one for anything: a program walled in by it tries each.

#![cfg(target_os = "macos")]

use std::ffi::OsString;
use std::fs;
use std::io::{BufRead as _, BufReader, Read as _};
use std::os::unix::net::UnixListener;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

use coganchor::fence::Fence;
use coganchor::fence::seatbelt::{Sockets, available, command, realpath};

#[path = "common/alone.rs"]
mod alone;

/// What a Mac has all of its user's files as besides, by the volume that they are on.
const VOLUME: &str = "/System/Volumes/Data";

/// The ways a path is said here: as on disk, in another case, and by its volume.
const SAID: [&str; 3] = ["plain", "case", "volume"];

/// A directory with what a fence is of in it, and a scratch beside that.
struct Place {
    _held: tempfile::TempDir,
    root: String,
    scratch: String,
}

impl Place {
    fn new() -> Self {
        let held = tempfile::tempdir().unwrap();
        let top = realpath(held.path().to_str().unwrap());
        let [root, scratch] = ["root", "scratch"].map(|one| format!("{top}/{one}"));
        for one in [&root, &scratch] {
            fs::create_dir(one).unwrap();
        }
        Self {
            _held: held,
            root,
            scratch,
        }
    }

    fn holding(files: &[&str]) -> Self {
        let place = Self::new();
        for file in files {
            let at = PathBuf::from(place.said("plain", file));
            fs::create_dir_all(at.parent().unwrap()).unwrap();
            fs::write(at, "held\n").unwrap();
        }
        place
    }

    /// What is at `name` here, said in one of these ways ([`SAID`]).
    fn said(&self, how: &str, name: &str) -> String {
        match how {
            "plain" => format!("{}/{name}", self.root),
            "case" => format!("{}/{}", self.root, name.to_uppercase()),
            _ => format!("{VOLUME}{}/{name}", self.root),
        }
    }

    /// The fence of a program that works here, held to these rules besides.
    fn fenced(&self, rules: &[(String, &str)]) -> Fence {
        let own = [("/".to_owned(), "read"), (self.root.clone(), "write")];
        let rules = own.iter().chain(rules);
        let rules: Vec<_> = rules
            .map(|(path, access)| (path.clone(), (*access).to_owned()))
            .collect();
        let mut fence = Fence::of(&rules, true, &self.root, "/nowhere", "", &[], &[], &[]).unwrap();
        fence.tmp.clone_from(&self.scratch);
        fence
    }
}

fn inside(fence: &Fence, sockets: &Sockets, script: &str) -> Command {
    let argv: Vec<OsString> = vec!["/bin/sh".into(), "-c".into(), script.into()];
    let line = command(fence, None, sockets, &argv);
    let mut command = Command::new(&line[0]);
    command.args(&line[1..]);
    command
}

/// A script that says of each of these whether it went through.
fn trying(all: &[(String, String)]) -> String {
    let lines = all
        .iter()
        .map(|(name, how)| format!("if ( {how} ) > /dev/null; then echo '{name}'; fi\n"));
    lines.collect()
}

/// Which of these a program inside the fence can do.
fn can(fence: &Fence, all: &[(String, String)]) -> Vec<String> {
    let script = format!("echo ready\n{}", trying(all));
    let out = inside(fence, &Sockets::default(), &script)
        .output()
        .unwrap();
    let said = String::from_utf8(out.stdout).unwrap();
    let mut said = said.lines().map(str::to_owned);
    let why = String::from_utf8_lossy(&out.stderr);
    assert_eq!(said.next().as_deref(), Some("ready"), "{why}");
    said.collect()
}

fn able() -> bool {
    if !available() {
        eprintln!("sandbox-exec cannot run here; skipped");
    }
    available()
}

/// A rule beneath another, and one beneath that, hold what they hold spelled as on disk, however
/// each is said: to a program that reads, writes, makes and moves by every name.
#[test]
fn rules_hold_what_they_hold_as_on_disk_however_each_is_said() {
    if !able() {
        return;
    }
    let files = ["kept/key", "kept/open/file", "kept/open/shut/key"];
    for levels in [
        ["none", "write", "none"],
        ["none", "read", "none"],
        ["read", "write", "none"],
        ["read", "write", "read"],
    ] {
        let mut want: Option<Vec<String>> = None;
        for index in 0..27 {
            let said = [index / 9, index / 3 % 3, index % 3].map(|at| SAID[at]);
            let place = Place::holding(&files);
            let rules = ["kept", "kept/open", "kept/open/shut"]
                .into_iter()
                .zip(said);
            let rules = rules.map(|(path, how)| place.said(how, path)).zip(levels);
            let fence = place.fenced(&rules.collect::<Vec<_>>());
            let mut tries = Vec::new();
            for (file, how) in files.iter().flat_map(|file| SAID.map(|how| (file, how))) {
                let at = place.said(how, file);
                tries.push((format!("read {file} {how}"), format!("cat '{at}'")));
                tries.push((format!("write {file} {how}"), format!("echo x >> '{at}'")));
                let made = format!("echo x > '{at}.{how}'");
                tries.push((format!("make by {file} {how}"), made));
            }
            for name in ["kept", "kept/open", "kept/open/shut"] {
                for how in SAID {
                    let at = place.said(how, name);
                    tries.push((
                        format!("move {name} {how}"),
                        format!("mv '{at}' '{at}.moved'"),
                    ));
                }
            }
            let found = can(&fence, &tries);
            let Some(want) = &want else {
                // As on disk, each file is held to the rule it is beneath.
                let mut all = Vec::new();
                for (file, level) in files.iter().zip(levels) {
                    for how in SAID {
                        let read = (level != "none").then(|| format!("read {file} {how}"));
                        let wrote = ["write", "make by"].map(|what| format!("{what} {file} {how}"));
                        let wrote = wrote.into_iter().filter(|_| level == "write");
                        all.extend(read.into_iter().chain(wrote));
                    }
                }
                assert_eq!(found, all, "{levels:?}");
                want = Some(found);
                continue;
            };
            assert_eq!(found, *want, "{levels:?} {said:?}");
        }
    }
}

/// Of two rules of one path that are not said alike the later decides, as of two that are.
#[test]
fn one_path_said_in_two_ways_is_held_to_the_later() {
    if !able() {
        return;
    }
    for (how, more) in [
        ("case", "read"),
        ("case", "write"),
        ("volume", "read"),
        ("volume", "write"),
    ] {
        for is_less_last in [true, false] {
            let place = Place::holding(&["kept/open/file"]);
            let mut two = vec![
                (place.said(how, "kept/open"), more),
                (place.said("plain", "kept/open"), "none"),
            ];
            if !is_less_last {
                two.reverse();
            }
            let fence = place.fenced(&[vec![(place.said("plain", "kept"), "none")], two].concat());
            let tries = SAID.map(|by| {
                let at = place.said(by, "kept/open/file");
                (by.to_owned(), format!("cat '{at}' || echo x >> '{at}'"))
            });
            let told = format!("{how} {more} {is_less_last}");
            let want: &[&str] = if is_less_last { &[] } else { &SAID };
            assert_eq!(can(&fence, &tries), want, "{told}");
        }
    }
}

/// A program that works beneath what a rule keeps, or kept to reading, is held to that and to what
/// is given it beneath, however each is said.
#[test]
fn the_work_is_held_beneath_a_rule_however_that_is_said() {
    if !able() {
        return;
    }
    for (how, by) in SAID.iter().flat_map(|how| SAID.map(|by| (*how, by))) {
        for (above, beneath, want) in [
            ("none", None, &[][..]),
            ("read", None, &["read"]),
            ("none", Some("read"), &["read"]),
            ("read", Some("write"), &["read", "write"]),
        ] {
            let place = Place::holding(&["top/work/file", "top/beside"]);
            let mut rules = vec![
                ("/".to_owned(), "read".to_owned()),
                (place.root.clone(), "write".to_owned()),
                (place.said(how, "top"), above.to_owned()),
            ];
            rules.extend(beneath.map(|access| (".".to_owned(), access.to_owned())));
            let work = place.said(by, "top/work");
            let mut fence = Fence::of(&rules, true, &work, "/nowhere", "", &[], &[], &[]).unwrap();
            fence.tmp.clone_from(&place.scratch);
            let file = place.said("plain", "top/work/file");
            let beside = place.said("plain", "top/beside");
            let tries = [
                ("read", format!("cat '{file}'")),
                ("write", format!("echo x >> '{file}'")),
                ("beside", format!("echo x >> '{beside}'")),
            ];
            let found = can(&fence, &tries.map(|(name, how)| (name.to_owned(), how)));
            assert_eq!(found, want, "{above} {how}, {beneath:?} {by}");
        }
    }
}

/// A name that is not there yet and that a volume may take for one of other letters: made by none
/// of them, and one that is near to it is made.
#[test]
fn what_is_not_there_yet_is_made_by_no_letters_of_its_name() {
    if !able() {
        return;
    }
    let sharp = ["Stra\u{df}e", "STRASSE", "strasse", "Stra\u{1e9e}e"];
    // Each written in a way of its own.
    let mixed = [
        "ssassbssc\u{df}d",
        "\u{df}assb\u{1e9e}cssd",
        "SSa\u{df}bSSc\u{1e9e}d",
    ];
    let accents = ["caf\u{e9}", "cafe\u{301}", "CAF\u{c9}", "CAFE\u{301}"];
    let dotless = ["private", "PRIVATE"];
    for (names, near) in [
        (&sharp[..], "strase"),
        (&mixed, "ssasbsscssd"),
        (&accents, "cafe"),
        (&dotless, "pr\u{131}vate"),
    ] {
        for rule in names {
            let place = Place::new();
            let fence = place.fenced(&[(format!("{}/{rule}", place.root), "none")]);
            let tries = names.iter().chain([&near]).map(|name| {
                let at = format!("{}/{name}", place.root);
                ((*name).to_owned(), format!("mkdir '{at}'"))
            });
            assert_eq!(can(&fence, &tries.collect::<Vec<_>>()), [near], "{rule}");
        }
    }
}

/// What a rule keeps and is not there yet is made by no name of it, nor a directory it would be in;
/// and once it is there, a program that ran before reads, or writes, none of it.
#[test]
fn what_is_not_there_yet_is_kept_however_it_is_said() {
    if !able() {
        return;
    }
    for (access, name, how) in ["none", "read"].into_iter().flat_map(|access| {
        let all = ["new", "gone/new"].into_iter();
        all.flat_map(move |name| SAID.map(|how| (access, name, how)))
    }) {
        let place = Place::new();
        let fence = place.fenced(&[(place.said(how, name), access)]);
        let mut before = Vec::new();
        let mut after = Vec::new();
        for by in SAID {
            let at = place.said(by, name);
            before.push((format!("directory {by}"), format!("mkdir -p '{at}'")));
            before.push((format!("file {by}"), format!("echo x > '{at}'")));
            after.push((format!("read {by}"), format!("cat '{at}/key'")));
            after.push((format!("write {by}"), format!("echo x >> '{at}/key'")));
        }
        let (made, plain) = (place.said("plain", "made"), place.said("plain", name));
        let script = format!(
            "echo ready\n{}echo tried\n\
             n=0; while [ ! -e '{made}' ] && [ $n -lt 600 ]; do sleep 0.05; n=$((n+1)); done\n{}",
            trying(&before),
            trying(&after)
        );
        let mut child = inside(&fence, &Sockets::default(), &script)
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        let mut said = BufReader::new(child.stdout.take().unwrap());
        let mut first = Vec::new();
        for line in said.by_ref().lines() {
            let line = line.unwrap();
            let is_last = line == "tried";
            first.push(line);
            if is_last {
                break;
            }
        }
        let told = format!("{access} {name} {how}");
        assert_eq!(first, ["ready", "tried"], "{told}");
        assert!(!Path::new(&plain).exists(), "{told}");
        fs::create_dir_all(&plain).unwrap();
        fs::write(format!("{plain}/key"), "held\n").unwrap();
        fs::write(made, "").unwrap();
        let mut rest = String::new();
        said.read_to_string(&mut rest).unwrap();
        child.wait().unwrap();
        let want = match access {
            "none" => Vec::new(),
            _ => SAID.map(|by| format!("read {by}")).to_vec(),
        };
        assert_eq!(rest.lines().collect::<Vec<_>>(), want, "{told}");
    }
}

/// A machine directory, or one of ssh masters, that is said by its volume: nothing connects to a
/// socket in it, nor makes a hard link of what is there.
#[test]
fn a_socket_is_shut_however_its_directory_is_said() {
    if !able() {
        return;
    }
    let place = Place::holding(&["kept/file"]);
    let socket = place.said("plain", "kept/s");
    let _heard = UnixListener::bind(&socket).unwrap();
    let fence = place.fenced(&[]);
    let connects = format!(
        "perl -MIO::Socket::UNIX -e 'exit(IO::Socket::UNIX->new(Peer => $ARGV[0]) ? 0 : 1)' \
         '{socket}'"
    );
    let file = place.said("plain", "kept/file");
    let links = format!("ln '{file}' '{}'", place.said("plain", "second"));
    let tries = [("connect", connects), ("link", links)];
    let tries = tries.map(|(name, how)| (name.to_owned(), how));
    let script = trying(&tries);
    let found = |machines: &[PathBuf], masters: &[PathBuf]| {
        let sockets = Sockets::at(machines, masters, None, &fence.write).unwrap();
        let out = inside(&fence, &sockets, &script).output().unwrap();
        let _ = fs::remove_file(place.said("plain", "second"));
        String::from_utf8(out.stdout).unwrap()
    };
    assert_eq!(found(&[], &[]), "connect\nlink\n");
    for how in SAID {
        let kept = [PathBuf::from(place.said(how, "kept"))];
        assert_eq!(found(&kept, &[]), "", "{how}");
        assert_eq!(found(&[], &kept), "", "{how}");
    }
}
