//! Standalone built-in env-driver executable (`hmz-envdriver-builtin`).
//!
//! Usage:
//! - `hmz-envdriver-builtin <driver-id>` (stdio NDJSON JSON-RPC 2.0 server)
//! - `hmz-envdriver-builtin <driver-id> exec <handle> -- <argv...>` (passthrough exec)

use std::env;

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    if args.is_empty() {
        eprintln!("Usage: hmz-envdriver-builtin <driver-id> [exec <handle> -- <argv...>]");
        std::process::exit(2);
    }
    let driver = &args[0];
    if !hmz_envdrivers::is_valid_driver(driver) {
        eprintln!("Unknown built-in env driver `{driver}`");
        std::process::exit(2);
    }

    if args.get(1).map(String::as_str) == Some("exec") {
        let handle = args.get(2).map(String::as_str).unwrap_or("");
        let sep_pos = args.iter().position(|a| a == "--");
        let cmd_argv: &[String] = match sep_pos {
            Some(pos) => &args[pos + 1..],
            None => args.get(3..).unwrap_or(&[]),
        };
        let code = hmz_envdrivers::run_exec_passthrough(driver, handle, cmd_argv);
        std::process::exit(code);
    }

    if let Err(err) = hmz_envdrivers::serve_stdio(driver) {
        eprintln!("hmz-envdriver-builtin ({driver}): {err}");
        std::process::exit(1);
    }
}
