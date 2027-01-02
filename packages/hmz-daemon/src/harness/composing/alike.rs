//! Rules said by any names of their paths come to what they come to as the disk has those.

use std::path::{Path, PathBuf};

use super::fence::{Fence, Machine};
use super::judged::Judged;
use super::judged::told::{
    self, GIVEN, MISSING, Missing, Plainly, Random, Said, TREE, VOLUME, World, placed, said, tree,
};
use super::session::{Seen, level};
use crate::wire::harness::Access;

/// The two are mended together.
#[test]
fn what_judges_a_path_is_one_text_with_the_controllers() {
    macro_rules! both {
        ($name:literal) => {
            [
                include_str!($name),
                include_str!(concat!("../../../../coganchor/src/fence/", $name)),
            ]
        };
    }
    for [ours, theirs] in [both!("judged.rs"), both!("told.rs")] {
        assert!(
            ours == theirs,
            "copy the one that was mended over the other"
        );
    }
}

fn drawn(said: &Said) -> Result<Seen, String> {
    Ok(Seen::of(&fenced(said)?))
}

fn fenced(said: &Said) -> Result<Fence, String> {
    let mut machine = Machine::known();
    machine.home = Some(PathBuf::from(&said.home));
    let access = |one: &str| match one {
        "none" => Access::None,
        "read" => Access::Read,
        _ => Access::Write,
    };
    let rules = said.rules.iter();
    let rules = rules
        .map(|(path, one)| (path.clone(), access(one)))
        .collect();
    let fence = Fence::of(rules, true, Path::new(&said.work), Vec::new(), &machine);
    let mut fence = fence.map_err(|why| format!("{why:?}"))?;
    fence.grants(&[], std::slice::from_ref(&said.state));
    Ok(fence)
}

/// All that was asked, and what of that was answered otherwise than for the rules as on disk.
fn counted(sets: usize, seed: u64) -> ([usize; 3], Vec<String>) {
    let within = &within();
    let mut random = Random(seed);
    let (mut asked, mut wrong) = ([0; 3], Vec::new());
    for _ in 0..sets / 20 {
        let world = World::new(within, &mut random);
        for _ in 0..20 {
            let [plain, other] = world.draws(&mut random);
            let (is, again) = match (drawn(&plain), drawn(&other)) {
                (Ok(is), Ok(again)) => (is, again),
                (Err(_), Err(_)) => continue,
                (is, again) => {
                    let (is, again) = (is.err(), again.err());
                    wrong.push(format!("{other:?}: {again:?}, and {is:?} as on disk"));
                    continue;
                }
            };
            let ways = plain.by_the_ways_of(&other);
            let by_ways = (ways != plain).then(|| drawn(&ways).unwrap());
            let by_ways = by_ways.as_ref().unwrap_or(&is);
            let rules = [Plainly::of(&plain, &plain), Plainly::of(&plain, &other)];
            for (path, way) in world
                .asked()
                .iter()
                .flat_map(|at| [(at, false), (at, true)])
            {
                let volume = if way { VOLUME } else { "" };
                let at = world.at(path);
                let by = world.other(&mut random, path, way);
                let plain = format!("{volume}{at}");
                let want = level(Some(&is), Path::new(&plain));
                let found = level(Some(&again), Path::new(&by));
                asked[want as usize] += 1;
                // By the volume, what the rules as on disk give where the same are by that.
                let same = match way {
                    true => level(Some(by_ways), Path::new(&plain)),
                    false => want,
                };
                if same != found {
                    wrong.push(format!("{by}: {found:?} for {same:?} by {other:?}"));
                }
                // By the rules alone: no more than they give, and all of it where the volume is
                // known to take for one what it does.
                for (found, rules) in [want, found].into_iter().zip(&rules) {
                    let (found, most) = match way {
                        false => (found as usize, rules.level(&at)),
                        // What a Mac is granted for what it has on the way is not in the rules.
                        true if cfg!(target_os = "macos") => continue,
                        true => (found as usize, rules.by_volume(&at)),
                    };
                    let is_less = |most| world.is_known() && found < most;
                    if let Some(most) = most.filter(|most| found > *most || is_less(*most)) {
                        wrong.push(format!("{by}: {found} for {most} of {other:?}"));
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
    let given = [0, 1, 2].map(|at| all.iter().map(|(asked, _)| asked[at]).sum::<usize>());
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

/// REQ-HRNDRV-050.
#[cfg(not(target_os = "macos"))]
#[test]
fn rules_come_to_what_they_do_as_on_disk_whatever_they_are_said_as() {
    holds_what_is_drawn();
}

/// A directory no fence grants, or keeps, for what it is.
fn within() -> PathBuf {
    let program = std::env::current_exe().unwrap();
    program.ancestors().nth(2).unwrap().to_owned()
}

fn named(level: Access) -> &'static str {
    match level {
        Access::None => "none",
        Access::Read => "read",
        Access::Write => "write",
    }
}

fn holds_what_is_given() {
    let (_tree, root, _put) = tree(&within(), Some(true), TREE);
    for (case, rules, given) in GIVEN {
        let seen = drawn(&said(&root, rules, "elsewhere")).unwrap();
        for (path, want) in *given {
            assert_eq!(
                given_of(&seen, &placed(&root, path)),
                *want,
                "{case}: {path}"
            );
        }
    }
}

fn given_of(seen: &Seen, at: &str) -> &'static str {
    named(level(Some(seen), Path::new(at)))
}

/// REQ-HRNDRV-050.
#[cfg(not(target_os = "macos"))]
#[test]
fn each_rule_is_held_by_any_name_of_its_path() {
    holds_what_is_given();
}

/// A rule that gives nothing more than the one above it grants nothing where a link of it leads.
#[cfg(not(target_os = "macos"))]
#[test]
fn a_rule_through_a_link_grants_nothing_of_its_own() {
    grants_nothing_through_a_link();
}

fn grants_nothing_through_a_link() {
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
        let seen = drawn(&said(&root, &rules, "elsewhere")).unwrap();
        let at = |name: &str| given_of(&seen, &format!("{root}/u/p/q/{name}"));
        assert_eq!([at("real/x"), at("other")], ["none", "read"], "{said_as}");
    }
}

/// Names that differ in case alone are two where a volume says so, and there each has its own: of
/// directories, and of files.
#[cfg(not(target_os = "macos"))]
#[test]
fn a_volume_that_tells_cases_apart_has_a_rule_for_each() {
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
        let seen = drawn(&said(root, &rules, "elsewhere")).unwrap();
        for (name, want) in [
            ("CAF\u{c9}/x", upper),
            ("caf\u{e9}/x", lower),
            ("file/CAFE\u{301}", upper),
            ("file/cafe\u{301}", lower),
        ] {
            assert_eq!(
                given_of(&seen, &format!("{root}/u/{name}")),
                want,
                "{kept}: {name}"
            );
        }
    }
}

/// Names that a volume tells apart, where it does not say so or not all that it does: a rule that
/// gives the one takes nothing from a rule that keeps the other, and gives none of that.
#[cfg(not(target_os = "macos"))]
#[test]
fn what_is_kept_is_given_by_no_rule_of_a_name_beside_it() {
    use super::judged::told::{Disk, Finds};

    for (folds, finds, [kept, given]) in [
        (None, Finds::Cased, ["a", "A"]),
        (Some(true), Finds::Simply, ["Masse", "Ma\u{df}e"]),
        (Some(true), Finds::Simply, ["\u{1c90}", "\u{10d0}"]),
        (Some(true), Finds::Simply, ["\u{1f7}", "\u{1bf}"]),
        (Some(true), Finds::Letters, ["caf\u{e9}", "cafe\u{301}"]),
        (Some(false), Finds::Exact, ["caf\u{e9}", "cafe\u{301}"]),
    ] {
        for [kept, given] in [[kept, given], [given, kept]] {
            let all = [kept, given].map(|one| format!("p/{one}"));
            let (_tree, root, _put) = tree(&within(), folds, &all.each_ref().map(String::as_str));
            let _told = told::put(Disk::new(root.clone().into(), folds).by(finds));
            let [shut, open] = [kept, given].map(|one| format!("@/p/{one}"));
            let rules = [
                ("/", "read"),
                ("@/p", "write"),
                (&shut, "none"),
                (&open, "write"),
            ];
            let seen = drawn(&said(&root, &rules, "elsewhere")).unwrap();
            let of = |name: &str| given_of(&seen, &format!("{root}/p/{name}/x"));
            assert_eq!(
                [of(kept), of(given)],
                ["none", "write"],
                "{kept} and {given}"
            );
            // What is kept to reading beneath the other is so for itself, in a program's wall too.
            let (of, at) = (format!("{open}/x"), format!("{root}/p/{given}/x"));
            let rules = [("/", "write"), (shut.as_str(), "none"), (&of, "read")];
            let fence = fenced(&said(&root, &rules, "elsewhere")).unwrap();
            assert_eq!(given_of(&Seen::of(&fence), &at), "read", "{given}");
            assert!(fence.keep.contains(&at), "{given}");
            // The work is in the one, and the other is given to write.
            let rules = [("/", "read"), (open.as_str(), "write")];
            let work = format!("{root}/p/{kept}");
            let said_of = Said {
                work,
                ..said(&root, &rules, "elsewhere")
            };
            let seen = drawn(&said_of).unwrap();
            assert_eq!(
                [
                    given_of(&seen, &format!("{root}/p/{kept}/x")),
                    given_of(&seen, &at)
                ],
                ["read", "write"],
                "{kept}"
            );
            // The work is in the one, and the other kept.
            let rules = [("/", "read"), (".", "write"), (shut.as_str(), "none")];
            let work = format!("{root}/p/{given}");
            let said = Said {
                work,
                ..said(&root, &rules, "elsewhere")
            };
            let seen = drawn(&said).unwrap();
            assert_eq!(
                given_of(&seen, &format!("{root}/p/{kept}/x")),
                "none",
                "{kept}"
            );
        }
    }
}

/// A rule gives what is not there yet by the names alone that its volume surely takes for its own,
/// and once the other of two is there too.
#[cfg(not(target_os = "macos"))]
#[test]
fn what_is_not_there_yet_is_given_by_no_name_that_may_be_another() {
    use super::judged::told::Disk;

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
    let rule = format!("@/p/{name}");
    let rules = [("/", "read"), ("@/p", "read"), (rule.as_str(), "write")];
    let seen = drawn(&said(root, &rules, "elsewhere")).unwrap();
    let of = |name: &str| given_of(&seen, &format!("{root}/p/{name}/x"));
    let want = if is_one { "write" } else { "read" };
    let case = format!("{finds:?}: {other} for {name}, {is_there}");
    assert_eq!([of(name), of(other)], ["write", want], "{case}");
}

/// A path of another machine is what it is said as: nothing of it is asked of this one, beneath it
/// or on the way to it.
#[cfg(not(target_os = "macos"))]
#[test]
fn a_path_of_another_machine_is_compared_as_it_is_said() {
    tells_another_machine_by_what_is_said();
}

fn tells_another_machine_by_what_is_said() {
    let (_tree, root, _put) = tree(&within(), Some(true), &["u"]);
    let there = |at: &str| Judged::elsewhere(&format!("{root}/{at}"));
    for (one, other) in [("u", "U"), ("u/caf\u{e9}", "u/cafe\u{301}")] {
        assert!(!there(&format!("{one}/x")).is_under(&there(other)));
        assert!(!there(one).join("a/x").is_under(&there(one).join("A")));
    }
    let by_volume = Judged::elsewhere(&format!("{VOLUME}{root}/u"));
    assert!(by_volume.way().is_empty());
    assert!(!by_volume.is_under(&there("u")));
}

/// The same of a volume of a Mac itself, by what the system says of it.
#[cfg(target_os = "macos")]
mod on_a_mac {
    use super::super::judged::told::Finds;
    use super::*;

    /// What a name that is not there yet is given by is asked of a volume of each kind.
    #[test]
    fn what_is_not_there_yet_is_given_by_no_name_that_may_be_another() {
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
    fn a_path_of_another_machine_is_compared_as_it_is_said() {
        tells_another_machine_by_what_is_said();
    }

    /// REQ-HRNDRV-050.
    #[test]
    fn rules_come_to_what_they_do_as_on_disk_whatever_they_are_said_as() {
        holds_what_is_drawn();
    }

    /// REQ-HRNDRV-050.
    #[test]
    fn each_rule_is_held_by_any_name_of_its_path() {
        holds_what_is_given();
    }

    #[test]
    fn the_state_of_a_cli_opens_nothing_that_is_kept_in_it() {
        opens_nothing_in_a_state();
    }

    #[test]
    fn a_rule_through_a_link_grants_nothing_of_its_own() {
        grants_nothing_through_a_link();
    }

    #[test]
    fn a_volume_that_tells_cases_apart_has_a_rule_for_each() {
        let volume = told::Image::new(&within(), told::Image::CASED);
        tells_cases_apart(&volume.root());
    }
}

/// Where the system says of a path what cannot be of it, a fence with a rule on it is refused, and
/// so is what is asked for by it.
#[cfg(not(target_os = "macos"))]
#[test]
fn what_the_system_does_not_tell_of_is_refused() {
    use super::judged::told::Disk;

    for other in ["/.vol/1/2", "/elsewhere/else", "no/path"] {
        let (_tree, root, _put) = tree(&within(), Some(true), &["u/astray", "u/shut"]);
        let mut disk = Disk::new(root.clone().into(), Some(true));
        disk.astray = Some((format!("{root}/u/astray").into(), other.into()));
        let _told = told::put(disk);
        let rules = [("/", "write"), ("@/u/astray", "none")];
        let why = drawn(&said(&root, &rules, "elsewhere")).err();
        assert!(why.is_some_and(|why| why.contains("u/astray")), "{other}");
        let rules = [("/", "write"), ("@/u/shut", "none")];
        let seen = drawn(&said(&root, &rules, "elsewhere")).unwrap();
        let level = |at: &str| named(level(Some(&seen), Path::new(&format!("{root}/u/{at}/x"))));
        assert_eq!(
            [level("astray"), level("other")],
            ["none", "write"],
            "{other}"
        );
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
            let fence = fenced(&said).unwrap();
            // The controller is told of it, and that alone.
            assert_eq!(fence.deny, [placed(&root, kept)], "{said:?}");
            let seen = Seen::of(&fence);
            for (at, want) in [
                ("state/x", "write"),
                ("state/kept/x", "none"),
                ("beside/x", above),
            ] {
                let at = format!("{root}/u/{at}");
                assert_eq!(given_of(&seen, &at), want, "{at} of {said:?}");
            }
        }
        // At the very path of the state it is granted, as it is wherever it lies.
        let rules = [("/", above), ("@/state", "none")];
        let seen = drawn(&said(&root, &rules, "elsewhere")).unwrap();
        assert_eq!(
            given_of(&seen, &format!("{root}/state/x")),
            "write",
            "{above}"
        );
    }
}
