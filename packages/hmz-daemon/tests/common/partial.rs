//! A partial clone, and the server it would get what it left out from.

use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::Command;

/// A repository of three commits cloned with the contents of no file but those checked out.
pub struct Partial {
    pub at: PathBuf,
    /// The first commit, where `a` and `b` are ones the clone left out.
    pub first: String,
    /// Where each time the server is asked leaves a line.
    asked: PathBuf,
}

impl Partial {
    /// One made at `at`, whose server is made in `beside`.
    pub fn new(at: &Path, beside: &Path) -> Self {
        let from = beside.join("server");
        fs::create_dir_all(&from).unwrap();
        run(&from, &["init", "-q", "-b", "main"]);
        run(&from, &["config", "uploadpack.allowFilter", "true"]);
        run(&from, &["config", "uploadpack.allowAnySHA1InWant", "true"]);
        let lines = |until: u32| (0..until).map(|one| format!("{one}\n")).collect::<String>();
        fs::write(from.join("a"), lines(100)).unwrap();
        fs::write(from.join("b"), lines(200)).unwrap();
        run(&from, &["add", "."]);
        run(&from, &["commit", "-qm", "one"]);
        run(&from, &["mv", "b", "c"]);
        fs::write(from.join("a"), lines(101)).unwrap();
        fs::write(from.join("c"), lines(201)).unwrap();
        run(&from, &["commit", "-qam", "two"]);
        fs::write(from.join("a"), lines(102)).unwrap();
        run(&from, &["commit", "-qam", "three"]);

        let asked = beside.join("asked");
        let serves = beside.join("serves");
        let does = format!(
            "#!/bin/sh\necho asked >>'{}'\nexec git-upload-pack \"$@\"\n",
            asked.display()
        );
        program(&serves, &does);
        let url = format!("file://{}", from.display());
        let (at, serves) = (at.to_str().unwrap(), serves.to_str().unwrap());
        run(beside, &["clone", "-q", "--filter=blob:none", &url, at]);
        let at = PathBuf::from(at);
        run(&at, &["config", "remote.origin.uploadpack", serves]);
        for (name, value) in [("user.name", "Ada"), ("user.email", "ada@example.com")] {
            run(&at, &["config", name, value]);
        }
        let first = run(&at, &["rev-parse", "HEAD~2"]).trim().to_owned();
        let one = Self { at, first, asked };
        assert_eq!(one.left_out(), 3);
        one
    }

    /// Runs git there, free to fetch.
    pub fn git(&self, args: &[&str]) -> String {
        run(&self.at, args)
    }

    /// How many objects it is without.
    pub fn left_out(&self) -> usize {
        let said = self.git(&["rev-list", "--objects", "--all", "--missing=print"]);
        said.lines().filter(|one| one.starts_with('?')).count()
    }

    pub fn reads(&self, name: &str) -> String {
        fs::read_to_string(self.at.join(name)).unwrap()
    }

    /// Whether its server has been asked for anything.
    pub fn is_asked(&self) -> bool {
        self.asked.exists()
    }
}

/// Puts in `tools` a git that knows nothing of `GIT_NO_LAZY_FETCH`, as one before 2.45 does not, nor
/// what a sparse checkout keeps, as one before 2.41 does not.
pub fn older(tools: &Path) {
    fs::create_dir_all(tools).unwrap();
    let does = "#!/bin/sh
unset GIT_NO_LAZY_FETCH
for one do
  [ \"$one\" != --no-lazy-fetch ] || { echo \"unknown option: $one\" >&2; exit 129; }
  [ \"$one\" != check-rules ] || { echo \"unknown subcommand: $one\" >&2; exit 129; }
done
PATH=/usr/bin:/bin exec git \"$@\"
";
    program(&tools.join("git"), does);
}

/// Whether the git there is here can be told to fetch nothing, as one before 2.45 cannot.
pub fn is_told_to_fetch_nothing() -> bool {
    let mut asked = Command::new("git");
    let said = asked.args(["--no-lazy-fetch", "version"]).output();
    said.unwrap().status.success()
}

fn program(at: &Path, does: &str) {
    fs::write(at, does).unwrap();
    fs::set_permissions(at, fs::Permissions::from_mode(0o755)).unwrap();
}

fn run(at: &Path, args: &[&str]) -> String {
    let said = Command::new("git")
        .args(["-c", "user.name=Ada", "-c", "user.email=ada@example.com"])
        .args(args)
        .current_dir(at)
        .env("GIT_CONFIG_GLOBAL", "/dev/null")
        .env("GIT_CONFIG_NOSYSTEM", "1")
        .output()
        .unwrap();
    assert!(said.status.success(), "{args:?}: {said:?}");
    String::from_utf8(said.stdout).unwrap()
}
