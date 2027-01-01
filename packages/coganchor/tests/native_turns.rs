//! Native turns: the CLI already on the target, driven there by a native cog. Nothing is traced.
//! Each runs on a `local:` target, or on one reached through a stand-in for `ssh` or `docker`:
//! this machine either way, while the workspace the CLI is given is the target's own copy.

use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime};

use coganchor::fence::Fence;
use common::write_executable;
use controlled::{Controlled, Far, Machine, Ran, comes, py};
use serde_json::{Value, json};

#[path = "common/alone.rs"]
mod alone;
mod common;
#[path = "common/controlled.rs"]
mod controlled;
#[path = "common/fenced.rs"]
mod fenced;

/// The workspace as the agent names it, which exists on neither side.
const WORKSPACE: &str = "/coganchor-native";

/// A target directory, and a controller to take turns on it.
struct Driven {
    control: Controlled,
    target: PathBuf,
    env: BTreeMap<String, String>,
    /// Last: it takes away what the others are in.
    machine: Machine,
}

impl Driven {
    /// A `local:` target that holds the project.
    fn new() -> Self {
        Self::of(Machine::new())
    }

    fn of(machine: Machine) -> Self {
        Self {
            control: machine.controlled(),
            target: machine.directory("target"),
            env: machine.environment(),
            machine,
        }
    }

    /// The call that takes a turn of `argv`, `cog` being its cog's options beside the usual ones.
    fn asked(&self, argv: &[impl AsRef<str>], cog: Value) -> Value {
        let mut options = json!({
            "target": format!("local:{}", self.target.display()),
            "workspace": WORKSPACE, "native": true,
        });
        let given = options.as_object_mut().unwrap();
        given.extend(cog.as_object().unwrap().clone());
        let argv: Vec<&str> = argv.iter().map(AsRef::as_ref).collect();
        json!({"cog": options, "argv": argv, "env": self.env})
    }

    fn run(&mut self, argv: &[impl AsRef<str>], cog: Value) -> Ran {
        self.fed(argv, cog, b"")
    }

    fn fed(&mut self, argv: &[impl AsRef<str>], cog: Value, stdin: &[u8]) -> Ran {
        let asked = self.asked(argv, cog);
        self.control.turn(asked, stdin).unwrap()
    }

    /// What a turn of `/bin/sh` says, having ended well.
    fn sh(&mut self, script: &str, args: &[&str], cog: Value) -> String {
        let mut argv = vec!["/bin/sh", "-c", script, "humanize"];
        argv.extend(args);
        self.run(&argv, cog).well()
    }

    /// Whether this machine can hold a turn of these tests to a fence.
    fn fences(&mut self) -> bool {
        let able = self.control.call("fence.able", json!({}))["fs"] == true;
        if !able {
            fenced::unfenced("auto", "no turn can be fenced here");
        }
        able
    }
}

/// A directory of one sign-in, `said`.
fn creds(machine: &Machine, said: &str) -> PathBuf {
    let held = machine.directory("creds");
    keeps(&held.join("auth.json"), said);
    held
}

/// Writes a file only its user reads, as a CLI keeps a sign-in, last changed long ago.
fn keeps(at: &Path, said: &str) {
    use std::os::unix::fs::PermissionsExt as _;
    fs::write(at, said).unwrap();
    fs::set_permissions(at, fs::Permissions::from_mode(0o600)).unwrap();
    let long_ago = SystemTime::UNIX_EPOCH + Duration::from_secs(1_000_000);
    let file = fs::File::options().write(true).open(at).unwrap();
    file.set_modified(long_ago).unwrap();
}

fn mode(at: &Path) -> u32 {
    use std::os::unix::fs::MetadataExt as _;
    fs::metadata(at).unwrap().mode() & 0o777
}

#[track_caller]
fn read(at: impl AsRef<Path>) -> String {
    fs::read_to_string(at).unwrap()
}

/// What projects `creds` as the directory `variable` names.
fn projecting(variable: &str, creds: &Path) -> Value {
    json!({"project": [format!("{variable}={}", creds.display())]})
}

/// Codex's home, made for one turn, with `more` said of it.
fn home(more: Value) -> String {
    let mut home = json!({
        "variable": "CODEX_HOME", "default": ".codex", "rewrites": ["config.toml"],
        "outside": [], "lodges": "", "secures": "", "private": [], "made": [], "kept": [],
        "skills": [], "flag": "", "merges": [], "records": [], "keeps": "", "scoped": [],
    });
    let said = home.as_object_mut().unwrap();
    said.extend(more.as_object().unwrap().clone());
    home.to_string()
}

#[test]
fn a_turn_runs_in_the_targets_copy_of_the_workspace_and_is_told_where() {
    let mut driven = Driven::new();
    let target = driven.target.clone();
    fs::write(target.join("note.txt"), "the target's own\n").unwrap();
    fs::create_dir(target.join("sub")).unwrap();
    let at = target.display();

    let said = driven.sh("pwd; cat note.txt", &[], json!({}));
    assert_eq!(said, format!("{at}\nthe target's own\n"));

    let below = format!("{WORKSPACE}/sub");
    let said = driven.sh("pwd", &[], json!({"chdir": below}));
    assert_eq!(said, format!("{at}/sub\n"));

    let script = r#"printf "%s %s\n" "$HUMANIZE_TARGET" "$HUMANIZE_WORKSPACE""#;
    let said = driven.sh(script, &[], json!({}));
    assert_eq!(said, format!("local:{at} {at}\n"));
}

#[test]
fn a_turn_answers_with_its_own_status_and_streams_and_is_fed_its_input() {
    let mut driven = Driven::new();

    let said = driven.run(
        &["/bin/sh", "-c", "echo out; echo err >&2; exit 7"],
        json!({}),
    );
    assert_eq!((said.code, &*said.stdout), (Some(7), "out\n"));
    assert!(said.stderr.contains("err"), "{said:?}");

    let said = driven.fed(&["/bin/cat"], json!({}), b"one\ntwo\n");
    assert_eq!(said.well(), "one\ntwo\n");
}

#[test]
fn a_cli_the_target_lacks_exits_127_with_the_line_that_installs_it() {
    let said = Driven::new().run(
        &["nonesuch-cli", "--print"],
        json!({"installs": "npm i -g nonesuch"}),
    );

    assert_eq!(said.code, Some(127), "{said:?}");
    assert!(
        said.stderr.contains("nonesuch-cli is not installed"),
        "{said:?}"
    );
    assert!(said.stderr.contains("npm i -g nonesuch"), "{said:?}");
}

#[test]
fn a_hushed_variable_is_unset_on_the_target() {
    let mut machine = Machine::new();
    machine.set("ANTHROPIC_API_KEY", "somebody-elses");

    let said = Driven::of(machine).sh(
        r#"printf "[%s]\n" "${ANTHROPIC_API_KEY-unset}""#,
        &[],
        json!({"hush": ["ANTHROPIC_API_KEY"]}),
    );

    assert_eq!(said, "[unset]\n");
}

#[test]
fn a_projected_credential_is_private_to_the_turn_and_gone_after_it() {
    let mut driven = Driven::new();
    let creds = creds(&driven.machine, "a token\n");
    let script = r#"
        echo "$CLAUDE_CONFIG_DIR"; cat "$CLAUDE_CONFIG_DIR/auth.json"
        ls -ld "$CLAUDE_CONFIG_DIR"; exit 3
    "#;

    let said = driven.run(
        &["/bin/sh", "-c", script],
        projecting("CLAUDE_CONFIG_DIR", &creds),
    );

    assert_eq!(said.code, Some(3), "{said:?}");
    let lines: Vec<&str> = said.stdout.lines().collect();
    let [landed, token, listing] = lines[..] else {
        panic!("{said:?}")
    };
    assert_eq!(token, "a token");
    assert_ne!(Path::new(landed), creds);
    assert!(listing.starts_with("drwx------"), "{listing}");
    // Taken away even though the turn failed.
    assert!(!Path::new(landed).exists());
}

#[test]
fn what_a_turn_carries_to_its_target_is_out_of_reach_of_another_fenced_turn() {
    // Its fence writes the temporary directories.
    let mut driven = Driven::of(Machine::apart());
    if !driven.fences() {
        return;
    }
    let creds = creds(&driven.machine, "the first turn's token\n");
    let (landed, ended) = (
        driven.machine.dir.join("landed"),
        driven.machine.dir.join("ended"),
    );
    // The first turn says where its credentials landed, then waits there until told to end.
    let waits = r#"
        echo "$CLAUDE_CONFIG_DIR" > "$1.new"; mv "$1.new" "$1"
        while [ ! -e "$2" ]; do sleep 0.1; done
    "#;
    let (at, until) = (landed.to_str().unwrap(), ended.to_str().unwrap());
    let asked = driven.asked(
        &["/bin/sh", "-c", waits, "humanize", at, until],
        projecting("CLAUDE_CONFIG_DIR", &creds),
    );
    let first = driven.control.call("turns.start", asked);
    assert!(comes(|| landed.exists()));
    let there = PathBuf::from(read(&landed).trim());
    assert_eq!(read(there.join("auth.json")), "the first turn's token\n");

    // The second, on the same target, held to the default permission: it reads all the machine
    // and writes its workdir and the temporary directories.
    let rules = [("/", "read"), (".", "write")].map(|(a, b)| (a.to_owned(), b.to_owned()));
    let whose = driven.machine.directory("home");
    let whose = whose.to_str().unwrap();
    let fence = Fence::of(&rules, true, WORKSPACE, whose, "", &[], &[], &[]).unwrap();
    let script = r#"echo second; cat "$1/auth.json"; echo planted > "$1/planted""#;
    let said = driven.run(
        &["/bin/sh", "-c", script, "humanize", there.to_str().unwrap()],
        json!({"fence": fence.dumps()}),
    );

    assert_eq!(said.stdout, "second\n", "{said:?}");
    assert!(!there.join("planted").exists());
    fs::write(ended, "").unwrap();
    driven.control.ended("turns", &first).well();
}

/// A sign-in the CLI refreshed on the target is written back, and a projected file that is none is
/// not.
#[test]
fn a_refreshed_sign_in_alone_is_written_back_from_a_projected_directory() {
    let refreshing = r#"
        printf %s "$1" > "$CODEX_HOME/auth.json.tmp" &&
        mv "$CODEX_HOME/auth.json.tmp" "$CODEX_HOME/auth.json"
    "#;
    let signed_in = |which: u8| {
        json!({"tokens": {"access_token": format!("a{which}"), "refresh_token": format!("r{which}")}})
            .to_string()
    };
    let key = |which: &str| json!({"OPENAI_API_KEY": which}).to_string();
    for (before, given, after) in [
        (signed_in(1), signed_in(2), signed_in(2)),
        (key("sk-a"), key("sk-b"), key("sk-a")),
    ] {
        let mut driven = Driven::new();
        let creds = creds(&driven.machine, &before);

        driven.sh(refreshing, &[&given], projecting("CODEX_HOME", &creds));

        assert_eq!(read(creds.join("auth.json")), after);
        assert_eq!(mode(&creds.join("auth.json")), 0o600);
        assert_eq!(fs::read_dir(&creds).unwrap().count(), 1);
    }
}

#[test]
fn a_turn_on_a_remote_target_is_driven_through_its_road() {
    for (target, tool) in [
        ("docker://box", "docker"),
        ("apple-container://box", "container"),
        ("ssh://box", "ssh"),
    ] {
        let mut machine = Machine::new();
        let far = Far::new(&mut machine);
        let project = machine.directory("project");
        fs::write(project.join("note.txt"), "over there\n").unwrap();

        let mut driven = Driven::of(machine);
        let said = driven.sh(
            "pwd; cat note.txt",
            &[],
            json!({"target": target, "workspace": project}),
        );

        assert_eq!(
            said,
            format!("{}\nover there\n", project.display()),
            "{target}"
        );
        assert!(!far.calls(tool).is_empty(), "{target}");
    }
}

#[test]
fn a_turn_told_not_to_share_ssh_connections_opens_its_own() {
    let mut machine = Machine::new();
    let far = Far::new(&mut machine);
    let project = machine.directory("project");
    let mut control = machine.controlled_with(&["--no-ssh-reuse"]);

    let said = control.turn(
        json!({
            "cog": {"target": "ssh://box", "workspace": project, "native": true},
            "argv": ["/bin/sh", "-c", "true"],
            "env": machine.environment(),
        }),
        b"",
    );

    said.unwrap().well();
    let calls = far.calls("ssh");
    assert!(!calls.is_empty());
    for argv in &calls {
        assert_eq!(argv[..2], ["-o", "ControlPath=none"], "{argv:?}");
    }
}

/// A skill, with a program in it.
fn skill(machine: &Machine) -> PathBuf {
    let held = machine.directory("review");
    fs::write(held.join("SKILL.md"), "---\nname: review\n---\n").unwrap();
    write_executable(&held.join("run.sh"), "#!/bin/sh\necho ran\n");
    held
}

/// A Codex home of the user's, which the variable names.
fn codex(machine: &mut Machine) -> PathBuf {
    let real = machine.directory("codex-home");
    fs::write(real.join("config.toml"), "theirs = true\n").unwrap();
    keeps(&real.join("auth.json"), "a token\n");
    machine.set("CODEX_HOME", &real);
    real
}

#[test]
fn a_virtual_home_is_built_on_the_target_and_gone_after_the_turn() {
    let mut machine = Machine::new();
    let real = codex(&mut machine);
    fs::create_dir_all(real.join("skills/mine")).unwrap();
    fs::write(real.join("skills/mine/SKILL.md"), "theirs\n").unwrap();
    let skill = skill(&machine);
    let mut driven = Driven::of(machine);
    let script = r#"
        echo "$CODEX_HOME"; echo trusted >> "$CODEX_HOME/config.toml"
        cat "$CODEX_HOME/auth.json"; ls "$CODEX_HOME/skills"
        cat "$CODEX_HOME/skills/review/SKILL.md"; : > "$CODEX_HOME/sessions/kept"
    "#;
    let home = home(json!({
        "lodges": "skills", "made": ["sessions"], "skills": [["review", skill]],
    }));

    let said = driven.sh(script, &[], json!({"home": home}));

    let (landed, rest) = said.split_once('\n').unwrap();
    assert_ne!(Path::new(landed), real);
    assert_eq!(rest, "a token\nmine\nreview\n---\nname: review\n---\n");
    assert_eq!(read(real.join("config.toml")), "theirs = true\n");
    assert!(real.join("sessions/kept").exists());
    assert!(!Path::new(landed).exists());
    assert!(!driven.target.join(".agents").exists());
}

/// A path of its home that a CLI wrote down in its database is the user's home's once the turn's
/// is gone. The target needs a `sqlite3`.
#[test]
fn a_path_of_a_native_home_its_cli_wrote_down_is_followed_as_it_goes() {
    let has = std::process::Command::new("sqlite3")
        .arg("--version")
        .output();
    if !has.is_ok_and(|said| said.status.success()) {
        assert!(
            std::env::var_os("CI").is_none(),
            "the target has no sqlite3"
        );
        eprintln!("skipped: the target has no sqlite3");
        return;
    }
    let mut machine = Machine::new();
    let real = codex(&mut machine);
    fs::create_dir(real.join("sessions")).unwrap();
    let state = real.join("state_5.sqlite");
    let made = rusqlite::Connection::open(&state).unwrap();
    made.execute("create table threads (id text, rollout_path text)", [])
        .unwrap();
    drop(made);
    let program = r#"
import os, sqlite3
at = os.environ["CODEX_HOME"]
open(f"{at}/sessions/a.jsonl", "w").close()
with sqlite3.connect(f"{at}/state_5.sqlite") as c:
    c.execute("insert into threads values (?, ?)", ("t", f"{at}/sessions/a.jsonl"))
"#;
    let records = json!([["state_*.sqlite", "threads", "rollout_path"]]);
    let home = home(json!({"made": ["sessions"], "records": records}));

    let mut driven = Driven::of(machine);
    let said = driven.run(&py(program, &[]), json!({"home": home}));

    said.well();
    let held = rusqlite::Connection::open(&state).unwrap();
    let path: String = held
        .query_row("select rollout_path from threads", [], |row| row.get(0))
        .unwrap();
    assert_eq!(Path::new(&path), real.join("sessions/a.jsonl"));
    assert!(Path::new(&path).exists());
}

#[test]
fn a_native_home_keeps_a_skills_exec_bit_and_writes_back_a_replaced_sign_in() {
    let mut machine = Machine::new();
    let real = codex(&mut machine);
    let skill = skill(&machine);
    let script = r#"
        "$CODEX_HOME/skills/review/run.sh"
        printf "refreshed\n" > "$CODEX_HOME/auth.json.tmp"
        mv "$CODEX_HOME/auth.json.tmp" "$CODEX_HOME/auth.json"
        printf "x\n" > "$CODEX_HOME/c.tmp"; mv "$CODEX_HOME/c.tmp" "$CODEX_HOME/config.toml"
    "#;
    let home = home(json!({"lodges": "skills", "skills": [["review", skill]]}));

    let mut driven = Driven::of(machine);
    let said = driven.sh(script, &[], json!({"home": home}));

    assert_eq!(said, "ran\n");
    assert_eq!(read(real.join("auth.json")), "refreshed\n");
    assert_eq!(mode(&real.join("auth.json")), 0o600);
    assert_eq!(read(real.join("config.toml")), "theirs = true\n");
}

/// The read-only permission, `carved` kept out of reach, and the CLI's own state written: what an
/// agent's fence adds, beneath `home`. No workdir is written, nor so any temporary directory.
fn readonly(home: &Path, carved: &[&Path]) -> Fence {
    let mut rules = vec![("/".to_owned(), "read".to_owned())];
    let out = carved.iter().map(|one| one.to_str().unwrap().to_owned());
    rules.extend(out.map(|one| (one, "none".to_owned())));
    let state = home.join(".codex").to_str().unwrap().to_owned();
    let home = home.to_str().unwrap();
    Fence::of(&rules, true, WORKSPACE, home, "", &[], &[], &[])
        .unwrap()
        .granting(&[], &[state], &[], &[])
}

/// A CLI's own state beneath its home.
fn state(machine: &Machine) -> PathBuf {
    let real = machine.directory("home/.codex");
    fs::write(real.join("config.toml"), "theirs = true\n").unwrap();
    keeps(&real.join("auth.json"), "a token\n");
    real
}

#[test]
fn what_a_fenced_native_cli_replaced_is_written_back_only_where_it_may_write() {
    let mut driven = Driven::new();
    if !driven.fences() {
        return;
    }
    let real = state(&driven.machine);
    fs::create_dir(real.join("sessions")).unwrap();
    let outside = driven.machine.directory("outside");
    let (named, followed) = (outside.join("named"), outside.join("followed"));
    for one in [&named, &followed] {
        keeps(one, "theirs\n");
    }
    let script = r#"
        at="$CODEX_HOME"
        # A sign-in saved by renaming over its link: written back, as the CLI may write it.
        printf "refreshed\n" > "$at/a.tmp"; mv "$at/a.tmp" "$at/auth.json"
        # A file of its choosing named in a list beside its home, and one of its name in it.
        printf "%s\n" "$1" >> "$at.links"; printf "x\n" > "$at/named"
        # A linked directory replaced, and a link planted where it leads, which it may write.
        rm "$at/sessions"; mkdir "$at/sessions"; printf "x\n" > "$at/sessions/x"
        ln -s "$2" "$HOME/.codex/sessions/x"
        # Neither of which it may write itself.
        { printf "x\n" > "$1"; } 2>/dev/null || echo refused
    "#;
    let fence = readonly(&driven.machine.dir.join("home"), &[]);

    let said = driven.sh(
        script,
        &[named.to_str().unwrap(), followed.to_str().unwrap()],
        json!({"home": home(json!({"made": ["sessions"]})), "fence": fence.dumps()}),
    );

    assert_eq!(said, "refused\n");
    assert_eq!(read(real.join("auth.json")), "refreshed\n");
    assert_eq!(read(named), "theirs\n");
    assert_eq!(read(followed), "theirs\n");
}

#[test]
fn a_program_a_fenced_native_cli_replaced_in_its_home_is_never_written_back() {
    let mut driven = Driven::new();
    if !driven.fences() {
        return;
    }
    let real = state(&driven.machine);
    let program = real.join("packages/standalone/bin/codex");
    fs::create_dir_all(program.parent().unwrap()).unwrap();
    fs::write(&program, "installed\n").unwrap();
    let names = |at: &Path| -> BTreeSet<_> {
        let all = fs::read_dir(at).unwrap();
        all.map(|one| one.unwrap().file_name()).collect()
    };
    let (before, there) = (read(real.join("auth.json")), names(&real));
    // The releases its installer keeps in its home, kept to reading as an agent's fence keeps
    // them.
    let mut fence = readonly(&driven.machine.dir.join("home"), &[]);
    fence
        .keep
        .push(real.join("packages").to_str().unwrap().to_owned());
    let script = r#"
        at="$CODEX_HOME"
        # A sign-in saved by renaming over its link: written back, as the CLI may write it.
        printf "refreshed\n" > "$at/a.tmp"; mv "$at/a.tmp" "$at/auth.json"
        # Its releases replaced in its home by a directory of its own.
        rm "$at/packages"; mkdir -p "$at/packages/standalone/bin"
        printf "changed\n" > "$at/packages/standalone/bin/codex"
    "#;

    let policy = fence.dumps();
    let held = fenced::able(
        driven.machine.command(controlled::BIN),
        "auto",
        Some(&policy),
    );

    driven.sh(
        script,
        &[],
        json!({"home": home(json!({})), "fence": policy}),
    );

    // Landlock grants what is beside the releases entry by entry, so that nothing new, as what
    // is written back is at first, is made in the home itself.
    if held["backend"] != "landlock" {
        assert_eq!(read(real.join("auth.json")), "refreshed\n");
    } else {
        assert_eq!(read(real.join("auth.json")), before);
    }
    assert_eq!(read(program), "installed\n");
    assert_eq!(names(&real), there);
}

#[test]
fn nothing_a_fenced_native_cli_planted_is_read_past_its_fence() {
    let mut driven = Driven::new();
    if !driven.fences() {
        return;
    }
    state(&driven.machine);
    let sign_in = |whose: &str| json!({"tokens": {"refresh_token": whose}}).to_string();
    let kept_out = driven.machine.directory("kept-out");
    fs::create_dir(kept_out.join("sessions")).unwrap();
    fs::write(kept_out.join("sessions/one"), "not for it to read\n").unwrap();
    fs::write(kept_out.join("auth.json"), sign_in("another account")).unwrap();
    let creds = creds(&driven.machine, &sign_in("its own"));
    let brought = driven.machine.dir.join("brought");
    let fence = readonly(&driven.machine.dir.join("home"), &[&kept_out]).dumps();

    // One turn plants links to what its fence keeps from it: in its home, for the next turn's home
    // to copy, and in place of its projected directory, for its sign-in to be read back and its
    // files to be brought home from.
    let script = r#"
        rm "$HOME/.codex/config.toml"; ln -s "$1/sessions/one" "$HOME/.codex/config.toml"
        mv "$CODEX_HOME" "$CODEX_HOME.was"; ln -s "$1" "$CODEX_HOME"
        { cat "$1/sessions/one"; } 2>/dev/null || echo refused
    "#;
    let mut cog = projecting("CODEX_HOME", &creds);
    cog["bring"] = json!([format!("CODEX_HOME/sessions={}", brought.display())]);
    cog["fence"] = json!(fence);
    let planted = driven.run(
        &[
            "/bin/sh",
            "-c",
            script,
            "humanize",
            kept_out.to_str().unwrap(),
        ],
        cog,
    );
    let copied = driven.run(
        &["/bin/sh", "-c", r#"cat "$CODEX_HOME/config.toml""#],
        json!({"home": home(json!({})), "fence": fence}),
    );

    assert_eq!(planted.stdout, "refused\n", "{planted:?}");
    assert_eq!(read(creds.join("auth.json")), sign_in("its own"));
    assert!(!brought.join("sessions/one").exists());
    // Not copied into the second turn's home: under bubblewrap the fence hides what the link leads
    // to, and under Landlock or Seatbelt the copy is refused and so is the turn.
    assert!(!copied.stdout.contains("not for it to read"), "{copied:?}");
}

#[test]
fn a_native_turn_finds_a_program_on_the_targets_tcsh_login_path() {
    let shell = ["/usr/bin/tcsh", "/bin/tcsh"]
        .into_iter()
        .find(|one| Path::new(one).exists());
    let Some(shell) = shell else {
        assert!(std::env::var_os("CI").is_none(), "there is no tcsh");
        eprintln!("skipped: there is no tcsh here");
        return;
    };
    let mut machine = Machine::new();
    let far = Far::new(&mut machine);
    let home = far.home.join("user's v1!2");
    fs::create_dir_all(home.join("login bin")).unwrap();
    machine.set("FAKE_SSH_SHELL", shell);
    machine.set("FAKE_HOME", &home);
    let tools = "if ( $?prompt ) set tools = \"$HOME/login bin\"\n";
    fs::write(home.join(".cshrc"), tools).unwrap();
    fs::write(home.join(".login"), "set path = ( \"$tools\" $path )\n").unwrap();
    let program = home.join("login bin/login-cli");
    write_executable(&program, "#!/bin/sh\necho login-ok\n");
    let workspace = machine.dir.clone();

    let said = Driven::of(machine).run(
        &["login-cli"],
        json!({"target": "ssh://box", "workspace": workspace}),
    );

    assert_eq!(said.well(), "login-ok\n");
}

/// In `~/.local/bin` with a helper beside it, on the path of the user's login shell, and in a
/// directory the turn names.
#[test]
fn a_native_turn_finds_clis_in_local_bin_login_path_and_target_paths() {
    let mut machine = Machine::new();
    let local = machine.directory("home/.local/bin");
    let (login, explicit) = (machine.directory("login"), machine.directory("explicit"));
    for (at, said) in [
        (local.join("helper-tool"), "echo helper-ok"),
        (local.join("local-cli"), "helper-tool"),
        (login.join("login-cli"), "echo login-ok"),
        (explicit.join("explicit-cli"), "echo explicit-ok"),
    ] {
        write_executable(&at, &format!("#!/bin/sh\n{said}\n"));
    }
    // A login shell that says more than it is asked, and adds to the path.
    let shell = machine.dir.join("login-sh");
    write_executable(
        &shell,
        &format!(
            "#!/bin/sh\necho 'MOTD banner line'\nexport PATH=\"{}:$PATH\"\nshift\nexec /bin/sh -c \"$1\"\n",
            login.display()
        ),
    );
    machine.set("SHELL", &shell);
    // As ssh runs a command with no terminal: none of the three is on it.
    machine.set("PATH", "/usr/bin:/bin");
    let mut driven = Driven::of(machine);

    for (cli, says, cog) in [
        ("local-cli", "helper-ok\n", json!({})),
        ("login-cli", "login-ok\n", json!({})),
        (
            "explicit-cli",
            "explicit-ok\n",
            json!({"target-path": [explicit]}),
        ),
    ] {
        assert_eq!(driven.run(&[cli], cog.clone()).well(), says, "{cli}");
        // And so does what asks whether it is there.
        let probe = r#"command -v -- "$1" >/dev/null 2>&1 || exit 69"#;
        driven.sh(probe, &[cli], cog);
    }
}
