//! The user's login service, which runs `serve` of this program: a systemd user unit on Linux, a
//! launchd agent on macOS.
//!
//! The file is the one `hmz service` of earlier releases writes, and is held by the same lock on
//! it as whoever installs or removes it goes on: of the two, whichever comes last has the service
//! run its own.

use std::env;
use std::ffi::OsString;
use std::fs::{self, File, OpenOptions};
use std::io::{self, ErrorKind, Read, Seek, Write};
use std::os::fd::AsRawFd;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use super::plist::Plist;
use super::{Refused, Told};
use crate::envs::is_program;
use crate::lifecycle::systemd;
use crate::{places, reach};

/// The launchd agent's label, and so its file's name.
const LABEL: &str = "ai.humanfia.hmz.daemon";
/// The systemd unit.
const UNIT: &str = "hmz-daemon.service";

/// The last line of a unit until the service that ran has been started anew by it: one that has it
/// is not what an install writes, and so the next one starts the service anew.
const UNSTARTED: &str = "# Not started anew yet: `hmz-daemon service install` does.\n";

/// What a unit says for only its own process to be ended with it.
const ENDS_ALONE: &str = "KillMode=process";

/// What launchctl ends with where a job it was to end has yet to.
const IN_PROGRESS: i32 = 36;
/// What it ends with where it has no such job.
const UNKNOWN: [i32; 2] = [3, 113];
/// How long a job of launchd's is waited for to be gone, which is killed 20 seconds after it was
/// told to end.
const GOING: Duration = Duration::from_secs(25);

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Doing {
    Install,
    Uninstall,
    Status,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Manager {
    Systemd,
    Launchd,
}

/// What a program of the manager's answered: its status, and what it wrote.
struct Answered {
    status: i32,
    said: String,
    complained: String,
}

/// A program of the manager's, asked something.
type Asks<'a> = &'a dyn Fn(&str, &[&str]) -> io::Result<Answered>;

/// Does something to the login service. `path` is the `PATH` of whoever asks, as they have it.
pub fn service(doing: Doing, path: Option<OsString>) -> Result<Told, Refused> {
    let manager = if cfg!(target_os = "macos") {
        Manager::Launchd
    } else if cfg!(target_os = "linux") {
        Manager::Systemd
    } else {
        return Err(Refused::failed("it runs on macOS and Linux alone"));
    };
    let home = places::home();
    let home = home.ok_or_else(|| Refused::failed("Could not determine home directory."))?;
    let at = match manager {
        Manager::Launchd => home.join(format!("Library/LaunchAgents/{LABEL}.plist")),
        Manager::Systemd => {
            let config = systemd::configured().unwrap_or_else(|| home.join(".config"));
            config.join(systemd::UNIT)
        }
    };
    let service = Service {
        manager,
        at,
        asks: &asks,
    };
    match doing {
        Doing::Status => service.tells(),
        Doing::Uninstall => service.removes(),
        Doing::Install => {
            let program = this_program(path.as_ref()).map_err(Refused::failed)?;
            service.installs(&program, &recorded(path.as_ref()))
        }
    }
}

fn asks(program: &str, args: &[&str]) -> io::Result<Answered> {
    let mut command = match program {
        "launchctl" => Command::new("launchctl"),
        _ => Command::new("systemctl"),
    };
    let ran = command.args(args).stdin(Stdio::null()).output();
    let ran = ran.map_err(|why| io::Error::new(why.kind(), format!("{program}: {why}")))?;
    let text = |said: &[u8]| String::from_utf8_lossy(said).into_owned();
    Ok(Answered {
        status: ran.status.code().unwrap_or(-1),
        said: text(&ran.stdout),
        complained: text(&ran.stderr),
    })
}

/// This very program by the path it was started by, links and all, for whoever updates it to
/// change what is there; else as the system has it.
fn this_program(path: Option<&OsString>) -> io::Result<PathBuf> {
    let own = env::current_exe()?;
    let is_own = |at: &PathBuf| {
        let same = |one: &fs::Metadata, other: &fs::Metadata| {
            (one.dev(), one.ino()) == (other.dev(), other.ino())
        };
        let both = at.metadata().ok().zip(own.metadata().ok());
        both.is_some_and(|(one, other)| same(&one, &other))
    };
    let said = PathBuf::from(env::args_os().next().unwrap_or_default());
    let found = if said.components().count() > 1 {
        Some(said)
    } else {
        let mut all = path.into_iter().flat_map(env::split_paths);
        all.find_map(|one| Some(one.join(&said)).filter(|at| is_program(at)))
    };
    let found = found.and_then(|at| std::path::absolute(at).ok());
    match found.filter(is_own) {
        Some(at) => Ok(at),
        None if is_program(&own) => Ok(own),
        None => {
            let why = format!("{} is no program any more", own.display());
            Err(io::Error::new(ErrorKind::NotFound, why))
        }
    }
}

/// What the service is given of its installer's environment, None for what they left unset.
///
/// A manager's own `PATH` has none of a user's directories, where `hmz-connector` may be. The
/// entries that are not whole paths are left out, as every start leaves them out.
fn recorded(path: Option<&OsString>) -> Vec<(&'static str, Option<OsString>)> {
    let locations = reach::PLACES.into_iter();
    let mut recorded: Vec<_> = locations.map(|name| (name, env::var_os(name))).collect();
    if places::runtime_dir().is_none() {
        recorded.push(("TMPDIR", Some(places::temporary().into())));
    }
    let entries = path.into_iter().flat_map(env::split_paths);
    let entries = env::join_paths(entries.filter(|one| one.is_absolute()));
    if let Some(path) = entries.ok().filter(|path| !path.is_empty()) {
        recorded.push(("PATH", Some(path)));
    }
    recorded
}

/// What runs `serve` of a program: by a shell, which has whatever it is to have unset first.
fn runs(program: &str, unset: &[&str]) -> [String; 5] {
    let runs = r#"exec "$0" "$@""#;
    let runs = match unset {
        [] => runs.to_owned(),
        _ => format!("unset {} && {runs}", unset.join(" ")),
    };
    let words = ["/bin/sh", "-c", &runs, program, "serve"];
    words.map(str::to_owned)
}

/// A word of a unit, which systemd takes for what it was.
fn word(said: &str) -> String {
    Value::from(said.replace('%', "%%")).to_string()
}

struct Service<'a> {
    manager: Manager,
    at: PathBuf,
    asks: Asks<'a>,
}

impl Service<'_> {
    fn program(&self) -> &'static str {
        match self.manager {
            Manager::Systemd => "systemctl",
            Manager::Launchd => "launchctl",
        }
    }

    /// What the manager says to what it is asked; else what it says of why it fails.
    fn says(&self, args: &[&str]) -> io::Result<String> {
        let ran = (self.asks)(self.program(), args)?;
        if ran.status == 0 {
            return Ok(ran.said);
        }
        Err(self.failed(&ran))
    }

    /// What the manager said of why it failed.
    fn failed(&self, ran: &Answered) -> io::Error {
        let said = [ran.complained.trim(), ran.said.trim()];
        io::Error::other(match said.into_iter().find(|one| !one.is_empty()) {
            Some(said) => said.to_owned(),
            None => format!("{} exited {}", self.program(), ran.status),
        })
    }

    fn systemctl(&self, args: &[&str]) -> io::Result<()> {
        self.says(&[&["--user"], args].concat()).map(drop)
    }

    /// The file that has a program served, with those locations.
    fn written(
        &self,
        program: &Path,
        recorded: &[(&'static str, Option<OsString>)],
    ) -> io::Result<Vec<u8>> {
        let refuses = |what: String| Err(io::Error::new(ErrorKind::InvalidInput, what));
        let is_kept = |said: &str| {
            self.manager == Manager::Launchd
                || !said
                    .chars()
                    .any(|one| one.is_ascii_control() && !matches!(one, '\t' | '\n'))
        };
        let manager = self.program();
        let named = program.to_str().filter(|said| is_kept(said));
        let Some(program) = named else {
            let at = program.display();
            return refuses(format!(
                "{manager} cannot store a character in the path {at}"
            ));
        };
        let mut set: Vec<(&'static str, &str)> = Vec::new();
        for (name, value) in recorded {
            let Some(value) = value else { continue };
            match value.to_str().filter(|said| is_kept(said)) {
                Some(value) => set.push((name, value)),
                None => {
                    return refuses(format!("{manager} cannot store a character in {name}"));
                }
            }
        }
        let unset = recorded.iter().filter(|(_, value)| value.is_none());
        let unset: Vec<&str> = unset.map(|(name, _)| *name).collect();
        if self.manager == Manager::Launchd {
            let words = runs(program, &unset).map(Plist::Text);
            let set = set.into_iter();
            let job = Plist::Table(vec![
                ("Label", Plist::text(LABEL)),
                ("ProgramArguments", Plist::List(words.into())),
                (
                    "EnvironmentVariables",
                    Plist::Table(
                        set.map(|(name, value)| (name, Plist::text(value)))
                            .collect(),
                    ),
                ),
                ("RunAtLoad", Plist::True),
                ("KeepAlive", Plist::True),
            ]);
            return Ok(job.written());
        }
        let unset = unset
            .iter()
            .map(|name| format!("UnsetEnvironment={name}\n"));
        let set = set
            .iter()
            .map(|(name, value)| format!("Environment={}\n", word(&format!("{name}={value}"))));
        let environment: String = unset.chain(set).collect();
        let words = runs(program, &[]).map(|one| word(&one.replace('$', "$$")));
        // Only `serve` is systemd's to end: it ends the connectors and the daemon it started, and
        // the runners go on for the next daemon. Killed, its connectors end with it, and the next
        // one looks after the daemon. A program of a runner's that the kernel ends for want of
        // memory ends alone: systemd would end the unit it is in, which is this one.
        let unit = format!(
            "[Unit]\nDescription=hmz service\n\n[Service]\n{environment}ExecStart={}\n\
             Restart=always\nRestartSec=5\n{ENDS_ALONE}\nOOMPolicy=continue\n\n\
             [Install]\nWantedBy=default.target\n",
            words.join(" ")
        );
        Ok(unit.into_bytes())
    }

    fn did(&self, action: &str) -> Told {
        let at = self.at.to_string_lossy();
        Told {
            text: format!("hmz-daemon service: {action} {at}"),
            json: json!({"action": action, "path": at}),
            status: 0,
        }
    }

    fn installs(
        &self,
        program: &Path,
        recorded: &[(&'static str, Option<OsString>)],
    ) -> Result<Told, Refused> {
        let does = || {
            let definition = self.written(program, recorded)?;
            if let Some(above) = self.at.parent() {
                fs::create_dir_all(above)?;
            }
            let (_held, is_there) = alone(&self.at, true)?;
            let same = is_there && fs::read(&self.at)? == definition;
            match self.manager {
                Manager::Systemd => self.enables(&definition, is_there && !same),
                Manager::Launchd => self.loads(&definition, same),
            }
        };
        does().map_err(Refused::failed)?;
        Ok(self.did("installed"))
    }

    /// Has systemd run what is written, and one that runs otherwise be started anew: by the unit
    /// written now, so that its runners go on.
    fn enables(&self, definition: &[u8], runs_otherwise: bool) -> io::Result<()> {
        let mut written = definition.to_vec();
        if runs_otherwise {
            written.extend(UNSTARTED.bytes());
        }
        fs::write(&self.at, &written)?;
        self.systemctl(&["daemon-reload"])?;
        self.systemctl(&["enable", "--now", UNIT])?;
        if runs_otherwise {
            self.systemctl(&["restart", UNIT])?;
            // It runs: a line left there only has the next install start it once more.
            let _ = settles(&self.at, &written, definition);
            let _ = self.systemctl(&["daemon-reload"]);
        }
        Ok(())
    }

    /// Has launchd run what is written, which it reads as it is told of it alone: one it has is
    /// told to it anew, unless it is the `same`.
    fn loads(&self, definition: &[u8], same: bool) -> io::Result<()> {
        if self.is_off()? {
            let job = format!("{}/{LABEL}", domain());
            let why = format!("it is disabled in launchd: run `launchctl enable {job}` first");
            return Err(io::Error::other(why));
        }
        if same && (self.asks)(self.program(), &["list", LABEL])?.status == 0 {
            return Ok(());
        }
        self.unloads()?;
        fs::write(&self.at, definition)?;
        let at = self.at.to_string_lossy();
        self.says(&["bootstrap", &domain(), &at]).map(drop)
    }

    /// Has launchd end the job where it has it, and waits until it has not: until it knows of none
    /// to end. `list` knows the jobs of its caller's session alone, which over SSH is another.
    fn unloads(&self) -> io::Result<()> {
        let job = format!("{}/{LABEL}", domain());
        let until = Instant::now() + GOING;
        loop {
            let ran = (self.asks)(self.program(), &["bootout", &job])?;
            match ran.status {
                status if UNKNOWN.contains(&status) => return Ok(()),
                0 | IN_PROGRESS if Instant::now() < until => {
                    std::thread::sleep(Duration::from_millis(100));
                }
                _ => return Err(self.failed(&ran)),
            }
        }
    }

    /// Whether launchd is told not to start the job.
    fn is_off(&self) -> io::Result<bool> {
        let said = self.says(&["print-disabled", &domain()])?;
        let how = after(&said, &format!("\"{LABEL}\" => ")).unwrap_or_default();
        Ok(how.starts_with("true") || how.starts_with("disabled"))
    }

    fn removes(&self) -> Result<Told, Refused> {
        let none = || {
            let at = self.at.display();
            Refused::failed(format!("no service is installed at {at}"))
        };
        if !is_there(&self.at).map_err(Refused::failed)? {
            return Err(none());
        }
        let _held = match alone(&self.at, false) {
            Err(why) if why.kind() == ErrorKind::NotFound => return Err(none()),
            held => held.map_err(Refused::failed)?,
        };
        let does = || {
            match self.manager {
                Manager::Systemd => {
                    self.ends_alone()?;
                    self.systemctl(&["disable", "--now", UNIT])?;
                }
                Manager::Launchd => self.unloads()?,
            }
            fs::remove_file(&self.at)?;
            if self.manager == Manager::Systemd {
                let _ = self.systemctl(&["daemon-reload"]);
            }
            Ok::<_, io::Error>(())
        };
        does().map_err(Refused::failed)?;
        Ok(self.did("uninstalled"))
    }

    /// Has systemd end the process of the service alone, so that its runners go on. A unit of
    /// 0.5.0-beta.1 or earlier does not say so, by which all of them would end.
    fn ends_alone(&self) -> io::Result<()> {
        let mut said = fs::read(&self.at)?;
        let mut lines = said.split(|one| *one == b'\n');
        if lines.any(|line| line == ENDS_ALONE.as_bytes()) {
            return Ok(());
        }
        said.extend(format!("\n[Service]\n{ENDS_ALONE}\n").bytes());
        fs::write(&self.at, said)?;
        self.systemctl(&["daemon-reload"])
    }

    /// Whether the service is there, enabled and active, and its pid.
    fn tells(&self) -> Result<Told, Refused> {
        let installed = is_there(&self.at).map_err(Refused::failed)?;
        let (enabled, active, pid) = if installed {
            let state = match self.manager {
                Manager::Systemd => self.of_systemd(),
                Manager::Launchd => self.of_launchd(),
            };
            state.map_err(Refused::failed)?
        } else {
            (false, false, None)
        };
        let manager = match self.manager {
            Manager::Systemd => "systemd",
            Manager::Launchd => "launchd",
        };
        let at = self.at.to_string_lossy();
        let text = if installed {
            let active = if active { "active" } else { "inactive" };
            let enabled = if enabled { "enabled" } else { "disabled" };
            let pid = pid.map_or_else(String::new, |pid| format!(", pid {pid}"));
            format!("{manager} service {active}, {enabled}{pid} ({at})")
        } else {
            format!("{manager} service not installed ({at})")
        };
        let json = json!({
            "manager": manager, "installed": installed, "enabled": enabled, "active": active,
            "pid": pid, "path": at,
        });
        Ok(Told {
            text,
            json,
            status: 0,
        })
    }

    fn of_systemd(&self) -> io::Result<(bool, bool, Option<u32>)> {
        let asked = "--property=UnitFileState,ActiveState,MainPID";
        let said = self.says(&["--user", "show", asked, UNIT])?;
        let of = |name: &str| {
            let mut all = said.lines().filter_map(|line| line.split_once('='));
            all.find_map(|(said, value)| (said == name).then_some(value))
                .unwrap_or("")
        };
        Ok((
            of("UnitFileState").starts_with("enabled"),
            of("ActiveState") == "active",
            of("MainPID").parse().ok().filter(|pid| *pid != 0),
        ))
    }

    fn of_launchd(&self) -> io::Result<(bool, bool, Option<u32>)> {
        let is_off = self.is_off()?;
        // It fails where it has not loaded the service, which then does not run.
        let listed = (self.asks)(self.program(), &["list", LABEL])?;
        let pid = after(&listed.said, "\"PID\" = ").filter(|_| listed.status == 0);
        let pid = pid.and_then(|said| said.split(';').next()?.trim().parse().ok());
        Ok((!is_off, pid.is_some(), pid))
    }
}

/// What comes after a text in another.
fn after<'a>(said: &'a str, name: &str) -> Option<&'a str> {
    said.split_once(name).map(|(_, after)| after)
}

/// Where launchd has the jobs of this user's.
fn domain() -> String {
    format!("gui/{}", nix::unistd::getuid())
}

/// Whether the service is written down, rather than masked by a link to /dev/null.
fn is_there(at: &Path) -> io::Result<bool> {
    match at.metadata() {
        Ok(found) => Ok(found.is_file()),
        Err(why) if matches!(why.kind(), ErrorKind::NotFound | ErrorKind::NotADirectory) => {
            Ok(false)
        }
        Err(why) => Err(why),
    }
}

/// Holds the service's file, for as long as what is answered is, for one that installs or removes
/// it, once any other is through; and whether the service was written there before. By a lock on
/// the file itself, which goes as this process does. Where the file system has none, nothing is
/// held. One who `makes` it makes it where it is not there, empty and its user's alone.
fn alone(at: &Path, makes: bool) -> io::Result<(File, bool)> {
    // To write, though a removal does not: over NFS nobody else is given the lock.
    let opens = || {
        let mut opens = OpenOptions::new();
        opens.read(true).write(true).mode(0o600);
        opens
    };
    loop {
        let (held, made) = match opens().create_new(makes).open(at) {
            Ok(held) => (held, makes),
            Err(why) if makes && why.kind() == ErrorKind::AlreadyExists => {
                (opens().create(true).truncate(false).open(at)?, false)
            }
            Err(why) if !makes && why.kind() == ErrorKind::PermissionDenied => {
                (File::open(at)?, false)
            }
            Err(why) => return Err(why),
        };
        // What masks it is no file of its own, and everybody's to lock.
        if !held.metadata()?.is_file() {
            return Ok((held, false));
        }
        // SAFETY: a plain system call on a descriptor open here.
        while unsafe { libc::flock(held.as_raw_fd(), libc::LOCK_EX) } < 0
            && io::Error::last_os_error().kind() == ErrorKind::Interrupted
        {}
        let now = held.metadata()?;
        match at.metadata() {
            Ok(there) if (there.dev(), there.ino()) == (now.dev(), now.ino()) => {
                return Ok((held, !made || now.len() > 0));
            }
            Err(why) if why.kind() != ErrorKind::NotFound => return Err(why),
            // It was removed by the one waited for.
            _ => {}
        }
    }
}

/// Writes the unit without its last line, where it is as this install wrote it.
fn settles(at: &Path, written: &[u8], whole: &[u8]) -> io::Result<()> {
    let mut held = OpenOptions::new().read(true).write(true).open(at)?;
    let mut said = Vec::new();
    held.read_to_end(&mut said)?;
    if said == written {
        held.rewind()?;
        held.write_all(whole)?;
        held.set_len(whole.len() as u64)?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use std::cell::RefCell;

    use super::*;

    /// A `launchctl` with a job of its own: what it was asked, what is loaded, and what fails.
    #[derive(Default)]
    struct Launchctl {
        asked: RefCell<Vec<String>>,
        loaded: RefCell<Option<Vec<u8>>>,
        /// How many more times a job it was told to end is there still.
        left: RefCell<u32>,
        fails: RefCell<Option<&'static str>>,
        disabled: bool,
    }

    impl Launchctl {
        fn answers(&self, args: &[&str]) -> Answered {
            let said = |status: i32, said: &str| Answered {
                status,
                said: said.to_owned(),
                complained: String::new(),
            };
            let fails = *self.fails.borrow();
            if fails == Some(args[0]) {
                let complained = "Boot-out failed: 5: Input/output error\n".to_owned();
                return Answered {
                    complained,
                    ..said(5, "")
                };
            }
            let mut loaded = self.loaded.borrow_mut();
            let mut left = self.left.borrow_mut();
            let asked = args.join(" ");
            let is_change = args[0].starts_with("boot");
            if is_change && self.asked.borrow().last() != Some(&asked) {
                self.asked.borrow_mut().push(asked);
            }
            match args[0] {
                "bootstrap" if loaded.is_some() => said(5, "Bootstrap failed"),
                "bootstrap" => {
                    *loaded = Some(fs::read(args[2]).unwrap());
                    said(0, "")
                }
                "bootout" if loaded.is_none() => said(3, ""),
                "bootout" => {
                    *left += 1;
                    if *left == 3 {
                        (*left, *loaded) = (0, None);
                    }
                    said(IN_PROGRESS, "")
                }
                "list" => match *loaded {
                    Some(_) => said(0, "{\n\t\"PID\" = 412;\n\t\"Label\" = \"x\";\n};\n"),
                    None => said(113, ""),
                },
                "print-disabled" => {
                    let how = if self.disabled { "disabled" } else { "enabled" };
                    let text = format!("disabled services = {{\n\t\"{LABEL}\" => {how}\n}}\n");
                    said(0, &text)
                }
                other => panic!("{other}"),
            }
        }
    }

    fn with<T>(launchctl: &Launchctl, at: &Path, does: impl FnOnce(&Service) -> T) -> T {
        let asks = |program: &str, args: &[&str]| {
            assert_eq!(program, "launchctl");
            Ok(launchctl.answers(args))
        };
        does(&Service {
            manager: Manager::Launchd,
            at: at.to_owned(),
            asks: &asks,
        })
    }

    fn said(value: &str) -> Vec<(&'static str, Option<OsString>)> {
        vec![
            ("XDG_DATA_HOME", Some(value.into())),
            ("XDG_CACHE_HOME", None),
            ("HUMANIZE_HOME", None),
        ]
    }

    /// REQ-DAEMON-083, REQ-DAEMON-084, on macOS: a job that is loaded is told to launchd anew where
    /// it is another, once it is gone, and is let be where it is the same.
    #[test]
    fn req_daemon_083_an_agent_of_launchd() {
        let root = tempfile::tempdir().unwrap();
        let at = root.path().join("Library/LaunchAgents/job.plist");
        let launchctl = Launchctl::default();
        let program = Path::new("/opt/hmz-daemon");
        let installs = |value: &str| {
            launchctl.asked.borrow_mut().clear();
            with(&launchctl, &at, |one| one.installs(program, &said(value)))
        };
        let (domain, path) = (domain(), at.display());
        let (starts, ends) = (
            format!("bootstrap {domain} {path}"),
            format!("bootout {domain}/{LABEL}"),
        );
        let told = installs("/srv/data").unwrap();
        assert_eq!(told.text, format!("hmz-daemon service: installed {path}"));
        assert_eq!(*launchctl.asked.borrow(), [ends.as_str(), &starts]);
        let written = String::from_utf8(fs::read(&at).unwrap()).unwrap();
        for one in [
            "<string>unset XDG_CACHE_HOME HUMANIZE_HOME &amp;&amp; exec \"$0\" \"$@\"</string>",
            "<string>/opt/hmz-daemon</string>",
            "<key>XDG_DATA_HOME</key>\n\t\t<string>/srv/data</string>",
            "<key>KeepAlive</key>\n\t<true/>",
        ] {
            assert!(written.contains(one), "{one}: {written}");
        }

        installs("/srv/data").unwrap();
        assert!(launchctl.asked.borrow().is_empty());
        // A control character is no trouble here.
        installs("/srv/\u{1}").unwrap();
        assert_eq!(*launchctl.asked.borrow(), [ends.clone(), starts.clone()]);
        assert_eq!(
            launchctl.loaded.borrow().as_ref(),
            fs::read(&at).ok().as_ref()
        );

        // One that is not told to launchd is the next time, though it is written already.
        *launchctl.fails.borrow_mut() = Some("bootstrap");
        assert!(installs("/srv/data").is_err());
        *launchctl.fails.borrow_mut() = None;
        installs("/srv/data").unwrap();
        assert_eq!(*launchctl.asked.borrow(), [ends.clone(), starts]);

        *launchctl.fails.borrow_mut() = Some("bootout");
        let why = with(&launchctl, &at, |one| one.removes()).unwrap_err();
        assert_eq!(why.message, "Boot-out failed: 5: Input/output error");
        assert!(at.exists());
        *launchctl.fails.borrow_mut() = None;
        launchctl.asked.borrow_mut().clear();
        with(&launchctl, &at, |one| one.removes()).unwrap();
        assert_eq!(*launchctl.asked.borrow(), [ends]);
        assert!(!at.exists() && launchctl.loaded.borrow().is_none());
        // One that is not loaded is removed all the same, and one that is not there is none.
        fs::write(&at, "").unwrap();
        with(&launchctl, &at, |one| one.removes()).unwrap();
        assert!(with(&launchctl, &at, |one| one.removes()).is_err());
    }

    /// REQ-DAEMON-083: what is told of an agent.
    #[test]
    fn req_daemon_083_the_state_of_an_agent() {
        let root = tempfile::tempdir().unwrap();
        let at = root.path().join("job.plist");
        let tells = |launchctl: &Launchctl| with(launchctl, &at, |one| one.tells()).unwrap().text;
        let loaded = || Launchctl {
            loaded: RefCell::new(Some(Vec::new())),
            ..Launchctl::default()
        };
        let path = at.display();
        let none = format!("launchd service not installed ({path})");
        assert_eq!(tells(&loaded()), none);
        fs::write(&at, "").unwrap();
        let runs = format!("launchd service active, enabled, pid 412 ({path})");
        assert_eq!(tells(&loaded()), runs);
        let off = Launchctl {
            disabled: true,
            ..Launchctl::default()
        };
        assert_eq!(
            tells(&off),
            format!("launchd service inactive, disabled ({path})")
        );
        // Which is not started at a login, whoever installs it.
        let installs = |one: &Service| one.installs(Path::new("/opt/hmz-daemon"), &said("/srv"));
        let why = with(&off, &at, installs).unwrap_err().message;
        assert!(why.contains("launchctl enable gui/"), "{why}");
        assert!(off.asked.borrow().is_empty());
    }
}
