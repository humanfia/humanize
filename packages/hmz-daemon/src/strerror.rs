//! What the system calls each of its errors, in the same words on every build of Linux.
//!
//! The programs a release holds are linked against musl, which has words of its own (`I/O error`
//! for `Input/output error`). A client, a record and a flow are told an error in glibc's, those
//! of every other program there, so every text of an error, the standard library's own included,
//! is asked for here.

use std::ffi::CStr;
#[cfg(target_env = "musl")]
use std::ffi::{c_char, c_int};

/// glibc's text of each number, from no error at all.
static SAID: [&CStr; 134] = [
    c"Success",
    c"Operation not permitted",
    c"No such file or directory",
    c"No such process",
    c"Interrupted system call",
    c"Input/output error",
    c"No such device or address",
    c"Argument list too long",
    c"Exec format error",
    c"Bad file descriptor",
    c"No child processes",
    c"Resource temporarily unavailable",
    c"Cannot allocate memory",
    c"Permission denied",
    c"Bad address",
    c"Block device required",
    c"Device or resource busy",
    c"File exists",
    c"Invalid cross-device link",
    c"No such device",
    c"Not a directory",
    c"Is a directory",
    c"Invalid argument",
    c"Too many open files in system",
    c"Too many open files",
    c"Inappropriate ioctl for device",
    c"Text file busy",
    c"File too large",
    c"No space left on device",
    c"Illegal seek",
    c"Read-only file system",
    c"Too many links",
    c"Broken pipe",
    c"Numerical argument out of domain",
    c"Numerical result out of range",
    c"Resource deadlock avoided",
    c"File name too long",
    c"No locks available",
    c"Function not implemented",
    c"Directory not empty",
    c"Too many levels of symbolic links",
    c"Unknown error 41",
    c"No message of desired type",
    c"Identifier removed",
    c"Channel number out of range",
    c"Level 2 not synchronized",
    c"Level 3 halted",
    c"Level 3 reset",
    c"Link number out of range",
    c"Protocol driver not attached",
    c"No CSI structure available",
    c"Level 2 halted",
    c"Invalid exchange",
    c"Invalid request descriptor",
    c"Exchange full",
    c"No anode",
    c"Invalid request code",
    c"Invalid slot",
    c"Unknown error 58",
    c"Bad font file format",
    c"Device not a stream",
    c"No data available",
    c"Timer expired",
    c"Out of streams resources",
    c"Machine is not on the network",
    c"Package not installed",
    c"Object is remote",
    c"Link has been severed",
    c"Advertise error",
    c"Srmount error",
    c"Communication error on send",
    c"Protocol error",
    c"Multihop attempted",
    c"RFS specific error",
    c"Bad message",
    c"Value too large for defined data type",
    c"Name not unique on network",
    c"File descriptor in bad state",
    c"Remote address changed",
    c"Can not access a needed shared library",
    c"Accessing a corrupted shared library",
    c".lib section in a.out corrupted",
    c"Attempting to link in too many shared libraries",
    c"Cannot exec a shared library directly",
    c"Invalid or incomplete multibyte or wide character",
    c"Interrupted system call should be restarted",
    c"Streams pipe error",
    c"Too many users",
    c"Socket operation on non-socket",
    c"Destination address required",
    c"Message too long",
    c"Protocol wrong type for socket",
    c"Protocol not available",
    c"Protocol not supported",
    c"Socket type not supported",
    c"Operation not supported",
    c"Protocol family not supported",
    c"Address family not supported by protocol",
    c"Address already in use",
    c"Cannot assign requested address",
    c"Network is down",
    c"Network is unreachable",
    c"Network dropped connection on reset",
    c"Software caused connection abort",
    c"Connection reset by peer",
    c"No buffer space available",
    c"Transport endpoint is already connected",
    c"Transport endpoint is not connected",
    c"Cannot send after transport endpoint shutdown",
    c"Too many references: cannot splice",
    c"Connection timed out",
    c"Connection refused",
    c"Host is down",
    c"No route to host",
    c"Operation already in progress",
    c"Operation now in progress",
    c"Stale file handle",
    c"Structure needs cleaning",
    c"Not a XENIX named type file",
    c"No XENIX semaphores available",
    c"Is a named type file",
    c"Remote I/O error",
    c"Disk quota exceeded",
    c"No medium found",
    c"Wrong medium type",
    c"Operation canceled",
    c"Required key not available",
    c"Key has expired",
    c"Key has been revoked",
    c"Key was rejected by service",
    c"Owner died",
    c"State not recoverable",
    c"Operation not possible due to RF-kill",
    c"Memory page has hardware error",
];

/// glibc's text of each number a name is not found with, 0 and the negative ones after it.
static SOUGHT: [&CStr; 13] = [
    c"Success",
    c"Bad value for ai_flags",
    c"Name or service not known",
    c"Temporary failure in name resolution",
    c"Non-recoverable failure in name resolution",
    c"No address associated with hostname",
    c"ai_family not supported",
    c"ai_socktype not supported",
    c"Servname not supported for ai_socktype",
    c"Address family for hostname not supported",
    c"Memory allocation failure",
    c"System error",
    c"Result too large for supplied buffer",
];

/// What a lookup asks for the text of its failure, in musl's place too.
#[cfg(target_env = "musl")]
#[unsafe(no_mangle)]
extern "C" fn gai_strerror(number: c_int) -> *const c_char {
    let at = number.checked_neg().and_then(|at| usize::try_from(at).ok());
    let known = at.and_then(|at| SOUGHT.get(at));
    known.map_or(c"Unknown error", |said| said).as_ptr()
}

/// What the standard library asks for the text of an error, in musl's place: the linker takes the
/// first there is.
///
/// # Safety
/// `into` has `room` bytes that may be written.
#[cfg(target_env = "musl")]
#[unsafe(no_mangle)]
unsafe extern "C" fn __xpg_strerror_r(number: c_int, into: *mut c_char, room: usize) -> c_int {
    let known = usize::try_from(number).ok().and_then(|at| SAID.get(at));
    let said = match known {
        Some(said) => said.to_bytes().to_vec(),
        None => format!("Unknown error {number}").into_bytes(),
    };
    let Some(most) = room.checked_sub(1) else {
        return libc::ERANGE;
    };
    let long = said.len().min(most);
    // SAFETY: no more than the room there is, the NUL at the end with it.
    unsafe {
        std::ptr::copy_nonoverlapping(said.as_ptr().cast(), into, long);
        into.add(long).write(0);
    }
    if long < said.len() { libc::ERANGE } else { 0 }
}

#[cfg(test)]
mod tests {
    use std::io;

    use super::{SAID, SOUGHT};

    #[test]
    fn every_error_is_said_in_the_words_of_glibc() {
        let said = |number| io::Error::from_raw_os_error(number).to_string();
        for (number, named) in SAID.iter().enumerate() {
            let named = named.to_str().unwrap();
            let number = i32::try_from(number).unwrap();
            assert_eq!(said(number), format!("{named} (os error {number})"));
        }
        assert_eq!(said(5), "Input/output error (os error 5)");
        assert_eq!(said(134), "Unknown error 134 (os error 134)");
        assert_eq!(said(-1), "Unknown error -1 (os error -1)");
        let sought = |number| {
            // SAFETY: a text of the C library's own, that ends in a NUL and is never freed.
            unsafe { std::ffi::CStr::from_ptr(libc::gai_strerror(number)) }
        };
        for (at, named) in SOUGHT.iter().enumerate() {
            assert_eq!(sought(-i32::try_from(at).unwrap()), *named);
        }
        assert_eq!(sought(1), c"Unknown error");
    }
}
