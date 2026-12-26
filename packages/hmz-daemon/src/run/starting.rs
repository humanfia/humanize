//! `epic.start`: an epic checked here, where a client is told of all that is wrong with it at
//! once, and then started by its host.

use std::path::Path;

use hmz_wire::harness::Strictness;
use semver::Version;
use serde_json::{Map, Value, json};

use super::admission::{Grounds, check};
use super::remembering::{Setup, remembers};
use super::setting::Settings;
use super::specs::parse_envs;
use super::{budget, drivers::Machines, parts};
use crate::api::Ask;
use crate::rpc::{RpcError, RpcResult};
use crate::session::lock;

/// From which protocol on a runner says what each start it takes is called.
const NAMING: (u64, u64) = (4, 5);
/// From which on one holds finite cost limits strictly.
const STRICTNESS: (u64, u64) = (4, 13);

/// Refuses a runner that cannot carry a start out as this daemon says it will. One that says no
/// protocol is this process's own.
pub fn speaks(protocol: &str, strict: Strictness) -> Result<(), RpcError> {
    if protocol.is_empty() {
        return Ok(());
    }
    let read = Version::parse(protocol)
        .ok()
        .map(|one| (one.major, one.minor));
    let cannot = match read {
        Some(read) if read >= STRICTNESS => return Ok(()),
        Some(read) if read >= NAMING && strict == Strictness::Off => return Ok(()),
        Some(read) if read >= NAMING => "hold strict cost caps",
        _ => "say what a start is called",
    };
    Err(RpcError::conflict(format!(
        "This host's runner speaks protocol {protocol}, which cannot {cannot}: stop the host, and \
         start the epic again."
    )))
}

/// Checks an epic to start before its host is asked to, and what is to be remembered of it. One
/// naming no flow is left to the host to refuse, and one of a flow fetched from another machine
/// to it to check.
pub async fn checks(
    grounds: &Grounds,
    workspace: &Path,
    said: &Map<String, Value>,
) -> Result<Option<Setup>, RpcError> {
    match said.get("flow_env") {
        None | Some(Value::Null) => {}
        Some(Value::String(at)) if at.is_empty() => {}
        Some(Value::String(at)) => {
            let settings = Settings::read(&grounds.places);
            let given = [format!("flow_env={at}")];
            parse_envs(&given, &*grounds.drivers, &Machines::of(&settings.held))
                .map_err(RpcError::bad_request)?;
        }
        Some(_) => return Err(RpcError::bad_request("flow_env must be a string.")),
    }
    let flow = said.get("flow").and_then(Value::as_str).unwrap_or("");
    if flow.is_empty() {
        return Ok(None);
    }
    let conflict = |mut why: RpcError| {
        if (400..500).contains(&why.code) {
            why.code = 409;
        }
        why
    };
    if !flow.starts_with("git+") {
        check(grounds, workspace, said).await.map_err(conflict)?;
    }
    if said.get("remember") != Some(&Value::Bool(true)) {
        return Ok(None);
    }
    let setup = remembers(grounds, workspace, said).await;
    setup.map(Some).map_err(conflict)
}

pub async fn start(ask: Ask) -> RpcResult {
    let sub = ask.session.subscription(ask.text("sub"))?;
    let hosted = &sub.hosted;
    if hosted.slot.starts_with("chat:") {
        // Before the flow is looked for: a chat host starts no flow of any name.
        return Err(RpcError::conflict("a chat is started with chat.start"));
    }
    let mut said = ask.but(&["sub", "idem", "attempt"]);
    // What the start is called is the one its frontend attached with, and once.
    let attempt = std::mem::take(&mut *lock(&sub.attempt));
    let workspace = Path::new(&hosted.workspace);
    let places = &ask.app.places;
    let _handing = if attempt.is_empty() {
        None
    } else {
        Some(ask.app.hosts.handing(&hosted.workspace, &attempt, &sub)?)
    };
    if !hosted.older {
        let budget = said.get("budget").and_then(Value::as_object);
        let asked = budget.and_then(|said| budget::read(said).ok());
        let strict = Settings::read(places).strict(&asked.unwrap_or_default());
        // Where that cannot be known, a runner that could not hold one strictly takes no start.
        let level = strict.map_or(Strictness::Exact, |one| one.level);
        let protocol = hosted.said.get("protocol").and_then(Value::as_str);
        speaks(protocol.unwrap_or(""), level)?;
    }
    let grounds = parts::checking(&ask.app, workspace);
    let setup = checks(&grounds, workspace, &said).await?;
    // One of an earlier release is refused every start alike, once the start is checked.
    hosted.starts()?;
    said.insert("do".into(), json!("start"));
    if !attempt.is_empty() {
        said.insert("attempt".into(), json!(attempt));
    }
    let mut answer = hosted.ask(sub.client(), said).await?;
    if let Some(setup) = setup {
        setup.write(places, workspace).map_err(|why| {
            let run = &answer["run"];
            let said = format!("Epic {run} started, and is not remembered: {}", why.message);
            RpcError::new(why.code, said)
        })?;
    }
    answer["slot"] = json!(hosted.slot);
    answer["workspace"] = json!(hosted.workspace);
    Ok(answer)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// REQ-DAEMON-005: a runner of an older protocol starts nothing it could not carry out.
    #[test]
    fn a_runner_that_cannot_carry_a_start_out_is_refused_it() {
        let why = |protocol: &str, strict| speaks(protocol, strict).err().map(|one| one.message);
        let (off, exact) = (Strictness::Off, Strictness::Exact);
        for (protocol, strict) in [
            ("", exact),
            ("4.5.0", off),
            ("4.13.0", exact),
            ("5.0.0", exact),
        ] {
            assert_eq!(why(protocol, strict), None, "{protocol}");
        }
        for protocol in ["4.4.9", "3.99.0", "4", "x"] {
            let said = format!(
                "This host's runner speaks protocol {protocol}, which cannot say what a start is \
                 called: stop the host, and start the epic again."
            );
            assert_eq!(why(protocol, exact), Some(said));
        }
        let said = "This host's runner speaks protocol 4.12.3, which cannot hold strict cost caps: \
                    stop the host, and start the epic again.";
        assert_eq!(why("4.12.3", exact).as_deref(), Some(said));
    }
}
