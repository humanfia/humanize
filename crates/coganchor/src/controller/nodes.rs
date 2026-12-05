//! Anchors on targets: `targets.check`, `anchors.open`, `anchors.close`.
//!
//! An anchor is started on its target down the target's road, the binary shipped there
//! first, and served over the pipe it was started with ([`proxy::Anchor`]); a `tcp://` target
//! is an anchor already listening there, serving its own exports. It belongs to the session
//! that opened it and ends with it.

use std::sync::Arc;

use serde_json::{Map, Value};

use super::proxy::Anchor;
use super::server::{Fault, Params, Session, blocking, locked};
use crate::transport::Target;

/// What an anchor started only to be asked what it is serves where it is given nothing: it
/// serves at least one export.
const ROOT: &str = "/";

/// `targets.check {target, exports?, token?}` -> `{hostname, platform, pid, exports, fence}`.
pub async fn check(p: &Params) -> Result<Value, Fault> {
    p.only(&["target", "exports", "token"])?;
    let target = parsed(p)?;
    let token = token(p, &target)?;
    let mut exports = exports(p)?;
    if exports.is_empty() && target.scheme != "tcp" {
        exports.push(ROOT.to_owned());
    }
    blocking(move || {
        let anchor = Anchor::open(&target, &exports, token.as_deref())?;
        let hello = anchor.hello().clone();
        anchor.close();
        let mut said = Map::new();
        for key in ["hostname", "platform", "pid", "exports", "fence"] {
            said.insert(key.into(), hello.get(key).cloned().unwrap_or(Value::Null));
        }
        Ok(Value::Object(said))
    })
    .await
}

/// `anchors.open {target, exports, token?}` -> `{anchor}`.
pub async fn open(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&["target", "exports", "token"])?;
    let target = parsed(p)?;
    let token = token(p, &target)?;
    if p.get("exports").is_none() {
        return Err(Fault::params("anchors.open needs exports."));
    }
    let exports = exports(p)?;
    match (target.scheme.as_str(), exports.is_empty()) {
        ("tcp", false) => {
            return Err(Fault::refused(
                "An anchor listening at a tcp:// target serves its own exports: give [].",
            ));
        }
        (scheme, true) if scheme != "tcp" => {
            return Err(Fault::refused("anchors.open needs an export."));
        }
        _ => {}
    }
    let anchor = blocking(move || Anchor::open(&target, &exports, token.as_deref())).await?;
    let named = session.controller.next("anchor");
    locked(&session.anchors).insert(named.clone(), Arc::new(anchor));
    if session.is_closed() {
        // The session ended while the anchor was being started: so does the anchor.
        if let Some(anchor) = locked(&session.anchors).remove(&named) {
            std::thread::spawn(move || anchor.close());
        }
    }
    Ok(serde_json::json!({"anchor": named}))
}

/// `anchors.close {anchor}`: the handle, its commands and tunnels, and the anchor.
pub async fn close(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&["anchor"])?;
    let named = p.text("anchor")?;
    let anchor = locked(&session.anchors)
        .remove(&named)
        .ok_or_else(|| Fault::missing(format!("There is no anchor {named}.")))?;
    locked(&session.execs).retain(|_, flow| flow.anchor != named);
    locked(&session.tunnels).retain(|_, flow| flow.anchor != named);
    locked(&session.pending).retain(|(anchor, _), _| *anchor != named);
    blocking(move || {
        anchor.close();
        Ok(Value::Object(Map::new()))
    })
    .await
}

fn parsed(p: &Params) -> Result<Target, Fault> {
    Target::parse(&p.text("target")?).map_err(Fault::refused)
}

/// `token`, which a `tcp://` target needs.
fn token(p: &Params, target: &Target) -> Result<Option<String>, Fault> {
    let token = p.opt_text("token")?;
    if target.scheme == "tcp" && token.is_none() {
        return Err(Fault::params(format!(
            "{} needs token for a tcp:// target.",
            p.method
        )));
    }
    Ok(token)
}

/// `exports`, each `{virtual, real}`, as the anchor's `--export`s; none where absent.
fn exports(p: &Params) -> Result<Vec<String>, Fault> {
    let wrong = || {
        Fault::params(format!(
            "{} takes exports as an array of {{virtual, real}}.",
            p.method
        ))
    };
    let Some(items) = p.get("exports") else {
        return Ok(Vec::new());
    };
    let mut said = Vec::new();
    for item in items.as_array().ok_or_else(wrong)? {
        let export = item.as_object().ok_or_else(wrong)?;
        let virtual_path = export
            .get("virtual")
            .and_then(Value::as_str)
            .ok_or_else(wrong)?;
        let real = export
            .get("real")
            .and_then(Value::as_str)
            .ok_or_else(wrong)?;
        said.push(format!("{virtual_path}:{real}"));
    }
    Ok(said)
}
