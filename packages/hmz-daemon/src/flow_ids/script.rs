//! The script that fetches a flow named by an id, run by `/bin/sh` as it is on any machine: against
//! repositories that the user's settings send to directories here, in a home of its own.

use std::collections::BTreeMap;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::time::{Duration, Instant, SystemTime};

const SCRIPT: &str = include_str!("fetch.sh");

/// A user with a home of their own, whose git is sent to `srv` for whatever is on `git.test`.
struct User {
    top: tempfile::TempDir,
}

impl User {
    fn new() -> Self {
        let top = tempfile::tempdir().unwrap();
        let user = Self { top };
        std::fs::create_dir_all(user.home()).unwrap();
        std::fs::create_dir_all(user.srv()).unwrap();
        let settings = format!(
            "[url \"file://{}/\"]\n\tinsteadOf = https://git.test/\n",
            user.srv().display()
        );
        std::fs::write(user.home().join(".gitconfig"), settings).unwrap();
        user
    }

    fn home(&self) -> PathBuf {
        self.top.path().join("home")
    }

    fn srv(&self) -> PathBuf {
        self.top.path().join("srv")
    }

    fn at(&self, name: &str) -> PathBuf {
        self.top.path().join(name)
    }

    /// A repository on `git.test` with the flow `goal` on `main`: its commit.
    fn repository(&self, name: &str) -> String {
        let at = self.srv().join(name);
        std::fs::create_dir_all(at.join("goal")).unwrap();
        std::fs::write(at.join("goal/hmz.toml"), "type = \"flow\"\n").unwrap();
        std::fs::write(at.join("goal/said"), name).unwrap();
        git(&at, &["init", "--quiet", "--initial-branch=main"]);
        git(&at, &["add", "--all"]);
        git(&at, &["commit", "--quiet", "-m", name]);
        git(&at, &["rev-parse", "HEAD"])
    }

    /// Where what is kept of a repository is.
    fn base(&self, repository: &str) -> PathBuf {
        self.home()
            .join(".cache/hmz/flows/git.test")
            .join(repository)
            .join("-")
    }

    /// The script, started in a directory, as a command.
    fn script(&self, within: &Path, args: &[&str]) -> Command {
        self.after("", within, args)
    }

    /// The same, after what a shell is told first.
    fn after(&self, first: &str, within: &Path, args: &[&str]) -> Command {
        let mut command = Command::new("/bin/sh");
        command
            .args(["-c", &format!("{first}set -eu\n{SCRIPT}"), "sh", ""])
            .args(args)
            .current_dir(within)
            .env_clear()
            .env("HOME", self.home())
            .env("PATH", std::env::var_os("PATH").unwrap())
            .env("GIT_CONFIG_NOSYSTEM", "1");
        command
    }

    fn runs(&self, within: &Path, args: &[&str]) -> Output {
        self.script(within, args).output().unwrap()
    }

    /// The flow `goal` of a repository at a version, fetched from `/`.
    fn fetches(&self, repository: &str, version: &str) -> Output {
        let args = ["fetch", "git.test", repository, "goal", version, ""];
        self.runs(Path::new("/"), &args)
    }

    /// The same, where the programs of `stand_ins` are found before those of the system.
    fn fetches_with(&self, stand_ins: &Path, repository: &str) -> Output {
        let args = ["fetch", "git.test", repository, "goal", "main", ""];
        let mut command = self.script(Path::new("/"), &args);
        command.env("PATH", before(stand_ins)).output().unwrap()
    }

    /// A directory of programs that stand in for those of the system, each a script. Each is
    /// copied there by another process: one that a test beside this one starts holds what this
    /// process has open, and a program open for writing is not run.
    fn stand_ins(&self, all: &[(&str, &str)]) -> PathBuf {
        let at = self.at("stand-ins");
        std::fs::create_dir_all(&at).unwrap();
        for (name, script) in all {
            let text = self.at(&format!("{name}.text"));
            std::fs::write(&text, format!("#!/bin/sh\n{script}\n")).unwrap();
            set_mode(&text, 0o755);
            let copied = Command::new("cp")
                .arg("-p")
                .arg(&text)
                .arg(at.join(name))
                .status();
            assert!(copied.unwrap().success());
            std::fs::remove_file(text).unwrap();
        }
        at
    }

    /// Where the setup of the flow `goal` at a commit holds what it makes a copy in.
    fn held(&self, repository: &str, commit: &str) -> PathBuf {
        let key = Command::new("sh")
            .args(["-c", "printf goal | git hash-object --stdin"])
            .output()
            .unwrap();
        let key = String::from_utf8(key.stdout).unwrap();
        let copy = format!("-setup-{commit}-{}.new", key.trim());
        self.base(repository).join(copy)
    }
}

impl Drop for User {
    /// What nobody may write is taken away too.
    fn drop(&mut self) {
        let _ = Command::new("chmod")
            .args(["-R", "u+rwx"])
            .arg(self.top.path())
            .status();
    }
}

fn git(at: &Path, all: &[&str]) -> String {
    let done = Command::new("git")
        .args(["-c", "user.name=t", "-c", "user.email=t@t.test"])
        .args(["-c", "commit.gpgsign=false"])
        .args(all)
        .current_dir(at)
        .env("GIT_CONFIG_GLOBAL", "/dev/null")
        .env("GIT_CONFIG_SYSTEM", "/dev/null")
        .output()
        .unwrap();
    assert!(done.status.success(), "{all:?}: {done:?}");
    String::from_utf8(done.stdout).unwrap().trim().to_owned()
}

/// What the script answered, by the name of each line.
fn answered(done: &Output) -> BTreeMap<String, String> {
    assert!(done.status.success(), "{done:?}");
    let out = String::from_utf8_lossy(&done.stdout);
    let lines = out.lines().skip_while(|one| *one != "hmz-fetched").skip(1);
    lines
        .filter_map(|one| one.split_once(' '))
        .map(|(name, value)| (name.to_owned(), value.to_owned()))
        .collect()
}

/// What the script refused, and why.
fn refused(done: &Output) -> String {
    assert_eq!(done.status.code(), Some(3), "{done:?}");
    String::from_utf8_lossy(&done.stderr).into_owned()
}

fn set_mode(at: &Path, mode: u32) {
    std::fs::set_permissions(at, std::fs::Permissions::from_mode(mode)).unwrap();
}

/// A cache, or what holds it, that is a link to a directory of this user's alone is taken; one
/// that anybody may write is refused, before any repository is asked; a sticky one is taken.
#[test]
fn a_cache_is_this_users_alone_a_link_to_one_followed() {
    let user = User::new();
    let commit = user.repository("a");
    let real = user.at("elsewhere");
    std::fs::create_dir_all(&real).unwrap();
    set_mode(&real, 0o700);
    std::os::unix::fs::symlink(&real, user.home().join(".cache")).unwrap();
    std::fs::create_dir_all(real.join("hmz-real")).unwrap();
    std::os::unix::fs::symlink(real.join("hmz-real"), real.join("hmz")).unwrap();
    let said = answered(&user.fetches("a", "main"));
    assert_eq!(said["commit"], commit);

    set_mode(&real, 0o777);
    std::fs::remove_dir_all(user.srv().join("a")).unwrap();
    let why = refused(&user.fetches("a", "main"));
    assert!(why.contains("hmz-refused not-private"), "{why}");
    assert!(
        why.contains(&user.home().join(".cache").display().to_string()),
        "{why}"
    );

    set_mode(&real, 0o1777);
    user.repository("a");
    answered(&user.fetches("a", "main"));
}

/// A repository whose last segment is a commit of another is kept apart from that one's checkout of
/// it: each is fetched whole, and each is new there the first time.
#[test]
fn what_is_kept_of_each_repository_is_apart() {
    let user = User::new();
    let commit = user.repository("a");
    let within = format!("a/{commit}");
    let theirs = user.repository(&within);
    let one = answered(&user.fetches("a", "main"));
    let other = answered(&user.fetches(&within, "main"));
    assert_eq!((&one["commit"], &one["first"]), (&commit, &"1".to_owned()));
    assert_eq!(
        (&other["commit"], &other["first"]),
        (&theirs, &"1".to_owned())
    );
    let again = answered(&user.fetches("a", "main"));
    assert_eq!(again["root"], one["root"]);
    let said = std::fs::read_to_string(Path::new(&again["at"]).join("said")).unwrap();
    assert_eq!(said, "a");
}

/// A setup that leaves what cannot be read as a tree of files is refused, and not taken for done;
/// a checkout that cannot be read is refused, and left where it is.
#[test]
fn what_cannot_be_read_is_refused_and_left() {
    let user = User::new();
    let commit = user.repository("a");
    answered(&user.fetches("a", "main"));
    let setup = ["sh", "-c", "git init --quiet dep"];
    let mut args = vec!["setup", "git.test", "a", "goal", &commit, "--"];
    args.extend(setup);
    let why = refused(&user.runs(Path::new("/"), &args));
    assert!(why.contains("hmz-refused unhashed"), "{why}");
    let done = std::fs::read_dir(user.base("a")).unwrap().flatten();
    let done: Vec<_> = done
        .filter(|one| one.file_name().to_string_lossy().ends_with(".done"))
        .collect();
    assert!(done.is_empty(), "{done:?}");

    let said = user.base("a").join(&commit).join("goal/said");
    set_mode(&said, 0o000);
    if std::fs::read(&said).is_ok() {
        return; // Whoever reads everything cannot be kept from a file.
    }
    let why = refused(&user.fetches("a", &commit));
    assert!(why.contains("hmz-refused unhashed"), "{why}");
    assert!(said.exists());
}

/// What a fetch or a check cut short left long ago is taken away, and what one going on now left
/// stays; a setup cut short takes away what it held.
#[test]
fn what_a_fetch_cut_short_left_is_taken_away() {
    let user = User::new();
    let commit = user.repository("a");
    answered(&user.fetches("a", "main"));
    let base = user.base("a");
    for name in ["-new.old", "-new.now"] {
        std::fs::create_dir_all(base.join(name).join("r")).unwrap();
        std::fs::write(base.join(name).join("r/x"), "").unwrap();
        set_mode(&base.join(name).join("r"), 0o555);
    }
    let long_ago = SystemTime::now() - Duration::from_secs(2 * 60 * 60);
    std::fs::File::open(base.join("-new.old"))
        .unwrap()
        .set_modified(long_ago)
        .unwrap();
    // A link a setup cut short left, which leads nowhere.
    let claimed = base.join("-gone.held.old");
    std::os::unix::fs::symlink("held.other", &claimed).unwrap();
    let old = base.join("-new.old");
    let touched = Command::new("touch")
        .arg("-h")
        .arg("-r")
        .arg(&old)
        .arg(&claimed)
        .status();
    assert!(touched.unwrap().success());
    answered(&user.fetches("a", "main"));
    assert!(!base.join("-new.old").exists());
    assert!(base.join("-new.now").exists());
    assert!(
        std::fs::symlink_metadata(&claimed).is_err(),
        "a link is left"
    );

    let mut args = vec!["setup", "git.test", "a", "goal", &commit, "--"];
    args.extend(["sleep", "60"]);
    let mut started = user.script(Path::new("/"), &args);
    std::os::unix::process::CommandExt::process_group(&mut started, 0);
    let mut started = started
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .unwrap();
    let held = || {
        std::fs::read_dir(&base)
            .unwrap()
            .flatten()
            .any(|one| one.file_name().to_string_lossy().ends_with(".new"))
    };
    let until = Instant::now() + Duration::from_secs(30);
    while !held() {
        assert!(Instant::now() < until, "no setup began");
        std::thread::sleep(Duration::from_millis(50));
    }
    let group = format!("-{}", started.id());
    let killed = Command::new("kill").args(["-TERM", "--", &group]).status();
    assert!(killed.unwrap().success());
    let ended = started.wait().unwrap();
    assert_eq!(ended.code(), Some(143), "{ended:?}");
    assert!(!held(), "what it held is left");
}

/// The repository the script is started in is none of its business: neither where it sends git,
/// nor the helpers, commands and transports its settings name.
#[test]
fn the_repository_it_is_started_in_tells_git_nothing() {
    let user = User::new();
    let commit = user.repository("team/flows");
    let within = user.at("theirs");
    std::fs::create_dir_all(&within).unwrap();
    git(&within, &["init", "--quiet"]);
    let marks = user.at("marks");
    std::fs::create_dir_all(&marks).unwrap();
    let settings = format!(
        "[url \"file:///nowhere/team/flows\"]\n\tinsteadOf = https://git.test/team/flows\n\
         [credential]\n\thelper = \"!touch '{0}/helper'\"\n\
         [core]\n\tsshCommand = touch '{0}/ssh'\n\taskPass = touch '{0}/askpass'\n\
         [protocol]\n\tallow = always\n",
        marks.display()
    );
    let config = within.join(".git/config");
    let mut all = std::fs::read_to_string(&config).unwrap();
    all.push_str(&settings);
    std::fs::write(&config, all).unwrap();
    let args = ["fetch", "git.test", "team/flows", "goal", "main", ""];
    let said = answered(&user.runs(&within, &args));
    assert_eq!(said["commit"], commit);
    let ran: Vec<_> = std::fs::read_dir(&marks).unwrap().flatten().collect();
    assert!(ran.is_empty(), "{ran:?}");
}

/// A `PATH` on which the programs of `stand_ins` are found before those of the system.
fn before(stand_ins: &Path) -> std::ffi::OsString {
    let mut path = std::ffi::OsString::from(stand_ins);
    path.push(":");
    path.push(std::env::var_os("PATH").unwrap());
    path
}

/// Where a program of the system is.
fn real(name: &str) -> String {
    let found = Command::new("sh")
        .args(["-c", &format!("command -v {name}")])
        .output()
        .unwrap();
    let found = String::from_utf8(found.stdout).unwrap().trim().to_owned();
    assert!(found.starts_with('/'), "{name}: {found}");
    found
}

fn id(what: &str) -> String {
    let said = Command::new("id").arg(what).output().unwrap();
    String::from_utf8(said.stdout).unwrap().trim().to_owned()
}

/// What holds the cache, where its group may write it, is taken where that group is the user's own
/// and holds nobody else; where it holds another, or is named otherwise, it is refused.
#[test]
fn a_group_that_may_write_what_holds_the_cache_holds_this_user_alone() {
    use std::os::unix::fs::MetadataExt;
    let user = User::new();
    user.repository("a");
    let holds = user.home().join(".cache");
    std::fs::create_dir_all(&holds).unwrap();
    let (name, gid) = (id("-un"), id("-g"));
    if std::fs::metadata(&holds).unwrap().gid().to_string() != gid {
        return; // Made with a group the directory above passes on: not the user's own.
    }
    let answer = user.at("group");
    let stand_ins = user.stand_ins(&[("getent", &format!("cat '{}'", answer.display()))]);
    for (mode, group, taken) in [
        (0o770, format!("{name}:x:{gid}:{name},another"), false),
        (0o775, format!("{name}:x:{gid}:another"), false),
        (0o770, format!("staff:x:{gid}:"), false),
        (0o770, format!("{name}:x:{gid}:"), true),
        (0o775, format!("{name}:x:{gid}:{name}"), true),
    ] {
        set_mode(&holds, mode);
        std::fs::write(&answer, format!("{group}\n")).unwrap();
        let done = user.fetches_with(&stand_ins, "a");
        if taken {
            answered(&done);
            continue;
        }
        let why = refused(&done);
        assert!(why.contains("hmz-refused not-private"), "{group}: {why}");
        let named = format!("{}\n", holds.display());
        assert!(why.contains(&named), "{group}: {why}");
    }
}

/// What holds the cache, or the cache, where `ls` marks an access list on it, is refused, whatever
/// the list says; where it marks none, it is taken.
#[test]
fn an_access_list_on_what_holds_the_cache_is_refused() {
    let user = User::new();
    user.repository("a");
    let holds = user.home().join(".cache");
    std::fs::create_dir_all(&holds).unwrap();
    set_mode(&holds, 0o700);
    let marked = user.at("marked");
    let marks = format!(
        "for last; do :; done\n\
         case $last in \"$(cat '{}')\") /bin/ls \"$@\" | sed '1s/^\\([^ ]*\\)/\\1+/' ;; *) exec /bin/ls \"$@\" ;; esac",
        marked.display()
    );
    let stand_ins = user.stand_ins(&[("ls", &marks)]);
    let cache = holds.join("hmz/flows");
    for at in [&holds, &holds.join("hmz"), &cache] {
        std::fs::write(&marked, format!("{}/", at.display())).unwrap();
        let why = refused(&user.fetches_with(&stand_ins, "a"));
        assert!(why.contains("hmz-refused not-private"), "{why}");
        let named = format!("{}\n", at.display());
        assert!(why.contains(&named), "{why}");
    }
    std::fs::write(&marked, "nowhere").unwrap();
    answered(&user.fetches_with(&stand_ins, "a"));
}

/// An access list of the file system's own, where it keeps one, passed on from what holds the
/// cache: refused, and taken once it is gone.
#[cfg(target_os = "linux")]
#[test]
fn an_access_list_passed_on_from_what_holds_the_cache_is_refused() {
    use std::os::unix::ffi::OsStrExt;
    let user = User::new();
    user.repository("a");
    let holds = user.home().join(".cache");
    std::fs::create_dir_all(&holds).unwrap();
    set_mode(&holds, 0o700);
    // What is made in it, a group of another's may write: as it is kept, in little-endian words.
    let other: u32 = id("-g").parse::<u32>().unwrap() + 1;
    let undefined = u32::MAX;
    let mut list = 2u32.to_le_bytes().to_vec();
    for (tag, may, whose) in [
        (0x01u16, 7u16, undefined),
        (0x04, 5, undefined),
        (0x08, 7, other),
        (0x10, 7, undefined),
        (0x20, 0, undefined),
    ] {
        list.extend(tag.to_le_bytes());
        list.extend(may.to_le_bytes());
        list.extend(whose.to_le_bytes());
    }
    let at = std::ffi::CString::new(holds.as_os_str().as_bytes()).unwrap();
    let name = c"system.posix_acl_default";
    // SAFETY: both names end in a nul, and the value is read for as long as it is.
    let kept = unsafe {
        libc::setxattr(
            at.as_ptr(),
            name.as_ptr(),
            list.as_ptr().cast(),
            list.len(),
            0,
        )
    };
    if kept != 0 {
        return; // A file system that keeps no access list.
    }
    let why = refused(&user.fetches("a", "main"));
    assert!(why.contains("hmz-refused not-private"), "{why}");
    let named = format!("{}\n", holds.display());
    assert!(why.contains(&named), "{why}");
    // SAFETY: as above.
    let gone = unsafe { libc::removexattr(at.as_ptr(), name.as_ptr()) };
    assert_eq!(gone, 0);
    std::fs::remove_dir_all(holds.join("hmz")).unwrap();
    answered(&user.fetches("a", "main"));
}

/// What the script makes to hold the cache, and in it, no other user may write, whatever the umask.
#[test]
fn what_it_makes_no_other_user_may_write() {
    let user = User::new();
    user.repository("team/flows");
    let args = ["fetch", "git.test", "team/flows", "goal", "main", ""];
    let done = user.after("umask 000\n", Path::new("/"), &args).output();
    answered(&done.unwrap());
    let mut at = user.home().join(".cache");
    for name in ["hmz", "flows", "git.test", "team", "flows", "-", ""] {
        let mode = std::fs::metadata(&at).unwrap().permissions().mode();
        assert_eq!(mode & 0o022, 0, "{}: {mode:o}", at.display());
        at.push(name);
    }
}

/// A setup is refused while another holds what it makes its copy in, and that is left to it; what
/// a setup cut short long ago held is taken over, and let go of when done. What was made while
/// another took it over is not taken for done, and what that one holds is left to it.
#[test]
fn one_setup_at_a_time_and_what_one_cut_short_held_taken_over() {
    let user = User::new();
    let commit = user.repository("a");
    answered(&user.fetches("a", "main"));
    let held = user.held("a", &commit);
    let done = held.with_extension("done");
    let setup = |argv: &[&str]| {
        let mut args = vec!["setup", "git.test", "a", "goal", &commit, "--"];
        args.extend(argv);
        user.runs(Path::new("/"), &args)
    };
    let holder = || std::fs::read_link(&held).ok();

    std::os::unix::fs::symlink("another", &held).unwrap();
    let why = refused(&setup(&["true"]));
    assert!(why.contains("hmz-refused being-set-up"), "{why}");
    assert_eq!(holder(), Some(PathBuf::from("another")));

    let long_ago = user.at("long-ago");
    std::fs::write(&long_ago, "").unwrap();
    let then = SystemTime::now() - Duration::from_secs(30 * 60);
    let file = std::fs::File::options().write(true).open(&long_ago);
    file.unwrap().set_modified(then).unwrap();
    let touched = Command::new("touch")
        .arg("-h")
        .arg("-r")
        .arg(&long_ago)
        .arg(&held)
        .status();
    assert!(touched.unwrap().success());
    answered(&setup(&["true"]));
    assert_eq!(holder(), None, "what it held is left");
    assert!(done.exists());

    std::fs::remove_file(&done).unwrap();
    let takes = format!("rm -f '{0}' && ln -s another '{0}'", held.display());
    let why = refused(&setup(&["sh", "-c", &takes]));
    assert!(why.contains("hmz-refused being-set-up"), "{why}");
    assert_eq!(holder(), Some(PathBuf::from("another")));
    assert!(!done.exists());
}

/// On a Mac, whose `ls` marks a mode `@` in place of `+` where a file has other attributes too, the
/// entries of an access list are read: one on what holds the cache is refused, and a mode marked
/// `@` alone is taken.
#[test]
fn on_a_mac_the_entries_of_an_access_list_are_read() {
    let user = User::new();
    user.repository("a");
    let holds = user.home().join(".cache");
    std::fs::create_dir_all(&holds).unwrap();
    set_mode(&holds, 0o700);
    let marked = user.at("marked");
    let marks = format!(
        "if [ \"$1\" = -lde ]; then\n\
           shift; [ \"$1\" != -- ] || shift\n\
           printf 'drwx------@ 3 u staff 96 Jan  1 00:00 %s\\n' \"$1\"\n\
           [ \"$1\" != \"$(cat '{}')\" ] || printf ' 0: group:staff allow add_file,delete_child\\n'\n\
           exit 0\n\
         fi\n\
         exec {} \"$@\"",
        marked.display(),
        real("ls")
    );
    let stand_ins = user.stand_ins(&[("uname", "echo Darwin"), ("ls", &marks)]);
    std::fs::write(&marked, format!("{}/", holds.display())).unwrap();
    let why = refused(&user.fetches_with(&stand_ins, "a"));
    assert!(why.contains("hmz-refused not-private"), "{why}");
    assert!(why.contains(&format!("{}\n", holds.display())), "{why}");
    std::fs::write(&marked, "nowhere").unwrap();
    answered(&user.fetches_with(&stand_ins, "a"));
}

/// Where `ls` marks no access list, as BusyBox's does not, what holds the cache is refused, saying
/// that whether another may write it could not be judged.
#[test]
fn where_ls_marks_no_access_list_the_cache_is_refused() {
    let user = User::new();
    user.repository("a");
    let busybox = format!(
        "[ \"$1\" != --help ] || {{ echo 'BusyBox v1.36.1 multi-call binary.' >&2; exit 1; }}\n\
         exec {} \"$@\"",
        real("ls")
    );
    let stand_ins = user.stand_ins(&[("ls", &busybox)]);
    let why = refused(&user.fetches_with(&stand_ins, "a"));
    assert!(why.contains("hmz-refused unjudged"), "{why}");
    let holds = user.home().join(".cache");
    assert!(why.contains(&format!("{}\n", holds.display())), "{why}");
}

/// What a setup cut short held is taken over by the setup that first claims it: another that
/// claims it between the judgement and the taking over keeps it, whether or not it has taken it
/// over yet, and nothing is set up.
#[test]
fn what_one_cut_short_held_is_taken_over_by_the_first_that_claims_it() {
    for swapped in [true, false] {
        let user = User::new();
        let commit = user.repository("a");
        answered(&user.fetches("a", "main"));
        let held = user.held("a", &commit);
        let claim = user.base("a").join("-gone.stale-one");
        let done = held.with_extension("done");
        std::os::unix::fs::symlink("stale-one", &held).unwrap();
        // Another, as this one judges what is held, claims it, and may have taken it over.
        let takes = if swapped {
            format!("rm -f '{0}' && ln -s another '{0}' && ", held.display())
        } else {
            String::new()
        };
        let judged = format!(
            "case \"$*\" in\n\
               *'{0} -prune -mmin +16'*) {1}ln -s another '{2}'; echo '{0}'; exit 0 ;;\n\
             esac\n\
             exec {3} \"$@\"",
            held.display(),
            takes,
            claim.display(),
            real("find")
        );
        let stand_ins = user.stand_ins(&[("find", &judged)]);
        let args = ["setup", "git.test", "a", "goal", &commit, "--", "true"];
        let mut setup = user.script(Path::new("/"), &args);
        let setup = setup.env("PATH", before(&stand_ins)).output().unwrap();
        let why = refused(&setup);
        assert!(why.contains("hmz-refused being-set-up"), "{swapped}: {why}");
        let holder = std::fs::read_link(&held).unwrap();
        let was = if swapped { "another" } else { "stale-one" };
        assert_eq!(holder, PathBuf::from(was), "{swapped}");
        assert_eq!(
            std::fs::read_link(&claim).unwrap(),
            PathBuf::from("another")
        );
        assert!(!done.exists(), "{swapped}");
    }
}

/// Every git the script starts speaks in the C locale, as what it says is read; the setup runs in
/// the user's own.
#[test]
fn git_speaks_in_the_c_locale_and_a_setup_in_the_users_own() {
    let user = User::new();
    let commit = user.repository("a");
    let told = user.at("told");
    let speaks = format!(
        "printf '%s|%s\\n' \"${{LC_ALL-unset}}\" \"${{LANGUAGE-unset}}\" >> '{}'\nexec {} \"$@\"",
        told.display(),
        real("git")
    );
    let stand_ins = user.stand_ins(&[("git", &speaks)]);
    let ran = user.at("ran");
    let says = format!(
        "printf '%s|%s' \"$LANG\" \"${{LC_ALL-unset}}\" > '{}'",
        ran.display()
    );
    for args in [
        vec!["fetch", "git.test", "a", "goal", "main", ""],
        vec![
            "setup", "git.test", "a", "goal", &commit, "--", "sh", "-c", &says,
        ],
    ] {
        let mut command = user.script(Path::new("/"), &args);
        let command = command
            .env("PATH", before(&stand_ins))
            .env("LANG", "de_DE.UTF-8")
            .env("LANGUAGE", "de");
        answered(&command.output().unwrap());
    }
    let told = std::fs::read_to_string(&told).unwrap();
    assert!(!told.is_empty());
    assert!(told.lines().all(|one| one == "C|"), "{told}");
    let ran = std::fs::read_to_string(&ran).unwrap();
    assert_eq!(ran, "de_DE.UTF-8|unset");
}

/// A copy set up and whole as it is judged is taken as it is: nothing of it is made again by a
/// setup that does not hold it, though it changes after.
#[test]
fn a_copy_judged_whole_is_not_made_again_unheld() {
    let user = User::new();
    let commit = user.repository("a");
    answered(&user.fetches("a", "main"));
    let args = ["setup", "git.test", "a", "goal", &commit, "--", "true"];
    let first = answered(&user.runs(Path::new("/"), &args));
    let copy = PathBuf::from(&first["root"]);
    // The checkout is hashed first, then the copy: after that, the copy changes.
    let counted = user.at("counted");
    let changes = format!(
        "case \"$*\" in\n\
           *-check.*) n=$(($(cat '{0}' 2>/dev/null || echo 0) + 1)); echo $n > '{0}'\n\
             [ $n != 3 ] || {{ chmod u+w '{1}' && touch '{1}/changed'; }} ;;\n\
         esac\n\
         exec {2} \"$@\"",
        counted.display(),
        copy.display(),
        real("mktemp")
    );
    let stand_ins = user.stand_ins(&[("mktemp", &changes)]);
    let mut setup = user.script(Path::new("/"), &args);
    let again = answered(&setup.env("PATH", before(&stand_ins)).output().unwrap());
    assert_eq!(again["root"], first["root"]);
    let held = user.held("a", &commit);
    assert!(std::fs::symlink_metadata(&held).is_err(), "it was held");
}
