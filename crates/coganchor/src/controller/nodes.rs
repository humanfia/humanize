//! Anchors on targets: `targets.check`, `anchors.open`, `anchors.close`, and starting the nodes
//! the controller runs.
//!
//! An anchor is `coganchor anchor --control stdio` started on its target down the target's
//! road, the binary shipped there first ([`ship::command`]); a `tcp://` target is an anchor
//! already listening there, serving its own exports, reached inside TLS-PSK under its secret.
//! An anchor a session opened belongs to it and ends with it.

use std::ffi::OsString;
use std::sync::Arc;

use serde_json::{Map, Value, json};

use super::link::{Node, Reach};
use super::proxy::Anchor;
use super::server::{Fault, Params, Session, blocking, locked};
use crate::transport::{Road, Target, ship};

/// The command line running `coganchor <args>` on `target`, shipped there first.
pub async fn line(target: &Target, args: Vec<OsString>) -> Result<Vec<OsString>, Fault> {
    let mut words: Vec<OsString> = Vec::new();
    if !crate::transport::road::shared() {
        words.push("--no-ssh-reuse".into());
    }
    words.extend(args);
    let target = target.clone();
    blocking(move || {
        ship::command(&Road::to(&target), &words).map_err(|e| {
            Fault::unreachable(format!(
                "{} cannot be reached from here: cannot put coganchor there: {e}",
                target.describe()
            ))
        })
    })
    .await
}

/// Starts an anchor on `target` serving `exports` (`[{virtual, real}]`), or reaches the one
/// listening at a `tcp://` target with the secret `token`, and configures it.
pub async fn start_anchor(
    target: &Target,
    exports: Vec<Value>,
    token: Option<String>,
    ice_servers: &[String],
) -> Result<Arc<Node>, Fault> {
    let spelled = target.describe();
    let local = target.scheme == "local";
    let reach = if target.scheme == "tcp" {
        Reach::Dialled {
            host: target.host.clone(),
            port: target.port.unwrap_or(0),
            secret: token.unwrap_or_default(),
        }
    } else {
        let args = ["anchor", "--control", "stdio"]
            .map(OsString::from)
            .to_vec();
        Reach::Started {
            argv: line(target, args).await?,
            cwd: None,
            env: None,
        }
    };
    let node = Node::open(spelled, local, reach).await?;
    let mut configure = Map::new();
    configure.insert("ice_servers".into(), json!(ice_servers));
    if target.scheme != "tcp" && !exports.is_empty() {
        configure.insert("exports".into(), Value::Array(exports));
    }
    node.configure(Some("anchor"), configure).await?;
    Ok(node)
}

/// `targets.check {target, exports?, token?}` -> `{hostname, platform, pid, exports, fence}`.
pub async fn check(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&["target", "exports", "token"])?;
    let target = parsed(p)?;
    let token = token(p, &target)?;
    let exports = exports(p)?;
    let ice = session.controller.ice_servers().to_vec();
    let node = start_anchor(&target, exports, token, &ice).await?;
    // Asked again now that it serves the exports: the first hello answered before it did.
    let hello = node
        .call(
            "node.hello",
            json!({"protocol": crate::node::control::PROTOCOL}),
        )
        .await;
    node.end();
    let hello = hello?;
    let mut said = Map::new();
    for key in ["hostname", "platform", "pid", "exports", "fence"] {
        said.insert(key.into(), hello.get(key).cloned().unwrap_or(Value::Null));
    }
    Ok(Value::Object(said))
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
    if target.scheme == "tcp" && !exports.is_empty() {
        return Err(Fault::refused(
            "An anchor listening at a tcp:// target serves its own exports: give [].",
        ));
    }
    let ice = session.controller.ice_servers().to_vec();
    let node = start_anchor(&target, exports, token, &ice).await?;
    let named = session.controller.next("anchor");
    locked(&session.anchors).insert(named.clone(), Arc::new(Anchor { node }));
    if session.is_closed() {
        // The session ended while the anchor was being started: so does the anchor.
        if let Some(anchor) = locked(&session.anchors).remove(&named) {
            anchor.node.end();
        }
    }
    Ok(json!({"anchor": named}))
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
    anchor.node.end();
    Ok(Value::Object(Map::new()))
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

/// `exports`, each `{virtual, real}`; none where absent.
fn exports(p: &Params) -> Result<Vec<Value>, Fault> {
    let wrong = || {
        Fault::params(format!(
            "{} takes exports as an array of {{virtual, real}}.",
            p.method
        ))
    };
    let Some(items) = p.get("exports") else {
        return Ok(Vec::new());
    };
    let items = items.as_array().ok_or_else(wrong)?;
    for item in items {
        let export = item.as_object().ok_or_else(wrong)?;
        let texts = ["virtual", "real"]
            .iter()
            .all(|key| export.get(*key).is_some_and(Value::is_string));
        if !texts || export.len() != 2 {
            return Err(wrong());
        }
    }
    Ok(items.clone())
}
