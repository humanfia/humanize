//! Virtual homes of the controller's turns, as `protocol/coganchor/` states them: beside a fence,
//! with the keys `own`, `copies`, `scoped` and `files`, and kept between turns. Each drives a
//! controller as a client does.

use std::fs;
use std::os::unix::fs::{MetadataExt as _, PermissionsExt as _, symlink};
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime};

use rand::rngs::StdRng;
use rand::{RngExt as _, SeedableRng as _};
use serde_json::{Value, json};

#[path = "common/alone.rs"]
mod alone;
#[path = "common/session.rs"]
mod session;

use session::{Client, Machine, Said, b64, fences, home, tree, waits};

/// Runs one turn with `keys` of a home, and `more` params, to its end.
fn homed(machine: &Machine, script: &str, keys: Value, more: Value) -> Said {
    let mut more = more;
    more["home"] = home(keys);
    machine.client().ran(machine, script, more)
}

/// Asserts that nothing built for a turn is left.
fn nothing_left(machine: &Machine) {
    let left = || tree(&machine.homes());
    assert!(
        waits(Duration::from_secs(5), || left().is_empty()),
        "{:?}",
        left()
    );
}

/// Makes `at` as old as `seconds` ago.
fn aged(at: &Path, seconds: u64) {
    let when = SystemTime::now() - Duration::from_secs(seconds);
    fs::File::open(at).unwrap().set_modified(when).unwrap();
}

// ---------------------------------------------------------------------------
// A home beside a fence
// ---------------------------------------------------------------------------

/// Without a fence a plain turn has its home too, which goes with it.
#[test]
fn a_plain_turn_has_a_home() {
    let machine = Machine::new();
    machine.has("a.json", "the user's");
    let said = homed(
        &machine,
        "echo \"$CLI\"; cat \"$CLI/a.json\"; echo x > \"$CLI/new\"",
        json!({}),
        json!({}),
    );
    assert_eq!(said.code(), 0, "{said:?}");
    let text = said.text();
    let (at, read) = text.split_once('\n').unwrap();
    assert!(Path::new(at).starts_with(machine.homes()), "{at}");
    assert_eq!(read, "the user's");
    nothing_left(&machine);
    assert_eq!(tree(&machine.cli()).len(), 1);
}

/// A flag that names the home comes right after the program's name.
#[test]
fn a_flag_moves_the_home_of_a_plain_turn() {
    let machine = Machine::new();
    machine.has("a.json", "a");
    let mut keys = home(json!({"flag": "--home-dir"}));
    keys["variable"] = "".into();
    let mut client = machine.client();
    let turn = client.ok(
        "turns.start",
        json!({"argv": ["/bin/echo", "said"], "cwd": machine.root, "env": machine.env(),
               "home": keys}),
    );
    let said = client.ended(&turn["sub"]);
    let text = said.text();
    let words: Vec<&str> = text.split_whitespace().collect();
    assert_eq!(words.len(), 2, "{said:?}");
    assert!(words[0].starts_with("--home-dir="), "{said:?}");
    assert!(words[0].contains("hmz/homes/hmz."), "{said:?}");
    assert_eq!(words[1], "said");
    nothing_left(&machine);
}

/// The home is built, and the fence lets the program read and write it.
#[test]
fn a_home_is_read_and_written_inside_the_fence() {
    if !fences() {
        return;
    }
    let machine = Machine::new();
    machine.has("a.json", "a");
    let secret = machine.root.join("secret");
    fs::write(&secret, "secret").unwrap();
    let said = homed(
        &machine,
        "echo x > \"$CLI/new\" && cat \"$CLI/new\" \"$CLI/a.json\"; ls \"$CLI\"; echo \"$CLI\"; \
         cat \"$SECRET\"; echo y > \"$HOME/.cli/no\"",
        json!({}),
        json!({
            "fence": machine.fence(&[], &[&secret]),
            "env": {"HOME": machine.user, "PATH": "/usr/bin:/bin", "SECRET": secret},
        }),
    );
    let text = said.text();
    assert!(text.starts_with("x\na"), "{said:?}");
    assert!(
        !text.contains("secret\n") && !text.ends_with("secret"),
        "{said:?}"
    );
    let at = PathBuf::from(text.lines().last().unwrap());
    assert!(at.starts_with(machine.homes()), "{at:?}");
    assert!(!machine.cli().join("no").exists());
    nothing_left(&machine);
}

/// No other fence lets a program see the home of a turn.
#[test]
fn the_home_of_another_turn_is_out_of_reach() {
    if !fences() {
        return;
    }
    let machine = Machine::new();
    machine.has("a.json", "a");
    let mut client = machine.client();
    let more = json!({"home": home(json!({})), "fence": machine.fence(&[], &[])});
    let first = client.turn(
        &machine,
        "echo mine > \"$CLI/own\"; echo \"at $CLI.\"; read x",
        more.clone(),
    );
    client.wrote(&first["sub"], ".\n");
    let said = session::output(&client.heard, &first["sub"]);
    let at = said.trim().trim_start_matches("at ").trim_end_matches('.');
    assert!(Path::new(at).is_dir());
    let other = client.ran(
        &machine,
        &format!("ls '{at}'; ls \"$CLI\"; cat '{at}/own'; echo z > '{at}/z'"),
        more,
    );
    assert_eq!(other.text(), "a.json\n", "{other:?}");
    assert!(!Path::new(at).join("z").exists());
    client.ok(
        "turns.stdin",
        json!({"turn": first["turn"], "data": b64("go\n"), "eof": true}),
    );
    client.ended(&first["sub"]);
}

/// A home is said once, beside `cog` or in it.
#[test]
fn a_home_beside_a_cog_is_refused() {
    let machine = Machine::new();
    let more =
        json!({"cog": {"target": "local", "workspace": machine.root}, "home": home(json!({}))});
    let refused = machine
        .client()
        .refused("turns.start", session::turn(&machine, "true", more));
    assert_eq!(refused.0, -32602, "{refused:?}");
}

/// A supervised turn takes a home and a fence together.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn a_supervised_turn_has_a_home_inside_its_fence() {
    if !fences() {
        return;
    }
    let machine = Machine::new();
    machine.has("a.json", "a");
    let work = machine.root.join("work");
    let shadow = machine.root.join("shadow");
    let secret = machine.root.join("secret");
    fs::create_dir(&work).unwrap();
    fs::write(work.join("f"), "of the work\n").unwrap();
    fs::write(&secret, "secret").unwrap();
    let mut cog = json!({
        "target": "local", "harness": "local", "workspace": work, "shadow": shadow,
        "home": home(json!({"rewrites": ["a.json"]})),
    });
    cog["local-path"] = json!([secret]);
    // A fence of a turn with a target says the rules it was drawn from too.
    let mut fence = machine.fence(&[&work], &[&secret]);
    fence["policy"]["drawn"] = json!([["/", "read"], [".", "write"], [secret, "none"]]);
    // By the shell alone: every command it runs, it runs on the target.
    let script = format!(
        "says() {{ read -r it < \"$1\"; echo \"$it\"; }}; echo x > \"$CLI/new\"; \
         for one in f \"$CLI/new\" \"$CLI/a.json\"; do says \"$one\"; done; \
         echo \"$CLI\"; it=; says '{}'",
        secret.display()
    );
    let more = json!({"cog": cog, "fence": fence});
    let said = machine.client().ran(&machine, &script, more);
    let text = said.text();
    let lines: Vec<&str> = text.lines().collect();
    let wanted: &[&str] = &["of the work", "x", "a"];
    let err = String::from_utf8_lossy(&said.err);
    assert_eq!(lines.get(..3), Some(wanted), "{said:?} {err}");
    assert!(Path::new(lines[3]).starts_with(machine.homes()), "{said:?}");
    assert!(!text.contains("secret"), "{said:?}");
    nothing_left(&machine);
}

/// REQ-COGANCHOR-022: a file is judged where its links lead, and left out where the program may
/// not read it: named by `rewrites` or by `copies`, or in a directory `copies` names.
#[test]
fn req_coganchor_022_what_the_program_may_not_read_is_left_out() {
    if !fences() {
        return;
    }
    let machine = Machine::new();
    let secret = machine.root.join("secret");
    fs::create_dir(&secret).unwrap();
    fs::write(secret.join("key"), "secret").unwrap();
    machine.has("open.json", "open");
    machine.has("d/open", "open");
    let shut = machine.has("d/shut", "secret");
    for name in ["a.json", "b.json"] {
        symlink(secret.join("key"), machine.cli().join(name)).unwrap();
    }
    symlink(&secret, machine.cli().join("e")).unwrap();
    let said = homed(
        &machine,
        "ls -R \"$CLI\"; cat \"$CLI/open.json\"; grep -r secret \"$CLI\"; echo ran",
        json!({"rewrites": ["a.json", "open.json"], "copies": ["b.json", "d", "e"]}),
        json!({"fence": machine.fence(&[], &[&secret, &shut])}),
    );
    let text = said.text();
    assert!(text.ends_with("openran\n"), "{said:?}");
    for name in ["a.json", "b.json", "shut", "key"] {
        assert!(!text.contains(name), "{name}: {said:?}");
    }
}

/// REQ-COGANCHOR-022: nor is one that the fence keeps by another case of its name, or that is asked
/// for by one, which a Mac's volume has alike; and nothing goes back to it.
#[cfg(target_os = "macos")]
#[test]
fn req_coganchor_022_what_the_program_may_not_read_is_left_out_in_any_case() {
    if !fences() {
        return;
    }
    let mut found = Vec::new();
    for shut in [
        ["shut.json", "d/shut", "kept.json"],
        ["Shut.json", "D/SHUT", "KEPT.json"],
    ] {
        let machine = Machine::new();
        for name in ["shut.json", "d/shut", "kept.json"] {
            aged(&machine.has(name, "secret"), 100);
        }
        for name in ["open.json", "d/open", "free.json"] {
            aged(&machine.has(name, "open"), 100);
        }
        let cli = machine.cli();
        let denied = shut.map(|one| cli.join(one));
        let denied = denied.each_ref().map(PathBuf::as_path);
        for names in [
            ["shut.json", "open.json", "d"],
            ["SHUT.json", "OPEN.json", "D"],
        ] {
            let said = homed(
                &machine,
                "cd \"$CLI\"; cat shut.json d/shut; cat open.json d/open; \
                 for one in kept free; do echo new > .new; mv .new $one.json; done",
                json!({"copies": names}),
                json!({"fence": machine.fence(&[&cli], &denied)}),
            );
            let back = ["kept.json", "free.json"];
            let back = back.map(|one| fs::read_to_string(cli.join(one)).unwrap());
            found.push((shut[0], names[0], said.text(), back));
        }
    }
    let want = |shut, asked| {
        let back = ["secret", "new\n"].map(str::to_owned);
        (shut, asked, "openopen".to_owned(), back)
    };
    let want = ["shut.json", "Shut.json"]
        .map(|shut| ["shut.json", "SHUT.json"].map(|asked| want(shut, asked)));
    assert_eq!(found, want.concat());
}

/// Whatever a program is held to, nothing its user's home has as a link into procfs is copied into
/// a home built for it, nor written to as that goes. Every other link of the user's is followed,
/// and the rest of the home is what it was.
#[cfg(target_os = "linux")]
#[test]
fn nothing_of_procfs_is_in_a_home() {
    let mut all = vec![("nothing", None)];
    if fences() {
        all.push(("a fence that lets all be written", Some(vec!["/"])));
        all.push(("a fence", Some(vec![])));
    }
    for (held, writes) in all {
        let machine = Machine::new();
        let cli = machine.cli();
        fs::create_dir_all(&cli).unwrap();
        let dotfile = machine.root.join("dotfiles/l");
        fs::create_dir(dotfile.parent().unwrap()).unwrap();
        fs::write(&dotfile, "the user's").unwrap();
        aged(&dotfile, 100);
        machine.has("open.json", "open");
        machine.has("d/open", "open");
        for (name, to) in [
            ("a.json", "/proc/self/status"),
            ("b.json", "/proc/self/status"),
            ("e", "/proc/sys/kernel/random"),
            ("c.json", "/proc/self/status"),
            ("l.json", dotfile.to_str().unwrap()),
            ("m.json", dotfile.to_str().unwrap()),
        ] {
            symlink(to, cli.join(name)).unwrap();
        }
        // What no key names is a link to what the user has, which the program follows itself. What
        // it puts in place of one goes back to there.
        let script = "cd \"$CLI\"; echo *; cat l.json d/open; \
                      for one in c m; do echo new > .new; mv .new $one.json; done";
        let more = writes.map_or_else(
            || json!({}),
            |writes| {
                let mut writes: Vec<&Path> = writes.into_iter().map(Path::new).collect();
                writes.extend([&*cli, dotfile.parent().unwrap()]);
                json!({"fence": machine.fence(&writes, &[])})
            },
        );
        let keys = json!({
            "rewrites": ["a.json", "l.json", "open.json"], "copies": ["b.json", "d", "e"],
        });
        let said = homed(&machine, script, keys, more);
        assert_eq!(said.code(), 0, "{held}: {said:?}");
        let text = "c.json d l.json m.json open.json\nthe user'sopen";
        assert_eq!(said.text(), text, "{held}: {said:?}");
        nothing_left(&machine);
        assert_eq!(fs::read_to_string(&dotfile).unwrap(), "new\n", "{held}");
        for name in ["a.json", "c.json", "l.json", "m.json"] {
            assert!(cli.join(name).is_symlink(), "{held}: {name}");
        }
    }
}

/// REQ-COGANCHOR-022: what the program cannot list is not told by the names of links to it.
#[test]
fn req_coganchor_022_the_names_of_what_cannot_be_listed_are_kept() {
    if !fences() {
        return;
    }
    let machine = Machine::new();
    machine.has("hidden-name", "x");
    let cli = machine.cli();
    let said = homed(
        &machine,
        "ls -a \"$CLI\"",
        json!({}),
        json!({"fence": machine.fence(&[], &[&cli])}),
    );
    assert_eq!(said.code(), 0, "{said:?}");
    assert!(!said.text().contains("hidden-name"), "{said:?}");
}

/// REQ-COGANCHOR-022: a file of Humanize's own is told by what it is, under whatever name the
/// user's home has it.
#[test]
fn req_coganchor_022_a_private_file_is_left_out_under_another_name() {
    if !fences() {
        return;
    }
    let machine = Machine::new();
    let store = machine.user.join(".local/share/hmz");
    fs::create_dir_all(&store).unwrap();
    fs::write(store.join("secrets.json"), "secret").unwrap();
    machine.has("open.json", "open");
    fs::hard_link(store.join("secrets.json"), machine.cli().join("a.json")).unwrap();
    let said = homed(
        &machine,
        "ls \"$CLI\"; cat \"$CLI/a.json\" 2>/dev/null; echo ran",
        json!({"rewrites": ["a.json", "open.json"]}),
        json!({"fence": machine.fence(&[], &[])}),
    );
    assert_eq!(said.text(), "open.json\nran\n", "{said:?}");
}

/// A home whose user has links to a file of Humanize's own, which each name it as `spelled`: one of
/// a name that is copied in, and one that is linked.
#[track_caller]
fn leaves_a_linked_store_alone(spelled: &str) {
    if !fences() {
        return;
    }
    let machine = Machine::new();
    let store = machine.user.join(".local/share/hmz/secrets.json");
    fs::create_dir_all(store.parent().unwrap()).unwrap();
    fs::write(&store, "secret").unwrap();
    machine.has("open.json", "open");
    let named = machine.user.join(spelled);
    assert_eq!(fs::read_to_string(&named).unwrap(), "secret");
    for name in ["a.json", "b.json"] {
        symlink(&named, machine.cli().join(name)).unwrap();
    }
    let said = homed(
        &machine,
        "cd \"$CLI\"; ls a.json 2>/dev/null; cat a.json b.json 2>/dev/null; \
         echo changed > .t && mv .t b.json; echo ran",
        json!({"rewrites": ["a.json", "open.json"]}),
        json!({"fence": machine.fence(&[&machine.user], &[])}),
    );
    assert_eq!(said.text(), "ran\n", "{said:?}");
    assert_eq!(fs::read_to_string(&store).unwrap(), "secret");
}

/// REQ-COGANCHOR-022: nor is it by a link, and nothing is written back there.
#[test]
fn req_coganchor_022_a_private_file_is_left_out_where_a_link_leads_to_it() {
    leaves_a_linked_store_alone(".local/share/hmz/secrets.json");
}

/// REQ-COGANCHOR-022: nor by one that names it in another case, which a Mac's volume reads alike.
#[cfg(target_os = "macos")]
#[test]
fn req_coganchor_022_a_private_file_is_left_out_whatever_case_a_link_names_it_in() {
    leaves_a_linked_store_alone(".LOCAL/Share/HMZ/Secrets.JSON");
}

/// A file goes back only where the program could have written it.
#[test]
fn nothing_is_written_back_past_the_fence() {
    if !fences() {
        return;
    }
    let machine = Machine::new();
    let shut = machine.has("a.json", "the user's");
    let led = machine.root.join("elsewhere");
    fs::write(&led, "the user's").unwrap();
    symlink(&led, machine.cli().join("b.json")).unwrap();
    machine.has("s/one", "the user's");
    let script = "cd \"$CLI\"; for one in a.json b.json s/one s/new; do \
                  echo changed > .t && mv .t \"$one\"; done; echo ran";
    let keys = json!({"own": [["s", "back"]]});
    let said = homed(
        &machine,
        script,
        keys.clone(),
        json!({"fence": machine.fence(&[], &[])}),
    );
    assert_eq!(said.text(), "ran\n", "{said:?}");
    let user = tree(&machine.cli());
    assert_eq!(fs::read_to_string(&shut).unwrap(), "the user's");
    assert_eq!(fs::read_to_string(&led).unwrap(), "the user's");
    assert_eq!(user[Path::new("s/one")], "the user's");
    assert!(!user.contains_key(Path::new("s/new")), "{user:?}");
    // A fence that lets the CLI's home be written, and not where a link of it leads.
    let cli = machine.cli();
    let said = homed(
        &machine,
        script,
        keys,
        json!({"fence": machine.fence(&[&cli], &[])}),
    );
    assert_eq!(said.text(), "ran\n", "{said:?}");
    let user = tree(&machine.cli());
    assert_eq!(fs::read_to_string(&shut).unwrap(), "changed\n");
    assert_eq!(user[Path::new("s/one")], "changed\n");
    assert_eq!(user[Path::new("s/new")], "changed\n");
    assert_eq!(fs::read_to_string(&led).unwrap(), "the user's");
}

/// A link the program puts in its home, in place of a file or of a directory,
/// is never followed as the home is written back: neither to read nor to write.
#[test]
fn no_link_a_program_makes_leads_the_write_back() {
    if !fences() {
        return;
    }
    let machine = Machine::new();
    machine.has("a.json", "the user's");
    machine.has("s/one/x", "the user's");
    let secret = machine.root.join("secret");
    fs::create_dir(&secret).unwrap();
    fs::write(secret.join("x"), "secret").unwrap();
    let cli = machine.cli();
    let script = format!(
        "cd \"$CLI\"; rm a.json; ln -s '{0}/x' a.json; rm -r s; ln -s '{0}' s; \
         mkdir t2; ln -s '{0}/x' t/new; rm -r '{1}/s/one'; ln -s '{0}' '{1}/s/one'; echo ran",
        secret.display(),
        cli.display()
    );
    let said = homed(
        &machine,
        &script,
        json!({"own": [["s", "back"], ["s/one", "back"], ["t", "back"]]}),
        json!({"fence": machine.fence(&[&cli], &[&secret])}),
    );
    assert_eq!(said.text(), "ran\n", "{said:?}");
    let all = tree(&cli);
    assert_eq!(all[Path::new("a.json")], "the user's");
    assert!(!all.values().any(|one| one == "secret"), "{all:?}");
    assert_eq!(tree(&secret).len(), 1);
}

/// REQ-COGANCHOR-022: a file swapped for a link again and again, by a program
/// of another turn that may write there, is never read or written where the link leads.
#[test]
fn req_coganchor_022_a_file_swapped_between_check_and_use_leads_nowhere() {
    if !fences() {
        return;
    }
    let machine = Machine::new();
    let secret = machine.root.join("secret");
    fs::create_dir(&secret).unwrap();
    fs::write(secret.join("d"), "secret").unwrap();
    machine.has("d/d", "open");
    machine.has("a.json", "open");
    let cli = machine.cli();
    let mut client = machine.client();
    let swapping = format!(
        "cd '{0}'; mkdir l; ln -s '{1}' l/d; ln -s '{1}/d' l/a.json; echo up; \
         while :; do mv d k; mv l/d d; mv d l/d; mv k d; \
         cp -P l/a.json m; mv m a.json; echo open > m; mv m a.json; done",
        cli.display(),
        secret.display()
    );
    let fence = machine.fence(&[&cli], &[&secret]);
    let swaps = client.turn(&machine, &swapping, json!({"fence": fence}));
    client.wrote(&swaps["sub"], "up");
    for _ in 0..25 {
        let said = client.ran(
            &machine,
            "cat \"$CLI/a.json\" \"$CLI/d/d\"; echo more > \"$CLI/t\"; mv \"$CLI/t\" \"$CLI/a.json\"; \
             echo more > \"$CLI/s/d\"",
            json!({
                "fence": fence,
                "home": home(json!({
                    "rewrites": ["a.json"], "copies": ["d"], "own": [["s", "back"]],
                })),
            }),
        );
        assert!(!said.text().contains("secret"), "{said:?}");
        assert_eq!(
            tree(&secret),
            std::collections::HashMap::from([(PathBuf::from("d"), "secret".to_owned())])
        );
    }
    client.ok(
        "turns.signal",
        json!({"turn": swaps["turn"], "sig": 9, "tree": true}),
    );
    client.ended(&swaps["sub"]);
}

// ---------------------------------------------------------------------------
// Files
// ---------------------------------------------------------------------------

/// Over a copy, with its mode, and 0600 where there is none; and never back.
#[test]
fn files_are_written_last_and_never_back() {
    let machine = Machine::new();
    let theirs = machine.has("settings.json", "the user's");
    fs::set_permissions(&theirs, fs::Permissions::from_mode(0o640)).unwrap();
    let own = machine.has("own.json", "the user's");
    let said = homed(
        &machine,
        "cd \"$CLI\"; cat settings.json own.json n/e/w; \
         python3 -c 'import os,sys; print([oct(os.lstat(p).st_mode & 0o777) for p in sys.argv[1:]])' \
         settings.json own.json n/e/w; for one in settings.json own.json n/e/w; do \
         echo changed > t; mv t \"$one\"; done",
        json!({
            "rewrites": ["settings.json"],
            "files": [["settings.json", b64("1")], ["own.json", b64("2")], ["n/e/w", b64("3\n")]],
        }),
        json!({}),
    );
    assert_eq!(
        said.text(),
        "123\n['0o640', '0o600', '0o600']\n",
        "{said:?}"
    );
    assert_eq!(fs::read_to_string(&theirs).unwrap(), "the user's");
    assert_eq!(fs::read_to_string(&own).unwrap(), "the user's");
    assert_eq!(tree(&machine.cli()).len(), 2);
}

/// A file beneath a directory of the user's that no key makes the home's own
/// cannot be given: the turn ends before its program, with status 1.
#[test]
fn a_file_beneath_a_link_ends_the_turn() {
    let machine = Machine::new();
    machine.has("agents/mine.md", "mine");
    let elsewhere = machine.root.join("elsewhere");
    fs::create_dir(&elsewhere).unwrap();
    symlink(&elsewhere, machine.cli().join("led")).unwrap();
    fs::write(machine.cli().join("led/x"), "x").unwrap();
    let before = tree(&machine.root.join("user"));
    for path in [
        "agents/a.md",
        "agents/b/a.md",
        "led/a.md",
        "agents/mine.md/a",
    ] {
        let ran = machine.root.join("ran");
        let said = homed(
            &machine,
            &format!("touch '{}'", ran.display()),
            json!({"files": [[path, b64("x")]]}),
            json!({}),
        );
        assert_eq!(said.code(), 1, "{path}: {said:?}");
        assert!(!said.err.is_empty(), "{path}");
        assert!(!ran.exists(), "{path}");
        assert_eq!(tree(&machine.root.join("user")), before, "{path}");
        assert_eq!(tree(&elsewhere).len(), 1);
    }
    nothing_left(&machine);
}

// ---------------------------------------------------------------------------
// Directories of a home's own
// ---------------------------------------------------------------------------

#[test]
fn an_own_directory_holds_links_to_the_users() {
    let machine = Machine::new();
    machine.has("rules/mine.rules", "mine");
    machine.has("rules/secret.key", "key");
    machine.has("rules/deep/x", "x");
    let said = homed(
        &machine,
        "cd \"$CLI\"; ls rules none; test -L rules/mine.rules && echo link; \
         test -L rules/hmz.rules || echo file; test -L rules && echo wrong",
        json!({
            "own": [["rules", ""], ["none", ""]], "private": ["rules/*.key"],
            "files": [["rules/hmz.rules", b64("x")]],
        }),
        json!({}),
    );
    assert_eq!(
        said.text(),
        "none:\n\nrules:\ndeep\nhmz.rules\nmine.rules\nlink\nfile\n",
        "{said:?}"
    );
    let user = tree(&machine.cli());
    assert_eq!(user.len(), 5, "{user:?}");
}

/// `*` matches one name, of a directory that is no link.
#[test]
fn a_pattern_matches_directories_that_are_no_links() {
    let machine = Machine::new();
    for path in ["s/a/x", "s/b/y", "elsewhere/z", "s/file"] {
        machine.has(path, path);
    }
    symlink(machine.cli().join("elsewhere"), machine.cli().join("s/c")).unwrap();
    let said = homed(
        &machine,
        "cd \"$CLI/s\"; for one in *; do test -L $one && echo \"$one link\" || echo \"$one own\"; \
         done; test -L a/x && echo link",
        json!({"own": [["s", ""], ["s/*", ""]]}),
        json!({}),
    );
    assert_eq!(
        said.text(),
        "a own\nb own\nc link\nfile link\nlink\n",
        "{said:?}"
    );
}

/// A directory `own` names that the program may not read ends the turn; one
/// that only a pattern matches is left as it was.
#[test]
fn an_own_directory_out_of_reach_ends_the_turn() {
    if !fences() {
        return;
    }
    let machine = Machine::new();
    machine.has("s/a/x", "x");
    machine.has("s/b/x", "x");
    let shut = machine.cli().join("s/a");
    let fence = json!({"fence": machine.fence(&[], &[&shut])});
    let ran = machine.root.join("tmp/ran");
    let said = homed(
        &machine,
        &format!("touch '{}'", ran.display()),
        json!({"own": [["s", ""], ["s/a", ""]]}),
        json!({"fence": machine.fence(&[&machine.root.join("tmp")], &[&shut])}),
    );
    assert_eq!(said.code(), 1, "{said:?}");
    assert!(!ran.exists());
    let said = homed(
        &machine,
        "ls \"$CLI/s/b\"; ls \"$CLI/s/a\"; echo ran",
        json!({"own": [["s", ""], ["s/*", ""]]}),
        fence,
    );
    assert_eq!(said.text(), "x\nran\n", "{said:?}");
}

/// A path of `made` below an `own` is made in the user's, and linked.
#[test]
fn what_is_made_below_an_own_directory_is_the_users() {
    let machine = Machine::new();
    machine.has("s/x", "x");
    let said = homed(
        &machine,
        "cd \"$CLI/s\"; ls; test -L log && echo link; echo y > log/y",
        json!({"own": [["s", ""]], "made": ["s/log"]}),
        json!({}),
    );
    assert_eq!(said.text(), "log\nx\nlink\n", "{said:?}");
    assert_eq!(tree(&machine.cli())[Path::new("s/log/y")], "y\n");
}

/// A name that is a link to a directory of the driver's, made where missing.
#[test]
fn a_scoped_name_leads_to_the_directory_it_names() {
    let machine = Machine::new();
    machine.has("sessions/theirs", "x");
    let kept = machine.root.join("kept/of/one");
    let said = homed(
        &machine,
        "cd \"$CLI\"; ls sessions; echo y > sessions/mine; readlink sessions",
        json!({"scoped": [["sessions", kept]]}),
        json!({}),
    );
    assert_eq!(said.text(), format!("{}\n", kept.display()), "{said:?}");
    assert_eq!(fs::read_to_string(kept.join("mine")).unwrap(), "y\n");
    assert_eq!(tree(&machine.cli()).len(), 2);
}

/// A home whose keys break what coganchor.1 says of them is refused, and
/// nothing is started.
#[test]
fn a_home_that_breaks_its_rules_is_refused() {
    let machine = Machine::new();
    machine.has("s/x", "x");
    let mut client = machine.client();
    let good = b64("x");
    for keys in [
        json!({"own": [["/s", ""]]}),
        json!({"own": [["../s", ""]]}),
        json!({"own": [["s/../t", ""]]}),
        json!({"own": [["", ""]]}),
        json!({"own": [["s", "forth"]]}),
        json!({"own": [["s/t", ""]]}),
        json!({"own": ["s"]}),
        json!({"copies": ["s/x"]}),
        json!({"copies": ["/etc/passwd"]}),
        json!({"copies": [["s", ""]]}),
        json!({"own": [["s", ""]], "copies": ["s"]}),
        json!({"own": [["s", ""], ["s/a", ""]], "copies": ["s/*"]}),
        json!({"files": [["../x", good]]}),
        json!({"files": [["/x", good]]}),
        json!({"files": [["x/", good]]}),
        json!({"files": [["x", "not base64!"]]}),
        json!({"files": [["x"]]}),
        json!({"files": [["s", good]], "own": [["s", ""]]}),
        json!({"scoped": [["a/b", "/tmp/x"]]}),
        json!({"scoped": [["..", "/tmp/x"]]}),
        json!({"scoped": [["a", "relative"]]}),
        json!({"scoped": [["s", "/tmp/x"]], "own": [["s", ""]]}),
        json!({"at": "relative"}),
        json!({"at": 1}),
        json!({"variable": "", "own": []}),
    ] {
        let more = json!({"home": home(keys.clone())});
        let refused = client.refused("turns.start", session::turn(&machine, "true", more));
        assert!([400, -32602].contains(&refused.0), "{keys}: {refused:?}");
    }
    let more = json!({"home": "text"});
    let refused = client.refused("turns.start", session::turn(&machine, "true", more));
    assert_eq!(refused.0, -32602);
}

/// A home with any other key is refused, which is named, and nothing is started.
#[test]
fn a_home_with_any_other_key_is_refused_by_its_name() {
    let machine = Machine::new();
    let ran = machine.root.join("ran");
    let script = format!("touch '{}'", ran.display());
    let mut client = machine.client();
    for (key, holds) in [
        ("merges", json!([])),
        ("merges", json!([["codex:rules", "[]"]])),
        ("copy", json!(["x"])),
        ("Own", json!([])),
        ("note", Value::Null),
    ] {
        let more = json!({"home": home(json!({key: holds}))});
        let (code, why) = client.refused("turns.start", session::turn(&machine, &script, more));
        assert_eq!(code, 400, "{key}: {why}");
        assert!(why.contains(&format!("{key:?}")), "{key}: {why}");
    }
    assert!(!ran.exists());
    nothing_left(&machine);
}

// ---------------------------------------------------------------------------
// Copies
// ---------------------------------------------------------------------------

#[test]
fn copies_take_the_place_of_links() {
    let machine = Machine::new();
    let one = machine.has("s/one/deep/f", "f");
    fs::set_permissions(&one, fs::Permissions::from_mode(0o640)).unwrap();
    aged(&one, 1000);
    aged(&machine.cli().join("s/one/deep"), 2000);
    symlink("deep/f", machine.cli().join("s/one/link")).unwrap();
    machine.has("s/two/f", "f");
    machine.has("v/m/lock", "lock");
    machine.has("v/m/log", "log");
    machine.has("v/m/deep/lock", "deep");
    let when = |at: &Path| fs::metadata(at).unwrap().mtime();
    let (file, dir) = (when(&one), when(&machine.cli().join("s/one/deep")));
    let said = homed(
        &machine,
        "cd \"$CLI\"; test -L s/one && echo wrong; test -L s/two && echo link; readlink s/one/link; \
         python3 -c 'import os; f = os.lstat(\"s/one/deep/f\"); d = os.lstat(\"s/one/deep\"); \
         print(int(f.st_mtime), oct(f.st_mode & 0o777), int(d.st_mtime))'; ls v/m; ls none",
        json!({
            "own": [["s", ""], ["v", ""]], "copies": ["s/one", "v/m", "v/none", "none"],
            "private": ["v/m/lock"],
        }),
        json!({}),
    );
    assert_eq!(
        said.text(),
        format!("link\ndeep/f\n{file} 0o640 {dir}\ndeep\nlog\n"),
        "{said:?}"
    );
}

/// Neither a socket nor a pipe stops a directory from being copied.
#[test]
fn what_is_no_file_is_left_out_of_a_copy() {
    let machine = Machine::new();
    machine.has("d/f", "f");
    nix::unistd::mkfifo(&machine.cli().join("d/pipe"), nix::sys::stat::Mode::S_IRWXU).unwrap();
    let _held = std::os::unix::net::UnixListener::bind(machine.cli().join("d/sock")).unwrap();
    let keys = json!({"copies": ["d"]});
    assert_eq!(
        homed(&machine, "ls \"$CLI/d\"", keys, json!({})).text(),
        "f\n"
    );
}

/// A file that `cred` answers is copied from what answers it, and goes back
/// there.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn a_file_cred_answers_is_copied_from_and_back_to_what_answers_it() {
    let machine = Machine::new();
    let theirs = machine.has("s/creds", "the user's");
    let other = machine.root.join("provider");
    fs::write(&other, "the provider's\n").unwrap();
    aged(&other, 100);
    let cred = json!({"keep": [[theirs, other]]});
    let script = "cat \"$CLI/s/creds\"";
    let said = homed(
        &machine,
        script,
        json!({"own": [["s", ""]], "copies": ["s/creds"]}),
        json!({"cred": cred}),
    );
    assert_eq!(said.text(), "the provider's\n", "{said:?}");
    let said = homed(
        &machine,
        "cd \"$CLI\"; echo new > t; mv t s/creds",
        json!({"own": [["s", "back"]]}),
        json!({"cred": cred}),
    );
    assert_eq!(said.code(), 0, "{said:?}");
    assert_eq!(fs::read_to_string(&theirs).unwrap(), "the user's");
    assert_eq!(fs::read_to_string(&other).unwrap(), "new\n");
}

/// Two accounts' sign-ins, beside the user's own: files outside the CLI's home.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
fn accounts(machine: &Machine) -> [PathBuf; 2] {
    ["one", "two"].map(|name| {
        let at = machine.root.join("accounts").join(name).join("creds");
        fs::create_dir_all(at.parent().unwrap()).unwrap();
        fs::write(&at, format!("{name}\n")).unwrap();
        aged(&at, 100);
        at
    })
}

/// `Cred`, `turns.start`: a path `cred` names is answered by whichever name the program has for
/// it, that of its home among them, inside a fence and outside: by `map` and by `keep`.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn what_cred_answers_is_answered_in_the_home_too() {
    let machine = Machine::new();
    let creds = machine.has("creds", "the user's\n");
    let deep = machine.has("s/creds", "the user's\n");
    // Only the account has this one.
    let none = machine.cli().join("s/none");
    let [one, _] = accounts(&machine);
    let script = "cat \"$HOME/.cli/creds\" \"$CLI/creds\" \"$CLI/s/creds\" \"$CLI/s/none\"; \
                  cd \"$CLI\" && cat creds s/creds";
    for key in ["keep", "map"] {
        for own in [json!([]), json!([["s", ""]]), json!([["s", "back"]])] {
            for fenced in [false, true] {
                if fenced && !fences() {
                    continue;
                }
                let mut more = json!({"cred": {key: [[creds, one], [deep, one], [none, one]]}});
                if fenced {
                    more["fence"] = machine.fence(&[], &[]);
                    more["fence"]["policy"]["drawn"] = json!([["/", "read"]]);
                }
                let said = homed(&machine, script, json!({"own": own}), more);
                assert_eq!(
                    said.text(),
                    "one\n".repeat(6),
                    "{key} {own} {fenced}: {said:?}"
                );
            }
        }
    }
    nothing_left(&machine);
}

/// `Cred`, `turns.start`: what the program saves over such a path in its home reaches what
/// answers it, never the user's.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn what_is_saved_over_a_path_cred_answers_reaches_what_answers_it() {
    let machine = Machine::new();
    let creds = machine.has("creds", "the user's\n");
    let deep = machine.has("s/creds", "the user's\n");
    let was = tree(&machine.cli());
    for key in ["keep", "map"] {
        let [one, two] = accounts(&machine);
        let said = homed(
            &machine,
            "cd \"$CLI\"; echo a1 > creds.tmp && mv creds.tmp creds; \
             echo b1 > s/other && mv s/other s/creds; cat creds s/creds; \
             echo a2 >> \"$CLI/creds\"; cat \"$HOME/.cli/creds\"",
            json!({"own": [["s", "back"]]}),
            json!({"cred": {key: [[creds, one], [deep, two]]}}),
        );
        assert_eq!(said.text(), "a1\nb1\na1\na2\n", "{key}: {said:?}");
        assert_eq!(fs::read_to_string(&one).unwrap(), "a1\na2\n", "{key}");
        assert_eq!(fs::read_to_string(&two).unwrap(), "b1\n", "{key}");
        assert_eq!(tree(&machine.cli()), was, "{key}");
        nothing_left(&machine);
    }
}

/// `Cred`, `turns.start`: however a pair names what the home links to -- all of the user's home,
/// a directory of it, a pattern, or where a link of the user's leads -- it is answered there.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn a_pair_answers_the_home_however_it_names_the_path() {
    let machine = Machine::new();
    machine.has("creds", "the user's\n");
    machine.has("s/a/creds", "the user's\n");
    machine.has("s/b/creds", "the user's\n");
    let dotfile = machine.root.join("dotfile");
    fs::write(&dotfile, "the user's\n").unwrap();
    symlink(&dotfile, machine.cli().join("led")).unwrap();
    let account = machine.root.join("account");
    for name in ["creds", "s/a/creds", "s/b/creds", "led"] {
        let at = account.join(name);
        fs::create_dir_all(at.parent().unwrap()).unwrap();
        fs::write(at, "the account's\n").unwrap();
    }
    let cli = machine.cli();
    let user = machine.root.join("linked");
    symlink(&machine.user, &user).unwrap();
    for (from, to, reads) in [
        (
            cli.clone(),
            account.clone(),
            "creds s/a/creds s/b/creds led",
        ),
        (cli.join("s"), account.join("s"), "s/a/creds s/b/creds"),
        (
            cli.join("s/*/creds"),
            account.join("s/*/creds"),
            "s/a/creds s/b/creds",
        ),
        (cli.join("cre*"), account.join("cre*"), "creds"),
        (dotfile, account.join("led"), "led"),
    ] {
        for own in [
            json!([]),
            json!([["s", "back"]]),
            json!([["s", ""], ["s/*", ""]]),
        ] {
            for home in [&machine.user, &user] {
                let said = homed(
                    &machine,
                    &format!("cd \"$CLI\"; cat {reads}"),
                    json!({"own": own}),
                    json!({
                        "cred": {"keep": [[from, to]]},
                        "env": {"HOME": home, "PATH": "/usr/bin:/bin"},
                    }),
                );
                let wanted = "the account's\n".repeat(reads.split(' ').count());
                assert_eq!(said.text(), wanted, "{from:?} {own} {home:?}: {said:?}");
            }
        }
    }
}

/// `Cred`, `turns.start`: a copy the home has is the home's own, whatever answers what it is a
/// copy of; so is what `files` gave it, and where `scoped` leads.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn a_copy_of_what_cred_answers_is_the_homes_own() {
    let machine = Machine::new();
    let account = machine.root.join("account");
    let scoped = machine.root.join("scoped");
    let names = [
        "a.json", "b.json", "s/c.json", "d/e", "new.json", "s/f.json",
    ];
    for name in names {
        machine.has(name, "the user's\n");
        let at = account.join(name);
        fs::create_dir_all(at.parent().unwrap()).unwrap();
        fs::write(at, "the account's\n").unwrap();
    }
    machine.has("sessions/x", "the user's\n");
    let was = tree(&account);
    let cli = machine.cli();
    let keys = json!({
        "rewrites": ["a.json", "new.json"], "copies": ["b.json", "s/c.json", "d"],
        "own": [["s", ""]], "files": [["s/f.json", b64("given\n")]],
        "scoped": [["sessions", scoped]],
    });
    let script = "cd \"$CLI\"; cat a.json b.json s/c.json d/e s/f.json; rm new.json; \
                  for one in a.json b.json s/c.json d/e new.json s/f.json sessions/x; do \
                  echo mine > \"$one\"; done; cat a.json b.json s/c.json d/e new.json";
    let whole = json!([[cli, account]]);
    let each = json!(names.map(|name| [cli.join(name), account.join(name)]));
    let stem = json!([
        [cli.join("a"), account.join("a")],
        [cli.join("b"), account.join("b")],
        [cli.join("s/c"), account.join("s/c")],
        [cli.join("d"), account.join("d")],
        [cli.join("new"), account.join("new")],
        [cli.join("s/f"), account.join("s/f")],
    ]);
    let pattern = json!([
        [cli.join("*.json"), account.join("*.json")],
        [cli.join("*/*"), account.join("*/*")],
    ]);
    for pairs in [whole, each, stem, pattern] {
        let said = homed(
            &machine,
            script,
            keys.clone(),
            json!({"cred": {"keep": pairs}}),
        );
        let wanted = format!(
            "{}given\n{}",
            "the account's\n".repeat(4),
            "mine\n".repeat(5)
        );
        assert_eq!(said.text(), wanted, "{pairs}: {said:?}");
        assert_eq!(tree(&account), was, "{pairs}");
        assert_eq!(fs::read_to_string(scoped.join("x")).unwrap(), "mine\n");
    }
}

/// `Cred`: each file in a directory that `copies` names is taken from what
/// answers it, and one that only the account has is there too.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn a_copied_directory_holds_what_cred_answers_in_it() {
    let machine = Machine::new();
    let creds = machine.has("d/in/creds", "the user's\n");
    machine.has("d/open", "open\n");
    let link = machine.cli().join("d/link");
    symlink(&creds, &link).unwrap();
    let missing = machine.cli().join("d/none");
    let deep = machine.cli().join("d/no/such");
    let [one, _] = accounts(&machine);
    let said = homed(
        &machine,
        "cd \"$CLI/d\"; cat open in/creds link none no/such; ls in/creds none no/such",
        json!({"copies": ["d"]}),
        json!({"cred": {"map": [[creds, one], [missing, one]], "keep": [[deep, one]]}}),
    );
    let wanted = format!("open\n{}in/creds\nno/such\nnone\n", "one\n".repeat(4));
    assert_eq!(said.text(), wanted, "{said:?}");
}

/// `Cred`: a supervised turn's home is answered as a plain one's is.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn a_supervised_turns_home_is_answered_too() {
    let machine = Machine::new();
    let creds = machine.has("creds", "the user's\n");
    let deep = machine.has("s/creds", "the user's\n");
    let was = tree(&machine.cli());
    let work = machine.root.join("work");
    fs::create_dir(&work).unwrap();
    // By the shell alone: every command it runs, it runs on the target.
    let script = "says() { read -r it < \"$1\"; echo \"$it\"; }; says \"$HOME/.cli/creds\"; \
                  says \"$CLI/creds\"; says \"$CLI/s/creds\"; echo new > \"$CLI/creds\"; \
                  says \"$CLI/creds\"";
    for key in ["keep", "map"] {
        let [one, two] = accounts(&machine);
        let cog = json!({
            "target": "local", "harness": "local", "workspace": work,
            "shadow": machine.root.join("shadow"), "home": home(json!({"own": [["s", "back"]]})),
        });
        let more = json!({"cog": cog, "cred": {key: [[creds, one], [deep, two]]}});
        let said = machine.client().ran(&machine, script, more);
        assert_eq!(said.text(), "one\none\ntwo\nnew\n", "{key}: {said:?}");
        assert_eq!(fs::read_to_string(&one).unwrap(), "new\n", "{key}");
        assert_eq!(tree(&machine.cli()), was, "{key}");
    }
    nothing_left(&machine);
}

// ---------------------------------------------------------------------------
// REQ-COGANCHOR-027: what goes back
// ---------------------------------------------------------------------------

/// REQ-COGANCHOR-027.
#[test]
fn req_coganchor_027_only_what_is_below_an_own_with_back_goes_back() {
    let machine = Machine::new();
    machine.has("s/one/log", "a\n");
    machine.has("s/two/log", "a\n");
    machine.has("c/one/log", "a\n");
    machine.has("only.json", "a\n");
    let said = homed(
        &machine,
        "cd \"$CLI\"; echo b >> s/one/log; echo new > s/new; mkdir -p s/dir/deep; \
         echo new > s/dir/deep/f; echo new > n/f; echo b >> c/one/log; echo new > c/one/new; \
         echo new > c/new; echo b >> only.json; cp s/two/log t; echo b >> t; mv t s/two/log",
        json!({
            "own": [["s", "back"], ["s/one", "back"], ["s/two", ""], ["n", ""], ["c", "back"]],
            "copies": ["c/one"], "rewrites": ["only.json"],
        }),
        json!({}),
    );
    assert_eq!(said.code(), 0, "{said:?}");
    let user = tree(&machine.cli());
    let is = |path: &str| user.get(Path::new(path)).map(String::as_str);
    assert_eq!(is("s/one/log"), Some("a\nb\n"));
    assert_eq!(is("s/new"), Some("new\n"));
    assert_eq!(is("s/dir/deep/f"), Some("new\n"));
    assert_eq!(is("c/new"), Some("new\n"));
    assert_eq!(is("c/one/log"), Some("a\n"));
    assert_eq!(is("c/one/new"), None);
    assert_eq!(is("n"), None);
    assert_eq!(is("only.json"), Some("a\n"));
    // Replaced below an own without back.
    assert_eq!(is("s/two/log"), Some("a\n"));
}

/// REQ-COGANCHOR-027: a file the user changed since is left as the user left it.
#[test]
fn req_coganchor_027_what_is_newer_stays() {
    let machine = Machine::new();
    let theirs = machine.has("s/log", "a\n");
    let said = homed(
        &machine,
        &format!(
            "cd \"$CLI/s\"; echo b > t; touch -t 200001010000 t; mv t log; echo c > '{}'",
            theirs.display()
        ),
        json!({"own": [["s", "back"]]}),
        json!({}),
    );
    assert_eq!(said.code(), 0, "{said:?}");
    assert_eq!(fs::read_to_string(&theirs).unwrap(), "c\n");
}

/// REQ-COGANCHOR-027: what `files` gives below an `own` with `back`, the program made no change
/// to, and the user's file of that name stays as it is.
#[test]
fn req_coganchor_027_what_files_gave_goes_nowhere() {
    let machine = Machine::new();
    machine.has("rules/hmz.rules", "mine\n");
    aged(&machine.cli().join("rules/hmz.rules"), 100);
    let said = homed(
        &machine,
        "cat \"$CLI/rules/hmz.rules\"; echo n > \"$CLI/rules/new\"",
        json!({"own": [["rules", "back"]], "files": [["rules/hmz.rules", b64("given\n")]]}),
        json!({}),
    );
    assert_eq!(said.text(), "given\n", "{said:?}");
    let user = tree(&machine.cli());
    assert_eq!(user[Path::new("rules/hmz.rules")], "mine\n");
    assert_eq!(user[Path::new("rules/new")], "n\n");
}

/// What `kept` names is the user's where `keeps` says, to copy too.
#[test]
fn a_copy_is_of_what_is_kept_elsewhere() {
    let machine = Machine::new();
    machine.has("state_1.db", "of the home\n");
    let keeps = machine.root.join("keeps");
    fs::create_dir(&keeps).unwrap();
    fs::write(keeps.join("state_1.db"), "kept\n").unwrap();
    let said = homed(
        &machine,
        "cat \"$CLI/state_1.db\"; echo x > \"$CLI/state_1.db\"",
        json!({"keeps": keeps, "kept": ["state_*.db"], "copies": ["state_1.db"]}),
        json!({}),
    );
    assert_eq!(said.text(), "kept\n", "{said:?}");
    let kept = fs::read_to_string(keeps.join("state_1.db")).unwrap();
    assert_eq!(kept, "kept\n");
}

/// REQ-COGANCHOR-027: whatever the user has and whatever
/// is made the home's own or copied, a program that changes everything it can reach through no
/// link changes nothing of the user's but below an `own` with `back`.
#[test]
fn req_coganchor_027_the_users_own_stays_whatever_a_home_names() {
    let machine = Machine::new();
    let mut client = machine.client();
    let mut dice = StdRng::seed_from_u64(6);
    for round in 0..100 {
        let cli = machine.cli();
        let _ = fs::remove_dir_all(&cli);
        fs::create_dir(&cli).unwrap();
        for _ in 0..dice.random_range(0..12) {
            let names: Vec<&str> = (0..dice.random_range(1..4))
                .map(|_| ["a", "b", "c"][dice.random_range(0..3)])
                .collect();
            let at = cli.join(names.join("/"));
            if fs::create_dir_all(at.parent().unwrap()).is_ok() && !at.exists() {
                fs::write(&at, "theirs").unwrap();
                aged(&at, 100);
            }
        }
        let mut own: Vec<(String, bool)> = Vec::new();
        let mut copies: Vec<String> = Vec::new();
        for path in ["a", "b", "c", "a/a", "a/b", "b/a", "b/c", "a/a/a"] {
            let parent = path.rsplit_once('/').map(|(parent, _)| parent);
            if cli.join(path).is_file() || !parent.is_none_or(|p| own.iter().any(|(o, _)| o == p)) {
                continue;
            }
            match dice.random_range(0..4) {
                0 | 1 => own.push((path.into(), dice.random())),
                2 => copies.push(path.into()),
                _ => {}
            }
        }
        let pairs: Vec<Value> = (own.iter())
            .map(|(path, back)| json!([path, if *back { "back" } else { "" }]))
            .collect();
        let before = tree(&cli);
        // Changes every file that is the home's own, and makes one in each directory of its own.
        let said = client.ran(
            &machine,
            "cd \"$CLI\"; find . -type f -exec sh -c 'echo ours > \"$1\"' _ {} \\;; \
             find . -mindepth 1 -type d -exec sh -c 'echo ours > \"$1/new\"' _ {} \\;",
            json!({"home": home(json!({"own": pairs, "copies": copies}))}),
        );
        assert_eq!(said.code(), 0, "{round}: {said:?}");
        let after = tree(&cli);
        for (path, was) in &before {
            assert_eq!(
                after.get(path),
                Some(was),
                "{round}: {path:?} {own:?} {copies:?}"
            );
        }
        for path in after.keys().filter(|path| !before.contains_key(*path)) {
            // The deepest `own` it is below says so, and it is below no copy.
            let below = |one: &str| path.starts_with(one);
            // One on the way to what goes back is made for it.
            if own
                .iter()
                .any(|(one, back)| *back && Path::new(one).starts_with(path))
            {
                continue;
            }
            let deepest = own
                .iter()
                .filter(|(one, _)| below(one))
                .max_by_key(|(one, _)| one.len());
            assert!(
                deepest.is_some_and(|(_, back)| *back),
                "{round}: {path:?} {own:?}"
            );
            assert!(
                !copies.iter().any(|one| below(one)),
                "{round}: {path:?} {copies:?}"
            );
        }
        for (path, _) in own.iter().filter(|(_, back)| *back) {
            assert_eq!(
                after[&Path::new(path).join("new")],
                "ours\n",
                "{round}: {own:?}"
            );
        }
    }
}

// ---------------------------------------------------------------------------
// A home kept between turns
// ---------------------------------------------------------------------------

/// A directory `homes.open` answered to the client: its handle and it.
fn opened(client: &mut Client) -> (Value, PathBuf) {
    let said = client.ok("homes.open", json!({}));
    let at = PathBuf::from(said["at"].as_str().unwrap());
    assert!(at.is_absolute(), "{at:?}");
    (said["home"].clone(), at)
}

#[test]
fn two_programs_have_one_home_until_it_is_closed() {
    let machine = Machine::new();
    machine.has("s/one", "a\n");
    let mut client = machine.client();
    let (handle, at) = opened(&mut client);
    let keys = json!({"at": at, "own": [["s", "back"]], "copies": ["s/one"]});
    let said = client.ran(
        &machine,
        "echo \"$CLI\"; echo 1 > \"$CLI/a.json\"; echo b >> \"$CLI/s/one\"; echo n > \"$CLI/s/new\"",
        json!({"home": home(keys.clone())}),
    );
    assert_eq!(said.text(), format!("{}\n", at.display()), "{said:?}");
    // Nothing goes back while it is kept.
    assert!(!machine.cli().join("s/new").exists());
    let said = client.ran(
        &machine,
        "cat \"$CLI/a.json\" \"$CLI/s/one\" \"$CLI/s/new\"",
        json!({"home": home(keys.clone())}),
    );
    assert_eq!(said.text(), "1\na\nb\nn\n", "{said:?}");
    assert_eq!(client.ok("homes.close", json!({"home": handle})), json!({}));
    assert!(!at.exists());
    nothing_left(&machine);
    assert_eq!(
        fs::read_to_string(machine.cli().join("s/new")).unwrap(),
        "n\n"
    );
    assert_eq!(
        fs::read_to_string(machine.cli().join("s/one")).unwrap(),
        "a\n"
    );
    let refused = client.refused("homes.close", json!({"home": handle}));
    let missing = format!("There is no home {}.", handle.as_str().unwrap());
    assert_eq!(refused, (404, missing));
    // Closed, it is no turn's any more.
    let more = json!({"home": home(keys)});
    let refused = client.refused("turns.start", session::turn(&machine, "true", more));
    assert_eq!(
        refused,
        (404, format!("There is no home at {}.", at.display()))
    );
    // One no turn was given goes too.
    let (handle, at) = opened(&mut client);
    client.ok("homes.close", json!({"home": handle}));
    assert!(!at.exists());
}

/// As the session ends, a home is written back and removed, a turn that still
/// runs in it killed first.
#[test]
fn a_home_goes_with_its_session() {
    let machine = Machine::new();
    machine.has("s/one", "a\n");
    for during in [false, true] {
        let mut client = machine.client();
        let (_, at) = opened(&mut client);
        let keys = json!({"at": at, "own": [["s", "back"]]});
        let name = format!("new-{during}");
        let pid = machine.root.join("pid");
        let _ = fs::remove_file(&pid);
        let turn = client.turn(
            &machine,
            &format!(
                "trap '' TERM; echo n > \"$CLI/s/{name}\"; echo $$ > '{}'; echo up; {}",
                pid.display(),
                if during { "sleep 60" } else { "true" }
            ),
            json!({"home": home(keys)}),
        );
        if during {
            client.wrote(&turn["sub"], "up");
        } else {
            client.ended(&turn["sub"]);
        }
        assert!(at.exists());
        drop(client);
        assert!(waits(Duration::from_secs(10), || !at.exists()), "{during}");
        nothing_left(&machine);
        assert!(!session::runs(session::pid_in(&pid)), "{during}");
        assert_eq!(
            fs::read_to_string(machine.cli().join("s").join(name)).unwrap(),
            "n\n"
        );
    }
}

/// REQ-COGANCHOR-038: what is written back is written back whole, though who asked for it gives it
/// up or goes while it is.
#[test]
fn req_coganchor_038_a_write_back_once_begun_is_finished() {
    /// So many that they are written back for a while.
    const FILES: usize = 3000;
    let machine = Machine::new();
    machine.has("s/one", "a\n");
    let mut caught = 0;
    for cancelled in [true, false] {
        let mut client = machine.client();
        let (handle, at) = opened(&mut client);
        let keys = json!({"at": at, "own": [["s", "back"]]});
        let name = |one: usize| format!("{cancelled}-{one}");
        let script = format!(
            "cd \"$CLI/s\" && for one in $(seq {FILES}); do echo $one > {cancelled}-$one; done"
        );
        let said = client.ran(&machine, &script, json!({"home": home(keys)}));
        assert_eq!(said.code(), 0, "{said:?}");
        let there = || {
            (1..=FILES)
                .filter(|one| machine.cli().join("s").join(name(*one)).exists())
                .count()
        };
        assert_eq!(there(), 0);
        let id = client.ask("homes.close", json!({"home": handle}));
        assert!(waits(Duration::from_secs(20), || there() > 0));
        if cancelled {
            client.tell("session.cancel", json!({"id": id}));
        } else {
            drop(client);
        }
        caught += usize::from(there() < FILES);
        assert!(
            waits(Duration::from_secs(60), || !at.exists()),
            "{cancelled}"
        );
        nothing_left(&machine);
        assert_eq!(there(), FILES, "{cancelled}");
        for one in [1, FILES] {
            let at = machine.cli().join("s").join(name(one));
            assert_eq!(fs::read_to_string(at).unwrap(), format!("{one}\n"));
        }
    }
    assert!(caught > 0, "nothing was caught being written back");
}

/// Neither closed nor given to another turn while one runs.
#[test]
fn a_home_is_one_turns_at_a_time() {
    let machine = Machine::new();
    let mut client = machine.client();
    let (handle, at) = opened(&mut client);
    let more = json!({"home": home(json!({"at": at}))});
    let turn = client.turn(&machine, "echo up; read x; echo \"$x\"", more.clone());
    client.wrote(&turn["sub"], "up");
    let runs = format!("The turn {} still runs.", turn["turn"].as_str().unwrap());
    let refused = client.refused("homes.close", json!({"home": handle}));
    assert_eq!(refused, (409, runs.clone()));
    let ran = machine.root.join("ran");
    let other = session::turn(
        &machine,
        &format!("touch '{}'", ran.display()),
        more.clone(),
    );
    assert_eq!(client.refused("turns.start", other), (409, runs));
    client.ok(
        "turns.stdin",
        json!({"turn": turn["turn"], "data": b64("on\n")}),
    );
    assert_eq!(client.ended(&turn["sub"]).text(), "up\non\n");
    assert!(!ran.exists());
    // Once `turns.exited` is sent, it is free.
    assert_eq!(client.ran(&machine, "echo next", more).text(), "next\n");
    client.ok("homes.close", json!({"home": handle}));
    assert!(!at.exists());
}

#[test]
fn only_a_directory_answered_to_the_session_is_a_home() {
    let machine = Machine::new();
    let mut client = machine.client();
    let (handle, at) = opened(&mut client);
    let mut other = machine.client();
    let (_, theirs) = opened(&mut other);
    let plain = machine.root.join("plain");
    fs::create_dir(&plain).unwrap();
    let link = machine.root.join("link");
    symlink(&at, &link).unwrap();
    let inside = at.join("..").join(at.file_name().unwrap());
    let beside = at.with_file_name("hmz.abcdefgh");
    for one in [&plain, &theirs, &link, &inside, &beside, &at.join("x")] {
        let more = json!({"home": home(json!({"at": one}))});
        let refused = client.refused("turns.start", session::turn(&machine, "true", more));
        assert_eq!(
            refused,
            (404, format!("There is no home at {}.", one.display()))
        );
        assert!(tree(one).is_empty(), "{one:?}");
    }
    let refused = client.refused("homes.close", json!({"home": "home-none"}));
    assert_eq!(refused.0, 404);
    assert_eq!(other.refused("homes.close", json!({"home": handle})).0, 404);
    // A harness on another machine.
    let cog = json!({
        "target": "local", "workspace": machine.root, "harness": "exec://elsewhere?argv=/bin/false",
        "home": home(json!({"at": at})),
    });
    let refused = client.refused(
        "turns.start",
        session::turn(&machine, "true", json!({"cog": cog})),
    );
    assert_eq!(refused.0, 400, "{refused:?}");
    // And a program that is the target's.
    let cog = json!({
        "target": "exec://elsewhere?argv=/bin/false", "workspace": machine.root, "native": true,
        "home": home(json!({"at": at})),
    });
    let refused = client.refused(
        "turns.start",
        session::turn(&machine, "true", json!({"cog": cog})),
    );
    assert_eq!(refused.0, 400, "{refused:?}");
    client.ok("homes.close", json!({"home": handle}));
}

/// What the first turn's fence let into a home is no other fence's to give.
#[test]
fn a_kept_home_has_one_fence() {
    if !fences() {
        return;
    }
    let machine = Machine::new();
    machine.has("a.json", "a");
    let secret = machine.root.join("secret");
    fs::write(&secret, "secret").unwrap();
    symlink(&secret, machine.cli().join("b.json")).unwrap();
    let mut client = machine.client();
    let (handle, at) = opened(&mut client);
    let keys = home(json!({"at": at, "copies": ["b.json"]}));
    let wide = machine.fence(&[], &[]);
    let said = client.ran(
        &machine,
        "cat \"$CLI/b.json\"",
        json!({"home": keys, "fence": wide}),
    );
    assert_eq!(said.text(), "secret", "{said:?}");
    let ran = machine.root.join("tmp/ran");
    for more in [
        json!({"home": keys, "fence": machine.fence(&[], &[&secret])}),
        json!({"home": keys, "fence": machine.fence(&[&machine.root.join("tmp")], &[])}),
        json!({"home": keys}),
    ] {
        let turn = session::turn(&machine, &format!("touch '{}'", ran.display()), more);
        assert_eq!(client.refused("turns.start", turn).0, 409);
    }
    assert!(!ran.exists());
    let said = client.ran(&machine, "echo same", json!({"home": keys, "fence": wide}));
    assert_eq!(said.text(), "same\n");
    client.ok("homes.close", json!({"home": handle}));
}

/// What a kept home is written back is judged by the fence
/// its turns ran with.
#[test]
fn a_kept_home_goes_back_within_its_fence() {
    if !fences() {
        return;
    }
    let machine = Machine::new();
    machine.has("s/one", "a");
    machine.has("t/one", "a");
    let mut client = machine.client();
    let (handle, at) = opened(&mut client);
    let open = machine.cli().join("s");
    let said = client.ran(
        &machine,
        "cd \"$CLI\"; echo n > s/new; echo n > t/new; echo ran",
        json!({
            "home": home(json!({"at": at, "own": [["s", "back"], ["t", "back"]]})),
            "fence": machine.fence(&[&open], &[]),
        }),
    );
    assert_eq!(said.text(), "ran\n", "{said:?}");
    client.ok("homes.close", json!({"home": handle}));
    assert!(machine.cli().join("s/new").exists());
    assert!(!machine.cli().join("t/new").exists());
}

/// A home whose first turn could not build it is as it was answered.
#[test]
fn a_home_that_could_not_be_built_is_still_there_to_close() {
    let machine = Machine::new();
    machine.has("agents/mine.md", "mine");
    let mut client = machine.client();
    let (handle, at) = opened(&mut client);
    let bad = home(json!({"at": at, "files": [["agents/a.md", b64("x")]]}));
    assert_eq!(client.ran(&machine, "true", json!({"home": bad})).code(), 1);
    let good = home(json!({"at": at}));
    let said = client.ran(&machine, "ls \"$CLI/agents\"", json!({"home": good}));
    assert_eq!(said.text(), "mine.md\n", "{said:?}");
    client.ok("homes.close", json!({"home": handle}));
    nothing_left(&machine);
}

/// REQ-COGANCHOR-027: whatever modes a program leaves its home with, it goes
/// back and goes.
#[test]
fn a_home_shut_by_its_program_is_closed() {
    let machine = Machine::new();
    machine.has("s/one", "a\n");
    let mut client = machine.client();
    for mode in ["0", "755"] {
        let (handle, at) = opened(&mut client);
        let keys = json!({"at": at, "own": [["s", "back"]]});
        let script = format!(
            "cd \"$CLI\"; echo {mode} > s/new; mkdir -p shut/in; echo x > shut/in/f; \
             chmod 500 shut/in; chmod 0 shut; chmod {mode} ."
        );
        let said = client.ran(&machine, &script, json!({"home": home(keys.clone())}));
        assert_eq!(said.code(), 0, "{said:?}");
        if mode == "755" {
            let said = client.ran(&machine, "cat \"$CLI/s/new\"", json!({"home": home(keys)}));
            assert_eq!(said.text(), "755\n", "{said:?}");
        }
        client.ok("homes.close", json!({"home": handle}));
        assert!(!at.exists());
        let back = fs::read_to_string(machine.cli().join("s/new")).unwrap();
        assert_eq!(back, format!("{mode}\n"));
    }
    nothing_left(&machine);
}

/// A home that could not be removed is the client's still, to close again.
#[test]
fn a_home_that_does_not_go_can_be_closed_again() {
    let machine = Machine::new();
    machine.has("s/one", "a\n");
    let mut client = machine.client();
    let (handle, at) = opened(&mut client);
    let keys = json!({"at": at, "own": [["s", "back"]]});
    let script = "echo n > \"$CLI/s/new\"";
    client.ran(&machine, script, json!({"home": home(keys)}));
    let mode = |mode| fs::Permissions::from_mode(mode);
    let outer = at.parent().unwrap();
    fs::set_permissions(outer, mode(0o500)).unwrap();
    let refused = client.refused("homes.close", json!({"home": handle}));
    assert_ne!(refused.0, 404, "{refused:?}");
    assert!(at.exists());
    let back = fs::read_to_string(machine.cli().join("s/new")).unwrap();
    assert_eq!(back, "n\n");
    fs::set_permissions(outer, mode(0o700)).unwrap();
    client.ok("homes.close", json!({"home": handle}));
    assert!(!at.exists());
    nothing_left(&machine);
}

/// REQ-COGANCHOR-027: a database that goes back out of an `own` names what
/// went back with it where the user has it.
#[test]
fn req_coganchor_027_a_database_that_goes_back_names_the_users_files() {
    let machine = Machine::new();
    machine.has("s/old", "a\n");
    let mut client = machine.client();
    let (handle, at) = opened(&mut client);
    let made = machine.root.join("made.db");
    let rows = |at: &Path| -> Vec<String> {
        let database = rusqlite::Connection::open(at).unwrap();
        let mut all = database
            .prepare("select path from t order by path")
            .unwrap();
        let all = all.query_map([], |row| row.get(0)).unwrap();
        all.map(Result::unwrap).collect()
    };
    let database = rusqlite::Connection::open(&made).unwrap();
    database.execute("create table t (path text)", []).unwrap();
    for name in ["s/new", "s/old", "s/none"] {
        let path = at.join(name).display().to_string();
        database
            .execute("insert into t values (?)", [path])
            .unwrap();
    }
    drop(database);
    let keys = json!({
        "at": at, "own": [["s", "back"]], "records": [["s/*.db", "t", "path"]],
    });
    let script = format!(
        "echo n > \"$CLI/s/new\"; cp '{}' \"$CLI/s/of.db\"",
        made.display()
    );
    let said = client.ran(&machine, &script, json!({"home": home(keys)}));
    assert_eq!(said.code(), 0, "{said:?}");
    client.ok("homes.close", json!({"home": handle}));
    let is = |at: &Path, name: &str| at.join(name).display().to_string();
    let cli = machine.cli();
    let mut wanted = vec![is(&cli, "s/new"), is(&cli, "s/old"), is(&at, "s/none")];
    wanted.sort();
    assert_eq!(rows(&cli.join("s/of.db")), wanted);
}

/// What `kept` names and the program made is moved to the user's home within the fence, and names
/// what is there.
#[test]
fn a_database_made_inside_a_fence_is_moved_to_the_users_home() {
    if !fences() {
        return;
    }
    let machine = Machine::new();
    machine.has("s/old", "a\n");
    let cli = machine.cli();
    for (write, goes) in [(vec![], false), (vec![&*cli], true)] {
        let mut client = machine.client();
        let (handle, at) = opened(&mut client);
        let made = machine.root.join(format!("made-{goes}.db"));
        let database = rusqlite::Connection::open(&made).unwrap();
        database.execute("create table t (path text)", []).unwrap();
        let path = at.join("s/old").display().to_string();
        database
            .execute("insert into t values (?)", [path])
            .unwrap();
        drop(database);
        let keys = json!({
            "at": at, "kept": ["state_*.db"], "records": [["state_*.db", "t", "path"]],
        });
        let script = format!("cp '{}' \"$CLI/state_1.db\"", made.display());
        let more = json!({"home": home(keys), "fence": machine.fence(&write, &[])});
        let said = client.ran(&machine, &script, more);
        assert_eq!(said.code(), 0, "{said:?}");
        client.ok("homes.close", json!({"home": handle}));
        let theirs = cli.join("state_1.db");
        assert_eq!(theirs.exists(), goes);
        if goes {
            let database = rusqlite::Connection::open(&theirs).unwrap();
            let named: String = database
                .query_row("select path from t", [], |row| row.get(0))
                .unwrap();
            assert_eq!(named, cli.join("s/old").display().to_string());
        }
    }
}

/// `turns.start`: a cog whose `home` says nothing, however it does, has none, and one in a list of
/// one is that one.
#[test]
fn a_cog_whose_home_says_nothing_has_none() {
    let machine = Machine::new();
    machine.has("a.json", "a\n");
    let work = machine.root.join("work");
    fs::create_dir(&work).unwrap();
    let mut client = machine.client();
    let (_, at) = opened(&mut client);
    let there = home(json!({"at": at}));
    let script = "echo \"home: $CLI\"";
    for (said, wanted) in [
        (Value::Null, "home: \n".to_owned()),
        (json!(""), "home: \n".to_owned()),
        (json!(false), "home: \n".to_owned()),
        (json!([]), "home: \n".to_owned()),
        (json!([there]), format!("home: {}\n", at.display())),
        (
            json!(there.to_string()),
            format!("home: {}\n", at.display()),
        ),
        (
            json!([there.to_string()]),
            format!("home: {}\n", at.display()),
        ),
    ] {
        for fence in [Value::Null, json!(""), json!(false)] {
            let cog = json!({
                "target": "local", "harness": "local", "workspace": work,
                "shadow": machine.root.join("shadow"), "home": said, "fence": fence,
            });
            let ran = client.ran(&machine, script, json!({"cog": cog}));
            assert_eq!(ran.text(), wanted, "{said}: {ran:?}");
        }
    }
}

/// `turns.start`: in a home that is kept, what a turn's `cred` answers is of
/// that turn: a copy is taken anew from what answers it now, and all else stays.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn a_kept_home_has_the_copies_of_each_turns_cred() {
    let machine = Machine::new();
    let creds = machine.has("creds", "the user's\n");
    let deep = machine.has("s/creds", "the user's\n");
    let inner = machine.has("d/in/creds", "the user's\n");
    machine.has("d/open", "open\n");
    machine.has("b.json", "b\n");
    let was = tree(&machine.cli());
    let mut client = machine.client();
    for rewritten in [false, true] {
        let accounts = accounts(&machine);
        let (handle, at) = opened(&mut client);
        let (rewrites, copies) = if rewritten {
            (json!(["creds", "b.json"]), json!(["s/creds", "d"]))
        } else {
            (json!([]), json!(["creds", "b.json", "s/creds", "d"]))
        };
        let keys = home(json!({
            "at": at, "rewrites": rewrites, "copies": copies, "own": [["s", "back"]],
        }));
        let script = "cd \"$CLI\"; cat creds s/creds d/in/creds b.json d/open; \
                      cat state s/new 2>/dev/null; \
                      for one in creds s/creds d/in/creds b.json d/open state s/new; \
                      do echo \"$TURN\" > \"$one\"; done";
        let mut before = "b\nopen\n".to_owned();
        for (turn, account) in [Some(0), Some(0), Some(1), None, Some(0)]
            .iter()
            .enumerate()
        {
            let pairs = |at: &PathBuf| json!([[creds, at], [deep, at], [inner, at]]);
            let cred = account.map_or(
                json!({}),
                |which: usize| json!({"map": pairs(&accounts[which])}),
            );
            let env = json!({"HOME": machine.user, "PATH": "/usr/bin:/bin",
                             "TURN": turn.to_string()});
            let more = json!({"home": keys, "cred": cred, "env": env});
            let said = client.ran(&machine, script, more);
            // The same account's copies are the home's own by now.
            let read = match (turn, account) {
                (1, _) => "0\n",
                (_, Some(0)) => "one\n",
                (_, Some(_)) => "two\n",
                (_, None) => "the user's\n",
            };
            let wanted = format!("{}{before}", read.repeat(3));
            assert_eq!(said.text(), wanted, "{rewritten} {turn}: {said:?}");
            before = format!("{turn}\n").repeat(4);
        }
        client.ok("homes.close", json!({"home": handle}));
        assert!(!at.exists());
        for (at, name) in accounts.iter().zip(["one\n", "two\n"]) {
            assert_eq!(fs::read_to_string(at).unwrap(), name);
        }
        let mut is = tree(&machine.cli());
        assert_eq!(is.remove(Path::new("s/new")).unwrap(), "4\n");
        assert_eq!(is, was);
        fs::remove_file(machine.cli().join("s/new")).unwrap();
    }
    nothing_left(&machine);
}

/// `turns.start`: what a program saved in a kept home goes back to what
/// answered it as it ran, whatever answers it by the time the home is closed.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn each_turns_sign_in_goes_back_to_its_own_account() {
    let machine = Machine::new();
    let creds = machine.has("creds", "the user's\n");
    machine.has("s/creds", "the user's\n");
    machine.has("open", "open\n");
    for at in ["creds", "s/creds"] {
        aged(&machine.cli().join(at), 100);
    }
    let script = "cd \"$CLI\"; cat creds s/creds; for one in creds s/creds; do \
                  echo \"$TURN\" > \"$one.tmp\"; mv \"$one.tmp\" \"$one\"; done; \
                  [ ! -e s/new ] || cat s/new; echo \"$TURN\" > s/new; \
                  cat mine; echo \"$TURN\" >> mine";
    // By each file's own name, by the whole home's, and by a pattern; the last in a fence.
    for how in 0..if fences() { 4 } else { 3 } {
        let account = |name: &str| machine.root.join(format!("{how}-{name}"));
        for name in ["one", "two"] {
            fs::create_dir_all(account(name).join("s")).unwrap();
            for at in ["creds", "s/creds"] {
                fs::write(account(name).join(at), format!("{name}\n")).unwrap();
                aged(&account(name).join(at), 100);
            }
        }
        let pairs = |name: &str| {
            let (cli, to) = (machine.cli(), account(name));
            match how {
                0 => json!([
                    [cli.join("creds"), to.join("creds")],
                    [cli.join("s"), to.join("s")]
                ]),
                1 => json!([[cli, to]]),
                _ => json!([
                    [cli.join("cr*"), to.join("cr*")],
                    [cli.join("s"), to.join("s")]
                ]),
            }
        };
        let mut client = machine.client();
        let (handle, at) = opened(&mut client);
        let keys = home(json!({"at": at, "own": [["s", "back"]]}));
        let mut mine = String::new();
        let mut last = "";
        let users = fs::read_to_string(&creds).unwrap();
        for (turn, (name, read, new)) in [
            ("", users.as_str(), ""),
            ("one", "one\n", ""),
            ("two", "two\n", ""),
            ("two", "2\n", "2\n"),
            ("one", "1\n", "1\n"),
            ("", "0\n", "0\n"),
        ]
        .into_iter()
        .enumerate()
        {
            let cred = match name {
                "" => json!({}),
                name => json!({"keep": pairs(name)}),
            };
            let env = json!({"HOME": machine.user, "PATH": "/usr/bin:/bin",
                             "TURN": turn.to_string()});
            let mut more = json!({"home": keys, "cred": cred, "env": env});
            if how == 3 {
                let writes = [&machine.cli(), &account("one"), &account("two")];
                more["fence"] = machine.fence(&writes.map(PathBuf::as_path), &[]);
                more["fence"]["policy"]["drawn"] = json!([["/", "read"], [machine.root, "write"]]);
            }
            // Of a home that is all of an account's, nothing is left for another.
            if how == 1 && name != last {
                mine.clear();
            }
            last = name;
            let said = client.ran(&machine, script, more);
            let wanted = format!("{}{new}{mine}", read.repeat(2));
            assert_eq!(said.text(), wanted, "{how} {turn}: {said:?}");
            mine += &format!("{turn}\n");
        }
        client.ok("homes.close", json!({"home": handle}));
        assert!(!at.exists());
        for (dir, last) in [(machine.cli(), 5), (account("one"), 4), (account("two"), 3)] {
            for name in ["creds", "s/creds", "s/new"] {
                let now = fs::read_to_string(dir.join(name)).unwrap();
                assert_eq!(now, format!("{last}\n"), "{how} {last} {name}");
            }
        }
        fs::remove_file(machine.cli().join("s/new")).unwrap();
    }
    nothing_left(&machine);
}

/// `turns.start`: a copy that a program made beside a sign-in, by a name that
/// `cred` answers otherwise for the next, is not there for that one; what it made by any other is.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn what_was_made_beside_a_sign_in_is_not_there_for_another() {
    let machine = Machine::new();
    let creds = machine.has("creds", "the user's\n");
    machine.has("s/creds", "the user's\n");
    let account = |name: &str| {
        let at = machine.root.join(name);
        fs::create_dir_all(at.join("s")).unwrap();
        for of in ["creds", "s/creds"] {
            fs::write(at.join(of), format!("{name}\n")).unwrap();
        }
        at
    };
    let accounts = [account("one"), account("two")];
    let mut client = machine.client();
    let (handle, at) = opened(&mut client);
    let keys = home(json!({
        "at": at, "copies": ["creds", "s/creds"], "own": [["s", "back"]],
    }));
    let script = "cd \"$CLI\"; cat creds s/creds; ls -d creds.bak s/creds.d s/creds.d/in mine; \
                  mkdir -p s/creds.d; cp creds creds.bak; cp creds s/creds.d/in; cp creds mine";
    let all = "creds.bak\nmine\ns/creds.d\ns/creds.d/in\n";
    for (cred, read, there) in [
        (Some(0), "one\n", ""),
        (Some(0), "one\n", all),
        (Some(1), "two\n", "mine\n"),
        (Some(1), "two\n", all),
        (None, "the user's\n", "mine\n"),
    ] {
        let pairs = cred.map_or(json!([]), |one: usize| {
            json!([
                [creds, accounts[one].join("creds")],
                [machine.cli().join("s/creds"), accounts[one].join("s/creds")]
            ])
        });
        let more = json!({"home": keys, "cred": {"keep": pairs}});
        let said = client.ran(&machine, script, more);
        assert_eq!(
            said.text(),
            format!("{read}{read}{there}"),
            "{cred:?}: {said:?}"
        );
    }
    client.ok("homes.close", json!({"home": handle}));
    nothing_left(&machine);
    // What each made beneath the directory that goes back is where its own account has it.
    for (dir, wanted) in [
        (machine.cli(), "the user's\n"),
        (accounts[0].clone(), "one\n"),
        (accounts[1].clone(), "two\n"),
    ] {
        for of in ["creds", "s/creds", "s/creds.d/in"] {
            assert_eq!(fs::read_to_string(dir.join(of)).unwrap(), wanted, "{of}");
        }
    }
}

/// A cog killed as a kept home goes from one account to
/// another touches no file of either, and nothing runs in that home any more.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn a_cog_killed_between_two_accounts_leaves_both_as_they_were() {
    let machine = Machine::new();
    let creds = machine.has("creds", "the user's\n");
    for number in 0..400 {
        machine.has(&format!("s/many/{number}"), "x");
    }
    let mut accounts = Vec::new();
    for name in ["one", "two"] {
        let at = machine.root.join(name);
        fs::create_dir_all(&at).unwrap();
        fs::write(at.join("creds"), format!("{name}\n")).unwrap();
        accounts.push(at.join("creds"));
    }
    let mut seen = 0;
    for wait in 0..24 {
        let mut client = machine.client();
        let (_, at) = opened(&mut client);
        let keys = home(json!({"at": at, "copies": ["creds", "s"]}));
        let more = |one: usize| json!({"home": keys, "cred": {"keep": [[creds, accounts[one]]]}});
        let said = client.ran(&machine, "cat \"$CLI/creds\"", more(0));
        assert_eq!(said.text(), "one\n", "{said:?}");
        let cog = machine.node("harness.json");
        let cog = nix::unistd::Pid::from_raw(cog.expect("a shared cog"));
        // Once the home is out of its place, or a while after the turn is asked for.
        let asked = client.ask(
            "turns.start",
            session::turn(&machine, "cat \"$CLI/creds\"", more(1)),
        );
        let outer = at.parent().unwrap();
        let from = std::time::Instant::now();
        while from.elapsed() < Duration::from_millis(400) {
            let beside = fs::read_dir(outer).unwrap().count() > 1;
            if beside {
                seen += 1;
                std::thread::sleep(Duration::from_micros(wait * 200));
                break;
            }
        }
        nix::sys::signal::kill(cog, nix::sys::signal::Signal::SIGKILL).unwrap();
        // It may have been told of, or be over by then; what matters is what is left.
        let _ = client.answer(asked);
        drop(client);
        let of = |at: &PathBuf| fs::read_to_string(at).unwrap();
        assert_eq!(of(&accounts[0]), "one\n", "{wait}");
        assert_eq!(of(&accounts[1]), "two\n", "{wait}");
        assert_eq!(of(&creds), "the user's\n", "{wait}");
        // By another session, whose cog knows nothing of it.
        if at.exists() {
            let mut client = machine.client();
            let turn = client.call(
                "turns.start",
                session::turn(&machine, "cat \"$CLI/creds\"", more(1)),
            );
            if turn.get("error").is_none() {
                let said = client.ended(&turn["result"]["sub"]);
                assert_ne!(said.code(), 0, "{wait}: {said:?}");
                assert_eq!(said.text(), "", "{wait}");
            }
        }
    }
    assert!(seen > 0, "no cog was killed in between");
    // Where it had only just made the place of the new one, the old beside it.
    let mut client = machine.client();
    let (_, at) = opened(&mut client);
    fs::create_dir(at.with_file_name("hmz.abcdefgh")).unwrap();
    let more = json!({"home": home(json!({"at": at, "copies": ["creds"]}))});
    let said = client.ran(&machine, "echo ran", more);
    assert_ne!(said.code(), 0, "{said:?}");
    assert_eq!(said.text(), "");
}

/// REQ-COGANCHOR-027: what answers a directory of the user's need not be there
/// yet: it is made once something goes back to it.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn what_answers_an_own_directory_may_be_yet_to_be_made() {
    let machine = Machine::new();
    machine.has("s/old", "the user's\n");
    let account = machine.root.join("account");
    let cred = json!({"keep": [[machine.cli().join("s"), account.join("s")]]});
    let said = homed(
        &machine,
        "ls \"$CLI/s\"; echo new > \"$CLI/s/new\"; cat \"$CLI/s/new\"",
        json!({"own": [["s", "back"]]}),
        json!({"cred": cred}),
    );
    assert_eq!(said.text(), "new\n", "{said:?}");
    nothing_left(&machine);
    assert_eq!(fs::read_to_string(account.join("s/new")).unwrap(), "new\n");
    assert_eq!(tree(&machine.cli().join("s")).len(), 1);
}

/// A kept home stands for the home of the user it was built for, whatever
/// `HOME` a later turn has and whatever answers that one.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn a_kept_home_stays_that_of_the_first_turns_user() {
    let machine = Machine::new();
    machine.has("creds", "the user's\n");
    let other = machine.root.join("other");
    fs::create_dir_all(other.join(".cli")).unwrap();
    fs::write(other.join(".cli/creds"), "another's\n").unwrap();
    let account = machine.root.join("account");
    fs::write(&account, "one\n").unwrap();
    let mut client = machine.client();
    let (handle, at) = opened(&mut client);
    let pair = json!([[machine.cli().join("creds"), account]]);
    for (keep, user, read) in [
        (pair, &machine.user, "one\n"),
        (json!([]), &other, "the user's\n"),
    ] {
        let more = json!({
            "home": home(json!({"at": at})), "cred": {"keep": keep},
            "env": {"HOME": user, "PATH": "/usr/bin:/bin"},
        });
        let said = client.ran(&machine, "cat \"$CLI/creds\"", more);
        assert_eq!(said.text(), read, "{said:?}");
    }
    client.ok("homes.close", json!({"home": handle}));
    nothing_left(&machine);
}

/// A turn that cannot start in a kept home takes nothing from the next one: what
/// the CLI made to keep is there still, and what it says there afterwards the user's.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn a_turn_that_cannot_start_leaves_a_kept_home_as_it_was() {
    let machine = Machine::new();
    machine.has("s/old", "a\n");
    let mut client = machine.client();
    let (handle, at) = opened(&mut client);
    let keys = home(json!({"at": at, "own": [["s", "back"]], "kept": ["state_*"]}));
    // Where a directory is to be, a file is.
    let account = machine.root.join("account");
    fs::create_dir(&account).unwrap();
    fs::write(account.join("s"), "").unwrap();
    let script = "cd \"$CLI\"; cat state_5 2>/dev/null; echo \"$TURN\" >> state_5";
    for (turn, (cred, code, read)) in [
        (json!({}), 0, ""),
        (json!({"keep": [[machine.cli(), account]]}), 1, ""),
        (json!({}), 0, "0\n"),
        (json!({}), 0, "0\n2\n"),
    ]
    .into_iter()
    .enumerate()
    {
        let env = json!({"HOME": machine.user, "PATH": "/usr/bin:/bin", "TURN": turn.to_string()});
        let more = json!({"home": keys, "cred": cred, "env": env});
        let said = client.ran(&machine, script, more);
        assert_eq!(
            (said.code(), said.text().as_str()),
            (code, read),
            "{said:?}"
        );
    }
    client.ok("homes.close", json!({"home": handle}));
    nothing_left(&machine);
    let kept = fs::read_to_string(machine.cli().join("state_5")).unwrap();
    assert_eq!(kept, "0\n2\n3\n");
    assert!(!account.join("state_5").exists());
}

/// REQ-COGANCHOR-027: a path is said again though much is beside it in its row; and where that is
/// too much for a program in a fence, every other row's is.
#[test]
fn req_coganchor_027_a_path_beside_much_else_is_said_again() {
    let machine = Machine::new();
    machine.has("s/old", "a\n");
    for fenced in [false, true] {
        if fenced && !fences() {
            continue;
        }
        let mut client = machine.client();
        let (handle, at) = opened(&mut client);
        let made = machine.root.join("made.db");
        let _ = fs::remove_file(&made);
        let database = rusqlite::Connection::open(&made).unwrap();
        database
            .execute("create table t (path text, more blob)", [])
            .unwrap();
        for more in [1, 20 << 20, if fenced { 100 << 20 } else { 2 }, 3] {
            let path = at.join("s/old").display().to_string();
            database
                .execute("insert into t values (?, zeroblob(?))", (path, more))
                .unwrap();
        }
        drop(database);
        let keys = json!({
            "at": at, "own": [["s", "back"]], "records": [["s/*.db", "t", "path"]],
        });
        let mut more = json!({"home": home(keys)});
        if fenced {
            more["fence"] = machine.fence(&[&machine.cli()], &[]);
        }
        let script = format!("cp '{}' \"$CLI/s/of.db\"", made.display());
        let said = client.ran(&machine, &script, more);
        assert_eq!(said.code(), 0, "{said:?}");
        client.ok("homes.close", json!({"home": handle}));
        let back = machine.cli().join("s/of.db");
        let database = rusqlite::Connection::open(&back).unwrap();
        let again: i64 = database
            .query_row(
                "select count(*) from t where path = ?",
                [machine.cli().join("s/old").display().to_string()],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(again, if fenced { 3 } else { 4 }, "{fenced}");
        drop(database);
        fs::remove_file(back).unwrap();
    }
    nothing_left(&machine);
}

/// REQ-COGANCHOR-027: a program in a fence that leaves a
/// database which never ends to read, or which would have more done as it is written, neither
/// keeps its home from being closed nor has any of it done.
#[test]
fn no_database_a_program_leaves_keeps_its_home() {
    let machine = Machine::new();
    machine.has("s/old", "a\n");
    let secret = machine.root.join("secret");
    let keys = |at: &Path| {
        home(json!({
            "at": at, "own": [["s", "back"]], "records": [["s/*.db", "t", "path"]],
        }))
    };
    let forever = "with recursive r(n) as (select 1 union all select n + 1 from r)";
    let row = "insert into t (path) values (__PATH__);";
    let cases = [
        (
            format!("create view t(path) as {forever} select __PATH__ || n from r;"),
            false,
        ),
        (
            format!("create view t(path) as {forever} select __PATH__ from r where n < 0;"),
            false,
        ),
        (
            "create virtual table t using fts5(path);".to_owned() + row,
            false,
        ),
        (
            format!(
                "create table t (path); create table u (n); {row} \
                     create trigger g after update on t begin insert into u \
                     {forever} select n from r; end;"
            ),
            true,
        ),
        (
            format!("create table t (path, more as (length(path)) stored); {row}"),
            false,
        ),
        (
            format!("create table t (path); create index i on t (length(path)); {row}"),
            false,
        ),
        (
            format!("create table t (path check (length(path) < 1000000)); {row}"),
            true,
        ),
        (format!("create table t (path); {row}"), true),
        ("no database".to_owned(), false),
    ];
    for (what, (sql, said_again)) in cases.iter().enumerate() {
        fs::write(&secret, "secret").unwrap();
        let mut client = machine.client();
        let (handle, at) = opened(&mut client);
        let made = machine.root.join(format!("made-{what}.db"));
        let path = at.join("s/old").display().to_string();
        if sql == "no database" {
            fs::write(&made, "x".repeat(10_000)).unwrap();
        } else {
            let database = rusqlite::Connection::open(&made).unwrap();
            let sql = sql.replace("__PATH__", &format!("'{path}'"));
            database.execute_batch(&sql).unwrap();
        }
        let name = format!("s/of-{what}.db");
        let mut more = json!({"home": keys(&at)});
        if fences() {
            more["fence"] = machine.fence(&[&machine.cli()], &[]);
        }
        let script = format!("cp '{}' \"$CLI/{name}\"", made.display());
        let said = client.ran(&machine, &script, more);
        assert_eq!(said.code(), 0, "{said:?}");
        let from = std::time::Instant::now();
        client.ok("homes.close", json!({"home": handle}));
        assert!(from.elapsed() < Duration::from_secs(30), "{sql}");
        assert!(!at.exists(), "{sql}");
        // It is the program's all the same, and goes back as it is.
        let back = machine.cli().join(&name);
        if !said_again {
            assert_eq!(fs::read(&back).unwrap(), fs::read(&made).unwrap(), "{sql}");
            continue;
        }
        if !fences() && sql.contains("trigger") {
            continue;
        }
        let database = rusqlite::Connection::open(&back).unwrap();
        let now: String = database
            .query_row("select path from t", [], |row| row.get(0))
            .unwrap();
        assert_eq!(now, machine.cli().join("s/old").display().to_string());
    }
    nothing_left(&machine);
}

/// Nor do the files SQLite looks for beside a database: a
/// pipe is not waited on, a link not followed, and a file outside the fence that a journal names
/// not removed.
#[cfg(target_os = "linux")]
#[test]
fn what_a_program_leaves_beside_a_database_leads_nowhere() {
    if !fences() {
        return;
    }
    let machine = Machine::new();
    machine.has("s/old", "a\n");
    // As SQLite names a journal of a change to several databases: any other name it leaves alone.
    let secret = machine.root.join("secret-mj01234596B");
    let journal = machine.root.join("journal");
    // A journal of one page, as SQLite writes one, of such a change.
    let mut bytes = vec![0xd9, 0xd5, 0x05, 0xf9, 0x20, 0xa1, 0x63, 0xd7];
    for number in [0_u32, 7, 2, 512, 4096] {
        bytes.extend(number.to_be_bytes());
    }
    bytes.resize(512, 0);
    let named = secret.to_str().unwrap().as_bytes();
    let sum = named.iter().map(|one| u32::from(*one)).sum::<u32>();
    bytes.extend((0x4000_0000_u32 / 4096 + 1).to_be_bytes());
    bytes.extend(named);
    bytes.extend((named.len() as u32).to_be_bytes());
    bytes.extend(sum.to_be_bytes());
    bytes.extend([0xd9, 0xd5, 0x05, 0xf9, 0x20, 0xa1, 0x63, 0xd7]);
    fs::write(&journal, bytes).unwrap();
    for (what, beside) in [
        ("journal", "cp \"$JOURNAL\" s/of.db-journal"),
        ("pipe", "mkfifo s/of.db-journal"),
        ("wal", "mkfifo s/of.db-wal"),
        ("link", "ln -s \"$SECRET\" s/of.db-journal"),
        ("wal link", "ln -s \"$SECRET\" s/of.db-wal"),
    ] {
        let mut client = machine.client();
        let (handle, at) = opened(&mut client);
        // It says which journals are of the change, this one among them, as the rest is a secret.
        let holds = format!("{}\0", at.join("s/of.db-journal").display());
        fs::write(&secret, &holds).unwrap();
        let made = machine.root.join("made.db");
        let _ = fs::remove_file(&made);
        let database = rusqlite::Connection::open(&made).unwrap();
        database.execute("create table t (path text)", []).unwrap();
        let path = at.join("s/old").display().to_string();
        database
            .execute("insert into t values (?)", [path])
            .unwrap();
        if what.starts_with("wal") {
            let mode: String = database
                .query_row("pragma journal_mode = wal", [], |row| row.get(0))
                .unwrap();
            assert_eq!(mode, "wal");
        }
        drop(database);
        let keys = json!({
            "at": at, "own": [["s", "back"]], "records": [["s/*.db", "t", "path"]],
        });
        let env = json!({"HOME": machine.user, "PATH": "/usr/bin:/bin", "MADE": made,
                         "SECRET": secret, "JOURNAL": journal});
        let said = client.ran(
            &machine,
            &format!("cd \"$CLI\"; cp \"$MADE\" s/of.db && {beside}"),
            json!({"home": home(keys), "fence": machine.fence(&[&machine.cli()], &[]), "env": env}),
        );
        assert_eq!(said.code(), 0, "{what}: {said:?}");
        let from = std::time::Instant::now();
        client.ok("homes.close", json!({"home": handle}));
        assert!(from.elapsed() < Duration::from_secs(30), "{what}");
        assert!(!at.exists(), "{what}");
        assert_eq!(fs::read_to_string(&secret).unwrap(), holds, "{what}");
        for name in ["of.db", "of.db-journal", "of.db-wal"] {
            let _ = fs::remove_file(machine.cli().join("s").join(name));
        }
    }
    nothing_left(&machine);
}

/// A program that cuts short what SQLite has mapped of a
/// database, as it is read for a home, ends no turn: neither that of the home, nor another
/// session's.
#[test]
fn a_database_cut_short_as_it_is_read_ends_no_turn() {
    let machine = Machine::new();
    machine.has("s/old", "a\n");
    let made = machine.cli().join("state.db");
    let mut database = rusqlite::Connection::open(&made).unwrap();
    let mode: String = database
        .query_row("pragma journal_mode = wal", [], |row| row.get(0))
        .unwrap();
    assert_eq!(mode, "wal");
    let all = database.transaction().unwrap();
    all.execute("create table t (path text, more text)", [])
        .unwrap();
    for number in 0..4000 {
        // As a home whose process was killed left them: they are followed as the next is built.
        all.execute(
            "insert into t values (?, ?)",
            (format!("/gone/hmz.abcdefgh/s/{number}"), "x".repeat(200)),
        )
        .unwrap();
    }
    all.commit().unwrap();
    drop(database);
    let mut other = machine.client();
    let waiting = other.turn(&machine, "echo here; read -r x; echo \"$x\"", json!({}));
    other.wrote(&waiting["sub"], "here");
    // What a program in a fence that may write there does, and faster than a shell would.
    let done = std::sync::atomic::AtomicBool::new(false);
    let shared = machine.cli().join("state.db-shm");
    std::thread::scope(|scope| {
        for _ in 0..2 {
            scope.spawn(|| {
                while !done.load(std::sync::atomic::Ordering::Relaxed) {
                    if let Ok(file) = fs::File::options().write(true).open(&shared) {
                        for _ in 0..64 {
                            let _ = file.set_len(0);
                        }
                    }
                }
            });
        }
        let ran = std::panic::catch_unwind(|| {
            let mut client = machine.client();
            for turn in 0..12 {
                let mut more = json!({
                    "home": home(json!({"records": [["state.db", "t", "path"]]})),
                });
                if fences() && turn % 2 == 0 {
                    more["fence"] = machine.fence(&[&machine.cli()], &[]);
                }
                let said = client.ran(&machine, "echo \"$CLI/s/old\"", more);
                assert_eq!(said.code(), 0, "{turn}: {said:?}");
            }
        });
        done.store(true, std::sync::atomic::Ordering::Relaxed);
        ran.unwrap();
    });
    other.ok(
        "turns.stdin",
        json!({"turn": waiting["turn"], "data": b64("still\n"), "eof": true}),
    );
    let said = other.ended(&waiting["sub"]);
    assert_eq!(said.text(), "here\nstill\n", "{said:?}");
    nothing_left(&machine);
}

/// REQ-COGANCHOR-027: every path of a table is said again, however many it has.
#[test]
fn req_coganchor_027_every_row_of_a_database_is_said_again() {
    let machine = Machine::new();
    machine.has("s/old", "a\n");
    let mut client = machine.client();
    let (handle, at) = opened(&mut client);
    let made = machine.root.join("made.db");
    let mut database = rusqlite::Connection::open(&made).unwrap();
    let all = database.transaction().unwrap();
    all.execute("create table t (path text)", []).unwrap();
    for number in -700_i64..700 {
        let path = at.join("s/old").display().to_string();
        all.execute(
            "insert into t (rowid, path) values (?, ?)",
            (number * 3, path),
        )
        .unwrap();
    }
    for (number, other) in [(i64::MIN, "s/old"), (i64::MAX, "s/old"), (1, "s/none")] {
        let path = at.join(other).display().to_string();
        all.execute("insert into t (rowid, path) values (?, ?)", (number, path))
            .unwrap();
    }
    all.commit().unwrap();
    drop(database);
    let keys = json!({
        "at": at, "own": [["s", "back"]], "records": [["s/*.db", "t", "path"]],
    });
    let script = format!("cp '{}' \"$CLI/s/of.db\"", made.display());
    client.ran(&machine, &script, json!({"home": home(keys)}));
    client.ok("homes.close", json!({"home": handle}));
    let database = rusqlite::Connection::open(machine.cli().join("s/of.db")).unwrap();
    let mut said = database
        .prepare("select path, count(*) from t group by path order by 2")
        .unwrap();
    let said = said
        .query_map([], |row| Ok((row.get(0)?, row.get(1)?)))
        .unwrap();
    let said: Vec<(String, i64)> = said.map(Result::unwrap).collect();
    let is = |at: &Path, name: &str| at.join(name).display().to_string();
    let wanted = vec![(is(&at, "s/none"), 1), (is(&machine.cli(), "s/old"), 1402)];
    assert_eq!(said, wanted);
}

/// However deep a program makes its home, nothing of it
/// stays, a copy of a sign-in least of all.
#[test]
fn a_home_goes_however_deep_it_is() {
    let machine = Machine::holding(Some(256));
    machine.has("creds", "secret\n");
    machine.has("s/creds", "secret\n");
    let keys = json!({"rewrites": ["creds"], "own": [["s", ""]], "copies": ["s/creds"]});
    let script = "cd \"$CLI\"; deep=0; while [ $deep -lt 1500 ]; do \
                  mkdir a && cd -P a || exit 1; deep=$((deep + 1)); done; echo made";
    let said = homed(&machine, script, keys.clone(), json!({}));
    assert_eq!(said.text(), "made\n", "{said:?}");
    nothing_left(&machine);
    let mut client = machine.client();
    let (handle, at) = opened(&mut client);
    let mut keys = keys;
    keys["at"] = json!(at);
    let said = client.ran(&machine, script, json!({"home": home(keys)}));
    assert_eq!(said.text(), "made\n", "{said:?}");
    client.ok("homes.close", json!({"home": handle}));
    nothing_left(&machine);
}

/// REQ-COGANCHOR-027: a file goes back as large as it is, and takes no more room than it did.
#[cfg(target_os = "linux")]
#[test]
fn req_coganchor_027_a_file_with_nothing_in_most_of_it_goes_back_as_it_is() {
    let machine = Machine::new();
    machine.has("s/old", "a\n");
    let said = homed(
        &machine,
        "cd \"$CLI/s\"; printf start > big; printf end | \
         dd of=big bs=1 seek=17179869184 conv=notrunc 2>/dev/null; echo made",
        json!({"own": [["s", "back"]]}),
        json!({}),
    );
    assert_eq!(said.text(), "made\n", "{said:?}");
    nothing_left(&machine);
    let back = fs::File::open(machine.cli().join("s/big")).unwrap();
    let seen = back.metadata().unwrap();
    assert_eq!(seen.len(), 17_179_869_184 + 3);
    assert!(seen.blocks() < 4096, "{}", seen.blocks());
    use std::os::unix::fs::FileExt as _;
    let mut start = [1; 6];
    back.read_exact_at(&mut start, 0).unwrap();
    assert_eq!(&start, b"start\0");
    let mut end = [1; 4];
    back.read_exact_at(&mut end, 17_179_869_183).unwrap();
    assert_eq!(&end, b"\0end");
}
