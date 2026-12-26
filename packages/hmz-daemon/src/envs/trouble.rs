//! What a system refused, here or on the machine an environment is on, as the environment error
//! a flow is raised.

use std::fmt;
use std::io;

use nix::errno::Errno;

use super::{paths, words};
use crate::seam::Failure;

/// The kinds of `hmz.flows` an environment fails with.
pub mod kind {
    pub const ERROR: &str = "EnvError";
    pub const UNAVAILABLE: &str = "EnvUnavailable";
    pub const CONNECTION: &str = "EnvConnectionError";
    pub const NOT_FOUND: &str = "EnvFileNotFound";
    pub const DENIED: &str = "EnvPermissionDenied";
    pub const TIMEOUT: &str = "EnvCommandTimeout";
    pub const UNMET: &str = "ResourceUnmet";
    pub const WORKTREE: &str = "WorktreeError";
    pub const REWIND: &str = "RewindError";
    pub const SCRATCH: &str = "ScratchError";
    pub const BUSY: &str = "TempCloneBusy";
    pub const VALUE: &str = "ValueError";
}

pub fn error(why: impl Into<String>) -> Failure {
    Failure::new(kind::ERROR, why)
}

pub fn unavailable(why: impl Into<String>) -> Failure {
    Failure::new(kind::UNAVAILABLE, why)
}

/// What the message of a call that would lead out of the workspace it stays beneath says.
pub fn leads_out(doing: &str, workspace: &str) -> Failure {
    Failure::new(
        kind::DENIED,
        format!("{doing}: it leads out of {workspace}"),
    )
}

/// The words the system has for an error of a number.
pub fn strerror(number: i32) -> String {
    let said = io::Error::from_raw_os_error(number).to_string();
    let end = said.rfind(" (os error ").unwrap_or(said.len());
    said[..end].to_owned()
}

/// Why something could not be done, before it is said as an environment's error.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Trouble {
    /// The system's number for it, or 0 where it has none.
    pub errno: i32,
    pub said: String,
    /// The path the system named, where it named one.
    pub named: Option<String>,
    /// Whether the machine said it over a connection that therefore works, so that an errno of a
    /// broken connection is about something there, such as a stale network mount.
    pub reported: bool,
    /// Whether it is the connection to the machine that is gone.
    pub gone: bool,
}

impl Trouble {
    pub fn says(errno: i32, said: impl Into<String>) -> Self {
        Self {
            errno,
            said: said.into(),
            named: None,
            reported: false,
            gone: false,
        }
    }

    pub fn gone(said: impl Into<String>) -> Self {
        Self {
            gone: true,
            ..Self::says(0, said)
        }
    }

    fn is(&self, any: &[Errno]) -> bool {
        any.iter().any(|one| *one as i32 == self.errno)
    }

    /// The error it is for an environment. `doing` begins the message; `missing` is whether a
    /// path that runs through a file is one that is not there, as it is for a read; `beneath` is
    /// the workspace the path was walked beneath, where it was.
    pub fn failure(&self, doing: &str, missing: bool, beneath: Option<&str>) -> Failure {
        if let Some(workspace) = beneath
            && self.is(&[Errno::EXDEV])
        {
            return leads_out(doing, workspace);
        }
        let broken = [
            Errno::EPIPE,
            Errno::ECONNRESET,
            Errno::ECONNREFUSED,
            Errno::ECONNABORTED,
            Errno::ETIMEDOUT,
            Errno::EHOSTUNREACH,
            Errno::ENETUNREACH,
            Errno::ESHUTDOWN,
            Errno::ENOTCONN,
        ];
        let kind = if !self.reported && (self.gone || self.is(&broken)) {
            kind::CONNECTION
        } else if self.is(&[Errno::ENOENT]) || missing && self.is(&[Errno::ENOTDIR]) {
            kind::NOT_FOUND
        } else if self.is(&[Errno::EACCES, Errno::EPERM, Errno::EROFS]) {
            kind::DENIED
        } else {
            kind::ERROR
        };
        Failure::new(kind, format!("{doing}: {}", self.said))
    }

    /// The error a program that could not be started is.
    pub fn unstarted(&self, program: &str, cwd: &str) -> Failure {
        let named = self.named.as_deref();
        if named.is_some_and(|one| paths::key(one) == paths::key(cwd))
            && self.is(&[Errno::ENOENT, Errno::ENOTDIR])
        {
            return unavailable(format!("the workdir {cwd} is not there"));
        }
        let program = words::repr(program);
        self.failure(&format!("could not run {program} in {cwd}"), false, None)
    }
}

/// As Python says an `OSError`.
impl fmt::Display for Trouble {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        if self.errno != 0 {
            write!(f, "[Errno {}] ", self.errno)?;
        }
        f.write_str(&self.said)?;
        match &self.named {
            Some(named) if self.errno != 0 => write!(f, ": {}", words::repr(named)),
            _ => Ok(()),
        }
    }
}

impl From<io::Error> for Trouble {
    fn from(why: io::Error) -> Self {
        match why.raw_os_error() {
            Some(number) => Self::says(number, strerror(number)),
            None => Self::says(0, why.to_string()),
        }
    }
}

impl From<Errno> for Trouble {
    fn from(why: Errno) -> Self {
        Self::says(why as i32, strerror(why as i32))
    }
}
