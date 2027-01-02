use super::*;
use crate::catalog::skills::{Skill, named};

/// A role type, up to what it sets.
const HEAD: &str = "from hmz.flows import Agent\nclass A(Agent):\n";

fn skill(at: &Path, name: &str) {
    let at = at.join("skills").join(name);
    fs::create_dir_all(&at).unwrap();
    fs::write(at.join("SKILL.md"), format!("# {name}\n")).unwrap();
}

fn told(all: &[Skill]) -> Vec<(&str, &str)> {
    all.iter()
        .map(|one| (one.name.as_str(), one.whose.as_str()))
        .collect()
}

#[test]
fn a_flow_brings_its_own_skills_and_those_it_names() {
    let held = Fixture::new();
    let at = held.at("flow");
    skill(&at, "b");
    skill(&at, "a");
    fs::create_dir(at.join("skills/none")).unwrap();
    skill(&held.at("elsewhere"), "secret");
    let secret = held.at("elsewhere/skills/secret");
    std::os::unix::fs::symlink(secret, at.join("skills/secret")).unwrap();
    let theirs = held.repository("srv/acme/skills");
    skill(&theirs.0, "a");
    skill(&theirs.0, "x");
    theirs.commit();
    let url = theirs.url();
    let of = |declared: &[String]| held.catalog.skills(&at, declared);
    assert_eq!(
        told(&of(&[]).unwrap()),
        [("a", "this flow"), ("b", "this flow")]
    );
    // One it has of its own is its own, and nothing is reached for.
    let own = [
        "file:///nowhere#a".to_owned(),
        "#x".to_owned(),
        " ".to_owned(),
    ];
    assert_eq!(of(&own).unwrap().len(), 2);
    let all = of(std::slice::from_ref(&url)).unwrap();
    assert_eq!(told(&all)[2], ("x", url.as_str()));
    let clones = held.catalog.places.machine.join("skills");
    assert!(all[2].at.starts_with(&clones), "{:?}", all[2].at);
    let kept = clones
        .read_dir()
        .unwrap()
        .next()
        .unwrap()
        .unwrap()
        .file_name();
    assert!(kept.to_str().unwrap().starts_with("acme-skills-"));
    let why = of(&[format!("{url}#z")]).unwrap_err();
    assert_eq!(
        why,
        format!("{url} holds no skill called 'z'; it holds a, x")
    );
    // What is here already is worked by where its repository cannot be reached.
    fs::remove_dir_all(&theirs.0).unwrap();
    assert_eq!(of(&[format!("{url}#x")]).unwrap().len(), 3);
    of(&["file:///nowhere/skills".to_owned()]).unwrap_err();
    // One kept elsewhere in the flow is the flow's.
    skill(&at.join("more"), "shared");
    std::os::unix::fs::symlink("../more/skills/shared", at.join("skills/shared")).unwrap();
    let every = [
        ("a", "this flow"),
        ("b", "this flow"),
        ("shared", "this flow"),
    ];
    assert_eq!(told(&of(&[]).unwrap()), every);
}

#[test]
fn an_installed_flow_holds_the_skills_it_names() {
    let held = Fixture::new();
    let theirs = held.theirs();
    let skills = held.repository("srv/skills");
    skill(&skills.0, "x");
    skill(&skills.0, "y");
    skills.write("shared", "shared");
    std::os::unix::fs::symlink("../../shared", skills.0.join("skills/x/link")).unwrap();
    skills.commit();
    let url = format!("{}#x", skills.url());
    flow(&theirs.join("inner"), "inner");
    skill(&theirs.join("inner"), "own");
    let text = format!("{HEAD}    skills = ('{url}', 'own')\n");
    fs::write(theirs.join("inner/roles.py"), text).unwrap();
    assert_eq!(named(&theirs.join("inner")).0, std::slice::from_ref(&url));
    let done = held.catalog.install("@theirs/inner", "").unwrap();
    assert_eq!(done.skills[&url], ["x"]);
    let at = held.catalog.kept("theirs").join("installed/inner");
    assert_eq!(
        fs::read_to_string(at.join("skills/x/link")).unwrap(),
        "shared"
    );
    fs::remove_dir_all(&skills.0).unwrap();
    fs::remove_dir_all(held.catalog.places.machine.join("skills")).unwrap();
    let all = held
        .catalog
        .skills(&at, std::slice::from_ref(&url))
        .unwrap();
    assert_eq!(told(&all), [("own", "this flow"), ("x", url.as_str())]);
}

/// REQ-DAEMON-042: what a flow brings is written into its own copy alone.
#[test]
fn a_flow_whose_skills_are_elsewhere_is_given_none() {
    let held = Fixture::new();
    let theirs = held.theirs();
    let skills = held.repository("srv/skills");
    skill(&skills.0, "x");
    skills.commit();
    let own = held.at("own");
    fs::create_dir(&own).unwrap();
    let at = theirs.join("inner");
    flow(&at, "inner");
    let text = format!("{HEAD}    skills = ('{}',)\n", skills.url());
    fs::write(at.join("roles.py"), text).unwrap();
    std::os::unix::fs::symlink(&own, at.join("skills")).unwrap();
    let why = held.catalog.install("@theirs/inner", "").unwrap_err();
    assert!(why.ends_with("its skills is a link out of it"), "{why}");
    assert_eq!(own.read_dir().unwrap().count(), 0);
    assert!(held.catalog.installed().is_empty());

    // One that leads to another directory of the flow's own is the flow's.
    fs::remove_file(at.join("skills")).unwrap();
    skill(&at.join("more"), "own");
    std::os::unix::fs::symlink("more/skills", at.join("skills")).unwrap();
    held.catalog.install("@theirs/inner", "").unwrap();
    let put = held.catalog.kept("theirs").join("installed/inner");
    assert!(put.join("more/skills/x/SKILL.md").is_file());
}
