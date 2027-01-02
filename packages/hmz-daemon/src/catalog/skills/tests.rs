use std::fs;

use super::*;

#[test]
fn a_repository_is_told_from_a_skill_of_the_flow() {
    for (said, expected) in [
        ("deep-research", false),
        ("https://x.test/x/y", true),
        ("x/y#one", true),
        ("git@x.test:x/y", false),
    ] {
        assert_eq!(is_remote(said), expected, "{said}");
    }
}

#[test]
fn a_clone_is_named_after_its_repository_and_the_whole_url() {
    let digest = |url: &str| hex::encode(Sha256::digest(url.as_bytes()))[..12].to_owned();
    for (url, named) in [
        ("https://x.test/acme/skills.git", "acme-skills-"),
        ("https://y.test/acme/skills.git", "acme-skills-"),
        ("https://x.test/../..//", ""),
        ("https://x.test/!!/$$", ""),
    ] {
        assert_eq!(kept_as(url), format!("{named}{}", digest(url)));
    }
    assert!(!kept_as("https://me:TOKEN@x.test/skills").contains("TOKEN"));
}

#[test]
fn the_skills_roles_name_are_read_off_every_file_of_a_flow() {
    let root = tempfile::tempdir().unwrap();
    let of = |name: &str, text: &str| fs::write(root.path().join(name), text).unwrap();
    of(
        "a.py",
        "from hmz.flows import Agent\n\
         class R(Agent):\n    skills = ('https://h/s#x', 'local-one')\n\
         class S(Agent):\n    skills: tuple[str, ...] = ('https://h/s', 'https://h/s#x')\n",
    );
    of("b.py", "this is not python(");
    of(
        "c.py",
        "from hmz.flows import Agent\nclass T(Agent):\n    skills: tuple[str, ...]\n    _skills = ('https://h/old',)\n",
    );
    of(
        "d.txt",
        "from hmz.flows import Agent\nclass T(Agent):\n    skills = 'https://h/no'\n",
    );
    let (skills, gone) = named(root.path());
    assert_eq!(skills, ["https://h/s#x", "https://h/s"]);
    let said = "'c.py' sets _skills, which is no longer read: name it skills";
    assert_eq!(gone, [said]);
}
