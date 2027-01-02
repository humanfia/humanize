//! Rules said by any names of their paths come to what they come to as the disk has those: by the
//! cog's judgement, and by the profile a program is walled in with.

use std::collections::HashMap;
use std::path::Path;

use super::judged::told::{
    self, Finds, GIVEN, MISSING, Missing, Plainly, Random, Said, TREE, VOLUME, World, placed, said,
    tree,
};
use super::private::Outside;
use super::seatbelt::{Sockets, profile};
use super::{Backend, Fence, seat};

/// What is asked of a profile.
const ASKED: [&str; 5] = [
    "file-read-data",
    "file-write-data",
    "file-write-create",
    "file-write-unlink",
    "process-exec",
];

/// A word of a profile, or a list of them.
#[derive(Debug)]
enum Word {
    Of(String),
    All(Vec<Word>),
}

impl Word {
    fn all(&self) -> &[Word] {
        match self {
            Word::All(all) => all,
            Word::Of(_) => &[],
        }
    }

    fn text(&self) -> &str {
        match self {
            Word::Of(text) => text,
            Word::All(_) => "",
        }
    }
}

fn words(text: &str) -> Vec<Word> {
    let mut stack: Vec<Vec<Word>> = vec![Vec::new()];
    let mut rest = text;
    while let Some(first) = rest.chars().next() {
        rest = &rest[first.len_utf8()..];
        match first {
            '(' => stack.push(Vec::new()),
            ')' => {
                let all = stack.pop().unwrap();
                stack.last_mut().unwrap().push(Word::All(all));
            }
            '"' => {
                let (text, after) = rest.split_once('"').unwrap();
                stack.last_mut().unwrap().push(Word::Of(text.to_owned()));
                rest = after;
            }
            one if one.is_whitespace() => {}
            one => {
                let end = rest.find(|one: char| one.is_whitespace() || "()\"".contains(one));
                let (more, after) = rest.split_at(end.unwrap_or(rest.len()));
                let word = Word::Of(format!("{one}{more}"));
                stack.last_mut().unwrap().push(word);
                rest = after;
            }
        }
    }
    stack.pop().unwrap()
}

/// The names of a path.
struct Names(Vec<String>);

impl Names {
    fn of(path: &str) -> Self {
        let names = path.split('/').filter(|one| !one.is_empty());
        Self(names.map(str::to_owned).collect())
    }
}

/// A path asked for, as on disk: its names, and how many of them are there.
struct Asked {
    names: Names,
    there: usize,
}

impl Asked {
    fn of(at: &str) -> Self {
        let there = Path::new(at)
            .ancestors()
            .find(|one| one.symlink_metadata().is_ok());
        Self {
            names: Names::of(at),
            there: there.map_or(0, |one| one.iter().count() - 1),
        }
    }
}

/// What a rule of a profile is of.
enum Filter {
    Subpath(Names),
    Literal(Names),
    Any(Vec<Filter>),
    All(Vec<Filter>),
    Not(Box<Filter>),
    Is(bool),
}

impl Filter {
    fn of(word: &Word, params: &HashMap<String, String>) -> Self {
        let (first, rest) = word.all().split_first().unwrap();
        let path = || match &rest[0] {
            Word::Of(path) => Names::of(path),
            named => Names::of(&params[named.all()[1].text()]),
        };
        let each = || rest.iter().map(|one| Self::of(one, params)).collect();
        match first.text() {
            "subpath" => Self::Subpath(path()),
            "literal" => Self::Literal(path()),
            "require-any" => Self::Any(each()),
            "require-all" => Self::All(each()),
            "require-not" => Self::Not(Box::new(Self::of(&rest[0], params))),
            // What is asked of is a directory.
            "vnode-type" => Self::Is(rest[0].text() == "DIRECTORY"),
            "regex" => Self::Is(false),
            other => panic!("{other}"),
        }
    }
}

/// A rule of a profile: whether it allows, what of, and where, which is anywhere where it is empty.
struct Rule {
    allows: bool,
    on: Vec<String>,
    filters: Vec<Filter>,
}

/// A profile, read as Seatbelt reads one: the last rule that holds decides.
struct Profile {
    rules: Vec<Rule>,
    finds: Finds,
}

impl Profile {
    fn of(fence: &Fence, finds: Finds) -> Self {
        let (text, params) = profile(fence, None, &Sockets::default());
        let params = params.into_iter().collect();
        let rules = words(&text);
        let rules = rules.iter().map(|rule| {
            let (head, rest) = rule.all().split_first().unwrap();
            let (on, filters): (Vec<&Word>, Vec<&Word>) =
                rest.iter().partition(|one| matches!(one, Word::Of(_)));
            let on = on.iter().map(|one| one.text().to_owned());
            let filters = filters.iter().map(|one| Filter::of(one, &params));
            (head.text() != "version").then(|| Rule {
                allows: head.text() == "allow",
                on: on.collect(),
                filters: filters.collect(),
            })
        });
        Self {
            rules: rules.flatten().collect(),
            finds,
        }
    }

    /// Whether `at` is `root` or beneath it. A name that is not there is one in another case too,
    /// letter for letter, where the volume has it so; any other is the one it has on disk. Neither
    /// form of an accent is taken for the other, nor a sharp s for two: nothing says that Seatbelt
    /// does.
    fn is_under(&self, at: &Asked, root: &Names) -> bool {
        let mut names = at.names.0.iter().enumerate();
        let lower = |one| self.finds.lower(one);
        root.0.iter().all(|one| {
            names.next().is_some_and(|(index, name)| {
                let is_cased = || name.chars().map(lower).eq(one.chars().map(lower));
                name == one || index >= at.there && is_cased()
            })
        })
    }

    fn holds(&self, filter: &Filter, at: &Asked) -> bool {
        match filter {
            Filter::Subpath(path) => self.is_under(at, path),
            Filter::Literal(path) => path.0.len() == at.names.0.len() && self.is_under(at, path),
            Filter::Any(all) => all.iter().any(|one| self.holds(one, at)),
            Filter::All(all) => all.iter().all(|one| self.holds(one, at)),
            Filter::Not(one) => !self.holds(one, at),
            Filter::Is(is) => *is,
        }
    }

    fn allows(&self, what: &str, at: &Asked) -> bool {
        let is_on = |one: &String| match one.strip_suffix('*') {
            Some(head) => what.starts_with(head),
            None => one == what || one == "default",
        };
        let said = self.rules.iter().rev().find(|rule| {
            let mut filters = rule.filters.iter();
            rule.on.iter().any(is_on)
                && (rule.filters.is_empty() || filters.any(|one| self.holds(one, at)))
        });
        said.is_some_and(|rule| rule.allows)
    }
}

/// What a fence of one saying comes to; why it is refused, where it is.
struct Drawn {
    outside: Outside,
    profile: Profile,
}

fn drawn(said: &Said, finds: Finds) -> Result<Drawn, String> {
    let of = Fence::of(
        &said.rules,
        true,
        &said.work,
        &said.home,
        "",
        &[],
        &[],
        std::slice::from_ref(&said.state),
    );
    let fence = of?.beside(&said.second, &said.home);
    let held = fence.protected(Backend::Seatbelt);
    let held = held.map_err(|why| super::policy::spelled(&why))?;
    let outside = Outside::of(&held).map_err(|why| why.to_string())?;
    let profiled = Fence {
        write: held.to_reach(None),
        ..held
    };
    Ok(Drawn {
        outside,
        profile: Profile::of(&profiled, finds),
    })
}

/// How many answers were nothing, reading and writing.
#[derive(Default)]
struct Given([usize; 3]);

impl Given {
    fn add(&mut self, [reads, writes]: [bool; 2]) {
        self.0[usize::from(reads) + usize::from(writes)] += 1;
    }
}

/// All that was asked, and what of that was answered otherwise than for the rules as on disk.
fn counted(sets: usize, seed: u64) -> (Given, Vec<String>) {
    let within = &within();
    let _held = seat::hold(Some(Vec::new()), None);

    let mut random = Random(seed);
    let (mut asked, mut wrong) = (Given::default(), Vec::new());
    for _ in 0..sets / 20 {
        let world = World::new(within, &mut random);
        let finds = world.volume.1;
        for _ in 0..20 {
            let [plain, other] = world.draws(&mut random);
            let (is, again) = match (drawn(&plain, finds), drawn(&other, finds)) {
                (Ok(is), Ok(again)) => (is, again),
                (Err(_), Err(_)) => continue,
                (is, again) => {
                    let (is, again) = (is.err(), again.err());
                    wrong.push(format!("{other:?}: {again:?}, and {is:?} as on disk"));
                    continue;
                }
            };
            let ways = plain.by_the_ways_of(&other);
            let by_ways = (ways != plain).then(|| drawn(&ways, finds).unwrap());
            let by_ways = by_ways.as_ref().unwrap_or(&is);
            let rules = [Plainly::of(&plain, &plain), Plainly::of(&plain, &other)];
            for path in world.asked() {
                let at = world.at(&path);
                // By the rules alone: no more than they give, and all of it where the volume is
                // known to take for one what it does.
                let differs = |[reads, writes]: [bool; 2], most: Option<usize>| {
                    let found = usize::from(reads) + usize::from(writes);
                    let is_less = |most| world.is_known() && found < most;
                    let most = most?;
                    (found > most || is_less(most)).then_some(())?;
                    Some(format!("of {at}: {found} for {most} by {other:?}"))
                };
                for way in [false, true] {
                    let volume = if way { VOLUME } else { "" };
                    let by = world.other(&mut random, &path, way);
                    let found = [(&is, format!("{volume}{at}")), (&again, by)].map(|(one, by)| {
                        [false, true].map(|write| one.outside.allows(&by, &[], write))
                    });
                    asked.add(found[0]);
                    for (found, rules) in found.into_iter().zip(&rules) {
                        let most = match way {
                            false => rules.level(&at),
                            // What a Mac is granted for what it has on the way is not in the rules.
                            true if cfg!(target_os = "macos") => None,
                            true => rules.by_volume(&at),
                        };
                        let how = if way { ", by the volume," } else { "" };
                        let told = differs(found, most).map(|one| format!("the cog{how} {one}"));
                        wrong.extend(told);
                    }
                    // By the volume, what the rules as on disk give where the same are by that.
                    let plain = format!("{volume}{at}");
                    let want = match way {
                        true => {
                            [false, true].map(|write| by_ways.outside.allows(&plain, &[], write))
                        }
                        false => found[0],
                    };
                    if want != found[1] {
                        let told = format!("{:?} for {want:?} by {other:?}", found[1]);
                        wrong.push(format!("the cog of {plain}: {told}"));
                    }
                }
                // What is there has one form of its accents, and what is not may be made in either.
                for form in &world.forms(&path) {
                    let at_of = Asked::of(form);
                    let of = |one: &Profile| ASKED.map(|what| one.allows(what, &at_of));
                    let (want, found) = (of(&is.profile), of(&again.profile));
                    asked.add([want[0], want[1]]);
                    for all in [want, found] {
                        let told = differs([all[0], all[1]], rules[0].level(&at));
                        wrong.extend(told.map(|one| format!("the profile {one}")));
                    }
                    if want != found {
                        let told = format!("{found:?} for {want:?} by {other:?}");
                        wrong.push(format!("the profile of {form}: {told}"));
                    }
                }
            }
        }
    }
    (asked, wrong)
}

/// How many sets of rules are drawn.
const SETS: usize = 600;

fn holds_what_is_drawn() {
    let all =
        (1..=4).map(|seed| std::thread::spawn(move || counted(SETS / 4, seed << 32 | 0x5eed)));
    let all: Vec<_> = all
        .collect::<Vec<_>>()
        .into_iter()
        .map(|one| one.join().unwrap())
        .collect();
    let given = [0, 1, 2].map(|at| all.iter().map(|(asked, _)| asked.0[at]).sum::<usize>());
    let asked: usize = given.iter().sum();
    let wrong: Vec<String> = all.into_iter().flat_map(|(_, wrong)| wrong).collect();
    let first = wrong.iter().take(5).cloned().collect::<Vec<_>>().join("\n");
    let first = first.replace(within().to_str().unwrap(), "");
    assert!(wrong.is_empty(), "{} of {asked}:\n{first}", wrong.len());
    assert!(
        given.iter().all(|one| one * 20 > asked),
        "{given:?} says little of each level"
    );
    println!("{asked} answers ({given:?}), each as on disk");
}

/// What a rule holds, it holds by any name of its path.
#[cfg(not(target_os = "macos"))]
#[test]
fn rules_come_to_what_they_do_as_on_disk_whatever_they_are_said_as() {
    holds_what_is_drawn();
}

/// A directory no fence grants, or keeps, for what it is: that of the program that runs is a store.
fn within() -> std::path::PathBuf {
    let program = std::env::current_exe().unwrap();
    program.ancestors().nth(2).unwrap().to_owned()
}

/// What the cog, and the profile, give of a path.
fn levels(drawn: &Drawn, at: &str, is: &str) -> [&'static str; 2] {
    let named = |read, write| match (read, write) {
        (_, true) => "write",
        (true, _) => "read",
        _ => "none",
    };
    let (cog, is) = (&drawn.outside, Asked::of(is));
    let allows = |what| drawn.profile.allows(what, &is);
    [
        named(cog.allows(at, &[], false), cog.allows(at, &[], true)),
        named(allows("file-read-data"), allows("file-write-data")),
    ]
}

fn holds_what_is_given() {
    let _held = seat::hold(Some(Vec::new()), None);
    let (_tree, root, _put) = tree(&within(), Some(true), TREE);
    for (case, rules, given) in GIVEN {
        let drawn = drawn(&said(&root, rules, "elsewhere/second"), Finds::Folded).unwrap();
        for (path, level) in *given {
            let [cog, profile] = levels(&drawn, &placed(&root, path), &placed(&root, path));
            assert_eq!(cog, *level, "{case}: {path}");
            // A program is judged by the system's own path alone, whatever it asks by.
            let is_by_volume = path.starts_with('%');
            assert!(
                is_by_volume || profile == *level,
                "{case}: {path}: {profile}"
            );
        }
    }
}

/// What a rule holds, it holds by any name of its path.
#[cfg(not(target_os = "macos"))]
#[test]
fn each_rule_is_held_by_any_name_of_its_path() {
    holds_what_is_given();
}

/// The same of a volume of a Mac itself, by what the system says of it.
#[cfg(target_os = "macos")]
mod on_a_mac {
    use std::os::unix::fs::OpenOptionsExt as _;
    use std::time::Duration;

    use super::*;

    /// What a rule holds, it holds by any name of its path.
    #[test]
    fn rules_come_to_what_they_do_as_on_disk_whatever_they_are_said_as() {
        holds_what_is_drawn();
    }

    /// What a rule holds, it holds by any name of its path.
    #[test]
    fn each_rule_is_held_by_any_name_of_its_path() {
        holds_what_is_given();
    }

    #[test]
    fn the_state_of_a_cli_opens_nothing_that_is_kept_in_it() {
        opens_nothing_in_a_state();
    }

    #[test]
    fn what_has_more_names_than_can_be_said_is_refused() {
        refuses_what_has_too_many_names();
    }

    /// What a name that is not there yet is given by is asked of a volume of each kind.
    #[test]
    fn what_is_not_there_yet_is_given_by_no_name_that_may_be_another() {
        let _held = seat::hold(Some(Vec::new()), None);
        for (made, by) in [
            (None, Finds::Folded),
            (Some(told::Image::CASED), Finds::Cased),
            (Some(told::Image::HFS), Finds::Simply),
            (Some(told::Image::EXFAT), Finds::Letters),
        ] {
            let image = made.map(|made| told::Image::new(&within(), made));
            let (_tree, here, _put) = tree(&within(), None, &[]);
            let root = image.as_ref().map_or(here, told::Image::root);
            // What one of elsewhere says of cases is its own to say.
            let of = MISSING.iter().filter(|one| one.1 == by);
            let of = of.filter(|one| by != Finds::Letters || !one.3);
            for (at, case) in of.enumerate() {
                let root = format!("{root}/{at}");
                std::fs::create_dir(&root).unwrap();
                gives_no_name_that_may_be_another(&root, case, false);
            }
        }
    }

    #[test]
    fn what_is_kept_past_a_link_is_kept_by_the_names_it_has_there() {
        let _held = seat::hold(Some(Vec::new()), None);
        let image = told::Image::new(&within(), told::Image::CASED);
        let (_tree, folds, _put) = tree(&within(), Some(true), &[]);
        keeps_past_a_link(&image.root(), &folds);
    }

    #[test]
    fn a_second_directory_is_held_to_the_rules_beneath_it() {
        holds_a_second_directory();
    }

    #[test]
    fn a_rule_through_a_link_grants_nothing_of_its_own() {
        grants_nothing_through_a_link();
    }

    /// Names that differ in case alone are two on a volume that says so: of directories, and of
    /// files.
    #[test]
    fn a_volume_that_tells_cases_apart_has_a_rule_for_each() {
        let _held = seat::hold(Some(Vec::new()), None);
        let volume = told::Image::new(&within(), told::Image::CASED);
        tells_cases_apart(&volume.root());
    }

    /// What a rule says by its number is held by every name of it, a directory that may be gone
    /// through and not listed too, and nothing beside it is.
    #[test]
    fn what_is_kept_by_its_number_is_kept_by_each_name_of_it() {
        use std::os::unix::fs::{MetadataExt as _, PermissionsExt as _};

        let _held = seat::hold(Some(Vec::new()), None);
        let all = ["u/drop/a.ini", "u/file.ini", "u/beside.ini"];
        let (_tree, root, _put) = tree(&within(), Some(true), &all);
        let drop = format!("{root}/u/drop");
        let opens = |mode| std::fs::set_permissions(&drop, std::fs::Permissions::from_mode(mode));
        opens(0o311).unwrap();
        for (kept, within) in [("u/drop", "/a.ini"), ("u/file.ini", "")] {
            let is = std::fs::symlink_metadata(format!("{root}/{kept}")).unwrap();
            let number = format!("/.vol/{}/{}", is.dev(), is.ino());
            let rules = [("/", "write"), (number.as_str(), "none")];
            let drawn = drawn(&said(&root, &rules, "elsewhere"), Finds::Folded).unwrap();
            let at = format!("{root}/{kept}{within}");
            for by in [
                at.clone(),
                at.to_uppercase(),
                format!("{VOLUME}{at}"),
                format!("{number}{within}"),
            ] {
                assert_eq!(levels(&drawn, &by, &at), ["none"; 2], "{by}");
            }
            let beside = format!("{root}/u/beside.ini");
            assert_eq!(levels(&drawn, &beside, &beside), ["write"; 2], "{kept}");
        }
        opens(0o755).unwrap();
    }

    /// Nothing is opened that a path is of: one that waits for a pipe to be read waits on.
    #[test]
    fn a_path_is_judged_and_what_is_there_left_alone() {
        let held = tempfile::tempdir_in(within()).unwrap();
        let at = held.path().canonicalize().unwrap().join("pipe");
        nix::unistd::mkfifo(&at, nix::sys::stat::Mode::S_IRWXU).unwrap();
        let writes = {
            let at = at.clone();
            std::thread::spawn(move || std::fs::OpenOptions::new().write(true).open(at).is_ok())
        };
        for _ in 0..50 {
            assert!(super::super::judged::Judged::of(at.to_str().unwrap()).is_told());
            std::thread::sleep(Duration::from_millis(10));
        }
        assert!(!writes.is_finished());
        // Now it is read.
        let reads = std::fs::OpenOptions::new()
            .read(true)
            .custom_flags(nix::libc::O_NONBLOCK)
            .open(&at);
        assert!(writes.join().unwrap());
        drop(reads);
    }
}

/// A second directory is held to each rule beneath it, as the work is.
#[cfg(not(target_os = "macos"))]
#[test]
fn a_second_directory_is_held_to_the_rules_beneath_it() {
    holds_a_second_directory();
}

fn holds_a_second_directory() {
    let _held = seat::hold(Some(Vec::new()), None);
    let (_tree, root, _put) = tree(&within(), Some(true), TREE);
    for kept in ["@/u/REF/kept", "%/u/ref/kept", "@/u/ref/KEPT"] {
        for access in ["read", "none"] {
            let rules = [("/", "read"), (".", "write"), (kept, access)];
            let drawn = drawn(&said(&root, &rules, "u/ref"), Finds::Folded).unwrap();
            let at = format!("{root}/u/ref/kept/x");
            assert_eq!(levels(&drawn, &at, &at), [access; 2], "{kept}");
            let at = format!("{root}/u/ref/x");
            assert_eq!(levels(&drawn, &at, &at), ["write"; 2], "{kept}");
        }
    }
}

/// Names that differ in case alone are two where a volume says so, and there each has its own: of
/// directories, and of files.
#[cfg(not(target_os = "macos"))]
#[test]
fn a_volume_that_tells_cases_apart_has_a_rule_for_each() {
    let _held = seat::hold(Some(Vec::new()), None);
    let (_tree, root, _put) = tree(&within(), Some(false), &[]);
    tells_cases_apart(&root);
}

fn tells_cases_apart(root: &str) {
    for name in ["u/CAF\u{c9}", "u/caf\u{e9}", "u/file"] {
        std::fs::create_dir_all(format!("{root}/{name}")).unwrap();
    }
    for name in ["CAF\u{c9}", "caf\u{e9}"] {
        std::fs::write(format!("{root}/u/file/{name}"), "held").unwrap();
    }
    for (kept, upper, lower) in [
        ("CAFE\u{301}", "none", "write"),
        ("cafe\u{301}", "write", "none"),
    ] {
        let (one, other) = (format!("@/u/{kept}"), format!("@/u/file/{kept}"));
        let rules = [
            ("/", "read"),
            ("@/u", "write"),
            (one.as_str(), "none"),
            (other.as_str(), "none"),
        ];
        let drawn = drawn(&said(root, &rules, "elsewhere"), Finds::Cased).unwrap();
        for (name, level) in [
            ("CAF\u{c9}/x", upper),
            ("caf\u{e9}/x", lower),
            ("file/CAF\u{c9}", upper),
            ("file/caf\u{e9}", lower),
        ] {
            let at = format!("{root}/u/{name}");
            assert_eq!(levels(&drawn, &at, &at), [level; 2], "{kept}: {name}");
        }
    }
}

/// Names that a volume tells apart, where it does not say so or not all that it does: a rule that
/// gives the one takes nothing from a rule that keeps the other, and gives none of that.
#[cfg(not(target_os = "macos"))]
#[test]
fn what_is_kept_is_given_by_no_rule_of_a_name_beside_it() {
    use super::judged::told::Disk;

    let _held = seat::hold(Some(Vec::new()), None);
    for (folds, finds, [kept, given]) in [
        (None, Finds::Cased, ["a", "A"]),
        (None, Finds::Cased, ["A", "a"]),
        (Some(true), Finds::Simply, ["Masse", "Ma\u{df}e"]),
        (Some(true), Finds::Simply, ["Ma\u{df}e", "Masse"]),
        (Some(true), Finds::Simply, ["\u{1c90}", "\u{10d0}"]),
        (Some(true), Finds::Simply, ["\u{1f7}", "\u{1bf}"]),
        (Some(true), Finds::Letters, ["caf\u{e9}", "cafe\u{301}"]),
        (Some(false), Finds::Exact, ["caf\u{e9}", "cafe\u{301}"]),
        (Some(false), Finds::Exact, ["cafe\u{301}", "caf\u{e9}"]),
    ] {
        let all = [kept, given].map(|one| format!("p/{one}"));
        let (_tree, root, _put) = tree(&within(), folds, &all.each_ref().map(String::as_str));
        let _told = told::put(Disk::new(root.clone().into(), folds).by(finds));
        let [shut, open] = [kept, given].map(|one| format!("@/p/{one}"));
        let (p, shut, open) = (("@/p", "write"), (shut.as_str(), "none"), open.as_str());
        let after = [("/", "read"), p, shut, (open, "write")];
        let before = [("/", "read"), p, (open, "write"), shut];
        let work = [("/", "read"), (".", "write"), shut];
        for (rules, work, is_given) in [
            (&after[..], "elsewhere", true),
            (&before, "elsewhere", false),
            (&work, all[1].as_str(), false),
        ] {
            let said = Said {
                work: format!("{root}/{work}"),
                ..said(&root, rules, "elsewhere")
            };
            let drawn = drawn(&said, Finds::Cased).unwrap();
            let at = |name: &str| format!("{root}/p/{name}/x");
            let of = |name: &str| levels(&drawn, &at(name), &at(name));
            assert_eq!(of(kept), ["none"; 2], "{kept} by {rules:?}");
            if is_given {
                assert_eq!(of(given), ["write"; 2], "{given} by {rules:?}");
            }
        }
        // Nor is a rule of the other taken away by one that gives as much of the one.
        let of = format!("{open}/x");
        let rules = [("/", "write"), (of.as_str(), "read"), (shut.0, "read")];
        let seen = drawn(&said(&root, &rules, "elsewhere"), Finds::Cased).unwrap();
        for name in [kept, given] {
            let at = format!("{root}/p/{name}/x");
            assert_eq!(levels(&seen, &at, &at), ["read"; 2], "{name}");
        }
        // What is given to write in the one gives the work, or a second directory, nothing in the
        // other.
        let rules = [("/", "read"), (open, "write")];
        for (work, second) in [(&all[0], "elsewhere"), (&"elsewhere".to_owned(), &all[0])] {
            let said = Said {
                work: format!("{root}/{work}"),
                ..said(&root, &rules, second)
            };
            let seen = drawn(&said, Finds::Cased).unwrap();
            for (name, level) in [(kept, "read"), (given, "write")] {
                let at = format!("{root}/p/{name}/x");
                assert_eq!(levels(&seen, &at, &at), [level; 2], "{name} of {work}");
            }
        }
        // Nor does a second directory in the one open what is kept in the other.
        let rules = [("/", "read"), (open, "none"), (shut.0, "write")];
        let seen = drawn(&said(&root, &rules, &all[0]), Finds::Cased).unwrap();
        let at = format!("{root}/p/{given}/x");
        assert_eq!(levels(&seen, &at, &at), ["none"; 2], "{given}");
        // What is kept to reading beneath the other is so for itself.
        let rules = [("/", "write"), shut, (&format!("{open}/x"), "read")];
        let seen = drawn(&said(&root, &rules, "elsewhere"), Finds::Cased).unwrap();
        let at = format!("{root}/p/{given}/x");
        assert_eq!(levels(&seen, &at, &at), ["read"; 2], "{given}");
    }
}

/// A rule gives what is not there yet by the names alone that its volume surely takes for its own,
/// and once the other of two is there too.
#[cfg(not(target_os = "macos"))]
#[test]
fn what_is_not_there_yet_is_given_by_no_name_that_may_be_another() {
    use super::judged::told::Disk;

    let _held = seat::hold(Some(Vec::new()), None);
    for case in MISSING {
        for is_there in [false, true] {
            let (_tree, root, _put) = tree(&within(), case.0, &[]);
            let _told = told::put(Disk::new(root.clone().into(), case.0).by(case.1));
            gives_no_name_that_may_be_another(&root, case, is_there);
        }
    }
}

fn gives_no_name_that_may_be_another(root: &str, case: &Missing, is_there: bool) {
    let (_, finds, [name, other], is_one) = *case;
    let there = if is_there { other } else { "" };
    std::fs::create_dir_all(format!("{root}/p/{there}")).unwrap();
    let case = format!("{finds:?}: {other} for {name}, {is_there}");
    let rule = format!("@/p/{name}");
    let of = |p: &str, access: &str| {
        let rules = [("/", "read"), ("@/p", p), (rule.as_str(), access)];
        let drawn = drawn(&said(root, &rules, "elsewhere"), finds).unwrap();
        [name, other].map(|name| {
            let at = format!("{root}/p/{name}/x");
            levels(&drawn, &at, &at)
        })
    };
    let [own, others] = of("read", "write");
    let want = if is_one { "write" } else { "read" };
    assert_eq!(others, [want; 2], "{case}");
    if !(is_one && is_there) {
        assert_eq!(own, ["write"; 2], "{case}");
    }
    // Nor is another that is there kept by the profile for being near to what is not.
    if !is_one && is_there {
        let [own, others] = of("write", "none");
        assert_eq!([own[1], others[1]], ["none", "write"], "{case}");
    }
}

/// What a link leads to is kept as where that is has names, whatever those are where the link is.
#[cfg(not(target_os = "macos"))]
#[test]
fn what_is_kept_past_a_link_is_kept_by_the_names_it_has_there() {
    use super::judged::told::Disk;

    let _held = seat::hold(Some(Vec::new()), None);
    let (_tree, root, _put) = tree(&within(), Some(false), &["cased", "folds"]);
    let [cased, folds] = ["cased", "folds"].map(|one| format!("{root}/{one}"));
    let mut disk = Disk::new(root.into(), Some(false));
    disk.mounted = Some((folds.clone().into(), Some(true), Finds::Folded));
    let _told = told::put(disk);
    keeps_past_a_link(&cased, &folds);
}

/// Of a directory on a volume that tells cases apart, and of one on a volume that folds names.
fn keeps_past_a_link(cased: &str, folds: &str) {
    let there = "ss1/ss2/ss3/ss4/ss5/ss6";
    std::fs::create_dir_all(format!("{folds}/{there}")).unwrap();
    std::os::unix::fs::symlink(folds, format!("{cased}/link")).unwrap();
    std::os::unix::fs::symlink(folds, format!("{folds}/link")).unwrap();
    let draws = |rule: String| {
        let rules = [("/", "read"), (folds, "write"), (rule.as_str(), "none")];
        drawn(&said(cased, &rules, "elsewhere"), Finds::Folded)
    };
    for link in [format!("{cased}/link"), format!("{folds}/link")] {
        // By more names than can be said, as it is where it is said by no link.
        for at in [&link, folds] {
            let why = draws(format!("{at}/ssassbssc\u{df}dssessf")).err();
            assert!(
                why.is_some_and(|why| why.contains("too many names")),
                "{at}"
            );
        }
        // By each of those there are.
        let drawn = draws(format!("{link}/ssassbssc\u{df}d")).unwrap();
        for name in [
            "ssassbssc\u{df}d",
            "\u{df}assb\u{1e9e}cSSd",
            "SSa\u{df}bSSc\u{1e9e}d",
        ] {
            let at = format!("{folds}/{name}/x");
            assert_eq!(levels(&drawn, &at, &at), ["none"; 2], "{link}: {name}");
        }
        // What is there has the one name that it has.
        let drawn = draws(format!("{link}/{there}/kept")).unwrap();
        for (name, level) in [("kept/x", "none"), ("other", "write")] {
            let at = format!("{folds}/{there}/{name}");
            assert_eq!(levels(&drawn, &at, &at), [level; 2], "{link}: {name}");
        }
    }
}

/// A rule that keeps what is not there yet, by more names than a wall could be told, has its fence
/// refused; once that is there it has one.
#[cfg(not(target_os = "macos"))]
#[test]
fn what_has_more_names_than_can_be_said_is_refused() {
    refuses_what_has_too_many_names();
}

fn refuses_what_has_too_many_names() {
    let _held = seat::hold(Some(Vec::new()), None);
    let (_tree, root, _put) = tree(&within(), Some(true), &["u/ssassassassassass"]);
    for (name, is_held) in [
        ("ssassassassass", true),
        ("ssassassassassass", true),
        ("ssassassassassassb", false),
        ("sssssssssssssssssssssssssssssssssssssssssssss", false),
    ] {
        for access in ["none", "read"] {
            let rule = format!("@/u/{name}");
            let rules = [("/", "read"), ("@/u", "write"), (rule.as_str(), access)];
            let why = drawn(&said(&root, &rules, "elsewhere"), Finds::Folded).err();
            let is_why = |why: &String| why.contains(name) && why.contains("too many names");
            assert_eq!(
                why.as_ref().map(is_why),
                (!is_held).then_some(true),
                "{name}"
            );
        }
    }
}

/// Where a volume does not say how it compares names, a rule that keeps is of every case of them,
/// and one that grants of none but its own.
#[cfg(not(target_os = "macos"))]
#[test]
fn a_volume_that_does_not_say_how_it_compares_names_gives_no_more() {
    let _held = seat::hold(Some(Vec::new()), None);
    let (_tree, root, _put) = tree(&within(), None, &["u/open", "u/shut"]);
    let rules = [
        ("/", "none"),
        ("@/u/open", "write"),
        ("@/u/open/shut", "none"),
    ];
    let drawn = drawn(&said(&root, &rules, "elsewhere"), Finds::Folded).unwrap();
    for (name, level) in [
        ("open/x", "write"),
        ("open/shut/x", "none"),
        ("open/SHUT/x", "none"),
        ("open/new/OPEN", "write"),
    ] {
        let at = format!("{root}/u/{name}");
        assert_eq!(levels(&drawn, &at, &at)[0], level, "{name}");
    }
    let rules = [("/", "none"), ("@/u/new", "write")];
    let drawn = super::alike::drawn(&said(&root, &rules, "elsewhere"), Finds::Folded).unwrap();
    for (name, level) in [("new/x", "write"), ("NEW/x", "none")] {
        let at = format!("{root}/u/{name}");
        assert_eq!(levels(&drawn, &at, &at)[0], level, "{name}");
    }
}

/// Where the system says of a path what cannot be of it, a fence with a rule on it is refused, and
/// so is what is asked for by it.
#[cfg(not(target_os = "macos"))]
#[test]
fn what_the_system_does_not_tell_of_is_refused() {
    use super::judged::told::Disk;

    let _held = seat::hold(Some(Vec::new()), None);
    for other in ["/.vol/1/2", "/elsewhere/else", "no/path"] {
        let (_tree, root, _put) = tree(&within(), Some(true), &["u/astray", "u/shut"]);
        let mut disk = Disk::new(root.clone().into(), Some(true));
        disk.astray = Some((format!("{root}/u/astray").into(), other.into()));
        let _told = told::put(disk);
        let rules = [("/", "write"), ("@/u/astray", "none")];
        let why = drawn(&said(&root, &rules, "elsewhere"), Finds::Folded).err();
        assert!(why.is_some_and(|why| why.contains("u/astray")), "{other}");
        let rules = [("/", "write"), ("@/u/shut", "none")];
        let drawn = drawn(&said(&root, &rules, "elsewhere"), Finds::Folded).unwrap();
        let level = |at: &str| {
            levels(
                &drawn,
                &format!("{root}/u/{at}/x"),
                &format!("{root}/u/{at}/x"),
            )
        };
        assert_eq!(level("astray")[0], "none", "{other}");
        assert_eq!(level("other")[0], "write", "{other}");
    }
}

/// A rule that gives nothing more than the one above it grants nothing where a link of it leads.
#[cfg(not(target_os = "macos"))]
#[test]
fn a_rule_through_a_link_grants_nothing_of_its_own() {
    grants_nothing_through_a_link();
}

fn grants_nothing_through_a_link() {
    let _held = seat::hold(Some(Vec::new()), None);
    let (_tree, root, _put) = tree(&within(), Some(true), &["u/p/q/real/x"]);
    std::os::unix::fs::symlink(format!("{root}/u/p/q/real"), format!("{root}/u/p/q/link")).unwrap();
    for said_as in ["@/u/p/q/link/x", "@/u/P/q/link/x", "%/u/p/q/link/x"] {
        let rules = [
            ("/", "read"),
            ("@/u/p", "none"),
            ("@/u/p/q", "read"),
            (said_as, "read"),
            ("@/u/p/q/real", "none"),
        ];
        let drawn = drawn(&said(&root, &rules, "elsewhere"), Finds::Folded).unwrap();
        let at = format!("{root}/u/p/q/real/x");
        assert_eq!(levels(&drawn, &at, &at), ["none"; 2], "{said_as}");
    }
}

/// What a CLI writes whatever the rules opens nothing that a rule keeps in it, where that is kept
/// beneath another such rule too, and by whatever link the one or the other is said.
#[cfg(not(target_os = "macos"))]
#[test]
fn the_state_of_a_cli_opens_nothing_that_is_kept_in_it() {
    opens_nothing_in_a_state();
}

fn opens_nothing_in_a_state() {
    let _held = seat::hold(Some(Vec::new()), None);
    let (_tree, root, _put) = tree(&within(), Some(true), &["u/state/kept", "u/beside"]);
    std::os::unix::fs::symlink(format!("{root}/u/state"), format!("{root}/u/link")).unwrap();
    for above in ["none", "read"] {
        for (state, kept) in [
            ("u/state", "@/u/state/kept"),
            ("u/link", "@/u/state/kept"),
            ("u/state", "@/u/link/kept"),
            ("u/link", "@/u/link/kept"),
        ] {
            let rules = [("/", above), (kept, "none")];
            let said = Said {
                state: format!("{root}/{state}"),
                ..said(&root, &rules, "elsewhere")
            };
            let drawn = drawn(&said, Finds::Folded).unwrap();
            for (at, level) in [
                ("state/x", "write"),
                ("state/kept/x", "none"),
                ("beside/x", above),
            ] {
                let at = format!("{root}/u/{at}");
                let [cog, profile] = levels(&drawn, &at, &at);
                assert_eq!(cog, level, "{at} of {said:?}");
                // The profile has a state that is a link by that name, and where it leads is added
                // as the wall is put up.
                let is_led = state == "u/link" && level == "write";
                assert!(is_led || profile == level, "{at} of {said:?}: {profile}");
            }
        }
        // At the very path of the state it is granted, as it is wherever it lies.
        let rules = [("/", above), ("@/state", "none")];
        let drawn = drawn(&said(&root, &rules, "elsewhere"), Finds::Folded).unwrap();
        let at = format!("{root}/state/x");
        assert_eq!(levels(&drawn, &at, &at), ["write"; 2], "{above}");
    }
}
