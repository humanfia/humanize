//! The signals that end the daemon, from its first moment on.
//!
//! One that comes before the daemon listens for them is kept, for whoever is starting it to look
//! at in between: nothing half started is left behind.

use std::sync::atomic::{AtomicI32, Ordering};

/// The first that came.
static TOLD: AtomicI32 = AtomicI32::new(0);

extern "C" fn tells(how: libc::c_int) {
    let _ = TOLD.compare_exchange(0, how, Ordering::AcqRel, Ordering::Acquire);
}

/// Hears a hangup, which nothing comes of. A handler, as whatever this process starts would be
/// left ignoring what it ignores.
extern "C" fn lets_be(_how: libc::c_int) {}

/// Keeps an interrupt or a terminate from now on, rather than dying of it, and lets a hangup be.
/// An interrupt this process was started ignoring, as a script's job in the background is, stays
/// ignored.
pub fn keeps() {
    let tells = tells as extern "C" fn(libc::c_int) as libc::sighandler_t;
    let lets_be = lets_be as extern "C" fn(libc::c_int) as libc::sighandler_t;
    // SAFETY: one handler does one atomic operation, and the other nothing.
    unsafe {
        libc::signal(libc::SIGHUP, lets_be);
        libc::signal(libc::SIGTERM, tells);
        if !ignores_interrupts() {
            libc::signal(libc::SIGINT, tells);
        }
    }
}

/// The same for `serve`, which an interrupt stops however it was started, and whose connectors
/// ignore a hangup as it does itself.
pub fn keeps_serving() {
    // SAFETY: nothing but which signal is ignored.
    unsafe { libc::signal(libc::SIGINT, libc::SIG_DFL) };
    keeps();
    // SAFETY: as above.
    unsafe { libc::signal(libc::SIGHUP, libc::SIG_IGN) };
}

pub fn ignores_interrupts() -> bool {
    // SAFETY: a query into a struct of this frame, for which all zeros is a value.
    unsafe {
        let mut now: libc::sigaction = std::mem::zeroed();
        libc::sigaction(libc::SIGINT, std::ptr::null(), &raw mut now) == 0
            && now.sa_sigaction == libc::SIG_IGN
    }
}

/// The signal that was kept, where one was.
pub fn told() -> Option<i32> {
    Some(TOLD.load(Ordering::Acquire)).filter(|how| *how != 0)
}

/// The status of a daemon ended by a signal before it served anybody (hmz-daemon(1)).
pub fn status(how: i32) -> u8 {
    if how == libc::SIGINT { 130 } else { 0 }
}
