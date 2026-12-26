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
    // Made before the fork, after which nothing is to be allocated.
    let mut held = vec![NONE; MOST];
    // SAFETY: async-signal-safe calls alone, on numbers and on memory made before.
    unsafe { command.pre_exec(move || keeps(&mut held)) };
}

/// How many descriptors are asked for by name.
const MOST: usize = 4096;
const NONE: libc::proc_fdinfo = libc::proc_fdinfo {
    proc_fd: 0,
    proc_fdtype: 0,
};

/// Marks every descriptor there is. The ones there may be are hundreds of thousands: until each
/// was looked at, what this process has, its lock too, would stay held by the one starting.
fn keeps(held: &mut [libc::proc_fdinfo]) -> io::Result<()> {
    // Not closed: by one of them the standard library says that the program could not be run.
    let marks = |one| {
        // SAFETY: a plain system call on a number, one that names nothing being refused.
        unsafe { libc::fcntl(one, libc::F_SETFD, libc::FD_CLOEXEC) };
    };
    let long = size_of_val(held);
    // SAFETY: the system writes no more than the size it is given.
    let wrote = unsafe {
        let to = held.as_mut_ptr().cast();
        libc::proc_pidinfo(libc::getpid(), libc::PROC_PIDLISTFDS, 0, to, long as i32)
    };
    let wrote = usize::try_from(wrote).unwrap_or(0);
    if wrote == 0 || wrote >= long {
        // SAFETY: a plain system call.
        (3..unsafe { libc::getdtablesize() }).for_each(marks);
        return Ok(());
    }
    let some = held.iter().take(wrote / size_of::<libc::proc_fdinfo>());
    some.map(|one| one.proc_fd)
        .filter(|one| *one > 2)
        .for_each(marks);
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
        // And where there are more than are asked for by name.
        assert!(!has(|command| {
            // SAFETY: as `apart`.
            unsafe { command.pre_exec(|| keeps(&mut [NONE])) };
        }));
        assert!(Command::new("/nowhere/at-all").status().is_err());
        let mut none = Command::new("/nowhere/at-all");
        apart(&mut none);
        let why = none.status().unwrap_err();
        assert_eq!(why.kind(), io::ErrorKind::NotFound);
    }
}
