//! How a program is started here: as the system runs one, and by nothing else where it does not. The
//! C library would hand a file that is no program to a shell.

use std::ffi::{CString, NulError, OsStr, OsString};
use std::io;
use std::os::unix::ffi::OsStrExt;
use std::path::Path;

use nix::errno::Errno;
use tokio::process::Command;

use crate::envs::machine::Env;
use crate::envs::trouble::Trouble;
use crate::lifecycle::apart;
use crate::seam::Failure;

/// Where a program is looked for where no PATH says.
const PATHS: &str = "/bin:/usr/bin";

/// A program, where, and what is laid over this process's variables for it. `first` is what the
/// new process does before it becomes the program.
///
/// # Safety
/// `first` makes async-signal-safe calls alone.
pub unsafe fn command(
    argv: &[String],
    cwd: &str,
    env: &Env,
    first: fn() -> io::Result<()>,
) -> io::Result<Command> {
    let execs = Execs::new(argv, env)?;
    let mut command = Command::new(&argv[0]);
    command.args(&argv[1..]).current_dir(cwd);
    apart(command.as_std_mut());
    // SAFETY: what is run between the fork and the exec allocates nothing, and is system calls on
    // what was made before.
    unsafe {
        command.pre_exec(move || {
            first()?;
            Err(execs.now())
        });
    }
    Ok(command)
}

/// Why a program was not started. The system does not say whether it is the workdir that is not
/// there, so that is looked at.
pub fn unstarted(why: io::Error, argv: &[String], cwd: &str) -> Failure {
    let mut why = Trouble::from(why);
    if !Path::new(cwd).is_dir() {
        why.named = Some(cwd.to_owned());
    }
    why.unstarted(&argv[0], cwd)
}

/// Texts as the system takes them: an array of pointers to each, with a null one at its end.
struct Texts {
    _held: Vec<CString>,
    at: Vec<*const libc::c_char>,
}

// SAFETY: the pointers are into what it holds itself, which nothing changes.
unsafe impl Send for Texts {}
// SAFETY: as above.
unsafe impl Sync for Texts {}

impl Texts {
    fn new(held: Vec<CString>) -> Self {
        let at = held.iter().map(|one| one.as_ptr());
        let at = at.chain([std::ptr::null()]).collect();
        Self { _held: held, at }
    }
}

/// What the program is asked for as, wherever it may be.
struct Execs {
    paths: Vec<CString>,
    argv: Texts,
    env: Texts,
}

impl Execs {
    fn new(argv: &[String], env: &Env) -> Result<Self, NulError> {
        let mut laid: Vec<(OsString, OsString)> = std::env::vars_os().collect();
        for (name, value) in env {
            let there = laid.iter_mut().find(|one| one.0 == name.as_str());
            match (value, there) {
                (Some(value), Some(there)) => there.1 = value.into(),
                (Some(value), None) => laid.push((name.into(), value.into())),
                (None, _) => laid.retain(|one| one.0 != name.as_str()),
            }
        }
        let program = argv[0].as_str();
        let paths = if program.contains('/') {
            vec![CString::new(program)?]
        } else {
            let within = laid.iter().find(|one| one.0 == "PATH");
            let within = within.map_or(PATHS.as_bytes(), |one| one.1.as_bytes());
            let within = within.split(|one| *one == b':');
            let paths = within.map(|one| {
                let one = Path::new(OsStr::from_bytes(one)).join(program);
                CString::new(one.as_os_str().as_bytes())
            });
            paths.collect::<Result<_, _>>()?
        };
        let argv = argv.iter().map(|one| CString::new(one.as_str()));
        let env = laid.iter().map(|(name, value)| {
            let one = [name.as_bytes(), value.as_bytes()].join(&b'=');
            CString::new(one)
        });
        Ok(Self {
            paths,
            argv: Texts::new(argv.collect::<Result<_, _>>()?),
            env: Texts::new(env.collect::<Result<_, _>>()?),
        })
    }

    /// Becomes the program, at the first of its paths there is one, or says why it does not.
    fn now(&self) -> io::Error {
        let (mut why, mut last) = (None, Errno::ENOENT);
        for path in &self.paths {
            // SAFETY: every pointer is to a text that ends with a null, and each array ends with
            // a null pointer.
            unsafe { libc::execve(path.as_ptr(), self.argv.at.as_ptr(), self.env.at.as_ptr()) };
            last = Errno::last();
            if why.is_none() && ![Errno::ENOENT, Errno::ENOTDIR].contains(&last) {
                why = Some(last);
            }
        }
        why.unwrap_or(last).into()
    }
}
