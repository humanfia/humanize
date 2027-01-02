//! The repositories flows, drivers and skills are fetched from, by the `git` on `PATH`.

use std::collections::BTreeMap;
use std::ffi::{OsStr, OsString};
use std::fs;
use std::io::{self, ErrorKind};
use std::os::fd::{AsFd, AsRawFd, BorrowedFd};
use std::os::unix::fs::PermissionsExt;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::{Duration, Instant, SystemTime};

use super::archive::{MOST_BYTES, MOST_MEMBERS};
use super::digest::blake2b;
use super::names::{plain, signed_out};
use super::placing::{Holding, Turn, keeps_private, put, unmoved};
use super::program::{SAYS, run, run_alone, told, wanted};
use super::source::{host_of, protects_skills};
use crate::epic::whole;
use crate::lifecycle::{apart, logs};
use crate::walking::walk;

/// How long one command is given. A repository of text files takes seconds.
const PATIENCE: Duration = Duration::from_secs(60);
/// How long one is given that has a checkout made, for which a repository is cloned with all it was.
const CHECKING_OUT: Duration = Duration::from_secs(120);

/// How old a lock is that is left over, whatever says that a git is at work: each that is started
/// here is ended long before, and one of its user's own holds none for as long.
const OVER: Duration = Duration::from_secs(3600);

/// What a repository is fetched over, also where its host sends git on to elsewhere.
const ROADS: &str = "https:ssh:file";

/// Those that nothing protects and that a server may send git on to.
const BARE: [&str; 3] = ["http", "ftp", "ftps"];
/// What keeps git from fetching a part of a repository from where its server says it is.
const WHOLLY: [&str; 2] = ["transfer.bundleURI=false", "fetch.uriProtocols="];

/// What a git at work in a repository that was fetched is told first. Where the user's settings have
/// it look for hooks among a repository's own files, whoever may push there would run what they
/// like here; and it leaves none to watch the files. It keeps the log that [`is_untouched`] reads,
/// also where the user's settings have git keep none. And one that only asks, as each listing does,
/// takes no lock that a fetch meanwhile would fail on.
const OWN: [&str; 7] = [
    "--no-optional-locks",
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "core.fsmonitor=false",
    "-c",
    "core.logAllRefUpdates=true",
];

/// What every git is told of this process's environment: where it and what it runs are, where its
/// settings are, and how it reaches a host: by which ssh, with the keys of which agent, through
/// which proxy, and trusting whom; and what leads it, and the helpers its user set up for it, to a
/// sign-in kept for that host.
const TOLD: [&str; 28] = [
    "PATH",
    "HOME",
    "XDG_CONFIG_HOME",
    "TMPDIR",
    "USER",
    "LOGNAME",
    "GIT_SSH_COMMAND",
    "GIT_SSH",
    "SSH_AUTH_SOCK",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "GIT_SSL_CAINFO",
    "GIT_CONFIG_GLOBAL",
    "GIT_CONFIG_SYSTEM",
    "XDG_RUNTIME_DIR",
    "XDG_CACHE_HOME",
    "DBUS_SESSION_BUS_ADDRESS",
    "GNUPGHOME",
    "PASSWORD_STORE_DIR",
    "GH_CONFIG_DIR",
];
/// A token of GitHub's own, told for what an author named only where GitHub has the repository.
const GITHUB: [&str; 2] = ["GH_TOKEN", "GITHUB_TOKEN"];
/// What answers whatever host asks, and what a program needs to ask its user: told for a repository
/// the user named, and never for one that somebody else did.
const ANSWERS: [&str; 4] = [
    "GIT_ASKPASS",
    "SSH_ASKPASS",
    "GH_ENTERPRISE_TOKEN",
    "GITHUB_ENTERPRISE_TOKEN",
];
const ASKS: [&str; 3] = ["DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY"];
/// How many settings of git's own are given by variables, and what each is and is set to, before
/// its number. They too are told for a repository the user named alone, as one may be a password.
const SETTINGS: &str = "GIT_CONFIG_COUNT";
const SETTING: [&str; 2] = ["GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"];
/// The settings of the git this process was started under, if by one: no git here is told them.
const PARAMETERS: &str = "GIT_CONFIG_PARAMETERS";

/// Who named a repository.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Named {
    ByUser,
    /// By somebody else: the author of a flow, a flowverse or a driver, or a project.
    ByAuthor,
}

/// Who named the repository a git is started for, which says how much of a sign-in it is told.
#[derive(Clone, Copy)]
enum By<'a> {
    User,
    /// Somebody else, by this URL; and what says that a git is at work in the clone of it.
    Author(&'a str, Option<BorrowedFd<'a>>),
    /// Humanize itself: it is told no more than of an author's that is none of
    /// GitHub's, as nobody signs in to it. No file it writes may have over so many bytes.
    Humanize(u64),
}

impl<'a> By<'a> {
    fn of(named: Named, url: &'a str) -> Self {
        match named {
            Named::ByUser => Self::User,
            Named::ByAuthor => Self::Author(url, None),
        }
    }

    /// The URL somebody else named the repository by, which git is not told again where a clone of
    /// it holds it.
    fn url(self) -> Option<&'a str> {
        match self {
            Self::User | Self::Humanize(_) => None,
            Self::Author(url, _) => Some(url),
        }
    }

    fn git(self) -> Command {
        let mut command = self.asks();
        if let Self::Author(url, _) = self
            && signs_github(url)
        {
            // Or git-lfs signs in, by the same token, to wherever the repository says that it stores
            // its large files: what is said here comes before that.
            command.args(["-c", &format!("lfs.url={}", self.stores(url))]);
        }
        if let Self::Author(_, Some(works)) = self {
            holds(&mut command, works);
        }
        command
    }

    /// Where git-lfs is to ask for the large files of a repository GitHub has. It leads that on by
    /// the user's settings, as git does the URL. Below the repository there is something over http
    /// alone: over ssh, or on this machine, git-lfs is told the repository.
    fn stores(self, url: &str) -> String {
        let led = self.led(&[], &words(&["--", url]));
        if !led.is_empty() && !led.starts_with("https://") && !led.starts_with("http://") {
            return led;
        }
        let repository = url.trim_end_matches('/');
        let repository = repository.strip_suffix(".git").unwrap_or(repository);
        format!("{repository}.git/info/lfs")
    }

    /// Where the user's settings lead git on to from the repository that follows `--` in what it is
    /// told, `at` what it is told of where it is.
    fn led(self, at: &[&OsStr], words: &[&OsStr]) -> String {
        let named = words.iter().skip_while(|one| **one != "--").take(2);
        let mut asks = self.asks();
        let asks = asks.args(at).args(["ls-remote", "--get-url"]).args(named);
        // Where there is no git, the one that is to ask says so.
        let led = run(asks, PATIENCE).map(|ran| ran.out);
        led.unwrap_or_default().trim().to_owned()
    }

    /// The same git, told nothing of git-lfs.
    fn asks(self) -> Command {
        let mut command = Command::new("git");
        apart(&mut command);
        let mut names = TOLD.to_vec();
        match self {
            Self::User => names.extend(GITHUB.iter().chain(&ANSWERS).chain(&ASKS)),
            Self::Author(url, _) if signs_github(url) => names.extend(GITHUB),
            Self::Author(..) | Self::Humanize(_) => {}
        }
        // Never a prompt for a password nobody is there to type.
        told(&mut command, &names).env("GIT_TERMINAL_PROMPT", "0");
        match self {
            Self::User => command.envs(settings()),
            // A program to ask that the user's settings name answers whatever host asks as well.
            Self::Author(..) | Self::Humanize(_) => command.args(["-c", "core.askPass="]),
        };
        command
    }

    /// What to add to why such a git did not reach a repository, by what it was not told: the names
    /// of what may hold a sign-in, never what they are set to.
    fn withheld(self) -> String {
        let Self::Author(url, _) = self else {
            return String::new();
        };
        withheld(signs_github(url))
    }
}

/// The same, where all the repositories are GitHub's, or are not.
fn withheld(are_githubs: bool) -> String {
    let github: &[&str] = if are_githubs { &[] } else { &GITHUB };
    let names = [&ANSWERS, github, &[SETTINGS, PARAMETERS]].concat();
    let names = names.into_iter();
    let names: Vec<_> = names
        .filter(|one| std::env::var_os(one).is_some_and(|said| !said.is_empty()))
        .collect();
    let shown = match names.split_last() {
        None => return String::new(),
        Some((last, [])) => (*last).to_owned(),
        Some((last, all)) => format!("{} and {last}", all.join(", ")),
    };
    format!(
        "; as somebody else than you named it, git was not given {shown}: a sign-in for it takes a \
         credential helper set up for its host"
    )
}

/// What a program that starts a git of its own is told (REQ-DAEMON-053), for the repositories
/// somebody else than the user named by `git+` URLs.
pub struct Fetching {
    repositories: usize,
    are_githubs: bool,
}

impl Fetching {
    pub fn of<'a>(urls: impl IntoIterator<Item = &'a str>) -> Self {
        let urls = urls.into_iter().filter_map(|one| one.strip_prefix("git+"));
        // `uv` reads a backslash as a `/`, which ends the host.
        let are: Vec<bool> = urls
            .map(|one| signs_github(one) && !one.contains('\\'))
            .collect();
        Self {
            repositories: are.len(),
            are_githubs: !are.is_empty() && are.iter().all(|one| *one),
        }
    }

    /// The lines of a shell script that leave its environment as such a program is to have it:
    /// one process fetches them all, so a token of GitHub's is left where all are GitHub's alone.
    pub fn script(&self) -> String {
        let github: &[&str] = if self.are_githubs { &[] } else { &GITHUB };
        let names = [&ANSWERS, &ASKS[..], github, &[SETTINGS, PARAMETERS]].concat();
        let [key, value] = SETTING;
        format!(
            "for one in $(env | sed -n 's/^\\({key}[0-9]*\\)=.*/\\1/p; s/^\\({value}[0-9]*\\)=.*/\\1/p')\n\
             do unset \"$one\"; done\n\
             unset {}\n\
             export GIT_TERMINAL_PROMPT=0 {SETTINGS}=1 {key}0=core.askPass {value}0=\n",
            names.join(" ")
        )
    }

    /// What to add to why one could not be fetched here, by what was left out for it.
    pub fn withheld(&self) -> String {
        if self.repositories == 0 {
            return String::new();
        }
        withheld(self.are_githubs)
    }
}

/// Has a program hold what this process has open for as long as it is there.
fn holds(command: &mut Command, open: BorrowedFd<'_>) {
    let open = open.as_raw_fd();
    let keeps = move || {
        // SAFETY: a plain system call, which may be made between a fork and an exec.
        match unsafe { libc::fcntl(open, libc::F_SETFD, 0) } {
            0 => Ok(()),
            _ => Err(io::Error::last_os_error()),
        }
    };
    // SAFETY: what is run there allocates nothing and takes no lock.
    unsafe { command.pre_exec(keeps) };
}

/// The settings given by variables: of so many as there are said to be, and how many that is.
fn settings() -> Vec<(OsString, OsString)> {
    let Some(said) = std::env::var_os(SETTINGS) else {
        return Vec::new();
    };
    let count = said.to_str().and_then(|one| one.trim().parse().ok());
    let is_one = |name: &OsString| {
        let name = name.to_str().unwrap_or("");
        let mut numbers = SETTING.iter().filter_map(|under| name.strip_prefix(under));
        numbers.any(|one| one.parse::<u32>().is_ok_and(|one| Some(one) < count))
    };
    let mut all: Vec<_> = std::env::vars_os()
        .filter(|(name, _)| is_one(name))
        .collect();
    all.push((SETTINGS.into(), said));
    all
}

/// Whether a token of GitHub's signs in to a repository: it is on GitHub's own hosts, and asked for
/// over https. What signs in over ssh is a key.
fn signs_github(url: &str) -> bool {
    let host = host_of(url);
    url.starts_with("https://") && (host == "github.com" || host.ends_with(".ghe.com"))
}

/// Gives a program that starts git for a flow named by an id what such a git is told of this
/// process's environment, whoever named it (REQ-DAEMON-053): GitHub's tokens only where GitHub has
/// the repository, and nothing that answers whatever host asks.
pub fn told_for_an_id(command: &mut Command, is_githubs: bool) -> &mut Command {
    let mut names = TOLD.to_vec();
    if is_githubs {
        names.extend(GITHUB);
    }
    told(command, &names).env("GIT_TERMINAL_PROMPT", "0")
}

/// What of its environment a git for a flow named by an id is not to have on another machine, where
/// nothing of this process's is handed on (REQ-DAEMON-053): what answers whatever host asks, git's
/// settings given by variables, and GitHub's tokens where GitHub does not have the repository.
pub fn untold_for_an_id(is_githubs: bool) -> Vec<&'static str> {
    let given = [SETTINGS, PARAMETERS];
    let mut names = [ANSWERS.as_slice(), ASKS.as_slice(), given.as_slice()].concat();
    if !is_githubs {
        names.extend(GITHUB);
    }
    names
}

/// A `git` for a repository the user named, or for one here, told no more of this process's
/// environment than it may be.
pub fn git_told() -> Command {
    By::User.git()
}

fn git(words: &[&OsStr]) -> Result<String, String> {
    said(By::User, PATIENCE, words)
}

fn said(by: By<'_>, patience: Duration, words: &[&OsStr]) -> Result<String, String> {
    let named = words.get(if words[0] == "-C" { 2 } else { 0 });
    let named = named.and_then(|one| one.to_str()).unwrap_or("");
    let runs = |command: &mut Command| {
        let ran = match by {
            By::Humanize(most) => run_alone(command, patience, most),
            _ => run(command, patience),
        };
        ran.map_err(|why| unrun(&why))
    };
    let strictly = [("GIT_ALLOW_PROTOCOL", ROADS)];
    let mut ran = runs(by.git().args(OWN).args(words).envs(strictly))?;
    if ran.well == Some(false) && is_mirrored(&ran.err, words) {
        let (set, led) = settled(by, words).map_err(|why| unrun(&why))?;
        let told = mirrored(&set);
        ran = runs(by.git().args(OWN).args(&told).args(words))?;
        if ran.well == Some(false)
            && let Some(stays) = signed_in(&ran.err, &led)
        {
            ran = runs(by.git().args(OWN).args(&told).args(stays).args(words))?;
        }
    }
    match ran.well {
        None => Err(format!(
            "git {named} took longer than {}s",
            patience.as_secs()
        )),
        Some(true) => Ok(ran.out),
        Some(false) if ran.err.trim().is_empty() => Err(format!("git {named} failed")),
        Some(false) => {
            let asks_a_host = ["clone", "fetch", "ls-remote"].contains(&named);
            let more = if asks_a_host {
                by.withheld()
            } else {
                String::new()
            };
            let asked = words.iter().filter_map(|one| one.to_str());
            let why = signed_out(ran.err.trim(), asked.chain(by.url()), "***");
            Err(why + &more)
        }
    }
}

/// Why no git could be run.
fn unrun(why: &io::Error) -> String {
    match why.kind() {
        ErrorKind::NotFound => "git is not installed here, and this is a git repository".to_owned(),
        _ => whole(why, Path::new("git")),
    }
}

/// What the user's settings say of the schemes a git told these words may ask by, and where they lead
/// it on to. They may say it of the repositories in one place alone, or of those with one remote: a
/// clone is not there yet, so an empty repository is that has its remote, for as long as they are asked.
fn settled(by: By<'_>, words: &[&OsStr]) -> io::Result<(String, String)> {
    let made = words.last().filter(|_| words[0] == "clone");
    let mut at = match words[0] == "-C" {
        true => words[..2].to_vec(),
        false => Vec::new(),
    };
    if let Some(made) = made {
        let mut makes = by.asks();
        let makes = makes.args(["init", "--quiet", "--"]).arg(made);
        if run(makes, PATIENCE)?.well == Some(true) {
            at = vec!["-C".as_ref(), made];
            let url = words.iter().skip_while(|one| **one != "--").nth(1);
            let mut names = by.asks();
            let names = names.args(&at).args(["config", "remote.origin.url"]);
            run(names.args(url), PATIENCE)?;
        }
    }
    let asks = ["config", "--get-regexp", r"^protocol\.(.*\.)?allow$"];
    let set = run(by.asks().args(&at).args(asks), PATIENCE);
    let led = by.led(&at, words);
    if let Some(made) = made {
        let _ = fs::remove_dir_all(made);
    }
    Ok((set?.out, led))
}

/// Whether git was to ask by a scheme it may not, which none of what it was given is of: its user's
/// own configuration has it ask another place.
fn is_mirrored(said: &str, words: &[&OsStr]) -> bool {
    let is_refused = said.split_once("transport '");
    let is_refused = is_refused.is_some_and(|(_, rest)| rest.contains("' not allowed"));
    let mut given = words.iter().filter_map(|one| one.to_str());
    is_refused && given.all(|one| protects_skills(one).is_ok())
}

/// What a git is told where its user's own configuration has it ask by another scheme than [`ROADS`],
/// by what that has `set` of those it may. It may by one of [`BARE`], unless it is never to, at the
/// address it starts from alone, and not at one a server names. The git of a backup is told the same
/// where it asks over https.
pub fn mirrored(set: &str) -> Vec<String> {
    let is_never = |key: &str| {
        let mut all = set.lines().filter_map(|line| line.split_once(' '));
        let last = all.rfind(|(one, _)| *one == key);
        last.map(|(_, said)| said.eq_ignore_ascii_case("never"))
    };
    let may = |scheme: &&str| {
        let of_it = is_never(&format!("protocol.{scheme}.allow"));
        !of_it
            .or_else(|| is_never("protocol.allow"))
            .unwrap_or(false)
    };
    let may = BARE.into_iter().filter(may);
    let may = may.map(|scheme| format!("protocol.{scheme}.allow=user"));
    let all = may.chain(WHOLLY.map(str::to_owned));
    all.flat_map(|one| ["-c".to_owned(), one]).collect()
}

/// What a git is told besides, by what it `said`, where it could not sign in to the mirror over plain
/// http that its user's settings `led` it to. An older libcurl, as that of Ubuntu 22.04, takes its own
/// second request, the one with what the URL signs in by, for one that a server sent it on to, which
/// [`mirrored`] has it refuse. So it may ask by http wherever that is, and is sent on from that
/// address to nowhere: what is said of a whole address goes before what the user says of a part. It
/// heeds neither where it cannot read the URL, as with a `%` that stands for itself, so it is told the
/// same of every address.
///
/// By a URL without a password a helper signs in, which libcurl does not ask again for; and which has
/// forgotten by then what was refused.
fn signed_in(said: &str, led: &str) -> Option<[String; 6]> {
    // By a remote helper, its name comes first.
    let helped = led.split_once("::").filter(|(name, _)| !name.contains('/'));
    let rest = helped.map_or(led, |(_, at)| at).strip_prefix("http://")?;
    let (host, path) = rest.split_once('/').unwrap_or((rest, ""));
    let (signs, host) = host.rsplit_once('@')?;
    let (user, _) = signs.split_once(':')?;
    let at = format!("{host}/{path}");
    let at = at.trim_end_matches('/');
    let failed = format!("fatal: Authentication failed for 'http://{at}");
    let is_so = |line: &str| {
        let rest = line.strip_prefix(&failed);
        rest.is_some_and(|rest| ["'", "/'"].contains(&rest))
    };
    let user = if user.is_empty() {
        String::new()
    } else {
        format!("{user}@")
    };
    let stays = format!("http.http://{user}{at}/.followRedirects=false");
    // The name of a setting ends at the first `=`.
    let is_told = !format!("{user}{at}").contains('=');
    (said.lines().any(is_so) && is_told).then(|| {
        let asks = "protocol.http.allow=always".to_owned();
        let all_stay = "http.followRedirects=false".to_owned();
        let c = || "-c".to_owned();
        [c(), asks, c(), all_stay, c(), stays]
    })
}

/// Whether what went wrong is for the user to see to: a file of theirs in the way, or a lock that a
/// git holds or left.
pub fn is_theirs(why: &str) -> bool {
    why.starts_with(IN_THE_WAY) || why.contains(".lock': File exists")
}

fn words<'a>(all: &[&'a str]) -> Vec<&'a OsStr> {
    all.iter().map(|one| OsStr::new(*one)).collect()
}

fn at<'a>(repository: &'a Path, all: &'a [&'a str]) -> Vec<&'a OsStr> {
    let mut said = vec![OsStr::new("-C"), repository.as_os_str()];
    said.extend(words(all));
    said
}

/// Whether a commit is written out whole.
pub fn is_commit(said: &str) -> bool {
    said.len() == 40
        && said
            .bytes()
            .all(|one| matches!(one, b'0'..=b'9' | b'a'..=b'f'))
}

/// Whether it may be a commit's id, written short.
fn is_short(said: &str) -> bool {
    (4..=64).contains(&said.len()) && said.bytes().all(|one| one.is_ascii_hexdigit())
}

/// Whether it names one ref or commit alone, which git fetches by no other name.
fn is_whole(said: &str) -> bool {
    said.starts_with("refs/") || is_commit(said)
}

/// Why nothing is fetched by a name the repository has no ref of.
fn unnamed(url: &str, of: &str) -> String {
    let url = plain(url);
    format!("{url}@{of} could not be fetched: there is no such ref")
}

/// Whether there is a repository's working copy at a path.
pub fn is_clone(at: &Path) -> bool {
    at.join(".git").exists()
}

/// The commit a clone stands at, or "" for what is none.
pub fn standing(clone: &Path) -> String {
    if !is_clone(clone) {
        return String::new();
    }
    let said = git(&at(clone, &["rev-parse", "HEAD"]));
    said.map(|said| said.trim().to_owned()).unwrap_or_default()
}

/// Whether anything a clone tracks was written into, which fetching it again takes back.
pub fn is_edited(clone: &Path) -> bool {
    let said = ["status", "--porcelain", "--untracked-files=no"];
    is_clone(clone) && git(&at(clone, &said)).is_ok_and(|said| !said.trim().is_empty())
}

/// How the log of a clone says that [`refresh`] took it to what was fetched.
const TAKEN: &str = "reset: moving to FETCH_HEAD";

/// Whether a clone is known to be as it was fetched: with nothing written into it or added there,
/// but for what its repository ignores or a reset that was cut short, and at the commit it was last
/// taken to, by whatever way it came back there.
pub fn is_untouched(clone: &Path) -> bool {
    // Not with what gpg says of each, which the user's settings may ask for.
    let log = ["log", "--walk-reflogs", "--no-show-signature"];
    let log = [&log[..], &["--format=%H %gs"]].concat();
    let stands_so = |said: String| {
        let mut all = said.lines().filter_map(|line| line.split_once(' '));
        let fetches = |how: &str| how.starts_with("clone:") || how == TAKEN;
        let Some((stands, _)) = all.clone().next() else {
            return is_at_fetched(clone);
        };
        all.find(|(_, how)| fetches(how))
            .is_some_and(|(commit, _)| commit == stands)
    };
    is_clone(clone)
        && git(&at(clone, &log)).is_ok_and(stands_so)
        && (is_clean(clone) || is_cut_short(clone))
}

/// Whether taking a clone to what was fetched was cut short, and nobody wrote into it since: git
/// writes the files first, then its index, and then where the clone stands. Each file is as it was
/// or as it was fetched, and what is neither is taken for somebody's.
fn is_cut_short(clone: &Path) -> bool {
    cut_short(clone).is_ok_and(|is_so| is_so)
}

fn cut_short(clone: &Path) -> Result<bool, String> {
    let asks = |all: &[&str]| git(&at(clone, all));
    let is_index_of =
        |of: &str| asks(&["diff", "--cached", "--name-only", of]).map(|said| said.is_empty());
    if !is_index_of("HEAD")? && !is_index_of("FETCH_HEAD")? {
        return Ok(false);
    }
    let said = asks(&["ls-tree", "-r", "-z", "FETCH_HEAD"])?;
    let entries = said
        .split_terminator('\0')
        .filter_map(|line| line.split_once('\t'));
    let theirs: BTreeMap<&str, &str> = entries.map(|(what, name)| (name, what)).collect();
    let how = [
        "status",
        "--porcelain",
        "-z",
        "--no-renames",
        "--ignored",
        "--untracked-files=all",
    ];
    let said = asks(&how)?;
    let (mut written, mut is_so) = (Vec::new(), false);
    for line in said.split_terminator('\0') {
        let (Some(how), Some(name)) = (line.get(1..2), line.get(3..)) else {
            return Ok(false);
        };
        is_so |= how != "!";
        match how {
            " " => {}
            "D" if !theirs.contains_key(name) => {}
            "!" if !meets(&theirs, name) => {}
            "M" | "T" | "?" | "!" if theirs.contains_key(name) => written.push(name),
            _ => return Ok(false),
        }
    }
    if !is_so || written.is_empty() {
        return Ok(is_so);
    }
    let is_file = |name: &&str| {
        let found = clone.join(name).symlink_metadata();
        found
            .ok()
            .filter(fs::Metadata::is_file)
            .map(|found| found.permissions().mode() & 0o100 != 0)
    };
    let asked = [&["hash-object", "--"], &written[..]].concat();
    let said = asks(&asked)?;
    let is_theirs = |(name, held): (&&str, &str)| {
        let mode = match is_file(name) {
            Some(true) => "100755",
            Some(false) => "100644",
            None => return false,
        };
        theirs[name] == format!("{mode} blob {held}")
    };
    Ok(said.lines().count() == written.len() && written.iter().zip(said.lines()).all(is_theirs))
}

/// Whether a file would be written over, or something put in its place or above it, by one of these.
fn meets<T>(theirs: &BTreeMap<&str, T>, name: &str) -> bool {
    let name = name.trim_end_matches('/');
    let above = name.match_indices('/').map(|(end, _)| &name[..end]);
    let within = format!("{name}/");
    let first = theirs.range(within.as_str()..).next();
    theirs.contains_key(name)
        || above.into_iter().any(|above| theirs.contains_key(above))
        || first.is_some_and(|(first, _)| first.starts_with(&within))
}

/// Makes an end of taking a clone to what was fetched, where that was cut short: once another is
/// fetched, nothing tells it from an edit.
fn finishes(by: By<'_>, clone: &Path) -> Result<(), String> {
    match is_cut_short(clone) {
        true => takes(by, clone),
        false => Ok(()),
    }
}

/// Whether a clone without a log of where it stood, as an earlier release left one where the user's
/// settings have git keep none, is at the commit last fetched into it, or else at one that was
/// fetched before: the last fetch may have reached nothing, or been cut short before the clone was
/// taken to it.
fn is_at_fetched(clone: &Path) -> bool {
    let commit = |of: &str| {
        let of = format!("{of}^{{commit}}");
        let said = git(&at(clone, &["rev-parse", "--quiet", "--verify", &of]));
        said.ok().map(|said| said.trim().to_owned())
    };
    let Some(stands) = commit("HEAD") else {
        return false;
    };
    let fetched = commit("FETCH_HEAD");
    if fetched.as_ref() == Some(&stands) {
        return true;
    }
    // What is fetched ends at a commit whose parents are not, and none that is made here does.
    let ends = fs::read_to_string(clone.join(".git/shallow")).unwrap_or_default();
    if ends.lines().any(|one| one == stands) {
        // From what was fetched last, only somebody goes back to another.
        return fetched.is_none() || fetched != commit("ORIG_HEAD");
    }
    if fetched.is_some() {
        return false;
    }
    let mut said = vec!["for-each-ref", "--points-at", &stands, "refs/remotes"];
    // A tag is cloned with no branch. On one, a tag there may be the user's own.
    if git(&at(clone, &["symbolic-ref", "--quiet", "HEAD"])).is_err() {
        said.push("refs/tags");
    }
    git(&at(clone, &said)).is_ok_and(|said| !said.trim().is_empty())
}

/// Takes what a repository says now into a clone of it, whatever is in that.
pub fn refresh(named: Named, clone: &Path, url: &str, to: Option<&str>) -> Result<(), String> {
    let by = By::of(named, url);
    unlocks(clone, OVER);
    finishes(by, clone)?;
    refreshed(by, clone, url, to)
}

/// Why a clone is not taken on where nobody asked for it: something may have been added, changed or
/// committed there.
pub const EDITED: &str = "somebody may have been at work in it";

/// As [`refresh`], where nobody asked for it: nothing that somebody has there is written over, nor
/// what they write or commit while it is fetched. Where git cannot tell, somebody has.
pub fn refresh_unasked(
    named: Named,
    clone: &Path,
    url: &str,
    to: Option<&str>,
) -> Result<(), String> {
    let by = By::of(named, url);
    let stays = |is_so: bool| match is_so {
        true => Ok(()),
        // What git was not let say, as nobody wants it any more, is no edit.
        false => wanted().and(Err(EDITED.to_owned())),
    };
    stays(is_untouched(clone))?;
    unlocks(clone, OVER);
    finishes(by, clone)?;
    let stands = standing(clone);
    // Where it stands may be what somebody committed since that was asked.
    stays(is_untouched(clone))?;
    fetches(by, clone, url, to)?;
    let in_the_way = in_the_way(clone);
    stays(is_clean(clone) && !stands.is_empty() && standing(clone) == stands)?;
    if let Some(one) = in_the_way? {
        return Err(format!("{IN_THE_WAY}{}", clone.join(one).display()));
    }
    takes(by, clone)
}

/// Whether nothing in a clone is other than what is committed there, or added to it.
fn is_clean(clone: &Path) -> bool {
    let said = ["status", "--porcelain", "--untracked-files=all"];
    git(&at(clone, &said)).is_ok_and(|said| said.trim().is_empty())
}

/// How it is said that somebody's own file is where one that was fetched goes.
const IN_THE_WAY: &str = "there is a file of your own at ";

/// The first file in a clone that is none of its repository's, and that what was fetched would
/// write over or take the place of.
fn in_the_way(clone: &Path) -> Result<Option<String>, String> {
    let said = ["ls-tree", "-r", "-z", "--name-only", "FETCH_HEAD"];
    let theirs = git(&at(clone, &said))?;
    let theirs = theirs.split_terminator('\0').map(|name| (name, ()));
    let theirs = theirs.collect();
    // Also those that are ignored, which git writes over without a word.
    let own = git(&at(clone, &["ls-files", "--others", "-z"]))?;
    let mut own = own.split_terminator('\0');
    Ok(own.find(|one| meets(&theirs, one)).map(str::to_owned))
}

fn refreshed(by: By<'_>, clone: &Path, url: &str, to: Option<&str>) -> Result<(), String> {
    fetches(by, clone, url, to)?;
    takes(by, clone)
}

fn fetches(by: By<'_>, clone: &Path, url: &str, to: Option<&str>) -> Result<(), String> {
    // One that an earlier release made is as the umask had it.
    keeps_private(clone)?;
    // Git fetches the tag where a branch has its name too, and clones the branch.
    let found = match to {
        Some(to) if !is_whole(to) => {
            let found = ref_of((by, PATIENCE), &at(clone, &[]), url, to)?;
            // Or git fetches what else it makes of the name: `main` for `+main`.
            if found.is_none() && !is_short(to) {
                return Err(unnamed(url, to));
            }
            found
        }
        _ => None,
    };
    let whole = found.as_ref().map(|(name, _)| name.as_str());
    let to = whole.or(to).unwrap_or("HEAD");
    let fetches = ["fetch", "--depth", "1", "--", url, to];
    said(by, PATIENCE, &at(clone, &fetches)).map(|_| ())
}

fn takes(by: By<'_>, clone: &Path) -> Result<(), String> {
    said(by, PATIENCE, &at(clone, &["reset", "--hard", "FETCH_HEAD"])).map(|_| ())
}

/// Clones a repository to a path, whole or not at all.
pub fn clone(named: Named, url: &str, to: &Path, of: Option<&str>) -> Result<(), String> {
    cloned(By::of(named, url), url, to, of)
}

/// Has the clone of a repository of skills that a flow names at a path, taken on to what it says
/// now where it can be reached.
pub fn skills(url: &str, to: &Path) -> Result<(), String> {
    if is_clone(to) {
        let works = at_work(to);
        let by = By::Author(url, works.as_ref().map(AsFd::as_fd));
        // One here already is what a flow works by where the repository cannot be reached.
        if let Err(why) = refreshed(by, to, "origin", None) {
            logs(format_args!(
                "{} could not be fetched again, so its skills are those fetched before: {why}",
                plain(url)
            ));
        }
        return Ok(());
    }
    cloned(By::Author(url, None), url, to, None)
}

/// Says that a git is at work in a clone, to every process here, for as long as what is answered is
/// held. What one that was killed left locked is let go of first. One that is not old may be of a
/// git that does not say so; and that one is at work may be said by what an earlier one left
/// running, as git does what keeps a password for it.
fn at_work(clone: &Path) -> Option<fs::File> {
    let git = clone.join(".git");
    let works = fs::File::open(&git).ok()?;
    let is_free = works.try_lock().is_ok();
    unlocks(clone, if is_free { PATIENCE * 2 } else { OVER });
    works.lock_shared().ok().map(|()| works)
}

/// Takes away every lock in a clone that is so old.
fn unlocks(clone: &Path, old: Duration) {
    let since = SystemTime::now().checked_sub(old);
    for one in locks(&clone.join(".git")) {
        let made = one.metadata().and_then(|of| of.modified());
        if made.is_ok_and(|made| since.is_some_and(|since| made < since)) {
            let _ = fs::remove_file(one);
        }
    }
}

/// Every lock there is in the directory git keeps a repository in.
pub fn locks(git: &Path) -> impl Iterator<Item = PathBuf> {
    let within = walk(git).into_iter();
    let within = within.filter_entry(|one| one.file_name() != "objects");
    let files = within.flatten().filter(|one| one.file_type().is_file());
    let files = files.map(walkdir::DirEntry::into_path);
    files.filter(|one| one.extension().is_some_and(|one| one == "lock"))
}

fn cloned(by: By<'_>, url: &str, to: &Path, of: Option<&str>) -> Result<(), String> {
    let holding = Holding::beside(to, PATIENCE * 2)?;
    let made = holding.0.join("clone");
    // A branch or a tag is said by its short name alone: another is fetched once cloned.
    let direct = of.filter(|of| is_whole(of));
    let mut asked = vec!["clone", "--depth", "1"];
    if let Some(of) = of.filter(|_| direct.is_none()) {
        asked.extend(["--branch", of]);
    }
    asked.extend(["--", url]);
    let mut asked = words(&asked);
    asked.push(made.as_os_str());
    said(by, PATIENCE, &asked)?;
    keeps_private(&made)?;
    if direct.is_some() {
        refreshed(by, &made, url, direct)?;
    }
    if !standing(to).is_empty() {
        return Ok(());
    }
    put(&made, to)
}

/// Fetches what a repository of Humanize's own has in one directory at a tag, but for what is
/// `without` of it, and answers where that is in `made`, which is not there yet. No more is asked of
/// it than those files, where its host can tell them apart. They are as they were committed, whatever
/// the user's settings or the repository would have git make of them. A commit is held to the bounds
/// of an archive before any file of it is written, as git reads all the names in it for a part.
pub fn directory(
    url: &str,
    tag: &str,
    (within, without): (&str, &[&str]),
    made: &Path,
    until: Instant,
) -> Result<PathBuf, String> {
    let by = By::Humanize(MOST_BYTES);
    let left = || {
        let left = until.saturating_duration_since(Instant::now());
        match left.is_zero() {
            true => Err("there was no time left for it".to_owned()),
            false => Ok(left),
        }
    };
    let clones = [
        "clone",
        "--quiet",
        "--no-checkout",
        "--depth=1",
        "--filter=blob:none",
        "--branch",
        tag,
    ];
    let mut clones = words(&clones);
    for one in &WHOLLY {
        clones.extend(words(&["-c", one]));
    }
    clones.extend(words(&["--", url]));
    clones.push(made.as_os_str());
    said(by, left()?, &clones)?;
    let all = words(&["ls-tree", "-r", "-z", "--name-only", "HEAD"]);
    let all = said(by, left()?, &[&at(made, &[])[..], &all].concat())?;
    if all.len() > SAYS || all.matches('\0').count() > MOST_MEMBERS {
        return Err(format!("it holds more than {MOST_MEMBERS} files at {tag}"));
    }
    let all = all.split_terminator('\0');
    let taken = all.filter(|one| Path::new(one).starts_with(within));
    let by = By::Humanize(MOST_BYTES / taken.count().max(1) as u64);
    let told = |name: &str, text: String| {
        let info = made.join(".git/info");
        let done = fs::create_dir_all(&info).and_then(|()| fs::write(info.join(name), text));
        done.map_err(|why| whole(&why, &info))
    };
    // Before what the repository and its user say of any file.
    let raw = "* -text -eol -ident -filter -working-tree-encoding\n";
    told("attributes", raw.to_owned())?;
    let mut only = format!("/{within}/\n");
    for one in without {
        only.push_str(&format!("!/{within}/{one}\n"));
    }
    told("sparse-checkout", only)?;
    let sparse = [
        "-c",
        "core.sparseCheckout=true",
        "-c",
        "core.sparseCheckoutCone=false",
    ];
    let mut takes = at(made, &sparse);
    takes.extend(words(&["checkout", "--quiet", "--detach", "HEAD"]));
    said(by, left()?, &takes)?;
    Ok(made.join(within))
}

/// Every tag of a repository, by name, and the commit each is at.
pub fn tags(named: Named, url: &str) -> Result<Vec<(String, String)>, String> {
    let by = By::of(named, url);
    let said = said(by, PATIENCE, &words(&["ls-remote", "--tags", "--", url]))?;
    let mut found = BTreeMap::new();
    for line in said.lines() {
        let Some((commit, name)) = line.split_once("\trefs/tags/") else {
            continue;
        };
        // An annotated tag is said twice, the second time with the commit it is of.
        match name.strip_suffix("^{}") {
            Some(name) => found.insert(name.to_owned(), commit.to_owned()),
            None => {
                let _ = found.entry(name.to_owned()).or_insert(commit.to_owned());
                None
            }
        };
    }
    Ok(found.into_iter().collect())
}

/// A directory of a checkout, "" for all of it.
pub fn inside(checkout: &Path, within: &str) -> PathBuf {
    match within {
        "" => checkout.to_owned(),
        within => checkout.join(within),
    }
}

/// Where the checkouts of a repository are kept, one to a commit.
fn pins(pinned: &Path, url: &str) -> PathBuf {
    pinned.join(blake2b(url.as_bytes(), 8))
}

/// The checkout [`pinned`] made of a commit already, or None. Nothing is fetched.
pub fn kept(under: &Path, url: &str, commit: &str) -> Option<PathBuf> {
    let at = pins(under, url).join(commit);
    (is_commit(commit) && is_clone(&at)).then_some(at)
}

/// A checkout of a repository at the commit `of` is at now, kept under `under` and made once.
pub fn pinned(named: Named, under: &Path, url: &str, of: Option<&str>) -> Result<PathBuf, String> {
    pins_within((By::of(named, url), CHECKING_OUT), (under, url, of))
}

fn pins_within(
    how: (By<'_>, Duration),
    (under, url, of): (&Path, &str, Option<&str>),
) -> Result<PathBuf, String> {
    let shown = plain(url);
    let kept = pins(under, url);
    let _turn = Turn::at(&kept)?;
    let commit = match of {
        Some(of) if is_commit(of) => Some(of.to_owned()),
        _ => {
            stands_at(how, url, of).map_err(|why| format!("{shown} could not be reached: {why}"))?
        }
    };
    let there = commit.as_ref().map(|commit| kept.join(commit));
    if let Some(there) = there.filter(|there| is_clone(there)) {
        return Ok(there);
    }
    let named = of.map(|of| format!("@{of}")).unwrap_or_default();
    // Not left to the clone, where names are not the repository's: `origin/main` is its `main` there.
    if commit.is_none()
        && let Some(of) = of.filter(|of| !is_short(of))
    {
        return Err(unnamed(url, of));
    }
    let of = commit.as_deref().or(of).unwrap_or("HEAD");
    checkout(how, &kept, url, of)
        .map_err(|why| format!("{shown}{named} could not be fetched: {why}"))
}

fn checkout(
    (by, patience): (By<'_>, Duration),
    kept: &Path,
    url: &str,
    of: &str,
) -> Result<PathBuf, String> {
    let holding = Holding::beside(&kept.join("clone"), patience * 5)?;
    let made = holding.0.join("clone");
    let said = ["clone", "--quiet", "--no-checkout", "--", url];
    let mut said = words(&said);
    said.push(made.as_os_str());
    self::said(by, patience, &said)?;
    keeps_private(&made)?;
    // Forced, or git says by nothing but words that there was a file it could not write.
    let said = ["checkout", "--quiet", "--force", "--detach", of, "--"];
    self::said(by, patience, &at(&made, &said))?;
    let commit = self::said(by, patience, &at(&made, &["rev-parse", "HEAD"]))?;
    let at = kept.join(commit.trim());
    match fs::rename(&made, &at) {
        // Another process made the same meanwhile.
        Err(why) if !is_clone(&at) => Err(unmoved(&why, &made, &at)),
        _ => Ok(at),
    }
}

/// The commit a ref of a repository is at, or None where it has none of that name.
fn stands_at(
    how: (By<'_>, Duration),
    url: &str,
    of: Option<&str>,
) -> Result<Option<String>, String> {
    let found = ref_of(how, &[], url, of.unwrap_or("HEAD"))?;
    Ok(found.map(|(_, commit)| commit))
}

/// The ref of a repository that a name is of, by its whole name, and the commit it is at; or None
/// where it has none of that name. It is asked from where `within` says.
fn ref_of(
    (by, patience): (By<'_>, Duration),
    within: &[&OsStr],
    url: &str,
    of: &str,
) -> Result<Option<(String, String)>, String> {
    // Every ref whose last parts are these is answered with, so that the one meant is looked for,
    // a branch before a tag, as a clone of it takes a name, and what the repository keeps of a
    // remote of its own last.
    // The commit of an annotated tag has a name of its own, which its tag's does not match, and
    // which is no ref's.
    if of.ends_with("^{}") {
        return Ok(None);
    }
    let peeled = format!("{of}^{{}}");
    let asks = ["ls-remote", "--", url, of, &peeled];
    let said = said(by, patience, &[within, &words(&asks)].concat())?;
    let lines = said.lines().filter_map(|line| line.split_once('\t'));
    let lines: BTreeMap<&str, &str> = lines.map(|(commit, name)| (name, commit)).collect();
    let mut named = ["", "refs/heads/", "refs/tags/", "refs/", "refs/remotes/"]
        .into_iter()
        .map(|under| format!("{under}{of}"));
    Ok(named.find_map(|name| {
        // The commit an annotated tag is of, rather than the tag.
        let peeled = lines.get(format!("{name}^{{}}").as_str());
        let commit = peeled.or_else(|| lines.get(name.as_str())).copied()?;
        Some((name, commit.to_owned()))
    }))
}

#[cfg(test)]
pub mod tests {
    use std::os::unix::fs::MetadataExt;

    use super::super::program::during;
    use super::*;

    /// A repository of a test's own, which nothing outside this machine is asked for.
    pub struct Repository(pub PathBuf);

    impl Repository {
        pub fn new(at: &Path) -> Self {
            fs::create_dir_all(at).unwrap();
            let one = Self(at.to_owned());
            one.git(&["init", "--quiet", "--initial-branch=main"]);
            one
        }

        pub fn git(&self, all: &[&str]) -> String {
            let ran = Command::new("git")
                .args(["-c", "user.name=t", "-c", "user.email=t@t.test"])
                .args(["-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"])
                // Nor is any left at work there, whose files come and go under who copies it.
                .args(["-c", "maintenance.auto=false", "-c", "gc.auto=0"])
                .args(all)
                .current_dir(&self.0)
                .env("GIT_CONFIG_GLOBAL", "/dev/null")
                .env("GIT_CONFIG_SYSTEM", "/dev/null")
                .output()
                .unwrap();
            let err = String::from_utf8_lossy(&ran.stderr);
            assert!(ran.status.success(), "{all:?}: {err}");
            String::from_utf8(ran.stdout).unwrap().trim().to_owned()
        }

        pub fn write(&self, name: &str, text: &str) {
            let at = self.0.join(name);
            fs::create_dir_all(at.parent().unwrap()).unwrap();
            fs::write(at, text).unwrap();
        }

        /// Commits all there is, and says the commit.
        pub fn commit(&self) -> String {
            self.git(&["add", "--all"]);
            self.git(&["commit", "--quiet", "--allow-empty", "-m", "x"]);
            self.git(&["rev-parse", "HEAD"])
        }

        pub fn url(&self) -> String {
            format!("file://{}", self.0.display())
        }
    }

    /// REQ-DAEMON-053: GitHub's tokens go by the host that is asked, which is after the last `@`.
    #[test]
    fn githubs_tokens_are_for_its_own_hosts_over_https() {
        for (url, is_so) in [
            ("https://github.com/a/b", true),
            ("https://x:y@GitHub.com:443/a/b", true),
            ("https://x@github.com:y@elsewhere.test/a", false),
            ("https://github.com@elsewhere.test/a", false),
            ("https://elsewhere.test/@github.com/a", false),
            ("ssh://git@github.com/a/b", false),
            ("git@github.com:a/b", false),
            ("http://github.com/a/b", false),
        ] {
            assert_eq!(signs_github(url), is_so, "{url}");
        }
    }

    /// One process fetches all that a flow depends on.
    #[test]
    fn a_fetcher_is_told_githubs_tokens_where_all_are_githubs() {
        for (urls, is_told) in [
            (&["git+https://github.com/a/b@v1"][..], true),
            (
                &["git+https://github.com/a/b", "https://elsewhere.test/c.whl"],
                true,
            ),
            (
                &["git+https://github.com/a/b", "git+https://elsewhere.test/c"],
                false,
            ),
            (&["git+https://github.com\\@elsewhere.test/c"], false),
            (&["https://github.com/a/b.whl"], false),
            (&[], false),
        ] {
            let script = Fetching::of(urls.iter().copied()).script() + "env";
            let mut command = Command::new("/bin/sh");
            command.args(["-euc", &script]);
            for name in [&GITHUB[..], &ANSWERS, &ASKS].concat() {
                command.env(name, "told");
            }
            let set = [
                (SETTINGS, "2"),
                (PARAMETERS, "'a.b'='c'"),
                ("GIT_CONFIG_KEY_1", "http.extraheader"),
                ("GIT_CONFIG_VALUE_1", "X: token"),
            ];
            let said = command.envs(set).output().unwrap();
            let said = String::from_utf8(said.stdout).unwrap();
            let mut said: Vec<&str> = said
                .lines()
                .filter(|one| one.starts_with("GIT_CONFIG_") || one.ends_with("=told"))
                .collect();
            said.sort_unstable();
            let github = ["GH_TOKEN=told", "GITHUB_TOKEN=told"];
            let settings = [
                "GIT_CONFIG_COUNT=1",
                "GIT_CONFIG_KEY_0=core.askPass",
                "GIT_CONFIG_VALUE_0=",
            ];
            let github = if is_told { &github[..] } else { &[] };
            let mut all = [github, &settings].concat();
            all.sort_unstable();
            assert_eq!(said, all, "{urls:?}");
        }
    }

    #[test]
    fn a_clone_is_of_a_branch_a_tag_a_full_ref_or_a_commit_and_taken_on() {
        let root = tempfile::tempdir().unwrap();
        let theirs = Repository::new(&root.path().join("theirs"));
        theirs.write("a", "1");
        let first = theirs.commit();
        theirs.git(&["tag", "-a", "v1", "-m", "x"]);
        theirs.write("a", "2");
        let second = theirs.commit();
        theirs.git(&["config", "uploadpack.allowAnySHA1InWant", "true"]);
        for (at, of, commit) in [
            ("tag", Some("v1"), &first),
            ("ref", Some("refs/tags/v1"), &first),
            ("commit", Some(first.as_str()), &first),
            ("branch", Some("main"), &second),
            ("default", None, &second),
        ] {
            let to = root.path().join("clones").join(at);
            clone(Named::ByUser, &theirs.url(), &to, of).unwrap();
            assert_eq!(standing(&to), *commit, "{at}");
        }
        let to = root.path().join("clones/default");
        assert!(!is_edited(&to));
        fs::write(to.join("a"), "mine").unwrap();
        assert!(is_edited(&to));
        theirs.write("a", "3");
        let third = theirs.commit();
        refresh(Named::ByUser, &to, &theirs.url(), None).unwrap();
        assert_eq!(
            (standing(&to), fs::read_to_string(to.join("a")).unwrap()),
            (third, "3".to_owned())
        );
        assert_eq!(
            tags(Named::ByUser, &theirs.url()).unwrap(),
            [("v1".to_owned(), first.clone())]
        );
        assert_eq!(standing(root.path()), "");
    }

    /// REQ-DAEMON-045: whoever looks at a clone keeps nobody from taking it on: the lock of its index
    /// is not taken to write down there what a look found.
    #[test]
    fn a_look_at_a_clone_leaves_its_index_alone() {
        let root = tempfile::tempdir().unwrap();
        let theirs = Repository::new(&root.path().join("theirs"));
        theirs.write("a", "1");
        theirs.commit();
        let to = root.path().join("clone");
        clone(Named::ByUser, &theirs.url(), &to, None).unwrap();
        let index = || {
            let of = fs::metadata(to.join(".git/index")).unwrap();
            (of.ino(), of.mtime(), of.mtime_nsec())
        };
        let was = index();
        // Written again as it was, so that the index no longer says how the file is.
        fs::remove_file(to.join("a")).unwrap();
        fs::write(to.join("a"), "1").unwrap();
        assert!(!is_edited(&to) && is_untouched(&to));
        assert_eq!(index(), was);
    }

    /// REQ-DAEMON-045: a clone is somebody's once they wrote into it or committed there, and not for
    /// what they took back, nor for what gpg says of what was fetched.
    #[test]
    fn a_clone_is_untouched_while_it_stands_as_it_was_fetched() {
        let root = tempfile::tempdir().unwrap();
        let theirs = Repository::new(&root.path().join("theirs"));
        theirs.write("a", "1");
        theirs.commit();
        // Signed, as what is merged on GitHub is.
        let said = theirs.git(&["cat-file", "commit", "HEAD"]);
        let (head, why) = said.split_once("\n\n").unwrap();
        let signed = "gpgsig -----BEGIN PGP SIGNATURE-----\n \n x\n -----END PGP SIGNATURE-----";
        let whole = theirs.0.join("signed");
        fs::write(&whole, format!("{head}\n{signed}\n\n{why}\n")).unwrap();
        let signed = theirs.git(&["hash-object", "-t", "commit", "-w", "signed"]);
        fs::remove_file(&whole).unwrap();
        theirs.git(&["reset", "--quiet", "--hard", &signed]);

        let to = root.path().join("clone");
        clone(Named::ByUser, &theirs.url(), &to, None).unwrap();
        let mine = Repository(to.clone());
        let gpg = root.path().join("gpg");
        fs::write(&gpg, "#!/bin/sh\necho 'gpg: whose is it?' >&2\nexit 2\n").unwrap();
        let runs = std::os::unix::fs::PermissionsExt::from_mode(0o755);
        fs::set_permissions(&gpg, runs).unwrap();
        mine.git(&["config", "gpg.program", gpg.to_str().unwrap()]);
        mine.git(&["config", "log.showSignature", "true"]);
        assert!(mine.git(&["log", "-1"]).contains("whose is it?"));
        assert!(is_untouched(&to), "as it was cloned");

        for back in [&["reset", "--hard"][..], &["stash"]] {
            mine.write("a", "mine");
            assert!(!is_untouched(&to), "written into");
            mine.git(back);
            assert!(is_untouched(&to), "taken back by {back:?}");
        }
        mine.write("a", "mine");
        mine.commit();
        assert!(!is_untouched(&to), "committed");
        mine.git(&["reset", "--hard"]);
        assert!(!is_untouched(&to), "a commit that is there still");
        refresh(Named::ByUser, &to, &theirs.url(), None).unwrap();
        assert!(is_untouched(&to), "taken to what is fetched");
    }

    /// REQ-DAEMON-045: what a listing asks of a clone locks nothing there, which a fetch of a start
    /// that comes to it meanwhile would fail on.
    #[test]
    fn what_is_asked_of_a_clone_writes_nothing_there() {
        let root = tempfile::tempdir().unwrap();
        let theirs = Repository::new(&root.path().join("theirs"));
        theirs.write("a", "1");
        theirs.commit();
        let to = root.path().join("clone");
        clone(Named::ByUser, &theirs.url(), &to, None).unwrap();
        // Written again with what it held, so that git has something new to keep of it.
        let old = SystemTime::now() - Duration::from_secs(3600);
        let file = fs::File::options().append(true).open(to.join("a")).unwrap();
        file.set_modified(old).unwrap();
        let index = to.join(".git/index");
        fs::File::open(&index).unwrap().set_modified(old).unwrap();
        assert!(!is_edited(&to) && is_untouched(&to));
        assert_eq!(index.metadata().unwrap().modified().unwrap(), old);
        Repository(to.clone()).git(&["status"]);
        assert_ne!(index.metadata().unwrap().modified().unwrap(), old);
    }

    /// Files, each with what is written there, or "" for one that is taken away.
    type Written<'a> = &'a [(&'a str, &'a str)];

    /// REQ-DAEMON-045: what a reset that was cut short leaves is nobody's edit, however far it came,
    /// and what somebody wrote besides is theirs. It is known also after a fetch that fails.
    #[test]
    fn a_reset_cut_short_is_told_from_an_edit() {
        let root = tempfile::tempdir().unwrap();
        let theirs = Repository::new(&root.path().join("theirs"));
        for (name, text) in [
            (".gitignore", "*.own"),
            ("a", "1"),
            ("gone", "1"),
            ("same", "1"),
        ] {
            theirs.write(name, text);
        }
        theirs.commit();
        let old = root.path().join("old");
        clone(Named::ByUser, &theirs.url(), &old, None).unwrap();
        for (name, text) in [("a", "2"), ("in/new", "2"), ("x.own", "2")] {
            theirs.write(name, text);
        }
        fs::remove_file(theirs.0.join("gone")).unwrap();
        theirs.git(&["add", "--force", "x.own"]);
        let second = theirs.commit();
        let fetches = ["fetch", "--depth", "1", "--", &theirs.url(), "HEAD"];
        Repository(old.clone()).git(&fetches);

        // What is written, whether the index is too, and whether that is nobody's edit.
        let half = [("a", "2"), ("gone", ""), ("x.own", "2")];
        let whole = [&half[..], &[("in/new", "2")]].concat();
        let cases: [(&str, Written, bool, bool); 14] = [
            ("nothing yet", &[], false, true),
            ("a file", &half[..1], false, true),
            ("some files", &half, false, true),
            ("every file", &whole, false, true),
            ("the index", &whole, true, true),
            (
                "one ignored beside",
                &[("a", "2"), ("y.own", "mine")],
                false,
                true,
            ),
            (
                "another text",
                &[("a", "2"), ("in/new", "mine")],
                false,
                false,
            ),
            (
                "another where it is ignored",
                &[("a", "2"), ("x.own", "mine")],
                false,
                false,
            ),
            (
                "another in the place of it",
                &[("a", "2"), ("x.own/y", "mine")],
                false,
                false,
            ),
            (
                "one that is the same",
                &[("a", "2"), ("same", "mine")],
                false,
                false,
            ),
            ("one of none", &[("a", "2"), ("own", "mine")], false, false),
            (
                "one that is there taken away",
                &[("a", "2"), ("same", "")],
                false,
                false,
            ),
            ("the index and one since", &[("a", "mine")], true, false),
            ("the index and one taken back", &[("a", "1")], true, false),
        ];
        for (what, written, is_index, is_nobodys) in cases {
            let to = root.path().join(what);
            let mine = Repository(to.clone());
            let copies = Command::new("cp").arg("-a").args([&old, &to]).status();
            assert!(copies.unwrap().success());
            if is_index {
                // Its index says when each file was made, and these are copies.
                mine.git(&["update-index", "--refresh"]);
                mine.git(&["read-tree", "-m", "-u", "HEAD", "FETCH_HEAD"]);
            }
            for (name, text) in written {
                match text.is_empty() {
                    true => drop(fs::remove_file(to.join(name))),
                    false => mine.write(name, text),
                }
            }
            assert_eq!(is_untouched(&to), is_nobodys, "{what}");
            if is_nobodys && !written.is_empty() {
                refresh_unasked(Named::ByUser, &to, "file:///nowhere/at-all", None).unwrap_err();
                assert_eq!(standing(&to), second, "{what}");
                assert!(is_untouched(&to), "{what}: after a fetch that failed");
                assert_eq!(to.join("y.own").exists(), what.contains("beside"));
            }
        }
        // One that may be run is not one that may not.
        let to = root.path().join("a file");
        let mine = Repository(to.clone());
        mine.git(&["reset", "--quiet", "--hard", "HEAD@{1}"]);
        mine.git(&fetches);
        mine.write("a", "2");
        assert!(is_cut_short(&to));
        fs::set_permissions(to.join("a"), PermissionsExt::from_mode(0o755)).unwrap();
        assert!(!is_cut_short(&to));
    }

    /// REQ-DAEMON-045: a file somebody has in a clone, which its repository ignores, is not written
    /// over by a fetch nobody asked for, nor what a directory of it holds, and keeps no other away.
    #[test]
    fn a_file_that_is_ignored_is_in_the_way_of_its_like_alone() {
        let root = tempfile::tempdir().unwrap();
        for (own, theirs, is_met) in [
            ("own/a", "own/a", true),
            ("own/a/b", "own/a", true),
            ("own/a", "own/a/b", true),
            ("own/a", "own/b", false),
            ("own/a", "own/a.b", false),
            ("own/a.b", "own/a", false),
        ] {
            let name = format!("{own} {theirs}").replace('/', "-");
            let one = Repository::new(&root.path().join("theirs").join(&name));
            one.write(".gitignore", "own\n");
            one.commit();
            let to = root.path().join(&name);
            clone(Named::ByUser, &one.url(), &to, None).unwrap();
            let mine = Repository(to.clone());
            mine.write(own, "mine");
            assert!(is_untouched(&to), "{name}");
            one.write(theirs, "theirs");
            one.git(&["add", "--force", theirs]);
            let commit = one.commit();
            let done = refresh_unasked(Named::ByUser, &to, &one.url(), None);
            assert_eq!(done.is_err(), is_met, "{name}: {done:?}");
            assert_eq!(standing(&to) == commit, !is_met, "{name}");
            assert_eq!(fs::read(to.join(own)).unwrap(), b"mine", "{name}");
        }
    }

    /// The same of a clone that an earlier release made without a log, whose last fetch reached
    /// nothing, or was cut short before the clone was taken to it.
    #[test]
    fn a_clone_without_a_log_is_known_after_a_fetch_that_went_wrong() {
        let root = tempfile::tempdir().unwrap();
        let theirs = Repository::new(&root.path().join("theirs"));
        let writes = |text: &str| {
            theirs.write("a", text);
            let commit = theirs.commit();
            theirs.git(&["tag", "--force", "-a", "v1", "-m", "x"]);
            theirs.git(&["branch", "--force", "other"]);
            commit
        };
        let first = writes("1");
        let mut second = writes("2");
        for (at, of, moves) in [
            ("default", None, true),
            ("tag", Some("v1"), true),
            ("branch", Some("other"), true),
            ("ref", Some("refs/heads/main"), true),
            ("commit", Some(first.as_str()), false),
        ] {
            for is_cut_short in [false, true] {
                let at = format!("{at}-{is_cut_short}");
                let to = root.path().join(&at);
                clone(Named::ByUser, &theirs.url(), &to, of).unwrap();
                let cloned = standing(&to);
                second = writes(&second);
                refresh(Named::ByUser, &to, &theirs.url(), of).unwrap();
                assert_eq!(standing(&to) != cloned, moves, "{at}");
                let mine = Repository(to.clone());
                mine.git(&["config", "core.logAllRefUpdates", "false"]);
                fs::remove_dir_all(to.join(".git/logs")).unwrap();
                assert!(is_untouched(&to), "{at}: as it was fetched");
                let fetched = standing(&to);
                if moves {
                    // Somebody went back to what was there before.
                    mine.git(&["reset", "--hard", &cloned]);
                    assert!(!is_untouched(&to), "{at}: taken back");
                    mine.git(&["reset", "--hard", &fetched]);
                }
                if is_cut_short {
                    second = writes(&second);
                    let of = of.unwrap_or("HEAD");
                    mine.git(&["fetch", "--depth", "1", "--", &theirs.url(), of]);
                } else {
                    let gone = format!("{}-gone", theirs.url());
                    refresh(Named::ByUser, &to, &gone, of).unwrap_err();
                    // A repository that is there to be asked, and gone as it is fetched, leaves this.
                    fs::write(to.join(".git/FETCH_HEAD"), "").unwrap();
                }
                assert_eq!(standing(&to), fetched);
                assert!(is_untouched(&to), "{at}: not taken on");
                mine.write("a", "mine");
                assert!(!is_untouched(&to), "{at}: written into");
                mine.commit();
                assert!(!is_untouched(&to), "{at}: committed");
                mine.git(&["reset", "--hard", &fetched]);
                mine.git(&["commit", "--amend", "-m", "mine"]);
                assert!(!is_untouched(&to), "{at}: written anew");
                // Taken on once, it has a log by which that is known.
                refresh(Named::ByUser, &to, &theirs.url(), of).unwrap();
                assert!(is_untouched(&to), "{at}: taken on");
                refresh(Named::ByUser, &to, "file:///nowhere/at-all", of).unwrap_err();
                assert!(is_untouched(&to), "{at}: not taken on again");
            }
        }
        // Who goes back once a fetch went wrong is known by the log alone, whatever is set there.
        let to = root.path().join("back");
        clone(Named::ByUser, &theirs.url(), &to, None).unwrap();
        let (mine, cloned) = (Repository(to.clone()), standing(&to));
        mine.git(&["config", "core.logAllRefUpdates", "false"]);
        fs::remove_dir_all(to.join(".git/logs")).unwrap();
        writes(&second);
        refresh(Named::ByUser, &to, &theirs.url(), None).unwrap();
        refresh(Named::ByUser, &to, "file:///nowhere/at-all", None).unwrap_err();
        assert!(is_untouched(&to));
        mine.git(&["reset", "--hard", &cloned]);
        assert!(!is_untouched(&to));
    }

    /// A repository of skills, and the clone of it that a flow which names it works by.
    fn of_skills(root: &Path) -> (Repository, PathBuf) {
        let theirs = Repository::new(&root.join("theirs"));
        theirs.write("a", "1");
        theirs.commit();
        let to = root.join("kept");
        skills(&theirs.url(), &to).unwrap();
        (theirs, to)
    }

    /// What there is of programs that name a directory; and where each of them is, and this one,
    /// where the system has what says so.
    fn at_work_on(root: &Path) -> String {
        let says = |program: &str, words: &[&str]| {
            let ran = Command::new(program).args(words).output();
            ran.map_or_else(
                |why| format!("{program}: {why}"),
                |ran| String::from_utf8_lossy(&[ran.stdout, ran.stderr].concat()).into_owned(),
            )
        };
        let name = root.file_name().unwrap().to_str().unwrap();
        let all = says("ps", &["-axo", "pid=,ppid=,stat=,command="]);
        let mut said: Vec<String> = all
            .lines()
            .filter(|one| one.contains(name))
            .map(Into::into)
            .collect();
        if cfg!(target_os = "macos") {
            let this = std::process::id().to_string();
            let pids = said.iter().filter_map(|one| one.split_whitespace().next());
            let pids: Vec<String> = pids.map(Into::into).chain([this]).collect();
            for pid in pids {
                said.push(says(
                    "/usr/bin/sample",
                    &[&pid, "1", "-file", "/dev/stdout"],
                ));
            }
        }
        said.join("\n")
    }

    /// `effects.yaml`, `signal://SIGTERM`: a git given up amid a fetch is told to end first, and
    /// takes its locks with it, so that the next one goes on.
    #[test]
    fn a_fetch_given_up_leaves_no_lock() {
        let root = tempfile::tempdir().unwrap();
        let (theirs, to) = of_skills(root.path());
        // More than a pipe holds, of which nothing can be packed.
        let much: String = (0..60_000_u32)
            .map(|one| blake2b(&one.to_le_bytes(), 8))
            .collect();
        theirs.write("much", &much);
        let commit = theirs.commit();
        // What is asked says the beginning of what it packs, and then nothing more.
        let script = |name: &str, does: &str| {
            let at = root.path().join(name);
            fs::write(&at, format!("#!/bin/sh\n{does}\n")).unwrap();
            let runs = std::os::unix::fs::PermissionsExt::from_mode(0o755);
            fs::set_permissions(&at, runs).unwrap();
            at.to_str().unwrap().to_owned()
        };
        let packs = script("packs", "\"$@\" | { head -c 80000; sleep 60; }");
        let why = root.path().join("why");
        let said = format!("exec 2>'{}'; echo asked >&2", why.display());
        let asks =
            format!("{said}; exec git -c uploadpack.packObjectsHook='{packs}' upload-pack \"$@\"",);
        let slow = script("slow", &asks);
        let mine = Repository(to.clone());
        mine.git(&["config", "remote.origin.uploadpack", &slow]);
        let call = tokio_util::sync::CancellationToken::new();
        let (url, at, given_up) = (theirs.url(), to.clone(), call.clone());
        let fetches = std::thread::spawn(move || during(given_up, || skills(&url, &at)));
        let locked = to.join(".git/shallow.lock");
        let until = std::time::Instant::now() + Duration::from_secs(30);
        while !locked.exists() {
            assert!(!fetches.is_finished(), "{:?}", fetches.join());
            let is_late = std::time::Instant::now() >= until;
            assert!(
                !is_late,
                "nothing is locked: {:?}\n{}",
                fs::read_to_string(&why),
                at_work_on(root.path())
            );
            std::thread::sleep(Duration::from_millis(5));
        }
        call.cancel();
        fetches.join().unwrap().unwrap();
        assert!(!locked.exists(), "a lock is left");
        mine.git(&["config", "--unset", "remote.origin.uploadpack"]);
        skills(&theirs.url(), &to).unwrap();
        assert_eq!(standing(&to), commit);
    }

    /// `effects.yaml`, `{role:skill}` fetched: what a git that was killed left locked is got over
    /// once no git can hold it, and is left alone while one may.
    #[test]
    fn a_lock_is_taken_away_once_no_git_holds_it() {
        let root = tempfile::tempdir().unwrap();
        let (theirs, to) = of_skills(root.path());
        let brings = || {
            skills(&theirs.url(), &to).unwrap();
            standing(&to)
        };
        let locks = ["shallow.lock", "index.lock", "refs/heads/main.lock"];
        // Something may be left running that holds what says a git is at work, as git leaves what
        // keeps a password for it.
        for (name, is_said) in locks.map(|one| [(one, false), (one, true)]).concat() {
            let before = standing(&to);
            theirs.write("a", &format!("{name} {is_said}"));
            let after = theirs.commit();
            let at = to.join(".git").join(name);
            let lock = fs::File::create(&at).unwrap();
            assert_eq!(brings(), before, "{name}: just made");
            assert!(at.exists(), "{name}: just made");

            let old = std::time::SystemTime::now() - PATIENCE * 3;
            lock.set_modified(old).unwrap();
            let works = fs::File::open(to.join(".git")).unwrap();
            works.lock_shared().unwrap();
            assert_eq!(brings(), before, "{name}: of one at work");
            assert!(at.exists(), "{name}: of one at work");

            // What is started here has all that is open here until it runs, whoever starts it.
            if is_said {
                let old = std::time::SystemTime::now() - Duration::from_secs(2 * 3600);
                lock.set_modified(old).unwrap();
            } else {
                works.unlock().unwrap();
            }
            let until = std::time::Instant::now() + Duration::from_secs(20);
            while brings() != after {
                let is_late = std::time::Instant::now() > until;
                assert!(!is_late, "{name}: of one that is gone");
            }
            assert!(!at.exists(), "{name}: of one that is gone");
        }
    }

    /// The same: a git is at work for as long as it is there, also once whoever started it is not.
    #[test]
    fn a_git_says_itself_that_it_is_at_work() {
        let root = tempfile::tempdir().unwrap();
        let (theirs, to) = of_skills(root.path());
        let (url, here) = (theirs.url(), at_work(&to).unwrap());
        let mut git = By::Author(&url, Some(here.as_fd())).git();
        git.args(["-c", "alias.waits=!exec sleep 60", "waits"]);
        let mut git = git.process_group(0).spawn().unwrap();
        drop(here);
        let looks = fs::File::open(to.join(".git")).unwrap();
        assert!(looks.try_lock().is_err(), "nothing says it is at work");
        // SAFETY: a plain system call, on what this test started and has not waited for.
        unsafe { libc::killpg(git.id() as i32, libc::SIGKILL) };
        git.wait().unwrap();
        let until = std::time::Instant::now() + Duration::from_secs(20);
        while looks.try_lock().is_err() {
            assert!(
                std::time::Instant::now() < until,
                "said by one that is gone"
            );
            std::thread::sleep(Duration::from_millis(5));
        }
    }

    /// REQ-DAEMON-045: where git keeps no log of a clone, a commit made there is somebody's too, and
    /// what was fetched is not.
    #[test]
    fn a_commit_in_a_clone_without_a_log_is_somebodys() {
        let root = tempfile::tempdir().unwrap();
        let theirs = Repository::new(&root.path().join("theirs"));
        theirs.write("a", "1");
        let first = theirs.commit();
        theirs.git(&["tag", "v1"]);
        theirs.git(&["branch", "other"]);
        theirs.write("a", "2");
        theirs.commit();
        for (at, of) in [
            ("default", None),
            ("tag", Some("v1")),
            ("branch", Some("other")),
            ("ref", Some("refs/heads/other")),
            ("commit", Some(first.as_str())),
        ] {
            let to = root.path().join(at);
            clone(Named::ByUser, &theirs.url(), &to, of).unwrap();
            let mine = Repository(to.clone());
            mine.git(&["config", "core.logAllRefUpdates", "false"]);
            // As a clone made under that setting is.
            fs::remove_dir_all(to.join(".git/logs")).unwrap();
            assert!(is_untouched(&to), "{at}: as it was cloned");
            mine.write("a", "mine");
            assert!(!is_untouched(&to), "{at}: written into");
            mine.commit();
            assert!(!is_untouched(&to), "{at}: committed");
            refresh(Named::ByUser, &to, &theirs.url(), of).unwrap();
            assert!(is_untouched(&to), "{at}: taken to what is fetched");
            mine.write("a", "mine");
            mine.commit();
            assert!(!is_untouched(&to), "{at}: committed again");
        }
    }

    /// REQ-DAEMON-047: what is itself named by a scheme nothing protects is not asked, as an earlier
    /// release may have kept one that a flowverse is asked for the tags of. An address that the
    /// user's own configuration made of a name is another matter.
    #[test]
    fn a_name_nothing_protects_is_no_mirror() {
        let refused = "fatal: transport 'http' not allowed";
        let is = |said, named| is_mirrored(said, &words(&["ls-remote", "--tags", "--", named]));
        assert!(is(refused, "https://github.com/me/flows"));
        assert!(is(refused, "/srv/flows"));
        assert!(!is(
            "fatal: repository not found",
            "https://github.com/me/flows"
        ));
        for named in ["http://h/x", "HTTP://h/x", "git://h/x", "ext::x"] {
            assert!(!is(refused, named), "{named}");
        }
        let host = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        host.set_nonblocking(true).unwrap();
        let url = format!("http://{}/x", host.local_addr().unwrap());
        let why = tags(Named::ByAuthor, &url).unwrap_err();
        assert!(why.contains("'http' not allowed"), "{why}");
        assert_eq!(host.accept().unwrap_err().kind(), ErrorKind::WouldBlock);
    }

    #[test]
    fn a_mirror_is_asked_again_by_its_own_address_alone() {
        let failed = |at: &str| format!("Cloning\nfatal: Authentication failed for '{at}'\n");
        let asks =
            |said: &str, led: &str| signed_in(said, led).map(|told| told.last().unwrap().clone());
        let said = failed("http://mirror.test/me/a/");
        for (led, stays) in [
            ("http://me:pass@mirror.test/me/a", "me@mirror.test/me/a"),
            ("http://me:p@ss@mirror.test/me/a/", "me@mirror.test/me/a"),
            ("x::http://me:pass@mirror.test/me/a", "me@mirror.test/me/a"),
            ("http://:pass@mirror.test/me/a", "mirror.test/me/a"),
        ] {
            let stays = format!("http.http://{stays}/.followRedirects=false");
            assert_eq!(asks(&said, led), Some(stays), "{led}");
        }
        for (said, led) in [
            (said.clone(), "http://me:pass@mirror.test/me/b"),
            (said.clone(), "http://me:pass@mirror.test/me"),
            (said.clone(), "https://me:pass@mirror.test/me/a"),
            (said.clone(), ""),
            // A helper is to sign in there, and has forgotten what was refused.
            (said.clone(), "http://mirror.test/me/a"),
            (said.clone(), "x::http://me@mirror.test/me/a"),
            (
                said.replace("fatal", "remote: fatal"),
                "http://me:pass@mirror.test/me/a",
            ),
            (
                "fatal: not found".to_owned(),
                "http://me:pass@mirror.test/me/a",
            ),
            (
                failed("http://mirror.test/a=b/"),
                "http://me:pass@mirror.test/a=b",
            ),
        ] {
            assert_eq!(asks(&said, led), None, "{said} {led}");
        }
    }

    #[test]
    fn what_cannot_be_cloned_leaves_nothing() {
        let root = tempfile::tempdir().unwrap();
        let to = root.path().join("clones/x");
        let url = format!("file://{}/none", root.path().display());
        clone(Named::ByUser, &url, &to, None).unwrap_err();
        assert_eq!(to.parent().unwrap().read_dir().unwrap().count(), 0);
        let why = pinned(Named::ByUser, root.path(), &url, None).unwrap_err();
        assert!(
            why.starts_with(&format!("{url} could not be reached: ")),
            "{why}"
        );
    }

    #[test]
    fn a_clone_keeps_one_made_meanwhile_and_takes_the_place_of_what_is_none() {
        let root = tempfile::tempdir().unwrap();
        let theirs = Repository::new(&root.path().join("theirs"));
        let commit = theirs.commit();
        let to = root.path().join("clone");
        fs::create_dir(&to).unwrap();
        fs::write(to.join("none"), "").unwrap();
        clone(Named::ByUser, &theirs.url(), &to, None).unwrap();
        assert_eq!(standing(&to), commit);
        assert!(!to.join("none").exists());
        // As another process has made one by the time this one is done.
        fs::write(to.join("theirs"), "").unwrap();
        theirs.commit();
        clone(Named::ByUser, &theirs.url(), &to, None).unwrap();
        assert_eq!(standing(&to), commit);
        assert!(to.join("theirs").exists());
        assert_eq!(root.path().read_dir().unwrap().count(), 2);
    }

    /// A clone, by its name in the temporary directory of a process that finds no git.
    const LEFT: &str = "clone-without-git";

    /// No test of its own: what the next one runs where there is no git.
    #[test]
    fn a_machine_without_git() {
        let at = std::env::temp_dir().join(LEFT);
        if !at.exists() {
            return;
        }
        let none = "git is not installed here, and this is a git repository";
        assert_eq!(
            refresh(Named::ByUser, &at, "file:///x", None).unwrap_err(),
            none
        );
        assert_eq!(
            clone(Named::ByUser, "file:///x", &at.join("in"), None).unwrap_err(),
            none
        );
        assert_eq!((standing(&at), is_edited(&at)), (String::new(), false));
        fs::write(at.join("done"), "").unwrap();
    }

    #[test]
    fn without_git_a_fetch_says_so_and_a_clone_is_told_nothing_of() {
        let root = tempfile::tempdir().unwrap();
        let left = Repository::new(&root.path().join(LEFT));
        left.write("a", "1");
        left.commit();
        left.write("a", "2");
        assert!(!standing(&left.0).is_empty() && is_edited(&left.0));
        let ran = Command::new(std::env::current_exe().unwrap())
            .args(["--exact", "catalog::git::tests::a_machine_without_git"])
            .env("TMPDIR", root.path())
            .env("PATH", root.path())
            .output()
            .unwrap();
        let said = String::from_utf8_lossy(&ran.stdout);
        assert!(
            ran.status.success() && left.0.join("done").exists(),
            "{said}"
        );
    }

    #[test]
    fn a_checkout_is_kept_by_its_commit() {
        let root = tempfile::tempdir().unwrap();
        let under = root.path().join("pinned");
        let theirs = Repository::new(&root.path().join("theirs"));
        theirs.write("a", "1");
        let first = theirs.commit();
        let at = pinned(Named::ByUser, &under, &theirs.url(), None).unwrap();
        assert!(at.ends_with(&first));
        assert_eq!(kept(&under, &theirs.url(), &first), Some(at.clone()));
        let mode = std::os::unix::fs::PermissionsExt::mode(&at.metadata().unwrap().permissions());
        assert_eq!(mode & 0o777, 0o700, "its URL is kept there whole");
        fs::write(at.join("mark"), "").unwrap();
        theirs.write("a", "2");
        let second = theirs.commit();
        assert_eq!(kept(&under, &theirs.url(), &second), None);
        assert!(
            pinned(Named::ByUser, &under, &theirs.url(), Some("main"))
                .unwrap()
                .ends_with(&second)
        );
        // Listed before it, and another branch all the same.
        theirs.git(&["checkout", "--quiet", "-b", "feat/main"]);
        theirs.write("a", "3");
        let third = theirs.commit();
        theirs.git(&["tag", "-a", "-m", "x", "v1"]);
        for (of, commit) in [
            ("main", &second),
            ("heads/main", &second),
            ("refs/heads/main", &second),
            ("feat/main", &third),
            ("v1", &third),
        ] {
            let at = pinned(Named::ByUser, &under, &theirs.url(), Some(of)).unwrap();
            assert!(at.ends_with(commit), "{of}");
        }
        // A branch before a tag of its name, as git's own clone takes it.
        theirs.git(&["branch", "both", &first]);
        theirs.git(&["branch", "again", &first]);
        theirs.git(&["tag", "both", &third]);
        theirs.git(&["tag", "-a", "-m", "x", "again", &third]);
        for of in ["both", "again"] {
            let at = pinned(Named::ByUser, &under, &theirs.url(), Some(of)).unwrap();
            assert!(at.ends_with(&first), "{of}");
        }
        pinned(Named::ByUser, &under, &theirs.url(), Some("none")).unwrap_err();
        // Kept already, so that nothing is asked of a repository that is gone.
        fs::remove_dir_all(&theirs.0).unwrap();
        let again = pinned(Named::ByUser, &under, &theirs.url(), Some(&first)).unwrap();
        assert!(again.join("mark").is_file());
        assert_eq!(kept(&under, &theirs.url(), "../x"), None);
    }

    /// What a test run again by itself is told, which is where the one that runs it is at work.
    const CRAMPED: &str = "HMZ_TEST_CRAMPED";

    /// Where a test is at work that [`cramped`] runs again.
    pub fn cramped_at() -> Option<PathBuf> {
        std::env::var_os(CRAMPED).map(PathBuf::from)
    }

    /// More than a file may hold where a test is [`cramped`].
    pub fn large() -> String {
        "a line of a large file\n".repeat(100_000)
    }

    /// Runs a test again by itself where no file grows past 1 MB: a write past it fails, as one to
    /// a full disk does.
    pub fn cramped(test: &str, at: &Path) {
        let mut again = Command::new(std::env::current_exe().unwrap());
        again.args(["--exact", test]).env(CRAMPED, at);
        // SAFETY: two async-signal-safe calls between the fork and the exec.
        unsafe {
            std::os::unix::process::CommandExt::pre_exec(&mut again, || {
                let room = libc::rlimit {
                    rlim_cur: 1 << 20,
                    rlim_max: 1 << 20,
                };
                libc::signal(libc::SIGXFSZ, libc::SIG_IGN);
                match libc::setrlimit(libc::RLIMIT_FSIZE, &raw const room) {
                    0 => Ok(()),
                    _ => Err(std::io::Error::last_os_error()),
                }
            });
        }
        let ran = again.output().unwrap();
        let said = String::from_utf8_lossy(&ran.stdout);
        let is_run = said.contains("1 passed");
        assert!(ran.status.success() && is_run, "{said}");
    }

    /// Git's own status says nothing of a file a plain checkout could not write.
    #[test]
    fn what_could_not_be_written_whole_is_not_kept() {
        let of = |at: &Path| (at.join("pinned"), at.join("clone"), at.join("theirs"));
        if let Some(at) = cramped_at() {
            let (under, to, theirs) = of(&at);
            let url = Repository(theirs).url();
            for why in [
                pinned(Named::ByUser, &under, &url, None).unwrap_err(),
                clone(Named::ByUser, &url, &to, None).unwrap_err(),
            ] {
                assert!(why.contains("unable to write file large"), "{why}");
            }
            return;
        }
        let root = tempfile::tempdir().unwrap();
        let (under, to, theirs) = of(root.path());
        let theirs = Repository::new(&theirs);
        theirs.write("large", &large());
        let commit = theirs.commit();
        cramped(
            "catalog::git::tests::what_could_not_be_written_whole_is_not_kept",
            root.path(),
        );
        assert_eq!(kept(&under, &theirs.url(), &commit), None);
        let left = fs::read_dir(pins(&under, &theirs.url())).unwrap();
        let left: Vec<_> = left.flatten().map(|one| one.path()).collect();
        assert!(!left.iter().any(|one| one.is_dir()), "{left:?}");
        assert!(!to.exists());
        // Once there is room, the same commit is checked out whole.
        let at = pinned(Named::ByUser, &under, &theirs.url(), None).unwrap();
        assert_eq!(at.file_name().unwrap().to_str(), Some(commit.as_str()));
        assert_eq!(fs::read_to_string(at.join("large")).unwrap(), large());
        let stands = Repository(at);
        assert_eq!(stands.git(&["status", "--porcelain"]), "");
        assert_eq!(stands.git(&["rev-parse", "--abbrev-ref", "HEAD"]), "HEAD");
    }

    /// A checkout is given the 120 s Python gives each of its commands.
    #[test]
    fn each_command_of_a_checkout_has_as_long_as_that_is_given() {
        assert_eq!(CHECKING_OUT.as_secs(), 120);
        let root = tempfile::tempdir().unwrap();
        // It takes connections, and never says a word.
        let silent = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("https://{}/x", silent.local_addr().unwrap());
        let commit = "a".repeat(40);
        for (of, slow) in [(None, "ls-remote"), (Some(commit.as_str()), "clone")] {
            let given = (root.path(), url.as_str(), of);
            let why = pins_within((By::User, Duration::from_secs(1)), given).unwrap_err();
            let end = format!(": git {slow} took longer than 1s");
            assert!(why.ends_with(&end), "{why}");
        }
    }
}
