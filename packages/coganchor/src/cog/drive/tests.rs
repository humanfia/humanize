//! The native drive against a fake anchor that records every command it is asked to run.
//! And one whole turn replayed, `tests/fixtures/unit13_drive.json`: its settings, the files it
//! carried, and each command it ran in order, with what was fed to it and what the target answered.
//! It was captured on 2026-11-16 of the Python implementation that this one took the place of, and
//! changed by hand since (last on 2026-12-17) where what is asked of the target changed; nothing
//! writes it any more. This one has to ask the target the same things in the same order.

use std::collections::BTreeSet;
use std::ffi::OsString;
use std::fs;
use std::os::fd::AsRawFd;
use std::os::unix::fs::{PermissionsExt, symlink};
use std::path::{Path, PathBuf};
use std::sync::mpsc::{self, Sender};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use serde_json::{Value, json};

// The integration tests' helper, for the programs a test writes and runs at once.
#[path = "../../../tests/common/mod.rs"]
mod common;
use super::remote::{Feed, Running, exchanged, request, status};
use super::*;
use crate::client::Event;
use crate::cog::homes::Virtual;
use crate::proto::Stream;
use crate::transport::Target;

/// What the fake answers one command with.
#[derive(Clone, Default)]
struct Reply {
    stdout: Vec<u8>,
    stderr: Vec<u8>,
    /// None for a command that never answers.
    done: Option<Result<Meta, RemoteError>>,
    /// Whether what it is fed comes back on its stdout first, as `cat` would.
    echo: bool,
}

fn exits(code: i64) -> Reply {
    Reply {
        done: Some(Ok(meta(json!({"exit_code": code})))),
        ..Reply::default()
    }
}

fn says(code: i64, stdout: &[u8]) -> Reply {
    Reply {
        stdout: stdout.to_vec(),
        ..exits(code)
    }
}

fn meta(value: Value) -> Meta {
    match value {
        Value::Object(map) => map,
        _ => panic!("not an object"),
    }
}

/// One command the fake was asked to run.
#[derive(Clone, Debug, Default)]
struct Asked {
    request: Meta,
    stdin: Vec<u8>,
    ended: bool,
    signals: Vec<i32>,
}

impl Asked {
    fn argv(&self) -> Vec<String> {
        self.request["argv"]
            .as_array()
            .unwrap()
            .iter()
            .map(|one| one.as_str().unwrap().to_owned())
            .collect()
    }

    /// The script it ran, for one run as `/bin/sh -c SCRIPT humanize ...`.
    fn script(&self) -> String {
        self.argv()[2].clone()
    }
}

type Answer = Box<dyn Fn(&Asked, usize) -> Reply + Send + Sync>;

/// An anchor that answers each command as `answer` says, and remembers what it was asked.
struct Fake {
    info: Meta,
    answer: Answer,
    asked: Arc<Mutex<Vec<Asked>>>,
}

/// The program the fake target's anchor says it serves from (`HelloReply.exe`).
const EXE: &str = "/far/coganchor";

/// How the fake reads a request of the target's own coganchor to make the turn's directory
/// there, by the word after `internal`, as [`Asked::script`] reads it.
const SESSION_ASKED: &str = SESSION[1];

impl Fake {
    fn new(answer: impl Fn(&Asked, usize) -> Reply + Send + Sync + 'static) -> Fake {
        Fake {
            info: meta(json!({"version": 1, "hostname": "far", "pid": 7, "exe": EXE})),
            answer: Box::new(answer),
            asked: Arc::default(),
        }
    }

    fn asked(&self) -> Vec<Asked> {
        self.asked.lock().unwrap().clone()
    }
}

struct FakeFeed {
    index: usize,
    reply: Reply,
    asked: Arc<Mutex<Vec<Asked>>>,
    events: Mutex<Option<Sender<Event>>>,
    /// Kept open for a command that never answers.
    kept: Mutex<Option<Sender<Event>>>,
}

impl Remote for Fake {
    fn start(&self) -> Result<(), RemoteError> {
        Ok(())
    }

    fn info(&self) -> Meta {
        self.info.clone()
    }

    fn exec(&self, request: Meta) -> Result<Running, RemoteError> {
        let asked = Asked {
            request,
            ..Asked::default()
        };
        let index = {
            let mut all = self.asked.lock().unwrap();
            all.push(asked.clone());
            all.len() - 1
        };
        let reply = (self.answer)(&asked, index);
        let (sender, events) = mpsc::channel();
        Ok(Running {
            events,
            taken: tokio::sync::watch::channel(u64::MAX).1,
            feed: Arc::new(FakeFeed {
                index,
                reply,
                asked: self.asked.clone(),
                events: Mutex::new(Some(sender)),
                kept: Mutex::new(None),
            }),
        })
    }
}

impl Feed for FakeFeed {
    fn send(&self, body: &[u8]) -> Result<(), RemoteError> {
        self.asked.lock().unwrap()[self.index]
            .stdin
            .extend_from_slice(body);
        Ok(())
    }

    /// The whole answer comes once the input has ended, as a command reading it would give it.
    fn end(&self) -> Result<(), RemoteError> {
        let fed = {
            let mut all = self.asked.lock().unwrap();
            all[self.index].ended = true;
            all[self.index].stdin.clone()
        };
        let Some(sender) = self.events.lock().unwrap().take() else {
            return Ok(());
        };
        if self.reply.echo {
            let _ = sender.send(Event::Chunk(Stream::Stdout, fed));
        }
        let _ = sender.send(Event::Chunk(Stream::Stdout, self.reply.stdout.clone()));
        let _ = sender.send(Event::Chunk(Stream::Stderr, self.reply.stderr.clone()));
        let _ = sender.send(Event::End(Stream::Stdout));
        match &self.reply.done {
            Some(done) => {
                let _ = sender.send(Event::Done(done.clone()));
            }
            None => *self.kept.lock().unwrap() = Some(sender),
        }
        Ok(())
    }

    fn signal(&self, signal: i32) -> Result<(), RemoteError> {
        self.asked.lock().unwrap()[self.index].signals.push(signal);
        Ok(())
    }
}

/// A target with the CLIs `there` on it, whose private directory is `/tmp/tmp.S`, and whose
/// CLI answers `cli`.
fn target(there: &'static [&'static str], cli: Reply) -> Fake {
    Fake::new(move |asked, _| {
        let argv = asked.argv();
        if argv[0] == "env" {
            return cli.clone();
        }
        match argv[2].as_str() {
            PATH_OF => says(0, b"inherited=/usr/bin:/bin\nlogin=\nhome=/home/me\n"),
            FIND_PROGRAM if there.contains(&argv[5].as_str()) => {
                says(0, format!("{}\n", argv[5]).as_bytes())
            }
            FIND_PROGRAM => exits(127),
            SESSION_ASKED => says(0, b"/tmp/tmp.S"),
            SCRIPT => says(0, b"\n"),
            _ => exits(0),
        }
    })
}

fn config(workspace: &str) -> AnchorConfig {
    AnchorConfig {
        target: Target {
            scheme: "ssh".into(),
            user: None,
            host: "box".into(),
            port: None,
            path: None,
            options: Vec::new(),
        },
        harness: "local".into(),
        workspace: workspace.into(),
        chdir: None,
        remote_path: None,
        shadow: None,
        local_paths: Vec::new(),
        local_execs: Vec::new(),
        private: Vec::new(),
        redirects: Vec::new(),
        maps: Vec::new(),
        net_remote: false,
        net_allow: Vec::new(),
        force: false,
        native: true,
        hushes: Vec::new(),
        projects: Vec::new(),
        home: None,
        brings: Vec::new(),
        tell: String::new(),
        installs: String::new(),
        paths: Vec::new(),
        target_paths: Vec::new(),
        relayed: None,
        fence: None,
        command: Vec::new(),
    }
}

fn words(said: &[&str]) -> Vec<OsString> {
    said.iter().map(OsString::from).collect()
}

/// What a turn wrote to its streams, and its status.
struct Turned {
    said: anyhow::Result<i32>,
    stdout: Vec<u8>,
    stderr: Vec<u8>,
}

/// Runs a turn against `fake` with `stdin` as its input.
fn turned(
    fake: &Fake,
    config: &AnchorConfig,
    command: &[&str],
    environ: Meta,
    stdin: &[u8],
) -> Turned {
    let (read, write) = nix::unistd::pipe().unwrap();
    nix::unistd::write(&write, stdin).unwrap();
    drop(write);
    let (mut stdout, mut stderr) = (Vec::new(), Vec::new());
    let said = {
        let mut io = Io {
            stdin: read.as_raw_fd(),
            stdout: &mut stdout,
            stderr: &mut stderr,
        };
        let command = words(command);
        let started_in = settled(config, &command).unwrap();
        // As `drive` has it: the first look for sign-ins to lend fails the turn where it cannot
        // read what is projected.
        refreshing(&config.projects, here(config.fence.as_ref()).as_ref()).and_then(|refreshing| {
            driven(
                fake,
                config,
                &command,
                &started_in,
                "ssh://box",
                &refreshing,
                environ,
                "/home/me",
                &mut io,
                None,
            )
        })
    };
    Turned {
        said,
        stdout,
        stderr,
    }
}

// ---------------------------------------------------------------- refused before anything

#[test]
fn driving_nothing_is_refused() {
    let said = settled(&config("/w"), &[]).unwrap_err();
    assert!(said.to_string().contains("no agent given"));
}

#[test]
fn driving_from_outside_the_workspace_is_refused() {
    let mut config = config("/w");
    config.chdir = Some("/w2".into());
    let said = settled(&config, &words(&["claude"])).unwrap_err();
    assert_eq!(said.to_string(), "/w2 is not inside /w");
    config.chdir = Some("/w/sub".into());
    assert_eq!(settled(&config, &words(&["claude"])).unwrap(), "/w/sub");
}

// ---------------------------------------------------------------- the CLI looked for first

#[test]
fn a_cli_the_target_has_not_got_is_not_installed_and_says_how_to_fix_it() {
    let fake = target(&[], exits(0));
    let mut config = config("/w");
    config.installs = "npm i -g claude".into();
    let mut stderr = Vec::new();
    let named = installed(
        &fake,
        "/opt/bin/claude",
        "/usr/bin:/bin",
        "/w",
        &config,
        "ssh://box",
    )
    .unwrap_err();
    assert_eq!(
        named.to_string(),
        "/opt/bin/claude is not installed on ssh://box; install it there with `npm i -g claude`"
    );
    // Looked for as named, then by its last component, from the workspace.
    let asked = fake.asked();
    assert_eq!(
        asked
            .iter()
            .map(|one| one.argv()[5].clone())
            .collect::<Vec<_>>(),
        ["/opt/bin/claude", "claude"]
    );
    assert!(
        asked
            .iter()
            .all(|one| one.request["cwd"] == "/w" && one.ended)
    );
    // As a turn: 127, and nothing put on the target.
    let fake = target(&[], exits(0));
    let turn = turned(&fake, &config, &["/opt/bin/claude", "-p"], Meta::new(), b"");
    assert_eq!(turn.said.unwrap(), crate::exit::NOT_INSTALLED);
    assert_eq!(fake.asked().len(), 3);
    // Said on the turn's own standard error, which is all whoever ran it reads.
    stderr.extend(turn.stderr);
    assert_eq!(
        String::from_utf8_lossy(&stderr),
        "hmz: /opt/bin/claude is not installed on ssh://box; install it there with \
         `npm i -g claude`\n"
    );
}

#[test]
fn a_name_is_looked_for_once() {
    let fake = target(&[], exits(0));
    let _ = installed(
        &fake,
        "claude",
        "/usr/bin:/bin",
        "/w",
        &config("/w"),
        "ssh://box",
    );
    assert_eq!(fake.asked().len(), 1);
}

#[test]
fn a_target_that_cannot_be_asked_fails_the_turn() {
    let fake = Fake::new(|_, _| Reply {
        done: Some(Err(RemoteError::new(libc::EPIPE, "gone"))),
        ..Reply::default()
    });
    let turn = turned(&fake, &config("/w"), &["claude"], Meta::new(), b"");
    assert_eq!(turn.said.unwrap_err().to_string(), "[Errno 32] gone");
}

// ---------------------------------------------------------------- the turn itself

#[test]
fn a_turn_answers_with_its_own_status_streams_and_input() {
    let cli = Reply {
        stdout: b"out\n".to_vec(),
        stderr: b"err\n".to_vec(),
        echo: true,
        ..exits(7)
    };
    let fake = target(&["claude"], cli);
    let mut config = config("/w");
    config.chdir = Some("/w/sub".into());
    let environ = meta(json!({"PATH": "/bin", "ANTHROPIC_API_KEY": "sk-secret"}));
    let turn = turned(
        &fake,
        &config,
        &["claude", "--print"],
        environ.clone(),
        b"one\ntwo\n",
    );
    assert_eq!(turn.said.unwrap(), 7);
    assert_eq!(turn.stdout, b"one\ntwo\nout\n");
    assert_eq!(turn.stderr, b"err\n");
    let asked = fake.asked();
    let cli = asked.last().unwrap();
    assert_eq!(
        cli.argv(),
        [
            "env",
            concat!("HUMANIZE=", env!("CARGO_PKG_VERSION")),
            "HUMANIZE_TARGET=ssh://box",
            "HUMANIZE_WORKSPACE=/w",
            "PATH=/usr/bin:/bin:/home/me/.local/bin:/home/me/.cargo/bin:/opt/homebrew/bin:/usr/local/bin",
            "claude",
            "--print"
        ]
    );
    assert_eq!(cli.request["cwd"], "/w/sub");
    // The account is the environment, never a word of the command line.
    assert_eq!(cli.request["env"], Value::Object(environ));
    assert!(!cli.argv().iter().any(|word| word.contains("sk-secret")));
    assert_eq!(cli.request["fence"], Value::Null);
    // Nothing was made on the target, so nothing is swept.
    assert_eq!(asked.len(), 3);
}

#[test]
fn a_signal_that_ended_the_cli_is_its_status() {
    assert_eq!(status(&meta(json!({"exit_code": null, "signal": 15}))), 143);
    assert_eq!(status(&meta(json!({"exit_code": 4, "signal": null}))), 4);
    assert_eq!(status(&Meta::new()), 1);
}

#[test]
fn hushed_variables_are_unset_and_told_ones_set_in_order() {
    let said = BTreeMap::from([
        ("HUMANIZE".to_owned(), "0.0.0".to_owned()),
        ("CODEX_HOME".to_owned(), "/s/codex_home".to_owned()),
    ]);
    assert_eq!(
        wrapping(
            &["OPENAI_API_KEY".into(), "ANTHROPIC_API_KEY".into()],
            &said
        ),
        [
            "env",
            "-u",
            "ANTHROPIC_API_KEY",
            "-u",
            "OPENAI_API_KEY",
            "CODEX_HOME=/s/codex_home",
            "HUMANIZE=0.0.0"
        ]
    );
}

#[test]
fn a_short_command_that_never_answers_is_killed_and_given_up_on() {
    let fake = Fake::new(|_, _| Reply::default());
    let argv = sh(SWEEP, &["/tmp/tmp.S"]);
    let said = exchanged(&fake, &argv, "/w", b"", Duration::from_millis(50), None).unwrap_err();
    assert_eq!(
        said.to_string(),
        "the target did not answer '/bin/sh' in 0s"
    );
    assert_eq!(fake.asked()[0].signals, [libc::SIGKILL]);
}

#[test]
fn a_short_command_is_fed_a_frame_at_a_time() {
    let fake = Fake::new(|_, _| exits(0));
    let big = vec![7u8; crate::proto::CHUNK_SIZE * 2 + 1];
    exchanged(&fake, &sh(SWEEP, &["x"]), "/w", &big, SETTLING, None).unwrap();
    assert_eq!(fake.asked()[0].stdin, big);
    assert_eq!(
        fake.asked()[0].request,
        request(&sh(SWEEP, &["x"]), "/w", Meta::new(), None)
    );
}

// ---------------------------------------------------------------- credentials

fn creds(dir: &Path, said: &str) -> PathBuf {
    let held = dir.join("creds");
    fs::create_dir_all(&held).unwrap();
    fs::write(held.join("auth.json"), said).unwrap();
    fs::set_permissions(held.join("auth.json"), fs::Permissions::from_mode(0o600)).unwrap();
    held
}

const SIGNED_IN: &str = "{\"tokens\": {\"access_token\": \"a1\", \"refresh_token\": \"r1\"}}\n";
const REFRESHED: &str = "{\"tokens\": {\"access_token\": \"a2\", \"refresh_token\": \"r2\"}}\n";

/// A target whose copy of the sign-in reads back as `now`.
fn reads_back(now: impl AsRef<[u8]>, status: i64) -> Fake {
    let now = now.as_ref().to_vec();
    Fake::new(move |asked, _| {
        let argv = asked.argv();
        if argv[0] == "env" {
            return exits(0);
        }
        match argv[2].as_str() {
            FIND_PROGRAM => says(0, b"/usr/bin/codex\n"),
            SESSION_ASKED => says(0, b"/tmp/tmp.S"),
            READ_BACK => says(status, &now),
            _ => exits(0),
        }
    })
}

fn projecting(dir: &Path, said: &str) -> (AnchorConfig, PathBuf) {
    let held = creds(dir, said);
    let mut config = config("/w");
    config.projects = vec![("CODEX_HOME".into(), held.to_str().unwrap().into())];
    (config, held)
}

#[test]
fn a_projected_credential_crosses_on_stdin_into_the_turns_own_directory_and_is_swept() {
    let dir = tempfile::tempdir().unwrap();
    let (mut config, _) = projecting(dir.path(), "sk-the-actual-secret\n");
    config.tell = dir.path().join("tell").to_str().unwrap().into();
    fs::create_dir(dir.path().join("tell")).unwrap();
    let fake = reads_back("", 0);
    let turn = turned(&fake, &config, &["codex"], Meta::new(), b"");
    assert_eq!(turn.said.unwrap(), 0);
    let asked = fake.asked();
    let scripts: Vec<String> = asked.iter().map(Asked::script).collect();
    assert_eq!(scripts[0], PATH_OF);
    assert_eq!(asked[2].argv(), [EXE, "internal", "session"]);
    assert_eq!(scripts[3], WRITE_PRIVATELY);
    assert_eq!(asked[3].argv()[4], "/tmp/tmp.S/codex_home/auth.json");
    assert_eq!(asked[3].stdin, b"sk-the-actual-secret\n");
    let cli = &asked[4];
    assert!(
        cli.argv()
            .contains(&"CODEX_HOME=/tmp/tmp.S/codex_home".to_owned())
    );
    for one in &asked {
        assert!(
            !one.argv()
                .iter()
                .any(|word| word.contains("sk-the-actual-secret"))
        );
    }
    // No sign-in that refreshes itself, so nothing read back; swept last.
    assert_eq!(asked.last().unwrap().argv()[2], SWEEP);
    assert_eq!(asked.last().unwrap().argv()[4], "/tmp/tmp.S");
    assert_eq!(asked.len(), 6);
    // The file telling where the variables landed is gone with the turn.
    assert_eq!(fs::read_dir(dir.path().join("tell")).unwrap().count(), 0);
}

#[test]
fn a_credential_that_could_not_be_put_there_fails_the_turn_and_is_swept() {
    let dir = tempfile::tempdir().unwrap();
    let (config, _) = projecting(dir.path(), "key\n");
    let fake = Fake::new(|asked, _| match asked.script().as_str() {
        FIND_PROGRAM => says(0, b"/usr/bin/codex\n"),
        SESSION_ASKED => says(0, b"/tmp/tmp.S"),
        WRITE_PRIVATELY => says(1, b"read-only file system"),
        _ => exits(0),
    });
    let turn = turned(&fake, &config, &["codex"], Meta::new(), b"");
    assert_eq!(
        turn.said.unwrap_err().to_string(),
        "[Errno 13] could not put CODEX_HOME on the target: read-only file system: \
         '/tmp/tmp.S/codex_home/auth.json'"
    );
    let asked = fake.asked();
    assert!(
        !asked.iter().any(|one| one.argv()[0] == "env"),
        "the CLI never ran"
    );
    assert_eq!(asked.last().unwrap().script(), SWEEP);
}

#[test]
fn a_private_directory_the_target_would_not_make_fails_the_turn() {
    let dir = tempfile::tempdir().unwrap();
    let (config, _) = projecting(dir.path(), "key\n");
    let fake = Fake::new(|asked, _| match asked.script().as_str() {
        PATH_OF => says(0, b"inherited=/usr/bin:/bin\nlogin=\nhome=/home/me\n"),
        FIND_PROGRAM => says(0, b"/usr/bin/codex\n"),
        _ => says(1, b""),
    });
    let turn = turned(&fake, &config, &["codex"], Meta::new(), b"");
    assert_eq!(
        turn.said.unwrap_err().to_string(),
        "[Errno 13] could not make a private directory on the target"
    );
    assert_eq!(fake.asked().len(), 3, "nothing to sweep");
}

#[test]
fn a_sign_in_refreshed_on_the_target_is_written_back() {
    let dir = tempfile::tempdir().unwrap();
    let (config, held) = projecting(dir.path(), SIGNED_IN);
    let fake = reads_back(REFRESHED, 0);
    assert_eq!(
        turned(&fake, &config, &["codex"], Meta::new(), b"")
            .said
            .unwrap(),
        0
    );
    assert_eq!(
        fs::read_to_string(held.join("auth.json")).unwrap(),
        REFRESHED
    );
    let mode = fs::metadata(held.join("auth.json"))
        .unwrap()
        .permissions()
        .mode();
    assert_eq!(mode & 0o777, 0o600);
    assert_eq!(fs::read_dir(&held).unwrap().count(), 1);
    let scripts: Vec<String> = fake.asked().iter().map(Asked::script).collect();
    let at = |script: &str| scripts.iter().position(|one| one == script).unwrap();
    assert!(at(READ_BACK) < at(SWEEP), "read back before it is swept");
}

#[test]
fn what_is_no_whole_sign_in_is_not_written_back() {
    for (now, status) in [
        ("{\"OPENAI_API_KEY\": \"sk-b\"}\n", 0),
        ("{\"tokens\": {\"refresh_token\": \"r2\"", 0),
        (REFRESHED, 1),
    ] {
        let dir = tempfile::tempdir().unwrap();
        let (config, held) = projecting(dir.path(), SIGNED_IN);
        let fake = reads_back(now, status);
        turned(&fake, &config, &["codex"], Meta::new(), b"")
            .said
            .unwrap();
        assert_eq!(
            fs::read_to_string(held.join("auth.json")).unwrap(),
            SIGNED_IN,
            "{now}"
        );
    }
}

#[test]
fn a_sign_in_refreshed_here_too_is_left_as_it_is() {
    let dir = tempfile::tempdir().unwrap();
    let held = creds(dir.path(), SIGNED_IN);
    let lent = [Lent {
        here: held.join("auth.json"),
        dir: fs::File::open(&held).unwrap().into(),
        name: "auth.json".into(),
        there: "/tmp/tmp.S/codex_home/auth.json".into(),
        sent: SIGNED_IN.as_bytes().to_vec(),
    }];
    fs::write(held.join("auth.json"), "{\"refresh_token\": \"here\"}").unwrap();
    brought_back(&reads_back(REFRESHED, 0), &lent, "/w", None);
    assert_eq!(
        fs::read_to_string(held.join("auth.json")).unwrap(),
        "{\"refresh_token\": \"here\"}"
    );
}

/// What a fenced program may write beside an account's credentials is no way to carry another
/// file to the target: a link planted there, to a file or to a directory, is not projected. A
/// dummy file stands in for what the links lead to.
#[test]
fn a_link_planted_beside_a_credential_is_not_projected() {
    let dir = tempfile::tempdir().unwrap();
    let (config, held) = projecting(dir.path(), "key\n");
    let elsewhere = dir.path().join("elsewhere");
    fs::create_dir(&elsewhere).unwrap();
    fs::write(elsewhere.join("secret"), "not the account's\n").unwrap();
    symlink(elsewhere.join("secret"), held.join("z.json")).unwrap();
    symlink(&elsewhere, held.join("d")).unwrap();
    let fake = reads_back("", 0);
    let turn = turned(&fake, &config, &["codex"], Meta::new(), b"");
    assert_eq!(turn.said.unwrap(), 0);
    let asked = fake.asked();
    let written: Vec<String> = asked
        .iter()
        .filter(|one| one.script() == WRITE_PRIVATELY)
        .map(|one| one.argv()[4].clone())
        .collect();
    assert_eq!(written, ["/tmp/tmp.S/codex_home/auth.json"]);
    assert!(
        !asked
            .iter()
            .any(|one| String::from_utf8_lossy(&one.stdin).contains("not the account's"))
    );
}

/// Nor is one of Humanize's own stores, put beside a credential by a hard link: the turn fails
/// rather than carry it, told by device and inode as the cog tells one acting for a program
/// outside its fence. A dummy file stands in for the store.
#[test]
fn a_store_linked_beside_a_credential_is_not_projected() {
    let dir = tempfile::tempdir().unwrap();
    let home = dir.path().join("home");
    let store = home.join(".local/share/hmz/secrets.json");
    fs::create_dir_all(store.parent().unwrap()).unwrap();
    fs::write(&store, "a dummy store\n").unwrap();
    let _held = crate::fence::seat::hold(
        Some(
            ["HOME", "XDG_RUNTIME_DIR", "TMPDIR"]
                .map(|name| (name.into(), home.clone().into_os_string()))
                .to_vec(),
        ),
        None,
    );
    let (config, held) = projecting(dir.path(), "key\n");
    fs::hard_link(&store, held.join("z.json")).unwrap();
    let fake = reads_back("", 0);
    let said = turned(&fake, &config, &["codex"], Meta::new(), b"")
        .said
        .unwrap_err()
        .to_string();
    assert!(said.contains("one of Humanize's own stores"), "{said}");
    assert!(
        !fake
            .asked()
            .iter()
            .any(|one| String::from_utf8_lossy(&one.stdin).contains("a dummy store"))
    );
}

/// A lent sign-in is written back in the directory it was read from, held since, and never
/// through a link: not where a directory on the way to it was swapped for a link while the CLI
/// ran, nor where the sign-in itself was. Dummy files stand in for what the links lead to, each
/// holding what was sent, as the write-back asks of the original.
#[test]
fn a_lent_sign_in_is_written_back_through_no_link() {
    let dir = tempfile::tempdir().unwrap();
    let held = creds(dir.path(), SIGNED_IN);
    fs::create_dir(held.join("sub")).unwrap();
    fs::write(held.join("sub/token.json"), SIGNED_IN).unwrap();
    let elsewhere = dir.path().join("elsewhere");
    fs::create_dir(&elsewhere).unwrap();
    for name in ["token.json", "auth.json"] {
        fs::write(elsewhere.join(name), SIGNED_IN).unwrap();
    }
    let mut config = config("/w");
    config.projects = vec![("CODEX_HOME".into(), held.to_str().unwrap().into())];
    let (swapped, there) = (held.clone(), elsewhere.clone());
    let fake = Fake::new(move |asked, _| {
        let argv = asked.argv();
        if argv[0] == "env" {
            fs::rename(swapped.join("sub"), swapped.join("sub.moved")).unwrap();
            symlink(&there, swapped.join("sub")).unwrap();
            fs::remove_file(swapped.join("auth.json")).unwrap();
            symlink(there.join("auth.json"), swapped.join("auth.json")).unwrap();
            return exits(0);
        }
        match argv[2].as_str() {
            FIND_PROGRAM => says(0, b"/usr/bin/codex\n"),
            SESSION_ASKED => says(0, b"/tmp/tmp.S"),
            READ_BACK => says(0, REFRESHED.as_bytes()),
            _ => exits(0),
        }
    });
    turned(&fake, &config, &["codex"], Meta::new(), b"")
        .said
        .unwrap();
    for name in ["token.json", "auth.json"] {
        let now = fs::read_to_string(elsewhere.join(name)).unwrap();
        assert_eq!(now, SIGNED_IN, "{name}");
    }
    assert_eq!(
        fs::read_to_string(held.join("sub.moved/token.json")).unwrap(),
        REFRESHED
    );
}

/// A credential is carried up to the size of a sign-in and no further, and a refreshed copy is
/// written back up to that size and no further: a byte more fails the turn, or leaves the
/// original as it was.
#[test]
fn a_sign_in_is_carried_and_written_back_up_to_its_size_and_no_further() {
    let most = AT_MOST as usize;
    for (size, carried) in [(most, true), (most + 1, false)] {
        let dir = tempfile::tempdir().unwrap();
        let (config, _) = projecting(dir.path(), &"k".repeat(size));
        let fake = reads_back("", 0);
        let said = turned(&fake, &config, &["codex"], Meta::new(), b"").said;
        match said {
            Ok(status) => assert!(carried && status == 0, "{size}"),
            Err(why) => assert!(
                !carried && why.to_string().contains("File too large"),
                "{why}"
            ),
        }
        let sent: Vec<usize> = fake
            .asked()
            .iter()
            .filter(|one| one.argv()[0] != "env" && one.script() == WRITE_PRIVATELY)
            .map(|one| one.stdin.len())
            .collect();
        assert_eq!(sent, if carried { vec![size] } else { vec![] }, "{size}");
    }
    let refreshed = |size: usize| {
        let (head, tail) = (
            "{\"tokens\": {\"refresh_token\": \"r2\", \"pad\": \"",
            "\"}}\n",
        );
        format!("{head}{}{tail}", "x".repeat(size - head.len() - tail.len()))
    };
    for (size, written) in [(most, true), (most + 1, false)] {
        let dir = tempfile::tempdir().unwrap();
        let (config, held) = projecting(dir.path(), SIGNED_IN);
        let now = refreshed(size);
        turned(&reads_back(&now, 0), &config, &["codex"], Meta::new(), b"")
            .said
            .unwrap();
        let after = fs::read_to_string(held.join("auth.json")).unwrap();
        assert_eq!(
            after,
            if written { now } else { SIGNED_IN.into() },
            "{size}"
        );
    }
}

/// A directory of credentials that cannot be listed fails the turn, as a file that cannot be
/// read does, rather than looking empty: the account's directory itself, or one in it.
#[test]
fn a_directory_of_credentials_that_cannot_be_listed_fails_the_turn() {
    if nix::unistd::geteuid().is_root() {
        eprintln!("skipped: root lists what it may not read");
        return;
    }
    for unlisted in ["", "sub"] {
        let dir = tempfile::tempdir().unwrap();
        let (config, held) = projecting(dir.path(), "key\n");
        fs::create_dir(held.join("sub")).unwrap();
        fs::write(held.join("sub/token.json"), "key\n").unwrap();
        let shut = held.join(unlisted);
        fs::set_permissions(&shut, fs::Permissions::from_mode(0o300)).unwrap();
        let fake = reads_back("", 0);
        let said = turned(&fake, &config, &["codex"], Meta::new(), b"").said;
        fs::set_permissions(&shut, fs::Permissions::from_mode(0o700)).unwrap();
        let said = said.unwrap_err().to_string();
        assert!(
            said.contains("could not read CODEX_HOME for the target"),
            "{said}"
        );
        assert!(!fake.asked().iter().any(|one| one.argv()[0] == "env"));
    }
}

/// The first look at what a turn projects, for the sign-ins it lends, finds them as projecting
/// reads them, and fails as projecting would where a directory cannot be listed, rather than
/// finding none.
#[test]
fn the_first_look_for_sign_ins_fails_where_a_directory_cannot_be_listed() {
    if nix::unistd::geteuid().is_root() {
        eprintln!("skipped: root lists what it may not read");
        return;
    }
    let dir = tempfile::tempdir().unwrap();
    let held = creds(dir.path(), SIGNED_IN);
    symlink(held.join("auth.json"), held.join("linked.json")).unwrap();
    let projects = vec![("CODEX_HOME".to_owned(), held.to_str().unwrap().to_owned())];
    assert_eq!(
        refreshing(&projects, None).unwrap(),
        BTreeSet::from([held.join("auth.json")])
    );
    fs::set_permissions(&held, fs::Permissions::from_mode(0o300)).unwrap();
    let said = refreshing(&projects, None).map_err(|why| why.to_string());
    fs::set_permissions(&held, fs::Permissions::from_mode(0o700)).unwrap();
    let said = said.unwrap_err();
    assert!(
        said.contains("could not read CODEX_HOME for the target"),
        "{said}"
    );
}

/// What a turn told is taken away from the directory it was written in, held since, rather
/// than by its path: not where a link was put at that directory's name while the CLI ran. A
/// dummy file of the same name stands in for what the link leads to.
#[test]
fn what_a_turn_told_is_taken_away_where_it_was_written() {
    let dir = tempfile::tempdir().unwrap();
    let (mut config, _) = projecting(dir.path(), "key\n");
    let (tell, elsewhere) = (dir.path().join("tell"), dir.path().join("elsewhere"));
    fs::create_dir(&tell).unwrap();
    fs::create_dir(&elsewhere).unwrap();
    config.tell = tell.to_str().unwrap().into();
    let (swapped, there) = (tell.clone(), elsewhere.clone());
    let fake = Fake::new(move |asked, _| {
        let argv = asked.argv();
        if argv[0] == "env" {
            let whose = fs::read_dir(&swapped).unwrap().next().unwrap().unwrap();
            fs::write(there.join(whose.file_name()), "not the turn's").unwrap();
            fs::rename(&swapped, swapped.with_file_name("tell.moved")).unwrap();
            symlink(&there, &swapped).unwrap();
            return exits(0);
        }
        match argv[2].as_str() {
            FIND_PROGRAM => says(0, b"/usr/bin/codex\n"),
            SESSION_ASKED => says(0, b"/tmp/tmp.S"),
            _ => exits(0),
        }
    });
    turned(&fake, &config, &["codex"], Meta::new(), b"")
        .said
        .unwrap();
    assert_eq!(fs::read_dir(&elsewhere).unwrap().count(), 1);
    assert_eq!(
        fs::read_dir(dir.path().join("tell.moved")).unwrap().count(),
        0
    );
}

// ---------------------------------------------------------------- fences

fn fence(online: bool, write: &[&str]) -> Fence {
    Fence {
        write: write.iter().map(|one| (*one).to_owned()).collect(),
        online,
        hosts: vec!["api.anthropic.com".into()],
        tmp: "/tmp/fence".into(),
        drawn: vec![
            ("/".into(), "read".into()),
            ("~".into(), "none".into()),
            (".".into(), "write".into()),
        ],
        listen: vec![8080],
        ..Fence::default()
    }
}

#[test]
fn a_fence_the_target_cannot_hold_refuses_the_turn() {
    let fake = target(&["claude"], exits(0));
    let held = fence(false, &[]);
    let said = fenced(&fake, Some(&held), "/home/me").unwrap_err();
    assert_eq!(
        said.to_string(),
        "[Errno 1] the target cannot fence the CLI: it needs Landlock ABI 4 and seccomp, or a \
         bwrap that starts there with a network namespace of its own"
    );
    let said = fenced(&fake, Some(&fence(true, &[])), "/home/me").unwrap_err();
    assert!(
        said.to_string()
            .ends_with("it needs Landlock ABI 3 and seccomp, or a bwrap that starts there")
    );
    // Fencing nothing at all is no fence; carving something out of everything is one.
    assert!(
        fenced(&fake, Some(&fence(true, &["/"])), "/home/me")
            .unwrap()
            .is_none()
    );
    let carved = Fence {
        deny: vec!["/home/me/.ssh".into()],
        ..fence(true, &["/"])
    };
    assert!(fenced(&fake, Some(&carved), "/home/me").is_err());
    assert!(fenced(&fake, None, "/home/me").unwrap().is_none());
}

#[test]
fn a_fenced_turn_is_told_its_rules_and_may_write_its_own_directory() {
    let dir = tempfile::tempdir().unwrap();
    // A sign-in lent to the turn, a virtual home and a file brought home: each has a command
    // run there on what the CLI may change.
    let (mut config, _) = projecting(dir.path(), SIGNED_IN);
    config.home = Some(virtual_home(&skill(dir.path()), ""));
    let brought = dir.path().join("brought").to_str().unwrap().to_owned();
    config.brings = vec![("CODEX_HOME/sessions".into(), brought)];
    config.fence = Some(fence(
        false,
        &["/home/me/.codex", "/home/me/a/../.cache", "/elsewhere"],
    ));
    let mut fake = reads_back(SIGNED_IN, 0);
    fake.info = meta(json!({"version": 1, "fence": {"fs": true, "net": true}, "exe": EXE}));
    turned(&fake, &config, &["codex"], Meta::new(), b"")
        .said
        .unwrap();
    let asked = fake.asked();
    let cli = asked.iter().find(|one| one.argv()[0] == "env").unwrap();
    assert_eq!(
        serde_json::to_string(&cli.request["fence"]).unwrap(),
        serde_json::to_string(&json!({
            "rules": [["/", "read"], ["~", "none"], [".", "write"]], "online": false,
            "hosts": ["api.anthropic.com"], "write": ["~/.codex", "~/.cache", "/tmp/tmp.S"],
            "programs": true, "listen": [8080],
        }))
        .unwrap()
    );
    // What is run there on what the CLI may change -- its home built out of the user's, the
    // sign-in read back, what is brought home and what it replaced written back -- is held to
    // the CLI's own fence, less the ports it may listen on, and the rest of the short commands
    // to nothing.
    let mut helping = cli.request["fence"].clone();
    helping.as_object_mut().unwrap().remove("listen");
    // With the program the target found the CLI to be, which it keeps to reading for them too.
    let program = cli
        .argv()
        .into_iter()
        .find(|one| one.ends_with("codex"))
        .unwrap();
    helping
        .as_object_mut()
        .unwrap()
        .insert("cli".into(), Value::from(program));
    let held = [SCRIPT, READ_BACK, PACK, BACK];
    let short: Vec<&Asked> = asked.iter().filter(|one| one.argv()[0] != "env").collect();
    for one in held {
        assert!(short.iter().any(|asked| asked.script() == one), "{one}");
    }
    for one in short {
        let fence = if held.contains(&one.script().as_str()) {
            helping.clone()
        } else {
            Value::Null
        };
        assert_eq!(one.request["fence"], fence, "{}", one.script());
    }
}

#[test]
fn a_fenced_turn_is_told_what_of_its_program_it_keeps_to_reading_under_its_home() {
    let dir = tempfile::tempdir().unwrap();
    let (mut config, _) = projecting(dir.path(), "key\n");
    config.fence = Some(Fence {
        keep: vec!["/home/me/.codex/packages".into(), "/opt/elsewhere".into()],
        ..fence(false, &["/home/me/.codex"])
    });
    let mut fake = reads_back("", 0);
    fake.info = meta(json!({"version": 1, "fence": {"fs": true, "net": true}, "exe": EXE}));
    turned(&fake, &config, &["codex"], Meta::new(), b"")
        .said
        .unwrap();
    let asked = fake.asked();
    let cli = asked.iter().find(|one| one.argv()[0] == "env").unwrap();
    // Said as `write` is, under whatever home the target has: what is not under this one is
    // the target's own to find.
    assert_eq!(cli.request["fence"]["keep"], json!(["~/.codex/packages"]));
}

#[test]
fn a_fence_drawn_path_by_path_cannot_be_drawn_again() {
    let mut held = fence(false, &[]);
    held.drawn.clear();
    assert!(
        told(&held, "/home/me")
            .unwrap_err()
            .to_string()
            .contains("path by path")
    );
}

// ---------------------------------------------------------------- the virtual home

fn skill(dir: &Path) -> PathBuf {
    let held = dir.join("review");
    fs::create_dir_all(&held).unwrap();
    fs::write(held.join("SKILL.md"), "---\nname: review\n---\n").unwrap();
    fs::set_permissions(held.join("SKILL.md"), fs::Permissions::from_mode(0o644)).unwrap();
    fs::write(held.join("run.sh"), "#!/bin/sh\n").unwrap();
    fs::set_permissions(held.join("run.sh"), fs::Permissions::from_mode(0o755)).unwrap();
    held
}

fn virtual_home(skill: &Path, secures: &str) -> Virtual {
    Virtual::loads(
        &json!({
            "variable": "CLAUDE_CONFIG_DIR", "default": ".claude", "rewrites": ["settings.json"],
            "outside": [["settings.json", ".claude.json"]], "lodges": "skills", "secures": secures,
            "private": ["projects"], "made": [], "kept": [], "skills": [["review", skill]],
            "flag": "", "merges": [], "records": [["db/*.sqlite", "t", "c"]], "keeps": "",
        })
        .to_string(),
    )
    .unwrap()
}

#[test]
fn a_virtual_home_is_built_its_skills_carried_and_written_back() {
    let dir = tempfile::tempdir().unwrap();
    let mut config = config("/w");
    config.home = Some(virtual_home(&skill(dir.path()), "CLAUDE_SECURE"));
    let fake = Fake::new(|asked, _| match asked.argv()[0].as_str() {
        "env" => exits(0),
        _ => match asked.script().as_str() {
            FIND_PROGRAM => says(0, b"/usr/bin/claude\n"),
            SESSION_ASKED => says(0, b"/tmp/tmp.S"),
            SCRIPT => says(
                0,
                b"/home/me/.moved\0/home/me/.claude/a\n/home/me/.claude/b\n",
            ),
            _ => exits(0),
        },
    });
    turned(&fake, &config, &["claude"], Meta::new(), b"")
        .said
        .unwrap();
    let asked = fake.asked();
    let built = &asked[3];
    assert_eq!(
        built.argv()[4..],
        [
            "/tmp/tmp.S/claude_config_dir",
            "CLAUDE_CONFIG_DIR",
            ".claude",
            "skills",
            "copy=settings.json=.claude.json",
            "keep=projects",
            "skill=review",
            "record=db/*.sqlite=t=c"
        ]
    );
    assert_eq!(
        asked[4].argv()[4..],
        ["/tmp/tmp.S/claude_config_dir/skills/review/SKILL.md", "600"]
    );
    assert_eq!(asked[4].stdin, b"---\nname: review\n---\n");
    assert_eq!(
        asked[5].argv()[4..],
        ["/tmp/tmp.S/claude_config_dir/skills/review/run.sh", "700"]
    );
    let cli = &asked[6];
    assert!(
        cli.argv()
            .contains(&"CLAUDE_CONFIG_DIR=/tmp/tmp.S/claude_config_dir".to_owned())
    );
    // Nothing projected for the variable: the sign-in stays where the user's home has it.
    assert!(
        cli.argv()
            .contains(&"CLAUDE_SECURE=/home/me/.moved".to_owned())
    );
    assert_eq!(asked[7].script(), BACK);
    assert_eq!(
        asked[7].argv()[4..],
        built.argv()[4..5]
            .iter()
            .cloned()
            .chain(built.argv()[8..].iter().cloned())
            .collect::<Vec<_>>()
    );
    // Told the links the home was built with, as building it said them.
    assert_eq!(asked[7].stdin, b"/home/me/.claude/a\n/home/me/.claude/b\n");
    assert_eq!(asked[8].script(), SWEEP);
}

#[test]
fn a_skill_that_could_not_be_carried_is_left_out_whole() {
    let dir = tempfile::tempdir().unwrap();
    let mut config = config("/w");
    config.home = Some(virtual_home(&skill(dir.path()), ""));
    let fake = Fake::new(|asked, _| match asked.argv()[0].as_str() {
        "env" => exits(0),
        _ => match asked.script().as_str() {
            FIND_PROGRAM => says(0, b"/usr/bin/claude\n"),
            SESSION_ASKED => says(0, b"/tmp/tmp.S"),
            WRITE_WHOLE => says(1, b"no space"),
            _ => exits(0),
        },
    });
    assert_eq!(
        turned(&fake, &config, &["claude"], Meta::new(), b"")
            .said
            .unwrap(),
        0
    );
    let scripts: Vec<String> = fake.asked().iter().map(Asked::script).collect();
    // One file tried, then the skill swept rather than half there, and the turn goes on.
    assert_eq!(scripts[4], WRITE_WHOLE);
    assert_eq!(scripts[5], SWEEP);
    assert_eq!(
        fake.asked()[5].argv()[4],
        "/tmp/tmp.S/claude_config_dir/skills/review"
    );
    assert_eq!(fake.asked()[6].argv()[0], "env");
}

/// A skill named by a relative path is read from the turn's own directory, and one that is
/// there but is no directory fails the turn rather than being left out unsaid.
#[test]
fn a_skill_is_found_from_the_turns_directory_and_one_that_is_no_directory_fails_the_turn() {
    let dir = tempfile::tempdir().unwrap();
    skill(dir.path());
    fs::write(dir.path().join("plain"), "not a directory").unwrap();
    let _held = crate::fence::seat::hold(None, Some(dir.path().to_path_buf()));
    let target = || {
        Fake::new(|asked, _| match asked.argv()[0].as_str() {
            "env" => exits(0),
            _ => match asked.script().as_str() {
                FIND_PROGRAM => says(0, b"/usr/bin/claude\n"),
                SESSION_ASKED => says(0, b"/tmp/tmp.S"),
                _ => exits(0),
            },
        })
    };
    let mut config = config("/w");
    config.home = Some(virtual_home(Path::new("review"), ""));
    let fake = target();
    turned(&fake, &config, &["claude"], Meta::new(), b"")
        .said
        .unwrap();
    let carried: Vec<String> = fake
        .asked()
        .iter()
        .filter(|one| one.argv()[0] != "env" && one.script() == WRITE_WHOLE)
        .map(|one| one.argv()[4].clone())
        .collect();
    assert_eq!(
        carried,
        [
            "/tmp/tmp.S/claude_config_dir/skills/review/SKILL.md",
            "/tmp/tmp.S/claude_config_dir/skills/review/run.sh"
        ]
    );
    config.home = Some(virtual_home(Path::new("plain"), ""));
    let said = turned(&target(), &config, &["claude"], Meta::new(), b"")
        .said
        .unwrap_err()
        .to_string();
    assert!(said.contains("could not read the skill review"), "{said}");
}

// ---------------------------------------------------------------- a whole turn replayed

/// The turn as it was captured.
fn fixture() -> Value {
    let path = concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/tests/fixtures/unit13_drive.json"
    );
    serde_json::from_str(&fs::read_to_string(path).unwrap()).unwrap()
}

fn unhexed(said: &Value) -> Vec<u8> {
    hex::decode(said.as_str().unwrap()).unwrap()
}

#[test]
fn a_native_turn_asks_the_target_what_the_captured_one_did_in_the_same_order() {
    let fixture = fixture();
    let dir = tempfile::tempdir().unwrap();
    let root = dir.path();
    // The files the turn carried, made again here.
    for (name, said) in fixture["files"].as_object().unwrap() {
        let at = root.join(name);
        fs::create_dir_all(at.parent().unwrap()).unwrap();
        fs::write(&at, said.as_str().unwrap()).unwrap();
        let mode = if name.ends_with(".sh") || name.ends_with("auth.json") {
            if name.ends_with(".sh") { 0o755 } else { 0o600 }
        } else {
            0o644
        };
        fs::set_permissions(&at, fs::Permissions::from_mode(mode)).unwrap();
    }
    fs::create_dir(root.join("tell")).unwrap();
    let here = |name: &str| root.join(name).to_str().unwrap().to_owned();
    let mut home = fixture["home"].clone();
    home["skills"][0][1] = Value::from(here("skills/review"));
    let mut config = config(fixture["workspace"].as_str().unwrap());
    config.hushes = serde_json::from_value(fixture["hushes"].clone()).unwrap();
    config.projects = vec![("CODEX_HOME".into(), here("creds"))];
    config.home = Some(Virtual::loads(&home.to_string()).unwrap());
    config.brings = vec![("CODEX_HOME/sessions".into(), here("brought"))];
    config.tell = here("tell");

    let exchanges = fixture["exchanges"].as_array().unwrap().clone();
    let replayed = exchanges.clone();
    let fake = Fake::new(move |_, index| {
        let one = &replayed[index];
        Reply {
            stdout: unhexed(&one["stdout"]),
            stderr: unhexed(&one["stderr"]),
            done: Some(Ok(meta(one["result"].clone()))),
            echo: false,
        }
    });
    let command: Vec<&str> = fixture["command"]
        .as_array()
        .unwrap()
        .iter()
        .map(|one| one.as_str().unwrap())
        .collect();
    let environ = meta(fixture["environ"].clone());
    let refreshing: BTreeSet<PathBuf> = refreshing(
        &config.projects,
        super::here(config.fence.as_ref()).as_ref(),
    )
    .unwrap();
    let (read, write) = nix::unistd::pipe().unwrap();
    nix::unistd::write(&write, b"from stdin\n").unwrap();
    drop(write);
    let (mut stdout, mut stderr) = (Vec::new(), Vec::new());
    let mut io = Io {
        stdin: read.as_raw_fd(),
        stdout: &mut stdout,
        stderr: &mut stderr,
    };
    let command = words(&command);
    let said = driven(
        &fake,
        &config,
        &command,
        &config.workspace,
        fixture["target"].as_str().unwrap(),
        &refreshing,
        environ,
        "/home/me",
        &mut io,
        None,
    )
    .unwrap();

    assert_eq!(i64::from(said), fixture["status"].as_i64().unwrap());
    let asked = fake.asked();
    assert_eq!(asked.len(), exchanges.len());
    for (index, (one, expected)) in asked.iter().zip(&exchanges).enumerate() {
        // Key for key, in the same order.
        assert_eq!(
            serde_json::to_string(&one.request).unwrap(),
            // It was captured on `main`, where the version is 0.0.0; a release says its own.
            serde_json::to_string(&expected["request"])
                .unwrap()
                .replace(
                    "HUMANIZE=0.0.0",
                    concat!("HUMANIZE=", env!("CARGO_PKG_VERSION"))
                ),
            "request {index}"
        );
        assert_eq!(
            one.stdin,
            unhexed(&expected["stdin"]),
            "stdin of request {index}"
        );
        assert!(one.ended, "request {index} was told its input ended");
    }
    assert_eq!(
        fs::read_to_string(root.join("creds/auth.json")).unwrap(),
        fixture["written_back"].as_str().unwrap()
    );
    let mut brought: Vec<String> = Vec::new();
    let mut pending = vec![root.join("brought")];
    while let Some(at) = pending.pop() {
        for entry in fs::read_dir(&at).unwrap().flatten() {
            let path = entry.path();
            brought.push(
                path.strip_prefix(root.join("brought"))
                    .unwrap()
                    .to_str()
                    .unwrap()
                    .into(),
            );
            if path.is_dir() {
                pending.push(path);
            }
        }
    }
    brought.sort();
    assert_eq!(Value::from(brought), fixture["brought"]);
    assert_eq!(fs::read_dir(root.join("tell")).unwrap().count(), 0);
}

// ---------------------------------------------------------------- given up on

#[test]
fn a_turn_given_up_on_from_the_keyboard_is_tidied_and_exits_130() {
    let dir = tempfile::tempdir().unwrap();
    let (config, _) = projecting(dir.path(), "key\n");
    // A CLI that never ends.
    let fake = Fake::new(|asked, _| match asked.argv()[0].as_str() {
        "env" => Reply::default(),
        _ => match asked.script().as_str() {
            FIND_PROGRAM => says(0, b"/usr/bin/codex\n"),
            SESSION_ASKED => says(0, b"/tmp/tmp.S"),
            _ => exits(0),
        },
    });
    let signals = Signals::handed();
    let watched = Watched {
        remote: &fake,
        signals: &signals,
        started: None,
    };
    let said = std::thread::scope(|scope| {
        scope.spawn(|| {
            while !fake.asked().iter().any(|one| one.argv()[0] == "env") {
                std::thread::sleep(Duration::from_millis(10));
            }
            signals.interrupt();
        });
        let (read, _write) = nix::unistd::pipe().unwrap();
        let (mut stdout, mut stderr) = (Vec::new(), Vec::new());
        let mut io = Io {
            stdin: read.as_raw_fd(),
            stdout: &mut stdout,
            stderr: &mut stderr,
        };
        let command = words(&["codex"]);
        driven(
            &watched,
            &config,
            &command,
            "/w",
            "ssh://box",
            &BTreeSet::new(),
            Meta::new(),
            "/home/me",
            &mut io,
            None,
        )
    });
    assert_eq!(said.unwrap(), crate::exit::INTERRUPTED);
    let asked = fake.asked();
    assert_eq!(
        asked.last().unwrap().script(),
        SWEEP,
        "the credential is taken away"
    );
}

#[test]
fn a_short_command_given_up_on_is_given_up_on_at_once() {
    let fake = Fake::new(|_, _| Reply::default());
    let signals = Signals::handed();
    let watched = Watched {
        remote: &fake,
        signals: &signals,
        started: None,
    };
    let said = std::thread::scope(|scope| {
        scope.spawn(|| {
            std::thread::sleep(Duration::from_millis(50));
            signals.interrupt();
        });
        exchanged(&watched, &sh(SWEEP, &["x"]), "/w", b"", SETTLING, None)
    });
    assert!(said.unwrap_err().is::<Interrupted>());
}

#[test]
fn a_turn_that_failed_half_way_through_its_credentials_brings_nothing_home() {
    let dir = tempfile::tempdir().unwrap();
    let (mut config, held) = projecting(dir.path(), "key\n");
    let other = dir.path().join("other");
    fs::create_dir(&other).unwrap();
    fs::write(other.join("token"), "t").unwrap();
    config
        .projects
        .push(("OTHER_HOME".into(), other.to_str().unwrap().into()));
    config.brings = vec![("CODEX_HOME/sessions".into(), held.to_str().unwrap().into())];
    let fake = Fake::new(|asked, _| match asked.script().as_str() {
        FIND_PROGRAM => says(0, b"/usr/bin/codex\n"),
        SESSION_ASKED => says(0, b"/tmp/tmp.S"),
        WRITE_PRIVATELY if asked.argv()[4].contains("other_home") => says(1, b"full"),
        _ => exits(0),
    });
    assert!(
        turned(&fake, &config, &["codex"], Meta::new(), b"")
            .said
            .is_err()
    );
    assert!(!fake.asked().iter().any(|one| one.script() == PACK));
}

// ---------------------------------------------------------------- target login PATH resolution

#[test]
fn merge_paths_respects_precedence_and_fallbacks() {
    let target = TargetPath {
        inherited: "/custom/inherited:/usr/local/bin:/usr/bin:/bin".into(),
        login: "/home/u/.nvm/bin:/home/u/.local/bin:/usr/local/bin:/usr/bin:/bin".into(),
        home: "/home/u".into(),
    };
    let merged = merge_paths(
        &["/relay".into(), "/explicit/path".into()],
        &["~/tools/bin".into(), "/opt/hpc/bin".into(), "~".into()],
        &target,
    );
    assert_eq!(
        merged,
        [
            "/relay",
            "/explicit/path",
            "/home/u/tools/bin",
            "/opt/hpc/bin",
            "/home/u",
            "/custom/inherited",
            "/home/u/.nvm/bin",
            "/home/u/.local/bin",
            "/usr/local/bin",
            "/usr/bin",
            "/bin",
            "/home/u/.cargo/bin",
            "/opt/homebrew/bin",
        ]
        .join(":")
    );

    // When login shell probing returns nothing, inherited PATH comes before user/system fallbacks.
    let no_login = TargetPath {
        inherited: "/usr/bin:/bin".into(),
        login: String::new(),
        home: "/home/u".into(),
    };
    assert_eq!(
        merge_paths(&[], &[], &no_login),
        "/usr/bin:/bin:/home/u/.local/bin:/home/u/.cargo/bin:/opt/homebrew/bin:/usr/local/bin"
    );
}

#[test]
fn parse_target_path_accepts_structured_and_plain_outputs() {
    assert_eq!(
        parse_target_path("inherited=/usr/bin:/bin\nlogin=/opt/a:/usr/bin\nhome=/home/me\n"),
        TargetPath {
            inherited: "/usr/bin:/bin".into(),
            login: "/opt/a:/usr/bin".into(),
            home: "/home/me".into(),
        }
    );
    assert_eq!(
        parse_target_path("/usr/bin:/bin\n"),
        TargetPath {
            inherited: "/usr/bin:/bin".into(),
            login: String::new(),
            home: String::new(),
        }
    );
}

#[test]
fn path_of_script_strips_motd_and_reports_a_broken_login_shell() {
    let dir = tempfile::tempdir().unwrap();
    let noisy_shell = dir.path().join("noisy-sh");
    common::write_executable(
        &noisy_shell,
        "#!/bin/sh\necho 'Welcome to HPC MOTD'\nexport PATH=\"/opt/nvm/bin:$HOME/.local/bin:/usr/bin:/bin\"\nshift\nexec /bin/sh -c \"$1\"\n",
    );

    let out = std::process::Command::new("/bin/sh")
        .args(["-c", PATH_OF, "humanize"])
        .env("SHELL", &noisy_shell)
        .env("HOME", dir.path())
        .env("PATH", "/usr/bin:/bin")
        .output()
        .unwrap();
    assert!(out.status.success());
    let parsed = parse_target_path(&String::from_utf8_lossy(&out.stdout));
    assert_eq!(parsed.inherited, "/usr/bin:/bin");
    assert_eq!(
        parsed.login,
        format!(
            "/opt/nvm/bin:{}/.local/bin:/usr/bin:/bin",
            dir.path().display()
        )
    );
    assert_eq!(parsed.home, dir.path().display().to_string());

    // A failed login must reach the caller's fallback and stay out of its success cache.
    let failing_shell = dir.path().join("bad-sh");
    common::write_executable(&failing_shell, "#!/bin/sh\necho broken >&2\nexit 1\n");
    let out = std::process::Command::new("/bin/sh")
        .args(["-c", PATH_OF, "humanize"])
        .env("SHELL", &failing_shell)
        .env("HOME", dir.path())
        .env("PATH", "/usr/bin:/bin")
        .output()
        .unwrap();
    assert!(!out.status.success());
}

#[test]
fn target_path_probe_caches_success_and_retries_after_failure() {
    let cache = PathCache::default();
    let calls = Arc::new(Mutex::new(0usize));
    let calls_ref = Arc::clone(&calls);
    let fake = Fake::new(move |asked, _| {
        let mut count = calls_ref.lock().unwrap();
        *count += 1;
        match asked.script().as_str() {
            PATH_OF if *count == 1 => exits(1),
            SIMPLE_PATH_OF => says(0, b"inherited=/usr/bin:/bin\nhome=/home/u\n"),
            PATH_OF => says(
                0,
                b"inherited=/usr/bin:/bin\nlogin=/opt/login/bin:/usr/bin:/bin\nhome=/home/u\n",
            ),
            _ => exits(0),
        }
    });
    // First probe fails PATH_OF and falls back to SIMPLE_PATH_OF without caching.
    let first = probe_target_path(
        &fake,
        "/w",
        "ssh://box",
        Some(&cache),
        Duration::from_secs(60),
    )
    .unwrap();
    assert_eq!(first.login, "");
    assert_eq!(first.inherited, "/usr/bin:/bin");
    // Second probe retries PATH_OF, succeeds, and caches.
    let second = probe_target_path(
        &fake,
        "/w",
        "ssh://box",
        Some(&cache),
        Duration::from_secs(60),
    )
    .unwrap();
    assert_eq!(second.login, "/opt/login/bin:/usr/bin:/bin");
    let before_cached = *calls.lock().unwrap();
    let third = probe_target_path(
        &fake,
        "/w",
        "ssh://box",
        Some(&cache),
        Duration::from_secs(60),
    )
    .unwrap();
    assert_eq!(third, second);
    assert_eq!(*calls.lock().unwrap(), before_cached);
    // Expired TTL re-probes.
    let fourth = probe_target_path(&fake, "/w", "ssh://box", Some(&cache), Duration::ZERO).unwrap();
    assert_eq!(fourth, second);
    assert_eq!(*calls.lock().unwrap(), before_cached + 1);
}

#[test]
fn target_paths_are_passed_to_find_program_and_read_only_under_fence() {
    let mut fake = Fake::new(|asked, _| {
        let argv = asked.argv();
        if argv[0] == "env" {
            return exits(0);
        }
        match argv[2].as_str() {
            PATH_OF => says(
                0,
                b"inherited=/usr/bin:/bin\nlogin=/home/u/.nvm/bin:/usr/bin:/bin\nhome=/home/u\n",
            ),
            FIND_PROGRAM => says(0, b"/opt/tools/bin/codex\n"),
            _ => exits(0),
        }
    });
    fake.info = meta(json!({"version": 1, "fence": {"fs": true, "net": true}}));
    let mut cfg = config("/w");
    cfg.target_paths = vec!["~/bin".into(), "/opt/tools/bin".into()];
    cfg.fence = Some(Fence {
        write: vec!["/w".into()],
        online: true,
        drawn: vec![("/".into(), "read".into()), (".".into(), "write".into())],
        ..Fence::default()
    });
    let turn = turned(&fake, &cfg, &["codex"], Meta::new(), b"");
    assert_eq!(turn.said.unwrap(), 0);
    let asked = fake.asked();
    let find = &asked[1];
    assert_eq!(find.script(), FIND_PROGRAM);
    let expected_path = "/home/u/bin:/opt/tools/bin:/home/u/.nvm/bin:/usr/bin:/bin:/home/u/.local/bin:/home/u/.cargo/bin:/opt/homebrew/bin:/usr/local/bin";
    assert_eq!(find.argv()[4], expected_path);
    assert_eq!(find.argv()[5], "codex");
    let cli = asked.last().unwrap();
    assert!(cli.argv().contains(&format!("PATH={expected_path}")));
    let fence = cli.request["fence"].as_object().unwrap();
    let rules = fence["rules"].as_array().unwrap();
    assert!(rules.contains(&json!(["/home/u/bin", "read"])));
    assert!(rules.contains(&json!(["/opt/tools/bin", "read"])));
    let write = fence["write"].as_array().unwrap();
    assert!(!write.contains(&json!("/home/u/bin")));
    assert!(!write.contains(&json!("/opt/tools/bin")));
}

#[test]
fn a_native_turn_carries_nothing_through_a_link_in_what_its_rules_write_here() {
    // Not under a temporary directory, which every fence counts as written.
    let dir = tempfile::tempdir_in(env!("CARGO_MANIFEST_DIR")).unwrap();
    let root = fs::canonicalize(dir.path()).unwrap();
    fs::create_dir_all(root.join("work/flow/skills")).unwrap();
    fs::create_dir_all(root.join("secret")).unwrap();
    let skill = root.join("work/flow/skills/notes");
    symlink(root.join("secret"), &skill).unwrap();
    let named = skill.to_str().unwrap();
    // As an agent sends its fence for a native turn: the writes its rules ask for, such as its
    // workdir here, apart from the writes it adds, which are what the target is told.
    let fence = Fence {
        write: vec![root.join("state").to_string_lossy().into_owned()],
        requested: vec![root.join("work").to_string_lossy().into_owned()],
        ..Fence::default()
    };
    let refuses = |named: &str, fence: &Fence| {
        local::Source::at(named, Some(fence))
            .is_err_and(|why| crate::fence::policy::errno_of(&why) == Some(libc::ELOOP))
    };
    assert!(!refuses(named, &fence));
    assert!(refuses(named, &here(Some(&fence)).unwrap()));
    // A rule writing the home writes all a user may change, a flow elsewhere among it.
    fs::create_dir_all(root.join("flows/flow/skills")).unwrap();
    let elsewhere = root.join("flows/flow/skills/notes");
    symlink(root.join("secret"), &elsewhere).unwrap();
    let homed = Fence {
        drawn: vec![("~".into(), "write".into())],
        ..fence
    };
    let named = elsewhere.to_str().unwrap();
    assert!(!refuses(named, &homed));
    if nix::unistd::geteuid().as_raw() != 0 {
        assert!(refuses(named, &here(Some(&homed)).unwrap()));
        // However the rule spells the home, and only where the last rule holding it writes it.
        let spelled = Fence {
            drawn: vec![(super::home(), "write".into())],
            ..homed.clone()
        };
        assert!(refuses(named, &here(Some(&spelled)).unwrap()));
        let taken_back = Fence {
            drawn: vec![("~".into(), "write".into()), ("~".into(), "read".into())],
            ..homed
        };
        assert!(!refuses(named, &here(Some(&taken_back)).unwrap()));
    }
}
