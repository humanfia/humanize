//! Standalone built-in harness-driver executable (`hmz-harnessdriver-builtin`).
//!
//! Usage: `hmz-harnessdriver-builtin <driver-id>` (bidirectional stdio NDJSON JSON-RPC 2.0 server)

use std::env;

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    if args.is_empty() {
        eprintln!("Usage: hmz-harnessdriver-builtin <driver-id>");
        std::process::exit(2);
    }
    let driver = &args[0];
    if !hmz_harnessdrivers::is_valid_driver(driver) {
        eprintln!("Unknown built-in harness driver `{driver}`");
        std::process::exit(2);
    }
    if let Err(err) = hmz_harnessdrivers::serve_stdio(driver) {
        eprintln!("hmz-harnessdriver-builtin ({driver}): {err}");
        std::process::exit(1);
    }
}
