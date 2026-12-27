//! Whose a file is once a rewind was cut off, by what kind it is, what was done to it before and
//! since, and whether anybody saw that rewind end: the next one makes it be what it is asked for, or
//! leaves it to its owner, or changes nothing at all and names it.

use std::time::Duration;

use super::spared::is_down;
use super::*;

/// What there is where a rewind was cut off, or none was under way.
#[derive(Clone, Copy, Debug)]
struct Row {
    /// Whether the files were edited before, or put there.
    is_edited: bool,
    cut: Option<Cut>,
    to: To,
}

#[derive(Clone, Copy, Debug)]
struct Cut {
    is_half: bool,
    since: Since,
    end: End,
}

#[derive(Clone, Copy, Debug, PartialEq)]
enum Since {
    Untouched,
    /// Somebody wrote it anew.
    Own,
    /// Somebody left the beginning alone of what the rewind wrote.
    Shorter,
}

#[derive(Clone, Copy, Debug, PartialEq)]
enum End {
    Known,
    Unknown,
    /// Nobody saw it, but that of another after it.
    OfAnother,
}

#[derive(Clone, Copy, Debug, PartialEq)]
enum To {
    First,
    Last,
    Snapshot,
}

/// The kinds of file, each with its name: tracked, tracked and git told not to look at it in either
/// way, such a one that is the same in both commits, ignored, and where a submodule was never made.
/// The last two are in the first commit alone.
const PLAIN: &str = "plain";
const ASSUMED: &str = "d/assumed";
const SKIPPED: &str = "d/skipped";
const STEADY: &str = "d/steady";
const IGNORED: &str = "i/ignored";
const WITHIN: &str = "sub/within";

const LAST: &str = "last\n";
const RECORDED: &str = "recorded\n";
const MINE: &str = "mine\n";
const SINCE: &str = "mine since\n";
const SHORTER: &str = "first first";

fn first() -> String {
    "first ".repeat(3000)
}

fn is_marked(kind: &str) -> bool {
    [ASSUMED, SKIPPED, STEADY].contains(&kind)
}

fn is_in_last(kind: &str) -> bool {
    ![IGNORED, WITHIN].contains(&kind)
}

/// What the commit or the snapshot has.
fn has(kind: &str, row: Row) -> Option<String> {
    match row.to {
        To::First if kind != STEADY => Some(first()),
        _ if !is_in_last(kind) => None,
        To::Snapshot if row.is_edited => Some(RECORDED.to_owned()),
        _ => Some(LAST.to_owned()),
    }
}

/// What is to be there, or nothing where nobody can tell whose it is.
fn wanted(kind: &str, row: Row, now: Option<&String>) -> Option<Option<String>> {
    let has = has(kind, row);
    if kind == PLAIN || is_marked(kind) && row.to == To::Snapshot {
        return Some(has);
    }
    if row.is_edited {
        return Some(now.cloned());
    }
    let Some(cut) = row.cut else { return Some(has) };
    // No rewind to the first commit writes what is the same there.
    let end = if kind == STEADY { End::Known } else { cut.end };
    match (cut.since, end) {
        (Since::Own, _) | (Since::Shorter, End::Known) => Some(now.cloned()),
        (Since::Untouched, End::Known) => Some(has),
        _ => (now == has.as_ref()).then_some(has),
    }
}

/// Has a rewind to the first commit be cut off as it has written the files.
async fn cuts(afar: &Afar, kinds: &[&str], cut: Cut, first: &str) {
    let half = |kind: &&str| {
        format!(
            "[ $(($(wc -c <{kind}))) -lt 9000 ] || {{ head -c 7000 <{kind} >.git/cut; cat .git/cut >{kind}; }}\n"
        )
    };
    let after = match cut.is_half {
        true => kinds.iter().map(half).collect(),
        false => ":".to_owned(),
    };
    if cut.end == End::Known {
        is_killed_at(afar, "-u", Some(&after));
    } else {
        is_down(afar, &after);
    }
    afar.env.rewind(first, false).await.unwrap_err();
    afar.mends();
}

/// Has one more rewind be cut off, before it does anything.
async fn cuts_another(afar: &Afar) {
    let once = afar.tree.at.with_file_name("once");
    let script = format!(
        "[ -e {0} ] || {{ : >{0}; kill -KILL 0; }}\nexec '$0' \"$@\"",
        once.display()
    );
    afar.has("git", &script);
    afar.env.rewind("HEAD", false).await.unwrap_err();
    assert!(once.exists());
    afar.mends();
}

async fn passes(kinds: &[&str], row: Row, is_removed: bool) {
    let afar = Afar::new().await;
    let tree = &afar.tree;
    let told = format!("{kinds:?}, {row:?}, {is_removed}");
    let all = |said: &str| kinds.iter().for_each(|kind| tree.puts(kind, said));
    let there = || -> Vec<_> { kinds.iter().map(|kind| tree.reads(kind)).collect() };
    all(&first());
    if kinds.contains(&STEADY) {
        tree.puts(STEADY, LAST);
    }
    tree.puts("other", "first\n");
    tree.commits();
    for kind in kinds {
        if is_in_last(kind) {
            tree.puts(kind, LAST);
        } else {
            tree.git(&["rm", "-q", kind]);
        }
    }
    tree.puts("other", LAST);
    tree.commits();
    if kinds.contains(&WITHIN) {
        tree.links("sub");
        tree.git(&["reset", "-q", "--soft", "HEAD~2"]);
        tree.git(&["commit", "-qm", "last"]);
    }
    tree.git(&["update-ref", "refs/heads/first", "HEAD~1"]);
    tree.git(&["update-ref", "refs/heads/last", "HEAD"]);
    tree.puts(".git/info/exclude", "i/\n");
    for (kind, mark) in [
        (ASSUMED, "--assume-unchanged"),
        (STEADY, "--assume-unchanged"),
        (SKIPPED, "--skip-worktree"),
    ] {
        if kinds.contains(&kind) {
            tree.git(&["update-index", mark, kind]);
        }
    }
    if row.is_edited {
        let edited = kinds.iter().filter(|kind| is_in_last(kind));
        edited.for_each(|kind| tree.puts(kind, RECORDED));
    }
    let kept = afar.env.snapshot(Some("kept")).await.unwrap();
    if row.is_edited {
        all(MINE);
    }
    if let Some(cut) = row.cut {
        cuts(&afar, kinds, cut, "first").await;
        assert_eq!(
            tree.reads(PLAIN).unwrap().len(),
            if cut.is_half { 7000 } else { 18000 }
        );
        if cut.since != Since::Untouched {
            if cut.end != End::Known {
                tokio::time::sleep(Duration::from_millis(1100)).await;
            }
            all(if cut.since == Since::Own {
                SINCE
            } else {
                SHORTER
            });
        }
        if cut.end == End::OfAnother {
            cuts_another(&afar).await;
        }
    }

    let now = there();
    let mut held: Vec<_> = kinds
        .iter()
        .zip(&now)
        .map(|(kind, now)| wanted(kind, row, now.as_ref()))
        .collect();
    let (to, at) = match row.to {
        To::First => ("first", "first"),
        To::Last => ("last", "last"),
        To::Snapshot => (kept.as_str(), "last"),
    };
    if held.contains(&None) {
        for _ in 0..2 {
            let why = afar.env.rewind(to, false).await.unwrap_err().to_string();
            assert!(why.contains("nothing was rewound"), "{told}: {why}");
            assert!(why.contains("remove") && why.contains("`touch`"), "{why}");
            for (kind, held) in kinds.iter().zip(&held) {
                assert_eq!(why.contains(kind), held.is_none(), "{told}: {kind}: {why}");
            }
            assert_eq!(there(), now, "{told}");
        }
        for ((kind, now), held) in kinds.iter().zip(&now).zip(&mut held) {
            if held.is_some() {
                continue;
            }
            let at = tree.at.join(kind);
            if is_removed {
                fs::remove_file(at).unwrap();
                *held = Some(has(kind, row));
            } else {
                let file = fs::File::options().write(true).open(at).unwrap();
                file.set_modified(std::time::SystemTime::now()).unwrap();
                *held = Some(now.clone());
            }
        }
    }
    // And again, as one that is whole leaves nothing in doubt.
    for is_again in [false, true] {
        for (kind, held) in kinds.iter().zip(&mut held) {
            if is_again && row.to == To::First && !is_in_last(kind) {
                // It is tracked by now, and no longer ignored.
                *held = Some(has(kind, row));
            }
        }
        let said = afar.env.rewind(to, false).await;
        assert!(said.is_ok(), "{told}: {said:?}");
        for ((kind, held), now) in kinds.iter().zip(&held).zip(there()) {
            assert!(held.as_ref() == Some(&now), "{told}: {kind} is {now:.20?}");
        }
        let heads = ["HEAD", at].map(|one| tree.git(&["rev-parse", one]));
        assert_eq!(heads[0], heads[1], "{told}");
        assert!(tree.is_tidy(), "{told}");
    }
    afar.env.close().await;
}

/// Each row there is, to one of the three: where nothing is ignored, and where all there is may be in
/// doubt.
async fn passes_all(to: To) {
    tokio::join!(
        passes_rows(&[PLAIN, ASSUMED, STEADY], to),
        passes_rows(&[PLAIN, SKIPPED, IGNORED, WITHIN], to),
    );
}

async fn passes_rows(kinds: &[&str], to: To) {
    use End::*;
    use Since::*;
    let mut cuts = vec![None];
    for end in [Known, Unknown, OfAnother] {
        for (is_half, since) in [
            (false, Untouched),
            (true, Untouched),
            (false, Own),
            (false, Shorter),
        ] {
            cuts.push(Some(Cut {
                is_half,
                since,
                end,
            }));
        }
    }
    for is_edited in [false, true] {
        for cut in &cuts {
            let cut = *cut;
            let row = Row { is_edited, cut, to };
            passes(kinds, row, false).await;
            let is_told = |cut: Cut| cut.end == Known || cut.since == Own;
            if !is_edited && !cut.is_none_or(is_told) {
                passes(kinds, row, true).await;
            }
        }
    }
}

#[tokio::test]
async fn req_daemon_034_a_file_is_the_commits_or_its_owners_after_a_rewind_was_cut_off() {
    passes_all(To::Last).await;
}

#[tokio::test]
async fn req_daemon_034_a_file_is_the_commits_or_its_owners_where_the_same_is_asked_for_again() {
    passes_all(To::First).await;
}

#[tokio::test]
async fn req_daemon_034_a_file_is_the_snapshots_or_its_owners_after_a_rewind_was_cut_off() {
    passes_all(To::Snapshot).await;
}

/// Though nothing is ignored, and the rewind ended half way by itself.
#[tokio::test]
async fn req_daemon_034_what_a_rewind_that_failed_wrote_is_no_edit() {
    for mark in ["--assume-unchanged", "--skip-worktree"] {
        let tree = Tree::new();
        for said in ["one\n", "two\n"] {
            for name in ["a", "d/a", "f"] {
                tree.puts(name, said);
            }
            tree.commits();
        }
        tree.git(&["update-index", mark, "f"]);
        tree.puts("a", "mine\n");
        let closed = tree.at.join("d");
        fs::set_permissions(&closed, fs::Permissions::from_mode(0o555)).unwrap();
        let said = tree.rewinds("", "HEAD~1", false).await;
        fs::set_permissions(&closed, fs::Permissions::from_mode(0o755)).unwrap();
        if said.is_ok() {
            eprintln!("skipped: this user may write to a directory that is read-only");
            return;
        }
        tree.rewinds("", "HEAD", false).await.unwrap();
        for name in ["a", "d/a", "f"] {
            assert_eq!(tree.reads(name).as_deref(), Some("two\n"), "{name}, {mark}");
        }
        assert!(tree.is_tidy());
    }
}

/// An edit is spared because git was told not to look at the file, and only as long as it is.
#[tokio::test]
async fn req_daemon_034_an_edit_git_looks_at_again_is_not_spared() {
    for mark in ["assume-unchanged", "skip-worktree"] {
        let afar = Afar::new().await;
        let tree = &afar.tree;
        tree.puts("f", "one\n");
        for said in ["one\n", "two\n"] {
            tree.puts("a", said);
            tree.commits();
        }
        tree.git(&["update-index", &format!("--{mark}"), "f"]);
        tree.puts("f", "mine\n");
        is_killed_at(&afar, "-u", None);
        afar.env.rewind("HEAD~1", false).await.unwrap_err();
        afar.mends();
        assert_eq!(tree.reads("f").as_deref(), Some("mine\n"));
        tree.git(&["update-index", &format!("--no-{mark}"), "f"]);
        afar.env.rewind("HEAD~1", false).await.unwrap();
        assert_eq!(tree.reads("f").as_deref(), Some("one\n"), "{mark}");
        assert_eq!(tree.status(), "");
        assert!(tree.is_tidy());
        afar.env.close().await;
    }
}

/// A name that a program could take for an option is a name.
#[tokio::test]
async fn req_daemon_034_a_file_written_half_way_is_told_whatever_its_name_begins_with() {
    let names = ["-x.env", "--help.env", "-", "d/-x.env"];
    for to in ["first", "last"] {
        let afar = Afar::new().await;
        let tree = &afar.tree;
        for name in names {
            tree.puts(name, &first());
        }
        tree.commits();
        tree.git(&["branch", "first"]);
        tree.git(&["rm", "-qr", "."]);
        tree.commits();
        tree.puts(".git/info/exclude", "*.env\n-\n");
        tree.git(&["branch", "last"]);
        let half =
            |name: &&str| format!("head -c 7000 <'./{name}' >.git/cut; cat .git/cut >'./{name}'\n");
        let after: String = names.iter().map(half).collect();
        is_killed_at(&afar, "-u", Some(&after));
        afar.env.rewind("first", false).await.unwrap_err();
        afar.mends();
        for name in names {
            assert_eq!(tree.reads(name).unwrap().len(), 7000, "{name}");
        }
        afar.env.rewind(to, false).await.unwrap();
        for name in names {
            let held = (to == "first").then(first);
            assert!(tree.reads(name) == held, "{name} of {to}");
        }
        assert_eq!(tree.status(), "");
        assert!(tree.is_tidy());
        afar.env.close().await;
    }
}

/// Has the names be ignored files of the first commit that the last is without, and a rewind to the
/// first be cut off once it has written them, which nobody sees.
async fn doubts(afar: &Afar, puts: impl Fn()) {
    let tree = &afar.tree;
    tree.puts("a", "one\n");
    puts();
    tree.commits();
    tree.git(&["branch", "first"]);
    tree.git(&["rm", "-qr", "."]);
    tree.puts("a", "two\n");
    tree.commits();
    tree.git(&["branch", "last"]);
    // In no commit, so a rewind takes them away from nobody.
    tree.puts(".git/info/exclude", "*.env\n");
    is_down(afar, ":");
    afar.env.rewind("first", false).await.unwrap_err();
    afar.mends();
}

fn touches(tree: &Tree, args: &[&str]) {
    let mut touch = Command::new("touch");
    let said = touch.args(args).current_dir(&tree.at).output().unwrap();
    assert!(said.status.success(), "{args:?}: {said:?}");
}

/// What is said is the name itself, whatever shell the machine has, or in quotes and as git shows it.
#[tokio::test]
async fn req_daemon_034_a_file_in_doubt_is_named_as_it_is() {
    let plain = ["\u{79d8}\u{5bc6}.env", "a\\nb.env", "100%d.env", "-n.env"];
    let odd = ["x\ny.env"];
    for shell in [None, found("bash")] {
        let afar = Afar::new().await;
        let tree = &afar.tree;
        if let Some(shell) = shell {
            let sh = tree.at.with_file_name("sh");
            std::os::unix::fs::symlink(shell, &sh).unwrap();
            *afar.double.sh.lock().unwrap() = Some(sh);
        }
        let all = plain.iter().chain(&odd);
        doubts(&afar, || {
            all.clone().for_each(|name| tree.puts(name, "one\n"))
        })
        .await;
        let why = afar
            .env
            .rewind("last", false)
            .await
            .unwrap_err()
            .to_string();
        let (said, _) = why.split_once(" may be yours").unwrap();
        for name in ["./-n.env", "\"x\\ny.env\""] {
            assert!(said.contains(name), "{name}: {why}");
        }
        // As they are said they are to be touched.
        let (_, said) = said.rsplit_once(": ").unwrap();
        let (quoted, said): (Vec<_>, Vec<_>) =
            said.split(", ").partition(|one| one.starts_with('"'));
        assert_eq!((quoted.len(), said.len()), (1, 4), "{why}");
        touches(tree, &[&said[..], &odd[..]].concat());
        afar.env.rewind("last", false).await.unwrap();
        for name in all {
            assert_eq!(tree.reads(name).as_deref(), Some("one\n"), "{name}");
        }
        assert_eq!(tree.reads("a").as_deref(), Some("two\n"));
        assert_eq!(tree.status(), "");
        assert!(tree.is_tidy());
        afar.env.close().await;
    }
}

/// A link is somebody's by what was done to it, and not to what it leads to, be that another's or
/// not there.
#[tokio::test]
async fn req_daemon_034_a_link_is_told_by_itself() {
    let links = [
        ("l.env", "/etc/passwd"),
        ("gone.env", "gone"),
        ("d/up.env", "../../later"),
    ];
    for is_seen in [false, true] {
        let afar = Afar::new().await;
        let tree = &afar.tree;
        let later = tree.at.with_file_name("later");
        fs::write(&later, "").unwrap();
        let makes = || {
            fs::create_dir_all(tree.at.join("d")).unwrap();
            for (name, to) in links {
                std::os::unix::fs::symlink(to, tree.at.join(name)).unwrap();
            }
        };
        doubts(&afar, makes).await;
        tokio::time::sleep(Duration::from_millis(1100)).await;
        fs::write(&later, "written since\n").unwrap();
        let why = afar
            .env
            .rewind("last", false)
            .await
            .unwrap_err()
            .to_string();
        assert!(why.contains("`touch -h`"), "{why}");
        assert!(why.contains("or make it anew"), "{why}");
        for (name, _) in links {
            assert!(why.contains(name), "{name}: {why}");
        }
        if is_seen {
            let [(anew, to), touched @ ..] = links;
            fs::remove_file(tree.at.join(anew)).unwrap();
            std::os::unix::fs::symlink(to, tree.at.join(anew)).unwrap();
            for (name, _) in touched {
                touches(tree, &["-h", name]);
            }
        } else {
            for (name, _) in links {
                fs::remove_file(tree.at.join(name)).unwrap();
            }
        }
        afar.env.rewind("last", false).await.unwrap();
        for (name, to) in links {
            let held = fs::read_link(tree.at.join(name)).ok();
            assert_eq!(held, is_seen.then(|| to.into()), "{name}");
        }
        assert!(!tree.at.join("gone").exists());
        assert_eq!(tree.status(), "");
        assert!(tree.is_tidy());
        afar.env.close().await;
    }
}

/// So is one of which the end was seen: what it leads to may be written at any time.
#[tokio::test]
async fn req_daemon_034_a_link_a_killed_rewind_made_goes_though_what_it_leads_to_is_new() {
    let afar = Afar::new().await;
    let tree = &afar.tree;
    let later = tree.at.with_file_name("later");
    fs::write(&later, "").unwrap();
    tree.puts("a", "one\n");
    std::os::unix::fs::symlink(&later, tree.at.join("l.env")).unwrap();
    tree.commits();
    tree.git(&["rm", "-q", "l.env"]);
    tree.puts(".gitignore", "*.env\n");
    tree.commits();
    is_killed_at(&afar, "-u", Some(":"));
    afar.env.rewind("HEAD~1", false).await.unwrap_err();
    afar.mends();
    tokio::time::sleep(Duration::from_millis(1100)).await;
    fs::write(&later, "written since\n").unwrap();
    afar.env.rewind("HEAD", false).await.unwrap();
    assert!(fs::symlink_metadata(tree.at.join("l.env")).is_err());
    assert_eq!(tree.status(), "");
    assert!(tree.is_tidy());
    afar.env.close().await;
}
