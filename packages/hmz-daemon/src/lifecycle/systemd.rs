//! Where the user's systemd manager looks for the login service.

use std::ffi::OsString;
use std::io;
use std::os::unix::ffi::OsStringExt;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::mpsc;
use std::time::Duration;

/// The login service, in a configuration directory.
pub const UNIT: &str = "systemd/user/hmz-daemon.service";

/// How long the manager is waited for, which no daemon starts before.
const ASKING: Duration = Duration::from_secs(5);

/// The configuration directory of the user's systemd manager itself, which a shell's startup files
/// may name otherwise, and the manager never see. None where it cannot be asked, or names none as a
/// whole path.
pub fn configured() -> Option<PathBuf> {
    let asked = environment().unwrap_or_default();
    let named = asked
        .lines()
        .find_map(|line| line.strip_prefix("XDG_CONFIG_HOME="));
    let named = named.map(|said| PathBuf::from(OsString::from_vec(unquoted(said))));
    named.filter(|at| at.is_absolute())
}

/// A value as `show-environment` writes it: as it is, or, where a shell would take that for
/// something else, between `$'` and `'`.
fn unquoted(said: &str) -> Vec<u8> {
    let quoted = said
        .strip_prefix("$'")
        .and_then(|said| said.strip_suffix('\''));
    let mut left = match quoted {
        Some(quoted) => quoted.bytes().peekable(),
        None => return said.into(),
    };
    let mut whole = Vec::new();
    while let Some(one) = left.next() {
        let Some(escaped) = (one == b'\\').then(|| left.next()).flatten() else {
            whole.push(one);
            continue;
        };
        whole.push(match escaped {
            b'a' => 7,
            b'b' => 8,
            b't' => b'\t',
            b'n' => b'\n',
            b'v' => 11,
            b'f' => 12,
            b'r' => b'\r',
            b'0'..=b'7' => {
                let mut number = escaped - b'0';
                for _ in 0..2 {
                    let digit = left.next_if(|one| matches!(one, b'0'..=b'7'));
                    number = digit.map_or(number, |one| {
                        number.wrapping_mul(8).wrapping_add(one - b'0')
                    });
                }
                number
            }
            other => other,
        });
    }
    whole
}

/// What the manager says its environment is, or None where it does not in time.
fn environment() -> Option<String> {
    let mut ran = Command::new("systemctl")
        .args(["--user", "show-environment"])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .ok()?;
    let from = ran.stdout.take()?;
    let (tells, told) = mpsc::channel();
    // Read on a thread of its own, as there is no reading a pipe up to a time.
    std::thread::spawn(move || tells.send(io::read_to_string(from).ok()));
    let said = told.recv_timeout(ASKING).ok().flatten();
    let _ = ran.kill();
    let _ = ran.wait();
    said
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_value_is_what_a_shell_takes_it_for() {
        for (said, whole) in [
            ("/home/x/.config", "/home/x/.config"),
            ("$'/data/my config'", "/data/my config"),
            (r"$'/it\'s \\ a\ttab\001\n é'", "/it's \\ a\ttab\u{1}\n é"),
            ("$'", "$'"),
            ("", ""),
        ] {
            assert_eq!(unquoted(said), whole.as_bytes(), "{said}");
        }
    }
}
