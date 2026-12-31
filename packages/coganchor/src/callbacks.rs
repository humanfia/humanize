//! `coganchor internal tools`, `internal hook` and `internal cli`: a turn's callbacks, made from
//! anything its program runs.
//!
//! Each is what the directory of a turn started with `--callbacks` holds `coganchor` for
//! ([`crate::cog::callbacks`]): it finds the turn's token and its socket in `HMZ_CALLBACK` --
//! its own, or, for a program a CLI started with an environment of its own choosing, that of
//! the nearest process above it that has one -- connects to the socket, says
//! `callback.hello` with the token and its kind, and then speaks the kind's protocol, one line
//! at a time, which the cog hands to the flow that started the turn.
//!
//! `tools` relays the CLI's tool protocol, one JSON object a line, between its standard input
//! and output and the connection. `hook` sends the one call a CLI's hook table writes on its
//! standard input as one line, and writes the one line it is answered with -- or, for a
//! `PreToolUse` call that line does not answer, a refusal of the tool. `cli` is one run of
//! a command line: it sends `{"name": NAME, "argv": [WORD, ...]}`, reads
//! `{"code": N, "out": TEXT, "err": TEXT}` back, prints it and exits with it.
//!
//! `relay` is the one of these that runs beside a native turn's CLI on the target rather than
//! under it ([`crate::cog::relay`]): it makes the turn's directory there, and carries every
//! connection made to the socket in it over its own standard streams, to the cog.

use std::ffi::OsString;
use std::io::{BufRead as _, BufReader, Read as _, Write as _};
use std::net::Shutdown;
use std::os::unix::net::UnixStream;

use crate::cli::{CliArgs, RelayArgs};
use crate::cog::callbacks::{HELLO, VARIABLE};

/// `coganchor internal tools`: 0 once either end has gone, 1 for a turn that cannot be
/// reached -- which the CLI reads as tools that are not available.
pub fn tools() -> i32 {
    let Some(held) = connected("tools") else {
        return 1;
    };
    let Ok(writing) = held.try_clone() else {
        return 1;
    };
    // Both ways at once: a client writes a request and waits, and a server may say something
    // before it is asked. The first of the two to end ends the relay.
    std::thread::spawn(move || {
        let mut writing = writing;
        moved(&mut std::io::stdin().lock(), &mut writing);
        // The CLI has closed its end: so is this one's, or the flow would read on forever.
        let _ = writing.shutdown(Shutdown::Write);
    });
    let mut reading = held;
    moved(&mut reading, &mut std::io::stdout().lock());
    0
}

/// The hook event a flow gates these CLIs' tools at: they wait on it before running a tool,
/// and run the tool where the hook says nothing.
const GATED: &str = "PreToolUse";

/// What the agent is told of a tool call refused for want of the flow's answer.
const UNANSWERED: &str =
    "No answer came from the flow's PreToolUse hook, so this tool call is refused.";

/// `coganchor internal hook`: 0 once the answer, if any, is written; 1 where the turn cannot
/// be reached. A `PreToolUse` call is answered with a refusal of the tool instead, and 0,
/// where the turn cannot be reached, the connection closes without a line, or the line is no
/// answer to it: a gate that could not be asked has not let the tool through. Never 2, which
/// these CLIs read as the hook itself refusing the tool.
pub fn hook() -> i32 {
    let mut said = Vec::new();
    let _ = std::io::stdin().lock().read_to_end(&mut said);
    let answered = connected("hook").and_then(|mut held| {
        let mut line = String::new();
        held.write_all(&one_line(&said))
            .and_then(|()| held.write_all(b"\n"))
            .and_then(|()| {
                let _ = held.shutdown(Shutdown::Write);
                BufReader::new(&held).read_line(&mut line)
            })
            .ok()
            .map(|_| line)
    });
    let line = if gated(&said) {
        answered
            .filter(|line| answers(line))
            .unwrap_or_else(refused)
    } else {
        let Some(line) = answered else {
            return 1;
        };
        line
    };
    let _ = std::io::stdout().lock().write_all(line.as_bytes());
    let _ = std::io::stdout().flush();
    0
}

/// Whether what a hook table wrote is a call about [`GATED`].
fn gated(said: &[u8]) -> bool {
    serde_json::from_slice::<serde_json::Value>(said).is_ok_and(|call| {
        call.get("hook_event_name")
            .and_then(serde_json::Value::as_str)
            == Some(GATED)
    })
}

/// Whether `line` is one of the answers a flow's gate gives a call about [`GATED`], which these
/// CLIs read as it was meant: `{}`, or `hookSpecificOutput` alone, naming the event, with a
/// refusal -- `permissionDecision` `deny` and a `permissionDecisionReason` -- an
/// `additionalContext`, or both, each of them text.
fn answers(line: &str) -> bool {
    let Ok(serde_json::Value::Object(answer)) = serde_json::from_str(line) else {
        return false;
    };
    if answer.is_empty() {
        return true;
    }
    let Some(serde_json::Value::Object(specific)) = answer.get("hookSpecificOutput") else {
        return false;
    };
    let text = |key: &str| specific.get(key).and_then(serde_json::Value::as_str);
    let refused =
        text("permissionDecision") == Some("deny") && text("permissionDecisionReason").is_some();
    let told = text("additionalContext").is_some();
    // No key but the ones counted, each of its kind.
    let named = 1 + 2 * usize::from(refused) + usize::from(told);
    answer.len() == 1
        && text("hookEventName") == Some(GATED)
        && (refused || told)
        && specific.len() == named
}

/// A call about [`GATED`] refused, as these CLIs read a hook's refusal: one line.
fn refused() -> String {
    let refusal = serde_json::json!({
        "hookSpecificOutput": {
            "hookEventName": GATED,
            "permissionDecision": "deny",
            "permissionDecisionReason": UNANSWERED,
        },
    });
    format!("{refusal}\n")
}

/// What a hook table wrote, as the one line the connection carries a message on: written
/// again compactly where it is JSON, its white space run together where it is not.
fn one_line(said: &[u8]) -> Vec<u8> {
    let said = if said.iter().all(u8::is_ascii_whitespace) {
        b"{}".as_slice()
    } else {
        said
    };
    match serde_json::from_slice::<serde_json::Value>(said) {
        Ok(value) => value.to_string().into_bytes(),
        Err(_) => said
            .split(u8::is_ascii_whitespace)
            .filter(|word| !word.is_empty())
            .collect::<Vec<_>>()
            .join(&b' '),
    }
}

/// Carries one stream into the other as it comes, each piece flushed at once: the protocol is
/// one object a line, and a line held back waits on the next.
fn moved(from: &mut dyn std::io::Read, to: &mut dyn std::io::Write) {
    let mut buffer = vec![0u8; 64 * 1024];
    loop {
        match from.read(&mut buffer) {
            Ok(0) => return,
            Ok(n) => {
                if to
                    .write_all(&buffer[..n])
                    .and_then(|()| to.flush())
                    .is_err()
                {
                    return;
                }
            }
            Err(why) if why.kind() == std::io::ErrorKind::Interrupted => {}
            Err(_) => return,
        }
    }
}

/// `coganchor internal relay [--cli NAME]... [--preload VARIABLE]`: makes the turn's directory,
/// furnished as `--callbacks` furnishes one, binds the socket `s` in it, writes its path and a
/// line feed, and carries each connection to the socket as frames over standard output and
/// input ([`crate::cog::relay::Frame`]) until standard input ends; then takes the directory
/// away and exits 0. 1 where the directory or the socket cannot be made.
pub fn relay(args: &RelayArgs) -> i32 {
    use crate::cog::callbacks::{Asked, Dir, furnished};
    use crate::cog::relay::{Frame, Frames, MOST, Writer, reader, writer};
    use nix::poll::{PollFd, PollFlags, poll};
    use std::collections::HashMap;
    use std::os::fd::AsFd as _;
    use std::sync::atomic::{AtomicBool, Ordering};
    use std::sync::{Arc, Mutex};

    /// How long the accepting thread waits for a connection, in milliseconds, before it looks
    /// again at whether the relay is ending.
    const ACCEPTING: u16 = 200;

    let asked = Asked {
        clis: &args.clis,
        preload: args.preload.as_deref(),
    };
    let made = Dir::made().and_then(|dir| {
        furnished(dir.path(), &asked)?;
        let listening = dir.bound()?;
        listening.set_nonblocking(true)?;
        Ok((dir, listening))
    });
    let (dir, listening) = match made {
        Ok(made) => made,
        Err(why) => {
            eprintln!("coganchor internal relay: {why}");
            return 1;
        }
    };
    let out = Arc::new(Mutex::new(std::io::stdout()));
    let said = |out: &Arc<Mutex<std::io::Stdout>>, bytes: &[u8]| {
        let mut out = out
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        out.write_all(bytes).and_then(|()| out.flush()).is_ok()
    };
    if !said(&out, format!("{}\n", dir.path().display()).as_bytes()) {
        return 1;
    }
    let held: Arc<Mutex<HashMap<u32, Writer>>> = Arc::default();
    // Set once standard input ends: the accepting thread then closes the socket, which has to
    // be closed before the directory is taken away -- a network file system keeps a socket
    // still bound, renamed aside, in it.
    let ending = Arc::new(AtomicBool::new(false));
    let accepting = {
        let (out, held, ending) = (Arc::clone(&out), Arc::clone(&held), Arc::clone(&ending));
        std::thread::spawn(move || {
            let mut id = 0u32;
            while !ending.load(Ordering::SeqCst) {
                // A moment at most between looks at `ending`.
                let mut ready = [PollFd::new(listening.as_fd(), PollFlags::POLLIN)];
                if !matches!(poll(&mut ready, ACCEPTING), Ok(1..)) {
                    continue;
                }
                let Ok((stream, _)) = listening.accept() else {
                    continue;
                };
                let Ok(reading) = stream
                    .set_nonblocking(false)
                    .and_then(|()| stream.try_clone())
                else {
                    continue;
                };
                id += 1;
                held.lock()
                    .unwrap_or_else(std::sync::PoisonError::into_inner)
                    .insert(id, writer(stream));
                if !said(&out, &Frame::Opened(id).encoded()) {
                    return;
                }
                let out = Arc::clone(&out);
                std::thread::spawn(move || reader(id, reading, |frame| said(&out, frame)));
            }
        })
    };
    let mut frames = Frames::default();
    let mut buffer = vec![0u8; MOST];
    let mut stdin = std::io::stdin().lock();
    loop {
        let n = match stdin.read(&mut buffer) {
            Ok(0) | Err(_) => break,
            Ok(n) => n,
        };
        let Ok(taken) = frames.take(&buffer[..n]) else {
            break;
        };
        for frame in taken {
            let mut held = held
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner);
            match frame {
                Frame::Data(id, data) => {
                    if let Some(writes) = held.get(&id) {
                        let _ = writes.send(Some(data));
                    }
                }
                Frame::Ended(id) => {
                    if let Some(writes) = held.remove(&id) {
                        let _ = writes.send(None);
                    }
                }
                Frame::Opened(_) => {}
            }
        }
    }
    ending.store(true, Ordering::SeqCst);
    let _ = accepting.join();
    // Each connection's writing end closed, as its reading end is once the other side has
    // gone: then the directory, which a socket still open would hold on a network file system.
    held.lock()
        .unwrap_or_else(std::sync::PoisonError::into_inner)
        .clear();
    drop(dir);
    0
}

/// `coganchor internal cli --name NAME -- WORD...`: what the flow said the program exits with,
/// or 1 for a turn that cannot be reached or gave no answer.
pub fn cli(args: CliArgs) -> i32 {
    let name = args.name;
    let Some(mut held) = connected("cli") else {
        eprintln!("{name}: the flow serving it has ended");
        return 1;
    };
    let argv: Vec<String> = args
        .words
        .iter()
        .map(|word| word.to_string_lossy().into_owned())
        .collect();
    let asked = serde_json::json!({"name": name, "argv": argv});
    let mut line = String::new();
    let exchanged = held
        .write_all(format!("{asked}\n").as_bytes())
        .and_then(|()| {
            // Said once and done: nothing more comes.
            let _ = held.shutdown(Shutdown::Write);
            BufReader::new(&held).read_line(&mut line)
        });
    let said = exchanged
        .ok()
        .and_then(|_| serde_json::from_str::<serde_json::Value>(&line).ok());
    let answered = said.as_ref().and_then(|said| {
        let code = said.get("code")?.as_i64()?;
        let out = said.get("out")?.as_str()?;
        let err = said.get("err")?.as_str()?;
        Some((code, out, err))
    });
    let Some((code, out, err)) = answered else {
        eprintln!("{name}: the flow serving it gave no answer");
        return 1;
    };
    let _ = std::io::stdout().lock().write_all(out.as_bytes());
    let _ = std::io::stdout().flush();
    let _ = std::io::stderr().lock().write_all(err.as_bytes());
    i32::try_from(code).unwrap_or(1)
}

/// A connection to the turn's callback socket, `kind` said; `None`, having said why on standard
/// error, where there is no turn to reach, it cannot be reached, or another user's listens there.
fn connected(kind: &str) -> Option<UnixStream> {
    let said = match std::env::var_os(VARIABLE).map_or_else(above, Ok) {
        Ok(said) => said,
        Err(why) => {
            eprintln!("coganchor internal {kind}: no turn to call back: {why}");
            return None;
        }
    };
    let said = said.to_string_lossy().into_owned();
    let Some((token, socket)) = endpoint(&said) else {
        eprintln!("coganchor internal {kind}: {VARIABLE} is not <token>:<socket>");
        return None;
    };
    // From inside its directory where the path is too long for an address: safe here, before
    // any thread of this program starts. What listens there has to be this user's.
    let connected = crate::node::attach::connect(std::path::Path::new(socket))
        .and_then(|held| crate::detach::mine(held, std::path::Path::new(socket)));
    let mut held = match connected {
        Ok(held) => held,
        Err(why) => {
            eprintln!("coganchor internal {kind}: {socket}: {why}");
            return None;
        }
    };
    let hello = serde_json::json!({
        "jsonrpc": "2.0",
        "method": HELLO,
        "params": {"token": token, "kind": kind},
    });
    held.write_all(format!("{hello}\n").as_bytes()).ok()?;
    Some(held)
}

/// `<token>:<socket>` split at its first colon; `None` where either is empty.
fn endpoint(said: &str) -> Option<(&str, &str)> {
    said.split_once(':')
        .filter(|(token, socket)| !token.is_empty() && socket.starts_with('/'))
}

/// `HMZ_CALLBACK` of the nearest process above this one that has it: what a program started
/// by a CLI that hands its children an environment of its own choosing finds its turn by.
fn above() -> Result<OsString, String> {
    #[cfg(target_os = "linux")]
    crate::sys::procfs::verify_pid_namespace().map_err(|why| {
        format!("the ancestor search for {VARIABLE} cannot start in this PID namespace: {why}")
    })?;
    let mut pid = std::process::id();
    for _ in 0..64 {
        let Some(ppid) = parent(pid).filter(|&ppid| ppid > 1) else {
            break;
        };
        if let Some(found) = environ_of(ppid).and_then(|env| variable_in(&env)) {
            return Ok(found);
        }
        pid = ppid;
    }
    Err(format!("{VARIABLE} is not set"))
}

/// The value of `HMZ_CALLBACK` in an environment block, `NAME=VALUE` entries each ended by a
/// NUL.
fn variable_in(block: &[u8]) -> Option<OsString> {
    use std::os::unix::ffi::OsStrExt as _;
    let prefix = format!("{VARIABLE}=");
    block
        .split(|byte| *byte == 0)
        .find_map(|entry| entry.strip_prefix(prefix.as_bytes()))
        .map(|value| std::ffi::OsStr::from_bytes(value).to_owned())
}

#[cfg(target_os = "linux")]
fn parent(pid: u32) -> Option<u32> {
    let stat = std::fs::read_to_string(format!("/proc/{pid}/stat")).ok()?;
    // `pid (comm) state ppid ...`, where comm may hold anything but ends at the last `)`.
    let rest = &stat[stat.rfind(')')? + 1..];
    rest.split_whitespace().nth(1)?.parse().ok()
}

#[cfg(target_os = "linux")]
pub(crate) fn environ_of(pid: u32) -> Option<Vec<u8>> {
    std::fs::read(format!("/proc/{pid}/environ")).ok()
}

#[cfg(target_os = "macos")]
fn parent(pid: u32) -> Option<u32> {
    let mut info: libc::proc_bsdinfo = unsafe { std::mem::zeroed() };
    let size = i32::try_from(std::mem::size_of::<libc::proc_bsdinfo>()).ok()?;
    // SAFETY: proc_pidinfo writes at most `size` bytes into `info`.
    let got = unsafe {
        libc::proc_pidinfo(
            i32::try_from(pid).ok()?,
            libc::PROC_PIDTBSDINFO,
            0,
            (&raw mut info).cast(),
            size,
        )
    };
    (got == size).then_some(info.pbi_ppid)
}

#[cfg(target_os = "macos")]
pub(crate) fn environ_of(pid: u32) -> Option<Vec<u8>> {
    let mut name = [
        libc::CTL_KERN,
        libc::KERN_PROCARGS2,
        i32::try_from(pid).ok()?,
    ];
    let mut size: libc::size_t = 0;
    // SAFETY: asked for the size alone first, then into a buffer of that size.
    let got = unsafe {
        libc::sysctl(
            name.as_mut_ptr(),
            3,
            std::ptr::null_mut(),
            &raw mut size,
            std::ptr::null_mut(),
            0,
        )
    };
    if got != 0 || size < 4 {
        return None;
    }
    let mut buffer = vec![0u8; size];
    // SAFETY: as above.
    let got = unsafe {
        libc::sysctl(
            name.as_mut_ptr(),
            3,
            buffer.as_mut_ptr().cast(),
            &raw mut size,
            std::ptr::null_mut(),
            0,
        )
    };
    if got != 0 {
        return None;
    }
    buffer.truncate(size);
    // argc, then the executable's path, padding NULs, argc arguments, and the environment.
    let argc = usize::try_from(i32::from_ne_bytes(buffer.get(..4)?.try_into().ok()?)).ok()?;
    let mut at = 4 + buffer[4..].iter().position(|byte| *byte == 0)?;
    while buffer.get(at) == Some(&0) {
        at += 1;
    }
    for _ in 0..argc {
        at += buffer.get(at..)?.iter().position(|byte| *byte == 0)? + 1;
    }
    Some(buffer[at..].to_vec())
}

#[cfg(not(any(target_os = "linux", target_os = "macos")))]
fn parent(_: u32) -> Option<u32> {
    None
}

#[cfg(not(any(target_os = "linux", target_os = "macos")))]
pub(crate) fn environ_of(_: u32) -> Option<Vec<u8>> {
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_endpoint_is_split_at_its_first_colon() {
        assert_eq!(
            endpoint("ab12:/tmp/x:y.sock"),
            Some(("ab12", "/tmp/x:y.sock"))
        );
        assert_eq!(endpoint(":/tmp/cog.sock"), None);
        assert_eq!(endpoint("ab12:relative"), None);
        assert_eq!(endpoint("ab12"), None);
    }

    #[test]
    fn the_variable_is_found_in_an_environment_block() {
        let block = b"PATH=/bin\0HMZ_CALLBACK=t:/s\0HOME=/h\0";
        assert_eq!(variable_in(block), Some(OsString::from("t:/s")));
        assert_eq!(variable_in(b"PATH=/bin\0"), None);
    }

    #[test]
    fn a_hook_call_is_said_on_one_line() {
        assert_eq!(one_line(b"{\n  \"a\": 1\n}\n"), b"{\"a\":1}");
        assert_eq!(one_line(b"not\n json"), b"not json");
        assert_eq!(one_line(b""), b"{}");
    }

    #[test]
    fn the_parent_of_this_process_is_found() {
        #[cfg(any(target_os = "linux", target_os = "macos"))]
        assert_eq!(
            parent(std::process::id()),
            Some(std::os::unix::process::parent_id())
        );
    }
}
