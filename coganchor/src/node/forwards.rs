//! What an anchor listens for on its own machine: `tunnel.listen` and `tunnel.programs`.
//!
//! The other way round from `tunnel.open`. A program on the anchor's machine connects to a
//! Unix-domain socket the anchor listens on, and each connection it makes is announced to the
//! controller as `tunnel.accepted` and then carried as a tunnel like any other: its bytes go up
//! as `tunnel.data`, what the controller sends comes down as `tunnel.send`. Which is how a
//! program the flow's agent runs on another machine reaches back to a socket of the flow's own.
//!
//! Every socket and every program is in one directory of the anchor's own, made the first time
//! one is asked for, only its user's (`0700`), and taken away with the anchor. Its path is short
//! enough to bind a socket in: under `TMPDIR` where that leaves room, else under `/tmp`.

use std::collections::{BTreeSet, HashMap};
use std::io::{Read as _, Write as _};
use std::net::Shutdown;
use std::os::unix::fs::{OpenOptionsExt as _, PermissionsExt as _};
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::sync::atomic::{AtomicU8, Ordering};

use base64::Engine as _;
use serde_json::{Value, json};

use crate::anchor::Sink;
use crate::node::control::Notify;
use crate::proto::{CHUNK_SIZE, RemoteError, Stream};

/// The longest path a socket may be bound at, `sun_path` less its terminating NUL.
const SOCKET_PATH: usize = 103;

/// The longest name a socket or a program in the directory may have: what keeps every socket
/// path inside [`SOCKET_PATH`] whatever directory was made.
pub const NAME: usize = 32;

/// Whether `name` may be a socket or a program in the directory: one plain component.
pub fn plain(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= NAME
        && name != "."
        && name != ".."
        && !name.contains('/')
        && !name.contains('\0')
}

/// The directory, its sockets and its programs.
#[derive(Default)]
pub struct Forwards {
    dir: Option<PathBuf>,
    /// Each socket listened on, by name: the listen it is, and what stops its accepting.
    listening: HashMap<String, (String, tokio::task::AbortHandle)>,
    /// The programs written there.
    programs: BTreeSet<String>,
}

impl Forwards {
    /// The directory, made the first time it is asked for.
    pub fn dir(&mut self) -> std::io::Result<PathBuf> {
        if let Some(dir) = &self.dir {
            return Ok(dir.clone());
        }
        let made = made()?;
        self.dir = Some(made.clone());
        Ok(made)
    }

    /// Whether `name` is a socket or a program already.
    pub fn taken(&self, name: &str) -> bool {
        self.listening.contains_key(name) || self.programs.contains(name)
    }

    /// Whether `name` is a socket listened on.
    pub fn listening(&self, name: &str) -> bool {
        self.listening.contains_key(name)
    }

    /// Notes a socket listened on.
    pub fn listened(&mut self, name: String, listen: String, accepting: tokio::task::AbortHandle) {
        self.listening.insert(name, (listen, accepting));
    }

    /// Writes `programs` (`name -> argv`), each a script that runs its argv with the words it
    /// was run with after it, and takes away every program written before that is not among
    /// them. Each is written whole and moved into place, so that one being run as it is
    /// written again runs the old or the new, never half of either.
    pub fn stock(&mut self, programs: &[(String, Vec<String>)]) -> std::io::Result<PathBuf> {
        let dir = self.dir()?;
        let named: BTreeSet<String> = programs.iter().map(|(name, _)| name.clone()).collect();
        for old in self.programs.difference(&named) {
            let _ = std::fs::remove_file(dir.join(old));
        }
        // Each kept until it is written again, so that one a failure leaves behind is still
        // taken away by a later call.
        self.programs.retain(|one| named.contains(one));
        for (name, argv) in programs {
            let words: Vec<String> = argv.iter().map(|word| quoted(word)).collect();
            let script = format!("#!/bin/sh\nexec {} \"$@\"\n", words.join(" "));
            let staged = dir.join(format!(".{name}.tmp"));
            let _ = std::fs::remove_file(&staged);
            let mut file = std::fs::OpenOptions::new()
                .write(true)
                .create_new(true)
                .mode(0o700)
                .open(&staged)?;
            file.write_all(script.as_bytes())?;
            drop(file);
            std::fs::rename(&staged, dir.join(name))?;
            self.programs.insert(name.clone());
        }
        Ok(dir)
    }

    /// Stops every socket's accepting, and takes the directory away.
    pub fn end(&mut self) {
        for (_, (_, accepting)) in self.listening.drain() {
            accepting.abort();
        }
        self.programs.clear();
        if let Some(dir) = self.dir.take() {
            let _ = std::fs::remove_dir_all(dir);
        }
    }
}

impl Drop for Forwards {
    fn drop(&mut self) {
        self.end();
    }
}

/// A word as `sh` reads it back: single-quoted, each `'` closed, escaped and reopened.
fn quoted(word: &str) -> String {
    format!("'{}'", word.replace('\'', r"'\''"))
}

/// A new directory of this user's alone, short enough to bind a socket of [`NAME`] in.
fn made() -> std::io::Result<PathBuf> {
    let template = "hmz.XXXXXXXX";
    let room = |base: &Path| base.as_os_str().len() + 1 + template.len() + 1 + NAME <= SOCKET_PATH;
    let base = std::env::var_os("TMPDIR")
        .filter(|tmp| !tmp.is_empty())
        .map(PathBuf::from)
        .filter(|tmp| tmp.is_absolute() && room(tmp))
        .unwrap_or_else(|| PathBuf::from("/tmp"));
    let dir = nix::unistd::mkdtemp(&base.join(template)).map_err(std::io::Error::from)?;
    std::fs::set_permissions(&dir, std::fs::Permissions::from_mode(0o700))?;
    Ok(dir)
}

/// A connection made to a socket listened on, as a tunnel: its reading half carried up as
/// `tunnel.data`, its writing half fed by the returned sink. `over` is called once both halves
/// have ended -- the program's side having sent its last byte and the controller its `eof` --
/// so that a program which says everything and then waits for its answer gets it.
pub fn carried(
    name: String,
    stream: UnixStream,
    notify: Notify,
    over: Arc<dyn Fn() + Send + Sync>,
) -> Result<Box<dyn Sink>, RemoteError> {
    let reading = stream
        .try_clone()
        .map_err(|e| RemoteError::from_io(&e, None))?;
    let ended = Arc::new(Ended {
        halves: AtomicU8::new(0),
        over,
    });
    let up = Arc::clone(&ended);
    std::thread::Builder::new()
        .name(format!("listened-{name}"))
        .spawn(move || {
            let mut reading = reading;
            let mut buffer = vec![0u8; CHUNK_SIZE];
            loop {
                match reading.read(&mut buffer) {
                    Ok(0) => break,
                    Ok(n) => notify(
                        "tunnel.data",
                        json!({"tunnel": name, "data": b64(&buffer[..n])}),
                    ),
                    Err(error) if error.kind() == std::io::ErrorKind::Interrupted => {}
                    Err(_) => break,
                }
            }
            notify(
                "tunnel.data",
                json!({"tunnel": name, "data": "", "eof": true}),
            );
            up.one();
        })
        .map_err(|e| RemoteError::from_io(&e, None))?;
    Ok(Box::new(Listened {
        stream,
        ended,
        written: false,
    }))
}

fn b64(data: &[u8]) -> String {
    base64::engine::general_purpose::STANDARD.encode(data)
}

/// How many halves of a connection have ended, and what to do once both have.
struct Ended {
    halves: AtomicU8,
    over: Arc<dyn Fn() + Send + Sync>,
}

impl Ended {
    fn one(&self) {
        if self.halves.fetch_add(1, Ordering::SeqCst) == 1 {
            (self.over)();
        }
    }
}

/// The writing half of a connection made to a socket listened on.
struct Listened {
    stream: UnixStream,
    ended: Arc<Ended>,
    written: bool,
}

impl Sink for Listened {
    fn feed(&mut self, _stream: Stream, body: &[u8]) -> Result<(), RemoteError> {
        (&self.stream)
            .write_all(body)
            .map_err(|e| RemoteError::from_io(&e, None))
    }

    fn end(&mut self, _stream: Stream) -> Result<(), RemoteError> {
        let _ = self.stream.shutdown(Shutdown::Write);
        if !std::mem::replace(&mut self.written, true) {
            self.ended.one();
        }
        Ok(())
    }

    fn shutdown(&mut self) {
        let _ = self.stream.shutdown(Shutdown::Both);
    }
}

/// What `tunnel.listen` answers beside the listen: the socket, its directory and the
/// `coganchor` that is serving it, which a program reaching the socket may run.
pub fn answer(listen: &str, path: &Path, dir: &Path) -> Value {
    let exe = std::env::current_exe()
        .map(|exe| exe.to_string_lossy().into_owned())
        .unwrap_or_default();
    json!({
        "listen": listen,
        "path": path.to_string_lossy(),
        "dir": dir.to_string_lossy(),
        "exe": exe,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_plain_name_is_one_component_of_a_bounded_length() {
        assert!(plain("tools.sock"));
        assert!(plain(".cli.sock"));
        for refused in ["", ".", "..", "a/b", "a\0b", &"x".repeat(NAME + 1)] {
            assert!(!plain(refused), "{refused:?}");
        }
    }

    #[test]
    fn programs_are_scripts_running_their_argv_and_are_replaced_whole() {
        let mut forwards = Forwards::default();
        let dir = forwards
            .stock(&[("one".into(), vec!["/bin/echo".into(), "it's".into()])])
            .unwrap();
        let script = std::fs::read_to_string(dir.join("one")).unwrap();
        assert_eq!(script, "#!/bin/sh\nexec '/bin/echo' 'it'\\''s' \"$@\"\n");
        let mode = std::fs::metadata(dir.join("one"))
            .unwrap()
            .permissions()
            .mode();
        assert_eq!(mode & 0o777, 0o700);
        let ran = std::process::Command::new(dir.join("one"))
            .arg("there")
            .output()
            .unwrap();
        assert_eq!(ran.stdout, b"it's there\n");
        forwards
            .stock(&[("two".into(), vec!["/bin/true".into()])])
            .unwrap();
        assert!(!dir.join("one").exists());
        assert!(dir.join("two").exists());
        assert!(forwards.taken("two") && !forwards.taken("one"));
        let mode = std::fs::metadata(&dir).unwrap().permissions().mode();
        assert_eq!(mode & 0o777, 0o700);
        forwards.end();
        assert!(!dir.exists());
    }
}
