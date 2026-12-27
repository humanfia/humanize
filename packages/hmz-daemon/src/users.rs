//! The users of this machine: their homes, names and login shells.
//!
//! On Linux `/etc/passwd` is read here, and whom it does not have `getent` is asked for, which asks
//! the directory service that has them. The C library of a static build asks none, and that of any
//! other would ask it in this process, for as long as the service takes.

use std::path::PathBuf;
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant};

use tokio::runtime::{Handle, RuntimeFlavor};

use crate::session::lock;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct User {
    pub name: String,
    pub home: PathBuf,
    pub shell: PathBuf,
}

/// The user of a name. None where nobody is known by it.
pub fn named(name: &str) -> Option<User> {
    aside(|| system::named(name))
}

/// The user this process is of. None where nobody knows them, or a service that may does not
/// answer: that is asked again, but for no more than one a minute, as each may wait for it.
pub fn own() -> Option<&'static User> {
    static OWN: Own = Own::new();
    let known = OWN.known.get();
    known.or_else(|| aside(|| OWN.found(Instant::now(), system::own)))
}

/// How long nobody known is taken for the answer.
const AGAIN: Duration = Duration::from_secs(60);

struct Own {
    known: OnceLock<User>,
    /// When it was last asked who they are.
    asked: Mutex<Option<Instant>>,
}

impl Own {
    const fn new() -> Self {
        Self {
            known: OnceLock::new(),
            asked: Mutex::new(None),
        }
    }

    /// Who they are, as `asks` says where that is to be asked `now`. Whoever comes while it is
    /// asked has the same answer.
    fn found(&self, now: Instant, asks: impl FnOnce() -> Option<User>) -> Option<&User> {
        let mut asked = lock(&self.asked);
        let due = asked.is_none_or(|one| now.saturating_duration_since(one) >= AGAIN);
        if due && self.known.get().is_none() {
            *asked = Some(now);
            if let Some(user) = asks() {
                let _ = self.known.set(user);
            }
        }
        self.known.get()
    }
}

/// Does what may take seconds, which holds up no other task of a runtime this is a task of.
fn aside<T>(does: impl FnOnce() -> T) -> T {
    let flavor = Handle::try_current().map(|one| one.runtime_flavor());
    match flavor {
        Ok(RuntimeFlavor::MultiThread) => tokio::task::block_in_place(does),
        _ => does(),
    }
}

#[cfg(not(target_os = "linux"))]
mod system {
    use super::User;

    fn known(user: nix::Result<Option<nix::unistd::User>>) -> Option<User> {
        user.ok().flatten().map(|one| User {
            name: one.name,
            home: one.dir,
            shell: one.shell,
        })
    }

    pub fn named(name: &str) -> Option<User> {
        known(nix::unistd::User::from_name(name))
    }

    pub fn own() -> Option<User> {
        known(nix::unistd::User::from_uid(nix::unistd::getuid()))
    }
}

#[cfg(target_os = "linux")]
mod system {
    use std::ffi::OsStr;
    use std::os::unix::ffi::OsStrExt;
    use std::os::unix::process::CommandExt;
    use std::process::{Command, Stdio};

    use super::User;
    use crate::lifecycle::apart;
    use crate::reach::answered;

    /// The most `getent` writes that is read as an answer.
    const LONGEST: usize = 1 << 16;

    type Entry<'a> = [&'a [u8]; 7];

    pub fn named(name: &str) -> Option<User> {
        // One that begins so is no name, and an option to `getent`.
        let asked = !name.is_empty() && !name.starts_with('-');
        let name = asked.then_some(name)?;
        found(name, !is_number(name), |entry| entry[0] == name.as_bytes())
    }

    pub fn own() -> Option<User> {
        let uid = nix::unistd::getuid().to_string();
        found(&uid, false, |entry| entry[2] == uid.as_bytes())
    }

    /// Whether `getent` takes a name for the number of a user: as `strtoul` reads one.
    fn is_number(name: &str) -> bool {
        let read = name.trim_start_matches([' ', '\t', '\n', '\x0b', '\x0c', '\r']);
        let read = read.strip_prefix(['+', '-']).unwrap_or(read);
        !read.is_empty() && read.bytes().all(|one| one.is_ascii_digit())
    }

    /// The first entry that `is` theirs, of those the system has and else of those `getent` says;
    /// or, where a user has `other_names`, the one entry it says. What it gives for a name is, for
    /// the service, the entry of that name, whichever name is in it: a service may pass over
    /// capitals, or have a domain in the name.
    fn found(who: &str, other_names: bool, is: impl Fn(&Entry) -> bool) -> Option<User> {
        let held = std::fs::read("/etc/passwd").unwrap_or_default();
        let first = |said: &[u8]| {
            lines(said)
                .filter_map(entry)
                .find(&is)
                .map(|one| user(&one))
        };
        first(&held).or_else(|| {
            let said = asked(who)?;
            let only = || {
                let mut all = lines(&said);
                let one = all.next().filter(|_| other_names && all.next().is_none())?;
                entry(one).map(|one| user(&one))
            };
            first(&said).or_else(only)
        })
    }

    fn lines(said: &[u8]) -> impl Iterator<Item = &[u8]> {
        said.split(|one| *one == b'\n')
            .filter(|one| !one.is_empty())
    }

    /// A line as the entry it is, where it is one.
    fn entry(line: &[u8]) -> Option<Entry<'_>> {
        let fields: Vec<&[u8]> = line.split(|one| *one == b':').collect();
        let entry: Entry = fields.try_into().ok()?;
        let number = std::str::from_utf8(entry[2]).ok()?;
        let named = !entry[0].is_empty() && !line.starts_with(b"#");
        (named && number.parse::<u32>().is_ok()).then_some(entry)
    }

    fn user(entry: &Entry) -> User {
        let path = |one: &[u8]| OsStr::from_bytes(one).into();
        User {
            name: String::from_utf8_lossy(entry[0]).into_owned(),
            home: path(entry[5]),
            shell: path(entry[6]),
        }
    }

    /// What `getent` says of a user, where it ends well and in time.
    fn asked(who: &str) -> Option<Vec<u8>> {
        let mut command = Command::new("getent");
        apart(&mut command);
        command.args(["passwd", who]).stdin(Stdio::null());
        command.stdout(Stdio::piped()).stderr(Stdio::null());
        // A group of its own, which is ended whole where it does not answer.
        let mut child = command.process_group(0).spawn().ok()?;
        let (status, said) = answered(&mut child, LONGEST).ok()?;
        status.success().then_some(said)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// REQ-DAEMON-067, REQ-DAEMON-068: a service that did not say who its user is, is asked again
    /// a minute later and not before, and one that did is not.
    #[test]
    fn who_is_not_known_is_asked_again_after_a_minute() {
        let dana = || User {
            name: "dana".to_owned(),
            home: "/home/dana".into(),
            shell: "/bin/sh".into(),
        };
        let own = Own::new();
        let since = Instant::now();
        let at = |seconds| since + Duration::from_secs(seconds);
        let unasked = || panic!("it is asked");
        assert_eq!(own.found(at(0), || None), None);
        assert_eq!(own.found(at(5), unasked), None);
        assert_eq!(own.found(at(59), unasked), None);
        assert_eq!(own.found(at(60), || None), None);
        assert_eq!(own.found(at(119), unasked), None);
        assert_eq!(own.found(at(120), || Some(dana())), Some(&dana()));
        assert_eq!(own.found(at(500), unasked), Some(&dana()));
    }
}
