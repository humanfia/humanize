//! The programs of the app's release on this machine, in WSL or on the host of an ssh route: what
//! is there, and putting them there, by the one script the SDK has for it. The archive is fetched
//! by that machine, or by the app and sent, and its SHA-256 is one the app was built with.

use std::collections::HashMap;
use std::fmt::Display;
use std::io::{BufRead, BufReader, Read, Write};
use std::process::Stdio;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use serde::Deserialize;
use sha2::{Digest, Sha256};

use crate::child;
use crate::pipes::place::Place;
use crate::pipes::stdio::Kids;
use crate::shell_env::Env;

/// The module of `hmz-connector`, which has the SDK's own script.
#[path = "../../../hmz-connector/src/script.rs"]
pub mod script;

/// What build.rs read of the `programs.json` a release is given, empty where there is none.
const STATED: &str = env!("PROGRAMS_JSON");

const RELEASES: &str = "https://github.com/humanfia/humanize/releases/download";

/// How long asking a machine what it has may take.
const ASKING: Duration = Duration::from_secs(60);

/// How long putting the programs there may take, all in all.
const PATIENCE: Duration = Duration::from_secs(900);

/// How long the server of the archive may take to answer.
const CONNECTING: Duration = Duration::from_secs(30);

/// How long nothing of it may come.
const SILENCE: Duration = Duration::from_secs(30);

/// How often what is waited for is looked at.
const POLLING: Duration = Duration::from_millis(250);

/// How large an archive may be: several times what one is.
const LARGEST: u64 = 512 << 20;

/// The release an app is of.
#[derive(Clone, Debug, Deserialize, PartialEq)]
pub struct Release {
    /// As its tag says it: `0.6.0-beta.1`.
    pub version: String,
    /// What its archive for each machine hashes to, by `<os>-<arch>`.
    pub sha256: HashMap<String, String>,
}

impl Release {
    /// The release of an app of `version`: none for one built from a checkout, which has no
    /// programs to put anywhere.
    pub fn of(version: &str) -> Option<Release> {
        let stated: Release = serde_json::from_str(STATED).ok()?;
        (stated.version == version && version != "0.0.0").then_some(stated)
    }

    /// Where the archive for a machine is.
    fn url(&self, build: &str) -> String {
        let version = &self.version;
        format!("{RELEASES}/v{version}/hmz-daemon-{version}-{build}.tar.gz")
    }
}

/// What carries a session on a machine.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub enum Carrier {
    /// Nothing.
    #[default]
    None,
    /// The `hmz-connector` of the version asked for.
    Own,
    /// One of another version, or the `hmz` of an earlier release.
    Other,
}

/// What the script found on a machine.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Found {
    /// `<os>-<arch>`, as the archives are named.
    build: String,
    /// Whether every program of the version asked for is there: `yes`, `broken` where they do not
    /// run on that machine, or empty.
    whole: String,
    pub carrier: Carrier,
    /// The version of what carries a session there, or of an `hmz` that carries none; None where
    /// there is nothing of Humanize.
    pub version: Option<String>,
    /// Which of the programs that putting them there takes it has.
    tools: Vec<String>,
}

impl Found {
    /// What is there, in the lines a probe answered.
    fn read(lines: &[String]) -> Option<Found> {
        let last = |key: &str| {
            let mut every = lines.iter().rev().filter_map(|line| said(line, key));
            every.next()
        };
        last("end")?;
        let carrier = last("connector").unwrap_or_default();
        let (kind, named) = carrier.split_once(' ').unwrap_or((carrier, ""));
        let carrier = match kind {
            "" => Carrier::None,
            "own" => Carrier::Own,
            _ => Carrier::Other,
        };
        let version = named.split_whitespace().last().map(ToOwned::to_owned);
        let version = version.or_else(|| last("hmz").map(tagged));
        let machine = last("machine").unwrap_or_default();
        let arch = match machine {
            "amd64" => "x86_64",
            "arm64" => "aarch64",
            other => other,
        };
        Some(Found {
            build: format!(
                "{}-{arch}",
                last("system").unwrap_or_default().to_lowercase()
            ),
            whole: last("whole").unwrap_or_default().to_owned(),
            carrier,
            version,
            tools: lines
                .iter()
                .filter_map(|line| said(line, "tool"))
                .map(ToOwned::to_owned)
                .collect(),
        })
    }

    /// What is there, as it is called: `hmz 0.5.1`.
    pub fn named(&self) -> String {
        let version = self.version.as_deref().unwrap_or_default();
        format!("hmz {version}").trim_end().to_owned()
    }

    fn has(&self, tools: &[&str]) -> bool {
        self.tools.iter().any(|one| tools.contains(&one.as_str()))
    }
}

/// What follows `key` in an answer that is of it.
fn said<'a>(line: &'a str, key: &str) -> Option<&'a str> {
    let rest = line.strip_prefix(key)?;
    match rest.strip_prefix(' ') {
        Some(rest) => Some(rest.trim()),
        None => rest.is_empty().then_some(""),
    }
}

/// A version as `hmz --version` says it, as its release's tag does: Python writes the pre-releases
/// `0.6.0-alpha.1` and `0.6.0-beta.1` as `0.6.0a1` and `0.6.0b1`.
fn tagged(said: &str) -> String {
    let release = said.trim_end_matches(|one: char| one.is_ascii_digit());
    let number = &said[release.len()..];
    let (stage, before) = match release.as_bytes() {
        [.., b'0'..=b'9', b'a'] => ("alpha", &release[..release.len() - 1]),
        [.., b'0'..=b'9', b'b'] => ("beta", &release[..release.len() - 1]),
        _ => return said.to_owned(),
    };
    match number {
        "" => said.to_owned(),
        _ => format!("{before}-{stage}.{number}"),
    }
}

/// Why the script did not do what it was to.
#[derive(Debug, PartialEq)]
enum Why {
    /// That machine could not fetch the archive, which can be sent to it still.
    Unfetched(String),
    Other(String),
}

impl Why {
    fn said(self) -> String {
        match self {
            Why::Unfetched(why) | Why::Other(why) => why,
        }
    }
}

/// Downloads what is at an address before a time, telling how much of it came in percent.
pub type Fetches<'a> = dyn Fn(&str, Instant, &dyn Fn(usize)) -> Result<Vec<u8>, String> + 'a;

/// A machine, and what is done with the programs on it.
#[derive(Clone, Copy)]
pub struct Machine<'a> {
    /// The processes of whoever asks, ended with it.
    pub kids: &'a Kids,
    pub place: &'a Place,
    /// What it is called where something fails.
    pub name: &'a str,
}

impl Machine<'_> {
    /// What of Humanize is there, for an app of `version`; nothing is changed.
    pub fn probe(&self, version: &str) -> Result<Found, String> {
        let until = Instant::now() + ASKING;
        let lines = self
            .asks("probe", &token(), &[version], until, None, &|_| {})
            .map_err(Why::said)?;
        Found::read(&lines).ok_or_else(|| self.unreached("it did not say what it has"))
    }

    /// Has the programs of `release` there, where `found` was a moment ago, telling each step.
    /// `fetches` downloads an archive here, for a machine that cannot.
    pub fn provision(
        &self,
        release: &Release,
        found: &Found,
        fetches: &Fetches,
        tell: &dyn Fn(&str),
    ) -> Result<(), String> {
        let (version, build) = (&release.version, &found.build);
        let until = Instant::now() + PATIENCE;
        let sha256 = release.sha256.get(build).ok_or_else(|| {
            format!(
                "no release has hmz-daemon {version} for {}, {build}",
                self.name
            )
        })?;
        match found.whole.as_str() {
            "yes" => return Ok(()),
            "broken" => {
                return Err(format!(
                    "the programs of hmz {version} on {} are of another platform: hmz-daemon does \
                     not run on that machine, {build}",
                    self.name
                ));
            }
            _ => {}
        }
        if !found.has(&["tar"]) {
            return Err(self.lacks("tar"));
        }
        let url = release.url(build);
        let mut sent = token();
        // A machine that cannot check an archive is sent one that was checked here.
        let fetches_there = found.has(&["curl", "wget"]) && found.has(&["sha256sum", "shasum"]);
        let fetched = if fetches_there {
            tell(&format!("Fetching hmz {version}"));
            match self.phase("fetch", &sent, &[version, &url], until, None, &|_| {}) {
                Ok(()) => true,
                Err(Why::Unfetched(why)) => {
                    log::info!("{why}; it is sent instead");
                    false
                }
                Err(why) => return Err(why.said()),
            }
        } else {
            false
        };
        if !fetched {
            let archive = fetches(&url, until, &|percent| {
                tell(&format!("Fetching hmz {version}: {percent}%"));
            })?;
            let is = hex(&Sha256::digest(&archive));
            if is != *sha256 {
                return Err(untrusted(&url, &is, "this machine"));
            }
            sent = token();
            let size = archive.len().max(1);
            let told = |bytes| tell(&format!("Sending hmz {version}: {}%", 100 * bytes / size));
            self.phase("send", &sent, &[version], until, Some(archive), &told)
                .map_err(Why::said)?;
        }
        let hears = |heard: &Heard| {
            if matches!(heard, Heard::Answer(line) if line == "unpacking") {
                tell(&format!("Unpacking hmz {version}"));
            }
        };
        // On this machine a link in `~/.local/bin` keeps a release only where the login service
        // names that link.
        let on = match self.place {
            #[cfg(unix)]
            Place::Here(_) => " here",
            _ => "",
        };
        let sum = format!("{sha256}{on}");
        let lines = self
            .asks("place", &sent, &[version, &sum], until, None, &hears)
            .map_err(|why| match why {
                Why::Other(why) => match why.strip_prefix(UNTRUSTED) {
                    Some(is) => untrusted(&url, is, self.name),
                    None => why,
                },
                why => why.said(),
            })?;
        let placed = lines.iter().any(|line| said(line, "placed").is_some());
        placed
            .then_some(())
            .ok_or_else(|| self.unreached("it did not say that the programs are there"))
    }

    /// One half of an install that leaves nothing where the other never comes.
    fn phase(
        &self,
        mode: &str,
        token: &str,
        arguments: &[&str],
        until: Instant,
        stdin: Option<Vec<u8>>,
        told: &dyn Fn(usize),
    ) -> Result<(), Why> {
        let hears = |heard: &Heard| {
            if let Heard::Sent(bytes) = heard {
                told(*bytes);
            }
        };
        let lines = self.asks(mode, token, arguments, until, stdin, &hears)?;
        if lines.iter().any(|line| line == "came") {
            return Ok(());
        }
        Err(Why::Other(
            self.unreached("it did not say that the archive came"),
        ))
    }

    /// Runs the script there, and answers what it says after `token`.
    fn asks(
        &self,
        mode: &str,
        token: &str,
        arguments: &[&str],
        until: Instant,
        stdin: Option<Vec<u8>>,
        hears: &dyn Fn(&Heard),
    ) -> Result<Vec<String>, Why> {
        let argv = script::asks(mode, &[&[token], arguments].concat());
        let mut command = self.place.command(&argv);
        command
            .stdin(if stdin.is_some() {
                Stdio::piped()
            } else {
                Stdio::null()
            })
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        // What it starts, as `curl`, is stopped with it.
        #[cfg(unix)]
        std::os::unix::process::CommandExt::process_group(&mut command, 0);
        let kid = self.kids.spawn(&mut command).map_err(Why::Other)?;
        let (Some(stdout), Some(stderr)) = (kid.take_stdout(), kid.take_stderr()) else {
            return Err(Why::Other("the process could not be read".into()));
        };
        let (heard, hear) = mpsc::channel();
        if let (Some(bytes), Some(mut into)) = (stdin, kid.take_stdin()) {
            let heard = heard.clone();
            thread::spawn(move || {
                let mut sent = 0;
                for piece in bytes.chunks(1 << 18) {
                    // Where it fails, the script says why, or its end does.
                    if into.write_all(piece).is_err() {
                        break;
                    }
                    sent += piece.len();
                    let _ = heard.send(Heard::Sent(sent));
                }
            });
        }
        let of = format!("{token} ");
        let answers = heard.clone();
        thread::spawn(move || {
            lines(stdout, |line| {
                answers.send(match line.strip_prefix(&of) {
                    Some(answer) => Heard::Answer(answer.to_owned()),
                    None => Heard::Else(line),
                })
            })
        });
        let (id, place) = (kid.id(), self.place.clone());
        thread::spawn(move || {
            let mut place = Some(place);
            lines(stderr, |line| {
                if place
                    .take()
                    .is_some_and(|place| place.is_its_pid(id, &line))
                {
                    return Ok(());
                }
                heard.send(Heard::Else(line))
            })
        });
        let (mut answers, mut otherwise) = (Vec::new(), String::new());
        // When its output is waited for no longer, and whether it said its last answer.
        let (mut lasts, mut done): (Option<Instant>, bool) = (None, false);
        loop {
            let now = Instant::now();
            let till = lasts.unwrap_or(until).min(until);
            let wait = till.saturating_duration_since(now).min(POLLING);
            match hear.recv_timeout(wait) {
                Ok(heard) => {
                    hears(&heard);
                    match heard {
                        Heard::Answer(line) => {
                            if ["end", "came"].contains(&line.as_str())
                                || said(&line, "failed").is_some()
                            {
                                done = true;
                                lasts = Some(now + child::LINGERING);
                            }
                            answers.push(line);
                        }
                        Heard::Else(line) if !line.trim().is_empty() => {
                            otherwise = line.trim().to_owned();
                        }
                        _ => {}
                    }
                }
                Err(mpsc::RecvTimeoutError::Disconnected) => break,
                Err(mpsc::RecvTimeoutError::Timeout) if lasts.is_some_and(|last| last <= now) => {
                    break;
                }
                Err(mpsc::RecvTimeoutError::Timeout) if until > now => {
                    if lasts.is_none() && !matches!(kid.try_wait(), Ok(None)) {
                        lasts = Some(now + child::LINGERING);
                    }
                }
                Err(mpsc::RecvTimeoutError::Timeout) => {
                    child::ended(&kid);
                    let late = format!("{} did not answer in time, and is let go of", self.name);
                    return Err(Why::Other(late));
                }
            }
        }
        let ended = match kid.try_wait() {
            // An `ssh` whose other end is held open there.
            Ok(None) if done => {
                child::ended(&kid);
                None
            }
            _ => Some(kid.wait()),
        };
        if let Some(failed) = answers.iter().find_map(|line| said(line, "failed")) {
            let (kind, why) = failed.split_once(' ').unwrap_or((failed, ""));
            return Err(match kind {
                "lacks" => Why::Other(self.lacks(why)),
                "unfetched" => Why::Unfetched(format!("{}: {why}", self.name)),
                "untrusted" => Why::Other(format!("{UNTRUSTED}{why}")),
                _ => Why::Other(format!("{}: {why}", self.name)),
            });
        }
        match ended {
            None => Ok(answers),
            Some(Ok(status)) if status.success() => Ok(answers),
            Some(Ok(status)) if otherwise.is_empty() => Err(Why::Other(
                self.unreached(&format!("what ran there: {status}")),
            )),
            Some(Ok(_)) => Err(Why::Other(self.unreached(&otherwise))),
            Some(Err(why)) => Err(Why::Other(self.unreached(&why.to_string()))),
        }
    }

    fn lacks(&self, what: &str) -> String {
        format!(
            "{} has no {what}, which putting the programs there takes",
            self.name
        )
    }

    fn unreached(&self, why: &str) -> String {
        format!("{} could not be reached: {why}", self.name)
    }
}

/// What a process says as it runs.
enum Heard {
    /// The script's own, without its token.
    Answer(String),
    /// Anything else: a login shell's, `ssh`'s or `wsl.exe`'s.
    Else(String),
    /// How much of the archive it has taken.
    Sent(usize),
}

/// Before the SHA-256 of an archive that is not the release's.
const UNTRUSTED: &str = "untrusted ";

fn untrusted(url: &str, is: &str, on: &str) -> String {
    format!("{url} is not the archive this app was released with: its SHA-256 is {is} on {on}")
}

/// Hands on each line `out` says, whatever bytes are in it, until nobody takes one.
fn lines<E>(out: impl Read, mut each: impl FnMut(String) -> Result<(), E>) {
    let mut out = BufReader::new(out);
    let mut line = Vec::new();
    while matches!(out.read_until(b'\n', &mut line), Ok(1..)) {
        // What `wsl.exe` says of itself is UTF-16.
        let said = String::from_utf8_lossy(&line).replace('\0', "");
        if each(said.trim_end_matches(['\r', '\n']).to_owned()).is_err() {
            break;
        }
        line.clear();
    }
}

/// Letters and digits no other command has, after the seconds since 1970: what the script is told
/// its own lines by, and the age of what it leaves.
pub fn token() -> String {
    static NEXT: AtomicU64 = AtomicU64::new(0);
    let now = SystemTime::now().duration_since(UNIX_EPOCH);
    let now = now.unwrap_or_default();
    let n = NEXT.fetch_add(1, Ordering::Relaxed);
    let (secs, nanos) = (now.as_secs(), now.subsec_nanos());
    format!("{secs}x{nanos:x}x{:x}x{n:x}", std::process::id())
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

/// An archive, downloaded by the app over https alone, telling how much of it came in percent;
/// `env` is the login environment. It is given up once `over` says that nobody waits for it.
pub fn fetched(
    env: &Env,
    url: &str,
    until: Instant,
    over: &dyn Fn() -> bool,
    told: &dyn Fn(usize),
) -> Result<Vec<u8>, String> {
    // Through the proxy the login shell names, as everything run from a terminal goes. It may have
    // a password in it, and is said nowhere.
    let proxy = ["HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"]
        .iter()
        .find_map(|name| {
            env.get(std::ffi::OsStr::new(name))?
                .to_str()
                .filter(|p| !p.is_empty())
        });
    let proxy = proxy
        .map(|proxy| ureq::Proxy::new(proxy).map_err(|_| "the proxy of the login shell is not one"))
        .transpose()?;
    let agent: ureq::Agent = ureq::Agent::config_builder()
        .https_only(true)
        .timeout_connect(Some(CONNECTING))
        .timeout_recv_response(Some(CONNECTING))
        .timeout_global(Some(until.saturating_duration_since(Instant::now())))
        .proxy(proxy)
        // What the system trusts, a company's own authority included.
        .tls_config(
            ureq::tls::TlsConfig::builder()
                .root_certs(ureq::tls::RootCerts::PlatformVerifier)
                .build(),
        )
        .build()
        .into();
    let failed = |why: &dyn Display| format!("{url} could not be fetched: {why}");
    let got = agent.get(url).call().map_err(|why| failed(&why))?;
    let size = got.body().content_length().filter(|&size| size <= LARGEST);
    let body = got.into_body().into_with_config().limit(LARGEST).reader();
    let mut archive = Vec::with_capacity(size.unwrap_or_default() as usize);
    received(body, over, SILENCE, &mut |piece| {
        archive.extend_from_slice(piece);
        if let Some(size) = size {
            told(100 * archive.len() / size.max(1) as usize);
        }
    })
    .map_err(|why| failed(&why))?;
    Ok(archive)
}

/// Reads all of `body`, handing on each piece, until `over` says that nobody waits for it, or
/// nothing of it comes for as long as `silence`. It is read on a thread of its own, as a read that
/// waits is ended by nothing here.
pub fn received(
    mut body: impl Read + Send + 'static,
    over: &dyn Fn() -> bool,
    silence: Duration,
    each: &mut dyn FnMut(&[u8]),
) -> Result<(), String> {
    let (sends, came) = mpsc::sync_channel::<std::io::Result<Vec<u8>>>(4);
    thread::spawn(move || {
        let mut chunk = vec![0; 256 << 10];
        loop {
            let read = body.read(&mut chunk).map(|n| chunk[..n].to_owned());
            let last = !matches!(&read, Ok(piece) if !piece.is_empty());
            if sends.send(read).is_err() || last {
                return;
            }
        }
    });
    let mut last = Instant::now();
    loop {
        if over() {
            return Err("nobody waits for it any more".into());
        }
        match came.recv_timeout(POLLING) {
            Ok(Ok(piece)) if piece.is_empty() => return Ok(()),
            Ok(Ok(piece)) => {
                last = Instant::now();
                each(&piece);
            }
            Ok(Err(why)) => return Err(why.to_string()),
            Err(mpsc::RecvTimeoutError::Disconnected) => return Err("it ended".into()),
            Err(mpsc::RecvTimeoutError::Timeout) if last.elapsed() >= silence => {
                return Err(format!("nothing came for {} s", silence.as_secs()));
            }
            Err(mpsc::RecvTimeoutError::Timeout) => {}
        }
    }
}
