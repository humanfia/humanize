use std::io;

use super::*;
use crate::catalog::names::{LOCAL, OFFICIAL, USER};
use crate::catalog::source::Source;
use crate::catalog::verses::{Flowverse, TAGS};

fn names(all: &[Flowverse]) -> Vec<&str> {
    all.iter().map(|one| one.name.as_str()).collect()
}

fn named(held: &Fixture, name: &str) -> Flowverse {
    held.catalog.flowverse(name).unwrap()
}

fn has(said: Result<Flowverse, String>, why: &str) {
    let said = said.unwrap_err();
    assert!(said.contains(why), "{said}");
}

#[test]
fn three_places_are_always_there() {
    let held = Fixture::new();
    let all = held.catalog.flowverses();
    assert_eq!(names(&all), [OFFICIAL, LOCAL, USER]);
    assert_eq!(all[0].url, "git+https://github.com/humanfia/flowverse");
    assert_eq!(
        (all[0].fetched, all[0].fixed, all[0].kind()),
        (false, true, "git")
    );
    assert_eq!(all[1].at, held.local(""));
    assert_eq!((all[2].at.clone(), all[2].fetched), (held.mine(""), true));
    assert_eq!(names(&held.catalog.nearest()), [USER, OFFICIAL]);
    for one in &all {
        assert_eq!(held.catalog.problem(one), "");
        has(
            held.catalog.remove(&one.name).map(|_| one.clone()),
            "is always here",
        );
    }
    assert_eq!(held.catalog.whence(&all[1]), "your own flows in .hmz/flows");
}

#[test]
fn a_ref_among_ones_own_flows_names_a_flowverse() {
    let held = Fixture::new();
    let there = held.at("there");
    verse(&there, ".");
    refers(&held.mine("zeta"), "git+file:///srv/z", "flowverse");
    refers(
        &held.mine("deep/down/alpha"),
        there.to_str().unwrap(),
        "flowverse",
    );
    refers(&held.local("near"), "https://x.test/v.tar.gz", "flowverse");
    refers(&held.mine("beside"), "./content", "flowverse");
    verse(&held.mine("beside/content"), ".");
    fs::create_dir_all(held.catalog.kept("orphan")).unwrap();
    let all = held.catalog.flowverses();
    assert_eq!(
        names(&all),
        [
            OFFICIAL, "alpha", "beside", "near", "zeta", "orphan", LOCAL, USER
        ]
    );
    let of = |at: usize| {
        (
            all[at].kind(),
            all[at].fetched,
            held.catalog.origin(&all[at]),
        )
    };
    assert_eq!(of(0), ("git", false, "builtin"));
    assert_eq!(of(1), ("path", true, "user"));
    assert_eq!(of(2), ("path", true, "user"));
    assert_eq!(all[2].at, held.mine("beside").join("./content"));
    assert_eq!(of(3), ("archive", false, "workspace"));
    assert_eq!(of(4), ("git", false, "user"));
    assert_eq!(of(5), ("", false, "user"));
    assert_eq!(of(6), ("", true, ""));
    assert_eq!(
        held.catalog.problem(&all[5]),
        "no ref names it any more; remove it"
    );
    assert!(held.catalog.remove("orphan").unwrap());
    assert!(held.catalog.flowverse("orphan").is_none());
}

#[test]
fn a_ref_whose_name_is_taken_is_passed_over() {
    let held = Fixture::new();
    refers(&held.local("same"), "git+file:///srv/a", "flowverse");
    refers(&held.mine("deep/same"), "git+file:///srv/b", "flowverse");
    refers(&held.mine("official"), "git+file:///srv/c", "flowverse");
    refers(&held.mine("x/deeper"), "git+file:///srv/d", "flowverse");
    refers(&held.mine("deeper"), "git+file:///srv/e", "flowverse");
    refers(&held.mine("no name"), "git+file:///srv/f", "flowverse");
    assert_eq!(named(&held, "same").url, "git+file:///srv/b");
    assert_eq!(named(&held, "deeper").url, "git+file:///srv/e");
    let passed: Vec<(PathBuf, String)> = held
        .catalog
        .passed_over()
        .into_iter()
        .map(|one| (one.at, one.why))
        .collect();
    let of = |at: &str| held.mine(at).display().to_string();
    assert_eq!(
        passed,
        [
            (
                held.mine("no name"),
                "'no name' is not a flowverse name".to_owned()
            ),
            (
                held.mine("official"),
                "official is always a flowverse of its own; name the directory otherwise"
                    .to_owned()
            ),
            (
                held.mine("x/deeper"),
                format!("{} names a flowverse deeper already", of("deeper"))
            ),
            (
                held.local("same"),
                format!("{} names a flowverse same already", of("deep/same"))
            ),
        ]
    );
    let user = named(&held, USER);
    assert_eq!(held.catalog.index(&user).skipped.len(), 3);
    assert_eq!(held.catalog.index(&named(&held, LOCAL)).skipped.len(), 1);
}

/// In the quotes of TOML that ask for the fewest escapes.
#[test]
fn a_ref_holds_any_url_as_it_was_said() {
    for (name, quotes) in [
        ("plain", "\""),
        ("it's", "\""),
        (r#"a"b"#, "'"),
        (r"a\b", "'"),
        (r#"a"b\c'd"#, "'''"),
    ] {
        let held = Fixture::new();
        let there = held.at(name);
        verse(&there, ".");
        let url = there.to_str().unwrap();
        assert_eq!(held.catalog.add(url, "mine").unwrap().url, url);
        let text = fs::read_to_string(held.mine("mine").join(manifest::FILE)).unwrap();
        let said = text.lines().last().unwrap();
        assert_eq!(said, format!("url = {quotes}{url}{quotes}"));
        let read: toml::Value = toml::from_str(&text).unwrap();
        assert_eq!(read["ref"]["url"].as_str(), Some(url));
    }
}

#[test]
fn a_repository_is_added_fetched_again_and_removed() {
    let held = Fixture::new();
    let theirs = held.repository("srv/theirs.git");
    verse(&theirs.0.join("sub"), "flows");
    let first = theirs.commit();
    let url = format!(" git+{}@main#sub ", theirs.url());
    let one = held.catalog.add(&url, "").unwrap();
    assert_eq!(
        (one.name.as_str(), one.kind(), one.fetched),
        ("sub", "git", true)
    );
    assert_eq!(git::standing(&one.at), first);
    let text = fs::read_to_string(held.mine("sub").join(manifest::FILE)).unwrap();
    let url = url.trim();
    assert_eq!(
        text,
        format!("format = \"0\"\ntype = \"ref\"\n\n[ref]\nof = \"flowverse\"\nurl = \"{url}\"\n")
    );
    has(
        held.catalog.add(url, ""),
        "there is already a flowverse called 'sub'",
    );
    assert_eq!(held.catalog.add(url, "mine").unwrap().name, "mine");

    let tags = held.catalog.kept("sub").join(TAGS);
    fs::write(&tags, "{}").unwrap();
    fs::write(one.at.join("sub/hmz.toml"), "edited").unwrap();
    assert!(named(&held, "sub").is_edited());
    theirs.write("sub/more", "");
    let second = theirs.commit();
    let one = held.catalog.fetch("sub").unwrap();
    assert_eq!(git::standing(&one.at), second);
    assert!(!one.is_edited() && !tags.exists());

    fs::write(held.mine("sub/notes.md"), "mine").unwrap();
    assert!(held.catalog.remove("sub").unwrap());
    assert!(!held.catalog.kept("sub").exists());
    assert!(!held.mine("sub/hmz.toml").exists() && held.mine("sub/notes.md").exists());
    assert!(!held.catalog.remove("sub").unwrap());
    assert!(held.catalog.remove("mine").unwrap());
    assert!(!held.mine("mine").exists());
}

/// REQ-DAEMON-042: the ref a URL names is what is cloned and fetched again, whatever its
/// repository is left at.
#[test]
fn the_ref_a_flowverse_names_is_what_is_fetched() {
    let held = Fixture::new();
    let theirs = held.repository("srv/theirs.git");
    verse(&theirs.0, "flows");
    theirs.commit();
    let moves = |to: &str| {
        theirs.git(&["checkout", "--quiet", "-B", "next"]);
        theirs.write("said", to);
        let next = theirs.commit();
        theirs.git(&["checkout", "--quiet", "main"]);
        assert_ne!(theirs.git(&["rev-parse", "HEAD"]), next);
        next
    };
    let first = moves("first");
    let url = format!("git+{}@next", theirs.url());
    let one = held.catalog.add(&url, "theirs").unwrap();
    assert_eq!(git::standing(&one.at), first);
    let second = moves("second");
    let one = held.catalog.fetch("theirs").unwrap();
    assert_eq!(git::standing(&one.at), second);
}

/// One that is listed and holds none says what is wrong with it, as it is listed and as its flows
/// are.
#[test]
fn a_flowverse_listed_says_why_it_lists_nothing() {
    let held = Fixture::new();
    let (bare, lone) = (held.at("bare"), held.at("lone"));
    fs::create_dir(&bare).unwrap();
    flow(&lone, "x");
    refers(&held.mine("bare"), bare.to_str().unwrap(), "flowverse");
    refers(&held.mine("lone"), lone.to_str().unwrap(), "flowverse");
    refers(&held.mine("gone"), "/nowhere/gone", "flowverse");
    for (name, why) in [
        ("bare", "has no hmz.toml"),
        ("lone", "is a flow, not a flowverse"),
        ("gone", "there is nothing at /nowhere/gone"),
    ] {
        let one = named(&held, name);
        let index = held.catalog.index(&one);
        for said in [held.catalog.problem(&one), index.error] {
            assert!(said.ends_with(why), "{name}: {said}");
        }
        assert!(index.flows.is_empty());
    }
}

#[test]
fn every_flowverse_is_fetched_but_for_one_written_into() {
    let held = Fixture::new();
    let theirs = held.repository("srv/theirs.git");
    verse(&theirs.0, "flows");
    let first = theirs.commit();
    // Written into as well, so that nothing outside this machine is asked for the official one.
    let all = [
        (OFFICIAL, true),
        ("clean", false),
        ("edited", true),
        ("committed", false),
    ];
    for (name, edited) in all {
        if name != OFFICIAL {
            let url = format!("git+{}", theirs.url());
            refers(&held.mine(name), &url, "flowverse");
        }
        let to = named(&held, name).at;
        git::clone(git::Named::ByUser, &theirs.url(), &to, None).unwrap();
        if edited {
            fs::write(to.join(manifest::FILE), "edited").unwrap();
        }
    }
    let gone = format!("git+file://{}", held.at("nowhere").display());
    refers(&held.mine("aside"), &gone, "flowverse");
    let second = theirs.commit();
    let own = Repository(named(&held, "committed").at);
    own.write("mine", "mine");
    let own = own.commit();
    held.catalog.fetch_every();
    let stands = |name: &str| git::standing(&named(&held, name).at);
    assert_eq!([stands("clean"), stands("committed")], [second, own]);
    // Once more, over what a fetch and not a clone left.
    let third = theirs.commit();
    held.catalog.fetch_every();
    assert_eq!(stands("clean"), third);
    assert_eq!([stands("edited"), stands(OFFICIAL)], [first.clone(), first]);
    assert!(!named(&held, "aside").fetched);
}

/// REQ-DAEMON-045 (No network): what somebody asks of a flowverse does not wait for the fetch of a
/// start, whose host does not answer.
#[test]
fn the_fetch_of_a_start_gives_way_to_what_is_asked() {
    let held = Fixture::new();
    // Written into, so that nothing outside this machine is asked for the official one.
    let theirs = held.repository("srv/theirs.git");
    verse(&theirs.0, "flows");
    theirs.commit();
    let to = named(&held, OFFICIAL).at;
    git::clone(git::Named::ByUser, &theirs.url(), &to, None).unwrap();
    fs::write(to.join(manifest::FILE), "edited").unwrap();
    let does: [&dyn Fn(); 2] = [
        &|| has(held.catalog.fetch("team"), "unable to access"),
        &|| assert!(held.catalog.remove("team").unwrap()),
    ];
    for does in does {
        // Whoever comes first is told nothing, and whoever comes next is sent away.
        let host = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("git+https://{}/x", host.local_addr().unwrap());
        let (asks, asked) = std::sync::mpsc::channel();
        std::thread::spawn(move || {
            let _silent = host.accept().unwrap();
            asks.send(()).unwrap();
            host.incoming().for_each(drop);
        });
        refers(&held.mine("team"), &url, "flowverse");
        git::clone(
            git::Named::ByUser,
            &theirs.url(),
            &named(&held, "team").at,
            None,
        )
        .unwrap();
        std::thread::scope(|scope| {
            let fetches = scope.spawn(|| held.catalog.fetch_every());
            asked.recv().unwrap();
            let since = std::time::Instant::now();
            does();
            let took = since.elapsed();
            assert!(took < std::time::Duration::from_secs(20), "{took:?}");
            fetches.join().unwrap();
        });
    }
    assert!(!held.catalog.kept("team").exists());
}

#[test]
fn a_directory_or_an_archive_is_added_where_it_is() {
    let held = Fixture::new();
    let there = held.at("team-flows");
    verse(&there, ".");
    let one = held.catalog.add(there.to_str().unwrap(), "").unwrap();
    assert_eq!((one.name.as_str(), &one.at), ("team-flows", &there));
    let packed = held.at("packed.tar");
    let mut made = tar::Builder::new(fs::File::create(&packed).unwrap());
    made.append_dir_all("top", &there).unwrap();
    made.finish().unwrap();
    let one = held.catalog.add(packed.to_str().unwrap(), "").unwrap();
    assert_eq!((one.name.as_str(), one.kind()), ("packed", "path"));
    assert_eq!(held.catalog.problem(&one), "");
}

#[test]
fn what_is_no_flowverse_is_not_added_and_leaves_nothing() {
    let held = Fixture::new();
    let empty = held.repository("srv/empty");
    empty.commit();
    let flowish = held.repository("srv/flowish");
    flow(&flowish.0, "x");
    flowish.commit();
    let of = |one: &Repository, more: &str| format!("git+{}{more}", one.url());
    for (url, name, why) in [
        ("  ".to_owned(), "", "no flowverse to add"),
        ("ftp://x.test/v".to_owned(), "", "is not git+<url>"),
        ("git+http://x.test/v".to_owned(), "", "git+http is refused"),
        (
            "owner/repo".to_owned(),
            "",
            "is a relative path; name it whole",
        ),
        ("git+file:///srv/x".to_owned(), OFFICIAL, "always listed"),
        ("git+file:///srv/x".to_owned(), LOCAL, "always listed"),
        (
            "git+file:///srv/x".to_owned(),
            "../up",
            "not a flowverse name",
        ),
        (of(&empty, ""), "", "is no flowverse: "),
        (of(&empty, "#sub"), "", "has no directory sub"),
        (of(&flowish, ""), "", "is a flow, not a flowverse"),
        (of(&empty, "@none"), "", "none"),
        (
            held.at("nowhere").display().to_string(),
            "",
            "there is nothing at",
        ),
    ] {
        has(held.catalog.add(&url, name), why);
        assert_eq!(held.catalog.flowverses().len(), 3, "{url}");
        let left = |at: PathBuf| at.read_dir().map_or(0, Iterator::count);
        assert_eq!(left(held.mine("")), 0, "{url}");
        assert_eq!(left(held.catalog.kept("")), 0, "{url}");
    }
}

#[test]
fn a_clone_is_kept_by_its_whole_source_whoever_signs_in() {
    let held = Fixture::new();
    let placed = |url: &str| {
        refers(&held.mine("team"), url, "flowverse");
        named(&held, "team")
    };
    let first = placed("git+https://first@GitHub.com/org/repo.git@main#catalog");
    let second = placed("git+https://second@github.com/org/repo@main#catalog");
    assert_eq!(first.at, second.at);
    let Some(Source::Git(of)) = &second.source else {
        panic!("{second:?}");
    };
    assert_eq!(of.url, "https://second@github.com/org/repo");
    let other = placed("git+https://second@github.com/org/repo@main#other");
    assert_ne!(first.at, other.at);
    let (one, two) = (
        placed("https://x.test/a/v.zip"),
        placed("https://x.test/b/v.zip"),
    );
    assert_ne!(one.at, two.at);
    assert!(one.at.ends_with("v.zip"));
}

#[test]
fn what_cannot_be_fetched_says_why() {
    let held = Fixture::new();
    fs::create_dir_all(held.catalog.kept("bare")).unwrap();
    for (name, why) in [
        ("nothing", "no flowverse called 'nothing'"),
        (
            LOCAL,
            "a directory of flows of your own, .hmz/flows; there is nothing to fetch",
        ),
        ("bare", "a flowverse nothing names any more; remove it"),
    ] {
        has(held.catalog.fetch(name), why);
    }
}

/// One in an archive is had again as it is fetched, and what cannot be leaves the one there is.
#[test]
fn an_archive_is_downloaded_again_as_it_is_fetched() {
    let runtime = tokio::runtime::Runtime::new().unwrap();
    let _within = runtime.enter();
    let held = Fixture::new();
    refers(
        &held.mine("team"),
        "https://u:tok@localhost:1/v.tar",
        "flowverse",
    );
    let at = named(&held, "team").at;
    fs::create_dir_all(at.parent().unwrap()).unwrap();
    fs::write(&at, "before").unwrap();
    assert!(named(&held, "team").fetched);
    has(
        held.catalog.fetch("team"),
        &format!(
            "https://***@localhost:1/v.tar could not be downloaded: <urlopen error [Errno {}] \
             Connection refused>",
            libc::ECONNREFUSED
        ),
    );
    assert_eq!(fs::read_to_string(&at).unwrap(), "before");
}

/// A flow kept in an archive is found by its id, and what only is called one is passed over.
#[test]
fn a_flow_in_an_archive_is_one_of_its_place() {
    let held = Fixture::new();
    fs::create_dir_all(held.mine("")).unwrap();
    let file = fs::File::create(held.mine("x.zip")).unwrap();
    let mut packed = zip::ZipWriter::new(file);
    let options = zip::write::SimpleFileOptions::default();
    packed.start_file(manifest::FILE, options).unwrap();
    io::Write::write_all(&mut packed, flow_text("x", &["main"]).as_bytes()).unwrap();
    packed.finish().unwrap();
    fs::write(held.mine("junk.zip"), "no archive").unwrap();
    let user = named(&held, USER);
    let offers = held.catalog.offers(&user);
    let names: Vec<&str> = offers.iter().map(|one| one.name.as_str()).collect();
    assert_eq!(names, ["@user/x"]);
    let at = held.catalog.within(&user, "x").unwrap();
    let text = fs::read_to_string(at.join(manifest::FILE)).unwrap();
    assert_eq!(text, flow_text("x", &["main"]));
    let passed = held.catalog.flows_of(&user).skipped;
    let passed: Vec<PathBuf> = passed.into_iter().map(|one| one.at).collect();
    assert_eq!(passed, [held.mine("junk.zip")]);
    assert_eq!(held.catalog.within(&user, "junk"), None);
}

#[test]
fn a_place_offers_what_there_is_to_run() {
    let held = Fixture::new();
    flow(&held.local("b"), "b");
    put(&held.local("deep/a"), &flow_text("a", &["y", "x"]));
    flow(&held.local("deep/c/b"), "b");
    refers(&held.local("r"), "./x", "flow");
    let local = named(&held, LOCAL);
    let offers = held.catalog.offers(&local);
    let said: Vec<&str> = offers.iter().map(|one| one.name.as_str()).collect();
    assert_eq!(said, ["@local/a:x", "@local/a:y", "@local/b"]);
    assert_eq!(
        (offers[0].about.as_str(), offers[2].about.as_str()),
        ("", "About b")
    );
    let whys: Vec<String> = held
        .catalog
        .flows_of(&local)
        .skipped
        .into_iter()
        .map(|one| one.why)
        .collect();
    assert!(whys[0].contains("is a flow called b already"), "{whys:?}");
    assert_eq!(
        whys[1],
        "a ref to a flow is followed only inside a flowverse"
    );

    let at = held.catalog.within(&local, "a").unwrap();
    assert_eq!(at, held.local("deep/a"));
    assert_eq!(held.catalog.beside(&at, "b"), Some(held.local("b")));
    assert_eq!(held.catalog.within(&local, "none"), None);
    // One in no place is beside those of the directory it is in.
    flow(&held.at("loose/one"), "one");
    flow(&held.at("loose/two"), "two");
    let beside = |id: &str| held.catalog.beside(&held.at("loose/one"), id);
    assert_eq!(beside("two"), Some(held.at("loose/two")));
    assert_eq!(beside("b"), None);
}
