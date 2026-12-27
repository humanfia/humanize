//! The users of this machine: their homes, names and login shells.
//!
//! On Linux `/etc/passwd` is read here, and whom it does not have `getent` is asked for, which asks
//! the directory service that has them. The C library of a static build asks none, and that of any
//! other would ask it in this process, for as long as the service takes.

use std::path::PathBuf;
use std::sync::OnceLock;

use tokio::runtime::{Handle, RuntimeFlavor};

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

/// The user this process is of, whom the system is asked for once. None where nobody knows them, for
/// good: a home found only later would be in the environment of nothing this process starts.
pub fn own() -> Option<&'static User> {
    static OWN: OnceLock<Option<User>> = OnceLock::new();
    let known = OWN.get();
    let known = known.unwrap_or_else(|| aside(|| OWN.get_or_init(system::own)));
    known.as_ref()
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

    pub fn named(name: &str) -> Option<User> {
        // One that begins so is no name, and an option to `getent`.
        let asked = !name.is_empty() && !name.starts_with('-');
        found(asked.then_some(name)?, |entry| entry[0] == name.as_bytes())
    }

    pub fn own() -> Option<User> {
        let uid = nix::unistd::getuid().to_string();
        found(&uid, |entry| entry[2] == uid.as_bytes())
    }

    /// The first entry that `is` theirs, of those the system has and else of those `getent` says.
    fn found(who: &str, is: impl Fn(&[&[u8]; 7]) -> bool) -> Option<User> {
        let held = std::fs::read("/etc/passwd").unwrap_or_default();
        entry(&held, &is).or_else(|| entry(&asked(who)?, &is))
    }

    fn entry(said: &[u8], is: impl Fn(&[&[u8]; 7]) -> bool) -> Option<User> {
        let mut lines = said.split(|one| *one == b'\n');
        lines.find_map(|line| {
            let fields: Vec<&[u8]> = line.split(|one| *one == b':').collect();
            let fields: [&[u8]; 7] = fields.try_into().ok()?;
            let numbered =
                std::str::from_utf8(fields[2]).is_ok_and(|one| one.parse::<u32>().is_ok());
            let path = |one: &[u8]| OsStr::from_bytes(one).into();
            let noted = line.starts_with(b"#");
            (numbered && !noted && is(&fields)).then(|| User {
                name: String::from_utf8_lossy(fields[0]).into_owned(),
                home: path(fields[5]),
                shell: path(fields[6]),
            })
        })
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
