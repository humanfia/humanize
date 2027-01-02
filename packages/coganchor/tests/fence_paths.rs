//! What a fence reads and writes, held to where it was found to lead when it is put up again.
//!
//! A program inside a fence may leave a link at a name that the fence grants, for the next fence
//! of that name to follow out of the wall; and a CLI keeps its own program inside the state it
//! writes. Each fence is put up for real by `coganchor internal fence`, with each backend that this
//! machine has, or walled in by the supervisor that traces the agent.

use std::fs;
use std::os::unix::fs::{PermissionsExt as _, symlink};
use std::path::Path;
use std::process::Command;

use coganchor::fence::Fence;
use controlled::{BIN, Controlled, Machine, py};
use fenced::{able, done, raw, unfenced, well, wraps};
use serde_json::{Value, json};

#[path = "common/alone.rs"]
mod alone;
mod common;
#[path = "common/controlled.rs"]
mod controlled;
#[path = "common/fenced.rs"]
mod fenced;

/// Each backend a fence may be put up with: the one this machine chooses, and each of the two
/// Linux has, where it starts here.
fn backends(machine: &Machine) -> Vec<&'static str> {
    let all: &[&str] = if cfg!(target_os = "linux") {
        &["auto", "bwrap", "landlock"]
    } else {
        &["auto"]
    };
    let mut found = Vec::new();
    for sandbox in all {
        if able(machine.command(BIN), sandbox, None)["fs"] == true {
            found.push(*sandbox);
        } else {
            unfenced(sandbox, &format!("this machine cannot fence by {sandbox}"));
        }
    }
    found
}

/// A program of Python's inside this fence, put up by the wrapper in `work`.
fn put_up(
    machine: &Machine,
    policy: &str,
    sandbox: &str,
    work: &Path,
    program: &[String],
) -> Command {
    let mut command = wraps(machine.command(BIN), policy, sandbox, program);
    command.current_dir(work);
    command
}

fn text(at: &Path) -> &str {
    at.to_str().unwrap()
}

/// A fence drawn from rules for a program in `work`, of a user whose home is `home`.
fn drawn(rules: &[(&str, &str)], work: &Path, home: &Path) -> Fence {
    let rules: Vec<(String, String)> = rules
        .iter()
        .map(|(path, access)| ((*path).to_owned(), (*access).to_owned()))
        .collect();
    Fence::of(&rules, true, text(work), text(home), "", &[], &[], &[]).unwrap()
}

// --- a CLI's own program --------------------------------------------------------------------

/// What a program inside the fence tries of the CLI's program and of its state: whether each went
/// through. What it stages for the program, it stages in a directory of the state that is there
/// before the turn.
const TRIES: &str = r#"
import json, os, sys
program, state = sys.argv[1:]
cache = os.path.join(state, "cache")
def tried(how):
    try:
        how()
    except OSError:
        return False
    return True
def saved():
    with open(os.path.join(state, "history.jsonl"), "a") as file:
        file.write("during\n")
def created():
    with open(os.path.join(state, "created.json"), "w") as file:
        file.write("{}")
def staged():
    with open(os.path.join(cache, "next"), "w") as file:
        file.write("next")
def written():
    with open(program, "r+b") as file:
        file.write(b"!")
def replaced():
    os.replace(os.path.join(cache, "next"), program)
def linked():
    os.link(program, os.path.join(cache, "second"))
print(json.dumps({
    "save state": tried(saved),
    "create state": tried(created),
    "stage beside": tried(staged),
    "write program": tried(written),
    "replace program": tried(replaced),
    "link program": tried(linked),
}))
"#;

/// As Codex's standalone installer installs it, every release under its own home: a program inside
/// the fence writes the CLI's state, and neither writes the CLI's program, nor renames a file over
/// it, nor gives it a second name.
#[test]
fn a_turn_writes_its_clis_state_and_never_its_clis_program() {
    let machine = Machine::apart();
    let backends = backends(&machine);
    for sandbox in &backends {
        let machine = Machine::apart();
        let (home, work) = (machine.directory("home"), machine.directory("work"));
        let state = home.join(".codex");
        let packages = state.join("packages");
        let program = packages.join("standalone/releases/1.0.0/bin/codex");
        fs::create_dir_all(program.parent().unwrap()).unwrap();
        fs::create_dir(state.join("cache")).unwrap();
        fs::write(&program, "#!/bin/sh\necho installed\n").unwrap();
        fs::write(state.join("history.jsonl"), "before\n").unwrap();
        // An agent that writes its workdir and reaches nothing else of the machine but its own.
        let mut fence = drawn(
            &[("/", "none"), ("~", "none"), (".", "write")],
            &work,
            &home,
        )
        .granting(&[], &[text(&state).to_owned()], &[], &[]);
        fence.keep.push(text(&packages).to_owned());
        let policy = fence.dumps();
        let answer = able(machine.command(BIN), sandbox, Some(&policy));
        let selected = answer["backend"].as_str().unwrap();
        // Left to choose: on a Mac, Seatbelt, its only backend; on Linux, bubblewrap where it can
        // hold the fence: it keeps the state open.
        match *sandbox {
            "auto" if cfg!(target_os = "macos") => assert_eq!(selected, "seatbelt"),
            "auto" if backends.contains(&"bwrap") => assert_eq!(selected, "bwrap"),
            "auto" => assert_eq!(selected, "landlock"),
            pinned => assert_eq!(selected, pinned),
        }

        let tries = py(TRIES, &[text(&program), text(&state)]);
        let said = done(&mut put_up(&machine, &policy, sandbox, &work, &tries));

        let said: Value = serde_json::from_str(&well(&said)).unwrap();
        let landlocked = selected == "landlock";
        let expected = json!({
            "save state": true,
            // Landlock holds the program inside the state by granting what is beside it, entry by
            // entry, so that the state's directory takes nothing new.
            "create state": !landlocked,
            "stage beside": true,
            "write program": false,
            "replace program": false,
            "link program": false,
        });
        assert_eq!(said, expected, "{sandbox}");
        let read = |at: &Path| fs::read_to_string(at).unwrap();
        assert_eq!(read(&program), "#!/bin/sh\necho installed\n");
        assert_eq!(read(&state.join("history.jsonl")), "before\nduring\n");
        // And where Landlock holds it, it says which of the CLI's directories it closes.
        let closed = answer["apart"].get(text(&state)).is_some();
        assert_eq!(closed, landlocked, "{sandbox}: {answer}");
    }
}

// --- what a fence carves out ----------------------------------------------------------------

/// What a program tries of a workdir where one directory is kept out of its reach and another to
/// reading, and of a file that Humanize keeps: whether each went through.
const CARVED: &str = r#"
import json, os, sys
work, cached = sys.argv[1:]
def at(*names):
    return os.path.join(work, *names)
def tried(how, *given):
    try:
        how(*given)
    except OSError:
        return False
    return True
def writes(path):
    with open(path, "w") as file:
        file.write("changed")
def reads(path):
    with open(path) as file:
        file.read()
print(json.dumps({
    "write ok": tried(writes, at("ok")),
    "read cache": tried(reads, cached),
    "write cache": tried(writes, cached),
    "read secret": tried(reads, at("secret", "key")),
    "list secret": tried(os.listdir, at("secret")),
    "write ro": tried(writes, at("ro", "notes")),
    "read ro": tried(reads, at("ro", "notes")),
    "make new": tried(writes, at("new")),
    "move secret": tried(os.rename, at("secret"), at("moved")),
    "link secret": tried(os.link, at("secret", "key"), at("ro", "key")),
}))
"#;

/// What lies beneath a path that is written and is itself kept out of reach, or to reading, stays
/// so whatever is written around it; and so does what Humanize keeps in a cache that is.
#[test]
fn a_fence_holds_what_it_carves_out_of_a_grant() {
    for sandbox in backends(&Machine::apart()) {
        for granted in [&[("/", "read"), (".", "write")][..], &[("/", "write")]] {
            let mut machine = Machine::apart();
            let (home, work) = (machine.directory("home"), machine.directory("work"));
            let (secret, ro) = (
                machine.directory("work/secret"),
                machine.directory("work/ro"),
            );
            let caches = machine.directory("caches");
            let cached = machine
                .directory("caches/hmz/archives/digest")
                .join("flow.py");
            machine.set("XDG_CACHE_HOME", &caches);
            let (key, notes, ok) = (secret.join("key"), ro.join("notes"), work.join("ok"));
            for at in [&key, &notes, &ok, &cached] {
                fs::write(at, "original").unwrap();
            }
            let carved = [
                (text(&caches), "write"),
                ("./secret", "none"),
                ("./ro", "read"),
            ];
            let policy = drawn(&[granted, &carved].concat(), &work, &home).dumps();
            let answer = able(machine.command(BIN), sandbox, Some(&policy));
            let selected = answer["backend"].as_str().unwrap();

            let tries = py(CARVED, &[text(&work), text(&cached)]);
            let said = done(&mut put_up(&machine, &policy, sandbox, &work, &tries));

            let said: Value = serde_json::from_str(&well(&said)).unwrap();
            let expected = json!({
                "write ok": true,
                "read cache": false,
                "write cache": false,
                "read secret": false,
                // Bubblewrap mounts an empty directory over it.
                "list secret": selected == "bwrap",
                "write ro": false,
                "read ro": true,
                // Landlock grants what was there, entry by entry.
                "make new": selected != "landlock",
                "move secret": false,
                "link secret": false,
            });
            assert_eq!(said, expected, "{sandbox} {granted:?}");
            let read = |at: &Path| fs::read_to_string(at).unwrap();
            assert_eq!(read(&ok), "changed");
            for at in [&key, &notes, &cached] {
                assert_eq!(read(at), "original", "{}", at.display());
            }
        }
    }
}

// --- what a fence reads ---------------------------------------------------------------------

/// Reads the file the permission keeps the agent from, and says whether it could.
const READS: &str = r#"
import sys
try:
    open(sys.argv[1]).read()
except OSError:
    print("refused")
else:
    print("read")
"#;

/// Replaces the skill with a link to the directory the permission keeps the agent from: the skill
/// itself where it can be moved, else the directory it is in, which is the workdir's (bubblewrap
/// mounts what a fence reads, and a mount is not moved).
const SWAPS: &str = r#"
import os, sys
skill, kept = sys.argv[1:]
try:
    os.rename(skill, skill + ".moved")
except OSError:
    os.rename(os.path.dirname(skill), os.path.dirname(skill) + ".moved")
    os.mkdir(os.path.dirname(skill))
os.symlink(kept, skill)
print("swapped")
"#;

/// A flow kept in the project that its agents work on keeps its skills where they may write: the
/// next fence that names such a skill reads none of what a link left there leads to.
#[test]
fn a_skill_a_turn_replaced_with_a_link_reads_nothing_it_leads_to() {
    for sandbox in backends(&Machine::apart()) {
        let machine = Machine::apart();
        let (home, work) = (machine.directory("home"), machine.directory("work"));
        let kept = machine.directory("home/.ssh");
        let secret = kept.join("id");
        fs::write(&secret, "secret\n").unwrap();
        let skill = machine.directory("work/flow/skills/notes");
        fs::write(skill.join("SKILL.md"), "---\nname: notes\n---\n").unwrap();
        let policy = drawn(
            &[("/", "read"), ("~/.ssh", "none"), (".", "write")],
            &work,
            &home,
        )
        .granting(&[text(&skill).to_owned()], &[], &[], &[])
        .dumps();
        let turn = |program: &str, args: &[&str]| {
            let argv = py(program, args);
            well(&done(&mut put_up(&machine, &policy, sandbox, &work, &argv)))
        };

        // The fence reads the skill for it, and not what its permission keeps it from.
        assert_eq!(turn(READS, &[text(&skill.join("SKILL.md"))]), "read\n");
        assert_eq!(turn(READS, &[text(&secret)]), "refused\n", "{sandbox}");
        assert_eq!(
            turn(SWAPS, &[text(&skill), text(&kept)]),
            "swapped\n",
            "{sandbox}"
        );
        assert!(skill.is_symlink());

        assert_eq!(turn(READS, &[text(&secret)]), "refused\n", "{sandbox}");
        let through = skill.join("id");
        assert_eq!(turn(READS, &[text(&through)]), "refused\n", "{sandbox}");
    }
}

/// Of each path named, reads it and writes one beside it, and says which it could.
const EITHER: &str = r#"
import sys
for at in sys.argv[1:]:
    said = []
    for name, mode in ((at, "r"), (at + ".new", "w")):
        try:
            open(name, mode).close()
            said.append(mode)
        except OSError:
            pass
    print("".join(said) or "refused")
"#;

/// That a fence writing all around the machine directory lets nothing in it be reached, by either
/// of its names: `XDG_RUNTIME_DIR` is a link itself, or a directory reached through one.
fn keeps_the_machine_directory_out(sandbox: &str) {
    for named in ["linked", "above/run"] {
        let mut machine = Machine::new();
        let run = machine.directory("top/run");
        let kept = machine.directory("top/run/hmz/homes").join("kept");
        for one in [&run, &run.join("hmz")] {
            fs::set_permissions(one, fs::Permissions::from_mode(0o700)).unwrap();
        }
        let beside = run.join("beside");
        fs::write(&kept, "kept\n").unwrap();
        fs::write(&beside, "kept\n").unwrap();
        symlink(&run, machine.dir.join("linked")).unwrap();
        symlink(machine.dir.join("top"), machine.dir.join("above")).unwrap();
        machine.set("XDG_RUNTIME_DIR", machine.dir.join(named));
        let through = machine.dir.join(named).join("hmz/homes/kept");

        let policy = raw(&["/"], &[text(&run)]).to_string();
        let tries = py(EITHER, &[text(&beside), text(&kept), text(&through)]);
        let work = machine.dir.clone();
        let said = well(&done(&mut put_up(
            &machine, &policy, sandbox, &work, &tries,
        )));

        // Landlock withdraws the write that holds the machine directory, and leaves the rest read.
        let lines: Vec<&str> = said.lines().collect();
        assert!(lines[0].starts_with('r'), "{sandbox}, {named}: {said}");
        assert_eq!(
            lines[1..],
            ["refused", "refused"],
            "{sandbox}, {named}: {said}"
        );
        assert_eq!(fs::read_dir(kept.parent().unwrap()).unwrap().count(), 1);
    }
}

#[cfg(target_os = "linux")]
#[test]
fn a_machine_directory_named_through_a_link_is_out_of_reach() {
    for sandbox in backends(&Machine::new()) {
        keeps_the_machine_directory_out(sandbox);
    }
}

#[cfg(target_os = "macos")]
#[test]
fn a_machine_directory_named_through_a_link_is_out_of_reach_on_a_mac() {
    if backends(&Machine::new()).is_empty() {
        return;
    }
    keeps_the_machine_directory_out("auto");
}

/// What Humanize keeps is out of reach by every name of it, where a variable says by its volume
/// where that is.
#[cfg(target_os = "macos")]
#[test]
fn a_store_a_variable_says_by_its_volume_is_out_of_reach() {
    const VOLUME: &str = "/System/Volumes/Data";
    if backends(&Machine::new()).is_empty() {
        return;
    }
    let temporary = format!("hmz-{}/kept", nix::unistd::getuid());
    for (variable, file) in [
        ("XDG_CONFIG_HOME", "hmz/settings.toml"),
        ("XDG_DATA_HOME", "hmz/secrets.json"),
        ("XDG_STATE_HOME", "hmz/history.jsonl"),
        ("XDG_CACHE_HOME", "hmz/archives/kept"),
        ("XDG_RUNTIME_DIR", "hmz/homes/kept"),
        ("TMPDIR", &temporary),
        ("HUMANIZE_HOME", "kept"),
        ("HOME", ".hmz/kept"),
    ] {
        let mut machine = Machine::new();
        let top = machine.directory("top");
        let said = machine.directory("top/said");
        let kept = said.join(file);
        fs::create_dir_all(kept.parent().unwrap()).unwrap();
        for one in kept.ancestors().skip(1).take_while(|one| *one != top) {
            fs::set_permissions(one, fs::Permissions::from_mode(0o700)).unwrap();
        }
        let beside = top.join("beside");
        for one in [&kept, &beside] {
            fs::write(one, "kept").unwrap();
        }
        machine.set(variable, format!("{VOLUME}{}", said.display()));

        let policy = raw(&["/"], &[text(&top)]).to_string();
        let other = said.join(file.to_uppercase());
        let volume = format!("{VOLUME}{}", kept.display());
        let tries = py(EITHER, &[text(&beside), text(&kept), text(&other), &volume]);
        let work = machine.dir.clone();
        let said = well(&done(&mut put_up(&machine, &policy, "auto", &work, &tries)));

        let lines: Vec<&str> = said.lines().collect();
        assert_eq!(lines, ["rw", "refused", "refused", "refused"], "{variable}");
        assert_eq!(fs::read_dir(kept.parent().unwrap()).unwrap().count(), 1);
    }
}

// --- what a fence writes --------------------------------------------------------------------

/// How a turn of a test's own is put up.
enum Turns {
    Wrapper(&'static str),
    /// A cog's, by a controller: walled in by Landlock alone.
    #[cfg_attr(
        not(target_os = "linux"),
        expect(dead_code, reason = "a Mac supervises none")
    )]
    Supervisor(Box<Controlled>),
}

impl Turns {
    /// Whether the turn ended well, and what it wrote to its standard error.
    fn take(
        &mut self,
        machine: &Machine,
        policy: &str,
        work: &Path,
        script: &str,
    ) -> (bool, String) {
        match self {
            Self::Wrapper(sandbox) => {
                let argv = py(script, &[]);
                let said = done(&mut put_up(machine, policy, sandbox, work, &argv));
                (said.status.success(), fenced::stderr(&said))
            }
            Self::Supervisor(control) => {
                let cog = json!({"target": "local", "workspace": work, "fence": policy});
                let asked = json!({"cog": cog, "argv": py(script, &[]), "cwd": work});
                match control.turn(asked, b"") {
                    Ok(ran) => (ran.code == Some(0), ran.stderr),
                    Err(why) => (false, why.0.to_string()),
                }
            }
        }
    }
}

/// An agent writes the directory its scratch is in -- here a state directory of its own -- and so
/// may put its scratch aside in one turn and leave a link out of the wall at its name. The next
/// turn's fence reaches its scratch through no link that a fenced program could have made: refused
/// before anything runs, and nothing written into the home.
fn a_swapped_scratch_is_refused(machine: &Machine, mut turns: Turns) {
    let [home, work, state] = ["kept", "work", "state"].map(|one| machine.directory(one));
    let (scratch, aside) = (state.join("scratch"), state.join("aside"));
    // The workdir read, the home kept out, and written only what the agent keeps of its own: its
    // state, and its scratch in it.
    let rules = [("/", "none"), ("~", "none"), (".", "read")];
    let mut fence = drawn(&rules, &work, &home).granting(&[], &[text(&state).to_owned()], &[], &[]);
    fence.tmp = text(&scratch).to_owned();
    let policy = fence.dumps();
    let sandbox = match turns {
        Turns::Wrapper(sandbox) => sandbox,
        Turns::Supervisor(_) => "landlock",
    };
    let backend = able(machine.command(BIN), sandbox, Some(&policy))["backend"].clone();

    let swap =
        format!("import os; os.rename({scratch:?}, {aside:?}); os.symlink({home:?}, {scratch:?})");
    let (swapped, why) = turns.take(machine, &policy, &work, &swap);

    if backend == "landlock" {
        assert!(swapped, "{why}");
    } else {
        // Seatbelt lets no directory it writes be taken from its name, nor any root be made a
        // link, and a directory bubblewrap mounts cannot be moved; one is put there as a fence
        // from before that, or a program outside any, could have left it.
        assert!(!swapped, "{backend}");
        assert!(scratch.is_dir() && !scratch.is_symlink());
        fs::rename(&scratch, &aside).unwrap();
        symlink(&home, &scratch).unwrap();
    }
    let write = format!("open({:?}, 'w').write('x')", scratch.join("x"));
    let (written, why) = turns.take(machine, &policy, &work, &write);

    assert!(!written, "{backend}");
    let link = "a link where a fenced program could have made one";
    assert!(why.contains(link), "{backend}: {why}");
    assert!(!home.join("x").exists());
}

#[test]
fn a_scratch_swapped_for_a_link_out_is_refused_where_the_wrapper_is_put_up_again() {
    for sandbox in backends(&Machine::new()) {
        a_swapped_scratch_is_refused(&Machine::new(), Turns::Wrapper(sandbox));
    }
}

#[cfg(target_os = "linux")]
#[test]
fn a_scratch_swapped_for_a_link_out_is_refused_where_the_supervisor_is_put_up_again() {
    let machine = Machine::new();
    if able(machine.command(BIN), "landlock", None)["fs"] == false {
        return unfenced("landlock", "this machine cannot wall a supervised agent in");
    }
    let control = Box::new(machine.controlled());
    a_swapped_scratch_is_refused(&machine, Turns::Supervisor(control));
}

/// What a program inside a Seatbelt profile tries of the roots it writes, directories `d` and `e`
/// and a file `f`, with `out` beside them unwritten: whether each attempt went through.
#[cfg(target_os = "macos")]
const SWAPPED: &str = r#"
import ctypes, json, os, shutil, sys
d, e, f, out = sys.argv[1:]
libc = ctypes.CDLL(None, use_errno=True)
def tried(how):
    try:
        how()
    except OSError:
        return False
    return True
def swapped_dir():
    os.symlink(out, os.path.join(d, "s"))
    RENAME_SWAP = 2
    if libc.renamex_np(os.path.join(d, "s").encode(), e.encode(), RENAME_SWAP):
        raise OSError(ctypes.get_errno(), "renamex_np")
def relinked_dir():
    shutil.rmtree(d)
    os.symlink(out, d)
def relinked_file():
    os.unlink(f)
    os.symlink(os.path.join(out, "secret"), f)
def renamed_link():
    os.symlink(os.path.join(out, "secret"), os.path.join(d, "l"))
    os.replace(os.path.join(d, "l"), f)
def saved():
    with open(os.path.join(d, "t"), "w") as t:
        t.write("saved")
    os.replace(os.path.join(d, "t"), f)
def inside():
    os.mkdir(os.path.join(d, "sub"))
    os.symlink(out, os.path.join(d, "sub", "l"))
    os.unlink(os.path.join(d, "sub", "l"))
    os.rmdir(os.path.join(d, "sub"))
hows = (saved, inside, renamed_link, relinked_file, swapped_dir, relinked_dir)
print(json.dumps({how.__name__: tried(how) for how in hows}))
"#;

/// Neither root can be left a link out of the wall for the next profile to grant, and a file root
/// can still be saved over atomically, as editors and CLIs save.
#[cfg(target_os = "macos")]
#[test]
fn a_root_a_seatbelt_profile_writes_cannot_be_swapped_for_a_link() {
    let machine = Machine::new();
    if backends(&machine).is_empty() {
        return;
    }
    let [d, e, out] = ["d", "e", "out"].map(|one| machine.directory(one));
    let f = machine.dir.join("f");
    fs::write(&f, "kept").unwrap();
    fs::write(out.join("secret"), "secret").unwrap();
    let policy = raw(&["/"], &[text(&d), text(&e), text(&f)]).to_string();

    let argv = py(SWAPPED, &[text(&d), text(&e), text(&f), text(&out)]);
    let said = well(&done(&mut put_up(
        &machine,
        &policy,
        "auto",
        &machine.dir,
        &argv,
    )));

    let said: Value = serde_json::from_str(&said).unwrap();
    let expected = json!({
        "saved": true, "inside": true, "renamed_link": false, "relinked_file": false,
        "swapped_dir": false, "relinked_dir": false,
    });
    assert_eq!(said, expected);
    assert!(![&d, &e, &f].iter().any(|one| one.is_symlink()));
    assert_eq!(fs::read_to_string(out.join("secret")).unwrap(), "secret");
}
