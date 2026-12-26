//! What a program that is started has of this process on macOS. A pipe or a socket is there made
//! first and only then marked to stay with its process, where Linux makes it so marked at once: a
//! program that another thread starts in between has it too, for as long as it runs, and whoever
//! waits for its end waits for that program.

use std::io;
use std::os::unix::process::CommandExt;
use std::process::Command;

/// Has a program be given no more of this process than its standard streams, and what is said to be
/// its own by what else is done before it runs, which is to follow this.
pub fn apart(command: &mut Command) {
    // SAFETY: async-signal-safe calls alone, on numbers.
    unsafe { command.pre_exec(keeps) };
}

fn keeps() -> io::Result<()> {
    // Not closed: by one of them the standard library says that the program could not be run.
    // SAFETY: plain system calls on numbers, those that name nothing being refused.
    unsafe {
        for one in 3..libc::getdtablesize() {
            libc::fcntl(one, libc::F_SETFD, libc::FD_CLOEXEC);
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use std::os::fd::AsRawFd;

    use super::*;

    #[test]
    fn a_program_has_nothing_that_was_about_to_be_marked() {
        let (_reads, writes) = nix::unistd::pipe().unwrap();
        let says = format!("test -e /dev/fd/{}", writes.as_raw_fd());
        let has = |does: fn(&mut Command)| {
            let mut command = Command::new("/bin/sh");
            command.args(["-c", &says]);
            does(&mut command);
            command.status().unwrap().success()
        };
        assert!(has(|_| {}));
        assert!(!has(apart));
        assert!(Command::new("/nowhere/at-all").status().is_err());
        let mut none = Command::new("/nowhere/at-all");
        apart(&mut none);
        let why = none.status().unwrap_err();
        assert_eq!(why.kind(), io::ErrorKind::NotFound);
    }
}
