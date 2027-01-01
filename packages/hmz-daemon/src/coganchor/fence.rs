//! What a program run on another machine may reach there.

use std::sync::Arc;

use serde_json::{Value, json};

use super::anchor::given;
use crate::seam::Failure;
use crate::seam::reach::ControllerSession;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Access {
    None,
    Read,
    Write,
}

/// A fence as rules, which the machine it is put up on draws on its own paths.
///
/// Each rule's path begins at `/`, at `~`, the home there, or at `.`, the working directory. A
/// path has the access of the last rule that holds it, and none where no rule does.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Fence {
    pub rules: Vec<(String, Access)>,
    /// Whether every host may be reached; those named are, either way.
    pub online: bool,
    pub hosts: Vec<String>,
}

impl Fence {
    /// As `exec.start`, `targets.check` and `flows.start` take it.
    pub fn told(&self) -> Value {
        let rule = |(path, access): &(String, Access)| {
            let access = match access {
                Access::None => "none",
                Access::Read => "read",
                Access::Write => "write",
            };
            json!([path, access])
        };
        let rules: Vec<_> = self.rules.iter().map(rule).collect();
        json!({ "rules": rules, "online": self.online, "hosts": self.hosts })
    }
}

/// What may be chosen to put up a fence.
pub const BACKENDS: [&str; 2] = ["landlock", "bwrap"];

/// What the settings have put fences up on this machine: one of [`BACKENDS`], or `auto`.
pub fn chosen(settings: &Value) -> &str {
    match settings["sandbox"]["backend"].as_str() {
        Some(said) if BACKENDS.contains(&said) => said,
        _ => "auto",
    }
}

/// What fences this machine can hold, and whether it can hold this policy, a `Fence` of the
/// controller's: the answer of `fence.able`, whose `unheld` says why it cannot. Asked of a CLI
/// that is `supervised` where the work is another machine's, whom Landlock alone holds here.
pub async fn able(
    session: &Arc<dyn ControllerSession>,
    policy: Option<Value>,
    sandbox: &str,
    supervised: bool,
) -> Result<Value, Failure> {
    let mut params = json!({ "sandbox": sandbox });
    given(&mut params, "supervised", supervised.then(|| true.into()));
    given(&mut params, "policy", policy);
    session.call("fence.able", params).await
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_setting_that_names_no_backend_is_automatic() {
        let said = |backend: Value| json!({ "sandbox": { "backend": backend } });
        assert_eq!(chosen(&said("landlock".into())), "landlock");
        assert_eq!(chosen(&said("bwrap".into())), "bwrap");
        assert_eq!(chosen(&said("seatbelt".into())), "auto");
        assert_eq!(chosen(&said(3.into())), "auto");
        assert_eq!(chosen(&json!({})), "auto");
    }
}
