use super::*;
use crate::catalog::index::{Index, Listed};
use crate::catalog::installing::{Installed, RECORD, recorded};
use crate::catalog::verses::TAGS;
use crate::plugins::Kind;

fn index(held: &Fixture) -> Index {
    let theirs = held.catalog.flowverse("theirs").unwrap();
    held.catalog.index(&theirs)
}

fn listed(held: &Fixture, id: &str) -> Listed {
    let index = index(held);
    let skipped = index.skipped;
    let one = index.flows.into_iter().find(|one| one.id == id);
    one.unwrap_or_else(|| panic!("no {id}: {skipped:?}"))
}

fn versions(one: &Listed) -> Vec<&str> {
    one.versions
        .iter()
        .map(|one| one.version.as_str())
        .collect()
}

fn refused<T: std::fmt::Debug>(said: Result<T, String>, why: &str) {
    let said = said.unwrap_err();
    assert!(said.contains(why), "{said}");
}

/// A repository of the flow `x` in `x/`, tagged, and the commit of each tag.
fn tagged(held: &Fixture, name: &str, tags: &[&str]) -> (Repository, Vec<String>) {
    let one = held.repository(name);
    let commits = tags
        .iter()
        .map(|tag| {
            put(&one.0.join("x"), &flow_text("x", &["one", "two"]));
            one.write("x/version", tag);
            let commit = one.commit();
            one.git(&["tag", tag]);
            commit
        })
        .collect();
    (one, commits)
}

#[test]
fn a_flow_held_has_one_version_and_a_ref_its_tags() {
    let held = Fixture::new();
    let theirs = held.theirs();
    let (flows, commits) = tagged(
        &held,
        "srv/flows",
        &[
            "v1.0.0",
            "v1.1.0",
            "v2.0.0-rc.1",
            "x-v1.5.0",
            "y-v9.0.0",
            "other",
        ],
    );
    flow(&theirs.join("deep/er"), "inner");
    env_driver(&theirs.join("env"), "inner");
    let url = format!("git+{}#x", flows.url());
    refers(&theirs.join("x"), &url, "flow");
    let found = index(&held);
    assert_eq!(found.error, "");
    let ids: Vec<&str> = found.flows.iter().map(|one| one.id.as_str()).collect();
    assert_eq!(ids, ["inner", "x"]);
    let (inner, x) = (&found.flows[0], &found.flows[1]);
    assert_eq!(
        (inner.kind.as_str(), inner.path.as_str(), &inner.url),
        (
            "flow",
            "flows/deep/er",
            &held.at("theirs").display().to_string()
        )
    );
    assert_eq!(
        (inner.name.as_str(), versions(inner)),
        ("The inner", vec!["current"])
    );
    assert_eq!(
        (x.kind.as_str(), &x.url, x.path.as_str()),
        ("ref", &url, "")
    );
    assert_eq!(
        versions(x),
        ["v2.0.0-rc.1", "x-v1.5.0", "v1.1.0", "v1.0.0", "other"]
    );
    assert_eq!(x.versions[0].commit, commits[2]);
    assert!(x.entries.is_empty());
    assert_eq!(found.drivers[0].id, "inner");

    // Its entry points are known once its default version is here.
    held.catalog.install("@theirs/x", "").unwrap();
    let keys: Vec<String> = listed(&held, "x")
        .entries
        .into_iter()
        .map(|one| one.key)
        .collect();
    assert_eq!(keys, ["one", "two"]);
}

/// The tags of one of several are told by the name of its own directory, however deep that is.
#[test]
fn a_flow_deep_in_a_repository_of_several_has_its_own_tags() {
    let held = Fixture::new();
    let theirs = held.theirs();
    let (flows, _) = tagged(&held, "srv/flows", &["x-v1.0.0", "y-v2.0.0"]);
    for (within, id) in [("flows/x", "x"), ("", "whole")] {
        flow(&flows.0.join(within), id);
        let url = format!("git+{}#{within}", flows.url());
        let url = url.trim_end_matches('#');
        refers(&theirs.join(id), url, "flow");
    }
    flows.commit();
    assert_eq!(versions(&listed(&held, "x")), ["x-v1.0.0"]);
    let whole = index(&held).flows.into_iter().find(|one| one.id != "x");
    assert_eq!(versions(&whole.unwrap()), ["x-v1.0.0", "y-v2.0.0"]);
}

#[test]
fn a_repository_is_asked_for_its_tags_once_a_fetch() {
    let held = Fixture::new();
    let theirs = held.theirs();
    let (flows, _) = tagged(&held, "srv/flows", &["v1.0.0"]);
    refers(&theirs.join("x"), &format!("git+{}#x", flows.url()), "flow");
    refers(&theirs.join("gone"), "git+file:///nowhere/gone", "flow");
    let whys = |index: Index| {
        index
            .skipped
            .into_iter()
            .map(|one| one.why)
            .collect::<Vec<_>>()
    };
    // Nobody is asked only to say that a flow is listed.
    let verse = held.catalog.flowverse("theirs").unwrap();
    assert!(held.catalog.lists(&verse, "x") && !held.catalog.lists(&verse, "y"));
    assert!(!held.catalog.kept("theirs").join(TAGS).exists());
    let first = whys(index(&held));
    assert!(
        first[0].starts_with("the tags of file:///nowhere/gone: "),
        "{first:?}"
    );
    flows.git(&["tag", "v1.1.0"]);
    assert_eq!(versions(&listed(&held, "x")), ["v1.0.0"]);
    assert_eq!(whys(index(&held)), first);
    held.catalog.fetch("theirs").unwrap();
    assert_eq!(versions(&listed(&held, "x")), ["v1.1.0", "v1.0.0"]);
    for tag in ["v1.0.0", "v1.1.0"] {
        flows.git(&["tag", "-d", tag]);
    }
    held.catalog.fetch("theirs").unwrap();
    let whys = whys(index(&held));
    assert!(
        whys.iter()
            .any(|why| why.ends_with("has no tags to install")),
        "{whys:?}"
    );
}

#[test]
fn a_ref_with_a_ref_an_archive_or_a_path_has_one_version() {
    let held = Fixture::new();
    let theirs = held.theirs();
    refers(&theirs.join("a"), "git+file:///srv/r@v3.0.0#x", "flow");
    refers(&theirs.join("b"), "git+file:///srv/y.git@main", "flow");
    refers(&theirs.join("c"), "https://x.test/z.tar.gz", "flow");
    refers(&theirs.join("d"), "../../../elsewhere/near", "flow");
    put(
        &held.at("elsewhere/near"),
        &flow_text("near", &["one", "two"]),
    );
    let flows = index(&held).flows;
    let said: Vec<(&str, &str, bool, &str)> = flows
        .iter()
        .map(|one| {
            let version = &one.versions[0];
            (
                one.id.as_str(),
                version.version.as_str(),
                version.semver,
                version.ref_.as_str(),
            )
        })
        .collect();
    assert_eq!(
        said,
        [
            ("near", "current", false, ""),
            ("x", "v3.0.0", true, "v3.0.0"),
            ("y", "main", false, "main"),
            ("z", "current", false, ""),
        ]
    );
    assert_eq!(flows[0].entries.len(), 2);
    assert_eq!(
        flows[0].url,
        held.at("elsewhere/near").display().to_string()
    );
}

#[test]
fn what_cannot_be_listed_is_skipped_with_why() {
    let held = Fixture::new();
    let theirs = held.theirs();
    flow(&theirs.join("one"), "same");
    flow(&theirs.join("two"), "same");
    put(&theirs.join("broken"), "type = \"nope\"");
    refers(&theirs.join("verse"), "git+file:///srv/v", "flowverse");
    refers(&theirs.join("bad"), "git+file:///srv/Bad", "flow");
    refers(&theirs.join("worse"), "git+file:///srv/a_b", "env-driver");
    let mut found: Vec<(String, String)> = index(&held)
        .skipped
        .into_iter()
        .map(|one| (source::name_of(&one.at), one.why))
        .collect();
    found.sort();
    for ((at, why), (name, says)) in found.iter().zip([
        ("bad", "names no flow id, [a-z][a-z0-9_-]*"),
        ("broken", "says type = 'nope'"),
        ("two", "is a flow called same already"),
        ("verse", "a ref to a flowverse is not taken here"),
        ("worse", "names no env driver id, [a-z][a-z0-9-]*"),
    ]) {
        assert!(at == name && why.contains(says), "{at}: {why}");
    }
    assert_eq!(found.len(), 5);
}

#[test]
fn a_flow_held_is_installed_with_its_record() {
    let held = Fixture::new();
    let theirs = held.theirs();
    flow(&theirs.join("deep/inner"), "inner");
    fs::create_dir(theirs.join("deep/inner/__pycache__")).unwrap();
    let done = held.catalog.install("@theirs/inner", "").unwrap();
    let url = held.at("theirs").display().to_string();
    assert_eq!(
        done,
        Installed {
            verse: "theirs".into(),
            id: "inner".into(),
            version: "current".into(),
            commit: String::new(),
            url,
            path: "flows/deep/inner".into(),
            skills: Default::default(),
            stale: Vec::new(),
        }
    );
    assert_eq!(done.called(), "@theirs/inner");
    let at = held.catalog.kept("theirs").join("installed/inner");
    assert!(at.join(manifest::FILE).is_file() && !at.join("__pycache__").exists());
    assert_eq!(recorded(&at), Some(done.clone()));
    assert_eq!(held.catalog.installed(), std::slice::from_ref(&done));
    let verse = held.catalog.flowverse("theirs").unwrap();
    assert_eq!(held.catalog.within(&verse, "inner"), Some(at.clone()));
    assert_eq!(held.catalog.offers(&verse)[0].name, "@theirs/inner");

    // Installed again it is replaced, with nothing left beside it.
    fs::write(at.join("old"), "").unwrap();
    assert_eq!(held.catalog.install("@theirs/inner", "").unwrap(), done);
    assert!(!at.join("old").exists());
    assert_eq!(at.parent().unwrap().read_dir().unwrap().count(), 1);
    // As an earlier release wrote where it is, through a link.
    let link = held.at("linked");
    std::os::unix::fs::symlink(held.at("theirs"), &link).unwrap();
    let linked = Installed {
        url: link.display().to_string(),
        ..done.clone()
    };
    fs::write(at.join(RECORD), serde_json::to_vec(&linked).unwrap()).unwrap();
    assert_eq!(held.catalog.install("@theirs/inner", "").unwrap(), done);

    // One of a working copy of somebody's own is what is written there, committed or not.
    let theirs = held.repository("theirs");
    theirs.commit();
    let inner = theirs.0.join("flows/deep/inner");
    for text in ["one", "two"] {
        fs::write(inner.join("notes"), text).unwrap();
        assert_eq!(held.catalog.install("@theirs/inner", "").unwrap(), done);
        assert_eq!(fs::read_to_string(at.join("notes")).unwrap(), text);
    }

    assert!(held.catalog.uninstall("@theirs/inner").unwrap());
    assert!(held.catalog.installed().is_empty());
    assert!(!held.catalog.uninstall("@theirs/inner").unwrap());
    flow(&at, "inner");
    assert!(!held.catalog.uninstall("@theirs/inner").unwrap());
}

/// REQ-DAEMON-042: the newest that is no prerelease is installed, and a switch takes its place.
#[test]
fn a_version_is_installed_switched_and_updated() {
    let held = Fixture::new();
    let theirs = held.theirs();
    let (flows, commits) = tagged(
        &held,
        "srv/flows",
        &["v1.0.0", "v1.10.0", "v1.2.0", "v2.0.0-rc.1", "other"],
    );
    let url = format!("git+{}#x", flows.url());
    refers(&theirs.join("x"), &url, "flow");
    let install = |version: &str| held.catalog.install("@theirs/x", version).unwrap();
    let updates = || {
        let all = held.catalog.updates().into_iter();
        all.map(|one| (one.installed.version, one.version))
            .collect::<Vec<_>>()
    };
    let done = install("");
    assert_eq!(
        (
            done.version.as_str(),
            &done.commit,
            &done.url,
            done.path.as_str()
        ),
        ("v1.10.0", &commits[1], &url, "x")
    );
    let at = held.catalog.kept("theirs").join("installed/x");
    let is = || fs::read_to_string(at.join("version")).unwrap();
    assert_eq!(is(), "v1.10.0");
    assert!(updates().is_empty());
    for (version, newer) in [
        ("v1.0.0", Some("v1.10.0")),
        ("v2.0.0-rc.1", None),
        ("other", None),
    ] {
        assert_eq!(install(version).version, version);
        assert_eq!(is(), version);
        let newer = newer.map(|newer| (version.to_owned(), newer.to_owned()));
        assert_eq!(updates(), Vec::from_iter(newer));
    }
}

#[test]
fn a_flow_is_not_switched_to_another_source() {
    let held = Fixture::new();
    let theirs = held.theirs();
    let (flows, _) = tagged(&held, "srv/flows", &["v1.0.0", "v1.1.0"]);
    let other = held.at("srv/other");
    flows.git(&["clone", "--quiet", &flows.url(), other.to_str().unwrap()]);
    let x = theirs.join("x");
    refers(&x, &format!("git+{}@v1.0.0#x", flows.url()), "flow");
    let old = held.catalog.install("@theirs/x", "").unwrap();
    refers(&x, &format!("git+{}@v1.1.0#x", flows.url()), "flow");
    assert!(held.catalog.updates().is_empty());
    for version in ["", "v1.1.0"] {
        refused(
            held.catalog.install("@theirs/x", version),
            "lists a different source",
        );
    }
    // Nor one that tags the very same commit.
    refers(&x, &format!("git+file://{}#x", other.display()), "flow");
    refused(
        held.catalog.install("@theirs/x", "v1.0.0"),
        "lists a different source",
    );
    assert_eq!(held.catalog.installed(), std::slice::from_ref(&old));
    // A record of no source that can be told, as one from a relative path, is said to be that.
    let at = held.catalog.kept("theirs").join("installed/x");
    let odd = Installed {
        url: "./flows".into(),
        ..old
    };
    fs::write(at.join(RECORD), serde_json::to_vec(&odd).unwrap()).unwrap();
    refused(held.catalog.install("@theirs/x", ""), "no usable source");
    assert!(held.catalog.uninstall("@theirs/x").unwrap());
    held.catalog.install("@theirs/x", "").unwrap();
}

/// The directory of a flow installed out of `theirs` at `v1.0.0`, with the record it was given.
fn installs(held: &Fixture, id: &str, url: &str, commit: &str) -> (PathBuf, Installed) {
    let at = held.catalog.kept("theirs").join("installed").join(id);
    flow(&at, id);
    let record = Installed {
        verse: "theirs".into(),
        id: id.into(),
        version: "v1.0.0".into(),
        commit: commit.into(),
        url: url.into(),
        path: String::new(),
        skills: Default::default(),
        stale: Vec::new(),
    };
    fs::write(at.join(RECORD), serde_json::to_vec(&record).unwrap()).unwrap();
    (at, record)
}

/// Each installed flow is told of by itself, and one that somebody else signs in at is of the
/// same source. No repository named here is there to be asked.
#[test]
fn one_flow_of_another_source_hides_no_update_of_the_rest() {
    let held = Fixture::new();
    let theirs = held.theirs();
    let commit = "a".repeat(40);
    let mut tags = serde_json::Map::new();
    for id in ["moved", "odd", "x"] {
        let url = format!("https://second@localhost:1/{id}");
        refers(&theirs.join(id), &format!("git+{url}"), "flow");
        let all = serde_json::json!({ "tags": [["v1.0.0", commit], ["v1.1.0", commit]] });
        tags.insert(url, all);
    }
    let kept = held.catalog.kept("theirs");
    installs(&held, "moved", "git+https://localhost:1/before", &commit);
    installs(&held, "odd", "./flows", &commit);
    let url = "git+https://first@localhost:1/x";
    let (_, x) = installs(&held, "x", url, &commit);
    let tags = serde_json::to_vec(&tags).unwrap();
    fs::write(kept.join(TAGS), tags).unwrap();
    let updates: Vec<(String, String)> = held
        .catalog
        .updates()
        .into_iter()
        .map(|one| (one.installed.called(), one.version))
        .collect();
    assert_eq!(updates, [("@theirs/x".to_owned(), "v1.1.0".to_owned())]);
    // The version there is already is not fetched, and another is.
    let install = |version: &str| held.catalog.install("@theirs/x", version);
    assert_eq!(install("v1.0.0").unwrap(), x);
    let why = format!("https://***@localhost:1/x@{commit} could not be fetched: ");
    refused(install("v1.1.0"), &why);
    assert_eq!(held.catalog.installed().len(), 3);
}

/// What does not say that it is a flow installed there is none, as one made by hand.
#[test]
fn a_record_that_is_of_no_flow_there_is_no_install() {
    let held = Fixture::new();
    held.theirs();
    let url = held.at("theirs").display().to_string();
    let (at, record) = installs(&held, "x", &url, "");
    assert_eq!(held.catalog.installed(), std::slice::from_ref(&record));
    let of = |verse: &str, id: &str| Installed {
        verse: verse.into(),
        id: id.into(),
        ..record.clone()
    };
    let said = |one: &Installed| serde_json::to_vec(one).unwrap();
    for text in [
        b"{".to_vec(),
        b"{\"id\": \"x\"}".to_vec(),
        said(&of("others", "x")),
        said(&of("theirs", "y")),
    ] {
        fs::write(at.join(RECORD), &text).unwrap();
        let text = String::from_utf8(text).unwrap();
        assert!(held.catalog.installed().is_empty(), "{text}");
        assert!(held.catalog.updates().is_empty(), "{text}");
    }
}

#[test]
fn a_version_that_holds_no_such_flow_is_passed_over_until_the_next_fetch() {
    let held = Fixture::new();
    let theirs = held.theirs();
    let (flows, _) = tagged(&held, "srv/flows", &["v1.0.0"]);
    fs::remove_dir_all(flows.0.join("x")).unwrap();
    flow(&flows.0.join("y"), "y");
    flows.commit();
    flows.git(&["tag", "v1.1.0"]);
    refers(&theirs.join("x"), &format!("git+{}#x", flows.url()), "flow");
    refers(
        &theirs.join("y"),
        &format!("git+{}@v1.0.0#y", flows.url()),
        "flow",
    );
    refused(
        held.catalog.install("@theirs/x", ""),
        "at v1.1.0 holds no flow: ",
    );
    refused(
        held.catalog.install("@theirs/y", ""),
        "at v1.0.0 holds no flow: ",
    );
    let found = index(&held);
    assert_eq!(versions(&found.flows[0]), ["v1.0.0"]);
    assert_eq!(versions(&found.flows[1]), Vec::<&str>::new());
    let mut whys: Vec<String> = found.skipped.into_iter().map(|one| one.why).collect();
    whys.sort();
    assert!(
        whys[0].starts_with("v1.0.0: ") && whys[1].starts_with("v1.1.0: "),
        "{whys:?}"
    );
    assert_eq!(whys.len(), 2);
    refused(held.catalog.install("@theirs/y", ""), "name one: none");
    assert_eq!(
        held.catalog.install("@theirs/x", "").unwrap().version,
        "v1.0.0"
    );
    held.catalog.fetch("theirs").unwrap();
    assert_eq!(versions(&listed(&held, "x")), ["v1.1.0", "v1.0.0"]);
}

/// REQ-DAEMON-042: an install that fails leaves what was there.
#[test]
fn an_install_that_fails_changes_nothing() {
    let held = Fixture::new();
    let theirs = held.theirs();
    let elsewhere = held.at("elsewhere");
    let (only, _) = tagged(&held, "srv/only", &["a", "b"]);
    flow(&elsewhere.join("real"), "real");
    refers(&elsewhere.join("chained"), "./real", "flow");
    for (name, to, of) in [
        ("chained", "chained", "flow"),
        ("named", "real/../named", "flow"),
        ("driver", "real", "env-driver"),
        ("gone", "gone", "flow"),
    ] {
        refers(&theirs.join(name), elsewhere.join(to).to_str().unwrap(), of);
    }
    flow(&elsewhere.join("named"), "other");
    refers(
        &theirs.join("only"),
        &format!("git+{}#x", only.url()),
        "flow",
    );
    flow(&theirs.join("inner"), "inner");
    let done = held.catalog.install("@theirs/inner", "").unwrap();
    for (name, version, why) in [
        ("@nothing/x", "", "no flowverse called 'nothing'"),
        ("@local/x", "", "is a directory of your own flows"),
        ("x", "", "official has not been fetched yet; fetch it first"),
        ("@theirs/none", "", "theirs lists no flow called none"),
        (
            "@theirs/inner",
            "v9",
            "theirs lists no version v9 of inner; there are: current",
        ),
        (
            "@theirs/x",
            "",
            "x has no version in order to install by default; name one: a, b",
        ),
        (
            "@theirs/chained",
            "",
            "a ref is followed once, never on to another",
        ),
        (
            "@theirs/named",
            "",
            "holds no flow named: its hmz.toml calls it other",
        ),
        ("@theirs/gone", "", "is neither a directory nor an archive"),
        ("@theirs/../x", "", "is not a flow's name"),
        ("@theirs", "", "is not a flow's name"),
        ("./x", "", "is not a flow's name"),
        ("", "", "is not a flow's name"),
        ("a/b", "", "is not a flow's name"),
        (".hidden", "", "is not a flow's name"),
        ("@/x", "", "is not a flow's name"),
        ("@-bad/x", "", "is not a flow's name"),
        ("@theirs/a/b", "", "is not a flow's name"),
    ] {
        refused(held.catalog.install(name, version), why);
    }
    let (one, listed, chosen) = held
        .catalog
        .chosen("theirs", "real", "", Kind::Env)
        .unwrap();
    let driver = held.catalog.brought(&one, &listed, &chosen, Kind::Env);
    refused(
        driver.map(|one| one.at),
        "is a flow, not the env-driver its ref says",
    );

    // A skill that cannot be had is found out before anything is moved.
    let text = "class A:\n    _skills = ('file:///nowhere/skills#s',)\n";
    fs::write(theirs.join("inner/__init__.py"), text).unwrap();
    let said = held.catalog.install("@theirs/inner", "");
    refused(
        said,
        "@theirs/inner current names a skill that cannot be fetched: ",
    );
    let at = held.catalog.kept("theirs").join("installed/inner");
    assert!(!at.join("__init__.py").exists());
    assert_eq!(held.catalog.installed(), [done]);
    assert_eq!(at.parent().unwrap().read_dir().unwrap().count(), 1);
}
