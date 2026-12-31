//! What `hmz-daemon` does beside being the daemon: says whether one runs, stops it, keeps it and its
//! connectors running, has that done at every login, and brings what drivers and flows run on (hmz-daemon(1)).

mod connector;
mod control;
mod fetch;
mod plist;
mod service;
mod serving;

use std::io::Write;

use serde_json::{Value, json};

pub use control::{status, stop};
pub use fetch::fetch;
pub use service::{Doing, service};
pub use serving::serve;

/// What a command did, as a person and as a program reads it, and the status to end with.
#[derive(Debug)]
pub struct Told {
    pub text: String,
    pub json: Value,
    pub status: u8,
}

/// Why a command did not do it, with the number a program knows that by: the daemon's own where it
/// refused, and 0 where there is none.
#[derive(Debug)]
pub struct Refused {
    pub status: u8,
    pub code: i64,
    pub message: String,
}

impl Refused {
    fn new(status: u8, code: i64, message: impl Into<String>) -> Self {
        Self {
            status,
            code,
            message: message.into(),
        }
    }

    /// One nobody has a number for.
    fn failed(why: impl std::fmt::Display) -> Self {
        Self::new(1, 0, format!("{why:#}"))
    }
}

/// Writes down what a command did, or why not, and gives the status to end with.
pub fn tells(command: &str, said: Result<Told, Refused>, as_json: bool) -> u8 {
    let (said, status) = match said {
        Ok(told) if as_json => (told.json.to_string(), told.status),
        Ok(told) => (told.text, told.status),
        Err(why) if as_json => {
            let error = json!({"error": {"code": why.code, "message": why.message}});
            (error.to_string(), why.status)
        }
        Err(why) => {
            complains(command, &why.message);
            return why.status;
        }
    };
    writes(&said);
    status
}

/// Writes lines to standard output, which may be read by nobody any more.
fn writes(said: &str) {
    let mut to = std::io::stdout().lock();
    let _ = writeln!(to, "{said}").and_then(|()| to.flush());
}

/// Says something on standard error, by the name of the command that says it.
fn complains(command: &str, said: &str) {
    let _ = writeln!(std::io::stderr(), "hmz-daemon {command}: {said}");
}
