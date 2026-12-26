//! One connection to the daemon, which can be left unread.

use std::io::{BufRead, BufReader, Write};
use std::os::unix::net::UnixStream;
use std::path::Path;
use std::sync::mpsc::{Receiver, RecvTimeoutError, channel};
use std::sync::{Arc, Condvar, Mutex};
use std::time::{Duration, Instant};

use serde_json::{Value, json};

/// Whether a connection is left unread for now.
#[derive(Default)]
struct Valve(Mutex<bool>, Condvar);

/// The other end has closed it.
#[derive(Debug)]
pub struct Closed;

pub struct Wire {
    writer: UnixStream,
    said: Receiver<Value>,
    valve: Arc<Valve>,
    count: u64,
}

impl Wire {
    /// One to whoever listens there, waited for where nobody does yet.
    pub fn new(at: &Path) -> Self {
        let until = Instant::now() + Duration::from_secs(60);
        let writer = loop {
            match UnixStream::connect(at) {
                Ok(writer) => break writer,
                Err(why) => assert!(Instant::now() < until, "nobody listens: {why}"),
            }
            std::thread::sleep(Duration::from_millis(5));
        };
        let from = BufReader::new(writer.try_clone().unwrap());
        let (tells, said) = channel();
        let valve = Arc::<Valve>::default();
        let held = valve.clone();
        std::thread::spawn(move || {
            for line in from.lines() {
                drop(held.1.wait_while(held.0.lock().unwrap(), |shut| *shut));
                // The last may be cut short, where this closed it.
                let said = line.ok().map(|line| serde_json::from_str(&line));
                let Some(Ok(said)) = said else { return };
                if tells.send(said).is_err() {
                    return;
                }
            }
        });
        Self {
            writer,
            said,
            valve,
            count: 0,
        }
    }

    /// Sends a call, and answers its id. One on a connection that has closed is never answered.
    pub fn sends(&mut self, method: &str, params: &Value) -> u64 {
        self.count += 1;
        let call = json!({
            "jsonrpc": "2.0", "id": self.count, "method": method, "params": params,
        });
        let _ = self.writer.write_all(format!("{call}\n").as_bytes());
        self.count
    }

    /// The next message, or None where none comes in time.
    pub fn next(&self, within: Duration) -> Result<Option<Value>, Closed> {
        match self.said.recv_timeout(within) {
            Ok(said) => Ok(Some(said)),
            Err(RecvTimeoutError::Timeout) => Ok(None),
            Err(RecvTimeoutError::Disconnected) => Err(Closed),
        }
    }

    /// Reads no more, or goes on reading.
    pub fn shuts(&self, shut: bool) {
        *self.valve.0.lock().unwrap() = shut;
        self.valve.1.notify_all();
    }
}

impl Drop for Wire {
    fn drop(&mut self) {
        let _ = self.writer.shutdown(std::net::Shutdown::Both);
        self.shuts(false);
    }
}
