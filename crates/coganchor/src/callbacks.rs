//! `coganchor internal tools` and `coganchor internal cli`: a flow's callbacks, reached from
//! wherever its agent runs.
//!
//! The same two programs as `hmz internal tools` and `hmz internal cli`, speaking the same
//! two protocols to the same sockets, for a machine that has `coganchor` and no Humanize: one
//! an agent's CLI runs on, the flow's sockets carried there by its anchor (`tunnel.listen`).
//!
//! `tools` relays the CLI's tool protocol, one JSON object a line, between its standard input
//! and output and the socket. `cli` is one run of a command line: it sends
//! `{"name": NAME, "argv": [WORD, ...]}` and a line feed, shuts its writing half, and reads one
//! line back, `{"code": N, "out": TEXT, "err": TEXT}`, which it prints and exits with.

use std::io::{BufRead as _, BufReader, Write as _};
use std::net::Shutdown;
use std::os::unix::net::UnixStream;

use crate::cli::{CliArgs, ToolsArgs};

/// `coganchor internal tools --at SOCKET`: 0 once either end has gone, 1 for a socket that is
/// not there -- a flow that has ended, which the CLI reads as tools that are not available.
pub fn tools(args: ToolsArgs) -> i32 {
    let held = match UnixStream::connect(&args.at) {
        Ok(held) => held,
        Err(why) => {
            eprintln!("coganchor internal tools: {}: {why}", args.at.display());
            return 1;
        }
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

/// `coganchor internal cli --at SOCKET --name NAME -- WORD...`: what the flow said the program
/// exits with, or 1 for a flow that is no longer there or gave no answer.
pub fn cli(args: CliArgs) -> i32 {
    let name = args.name;
    let mut held = match UnixStream::connect(&args.at) {
        Ok(held) => held,
        Err(why) => {
            eprintln!("{name}: the flow serving it has ended ({why})");
            return 1;
        }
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
            // Said once and done: the flow reads one line, and needs to know nothing more comes.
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

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Read as _;
    use std::os::unix::net::UnixListener;
    use std::path::PathBuf;

    #[test]
    fn a_run_is_one_line_asked_and_one_line_answered() {
        let dir = tempfile::tempdir().unwrap();
        let at = dir.path().join("cli.sock");
        let listener = UnixListener::bind(&at).unwrap();
        let serving = std::thread::spawn(move || {
            let (held, _) = listener.accept().unwrap();
            let mut asked = String::new();
            BufReader::new(&held).read_line(&mut asked).unwrap();
            let mut rest = Vec::new();
            (&held).read_to_end(&mut rest).unwrap();
            (&held)
                .write_all(b"{\"code\": 3, \"out\": \"\", \"err\": \"\"}\n")
                .unwrap();
            (asked, rest)
        });
        let code = cli(CliArgs {
            at: at.clone(),
            name: "tix".into(),
            words: vec!["go".into(), "--help".into()],
        });
        let (asked, rest) = serving.join().unwrap();
        assert_eq!(code, 3);
        assert_eq!(asked, "{\"name\":\"tix\",\"argv\":[\"go\",\"--help\"]}\n");
        assert!(rest.is_empty());
    }

    #[test]
    fn a_flow_that_has_gone_is_a_run_that_failed() {
        let gone = CliArgs {
            at: PathBuf::from("/nonexistent/cli.sock"),
            name: "tix".into(),
            words: Vec::new(),
        };
        assert_eq!(cli(gone), 1);
        let gone = ToolsArgs {
            at: PathBuf::from("/nonexistent/tools.sock"),
        };
        assert_eq!(tools(gone), 1);
    }
}
