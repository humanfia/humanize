//! What holds the CLI of a session, as the run's record says it, and what the fence takes away to
//! hold it, as whoever watches the session is told.

use serde_json::{Map, Value};

use super::Programs;
use crate::coganchor::anchor::check;
use crate::coganchor::running::Fences;
use crate::harness::composing::Place;
use crate::harness::composing::session::Composer;
use crate::wire::Fault;
use crate::wire::harness::{ErrorKind, Holder, HolderKind, Side};

/// What a machine says of a command it ran with nothing around it.
pub(super) const OPEN: &str = "open";

/// What holds the CLI of a session, for as long as it is asked about.
#[derive(Clone)]
pub struct HeldBy {
    holder: Holder,
    fences: Fences,
    /// Whether it calls back, as a command that a client holds for its CLI does not.
    calls: bool,
}

impl HeldBy {
    pub(super) fn new(holder: Holder, fences: Fences, calls: bool) -> Self {
        Self {
            holder,
            fences,
            calls,
        }
    }

    /// Whether it is of the CLI after this one, and not of a command held for this one.
    pub fn is_followed_by(&self, next: &Self) -> bool {
        next.calls || !self.calls
    }

    /// As it is by now, `before` being what fenced the commands of the session that ran where its
    /// work is under the CLIs before this one.
    pub fn now(&self, before: &[String]) -> Holder {
        let ran = self.fences.said().into_iter().filter(|one| one.command);
        let ran = before.iter().cloned().chain(ran.map(|one| one.backend));
        with(self.holder.clone(), ran)
    }
}

/// What holds a CLI, by what fenced each command that ran where its work is.
fn with(mut said: Holder, ran: impl Iterator<Item = String>) -> Holder {
    if said.kind != HolderKind::Supervised {
        return said;
    }
    let mut seen = Vec::<String>::new();
    for one in ran {
        if !seen.contains(&one) {
            seen.push(one);
        }
    }
    if !seen.is_empty() && seen.iter().all(|one| one == OPEN) {
        said.limitations.retain(|one| one.side != Side::There);
    }
    said.there = Some(seen).filter(|seen| !seen.is_empty());
    said
}

/// What holding a fence takes away, as the machines that put it up foresee it.
#[derive(Debug, Default, PartialEq, Eq)]
pub(super) struct Withheld {
    /// Each path that is only read, and what is kept so by that.
    readonly: Map<String, Value>,
    /// Whether nothing inside can open a pseudo-terminal.
    unseated: bool,
    /// Each directory that takes no new entry, and what is kept in it.
    apart: Map<String, Value>,
}

impl Withheld {
    pub fn of(said: &Value) -> Self {
        let all = |name: &str| said[name].as_object().cloned().unwrap_or_default();
        Self {
            readonly: all("readonly"),
            unseated: said["terminals"] == false,
            apart: all("apart"),
        }
    }

    /// With what the machine of the work takes away as well.
    fn and(self, there: Self) -> Self {
        let mut readonly = there.readonly;
        for (root, here) in self.readonly {
            let both = match readonly.get(&root) {
                Some(kept) if *kept != here => format!("{}, {}", text(kept), text(&here)).into(),
                _ => here,
            };
            readonly.insert(root, both);
        }
        Self {
            readonly,
            unseated: self.unseated || there.unseated,
            apart: self.apart,
        }
    }

    pub fn told(&self) -> Vec<String> {
        let listed = |all: &Map<String, Value>, why: &str| {
            let one = |(root, kept): (&String, &Value)| format!("{root} (to {why} {})", text(kept));
            all.iter().map(one).collect::<Vec<_>>().join(", ")
        };
        let mut told = Vec::new();
        if !self.readonly.is_empty() {
            told.push(format!(
                "Landlock made these paths read-only: {}. Start in a project directory, narrow \
                 the write rules or use bubblewrap.",
                listed(&self.readonly, "protect")
            ));
        }
        if self.unseated {
            told.push(
                "Landlock holds this fence without pseudo-terminals, so commands inside cannot \
                 open one: the machine cannot give it pseudo-terminals of its own. Allow \
                 unprivileged user namespaces there, or use bubblewrap, installed where your user \
                 can neither write nor own it."
                    .to_owned(),
            );
        }
        if !self.apart.is_empty() {
            told.push(format!(
                "Landlock closes these directories to new entries during each turn to keep what \
                 is in them read-only: {}. A CLI that saves its sessions or databases there may \
                 lose them and be unable to resume, as Codex installed by its standalone \
                 installer records no thread. Where bubblewrap can hold the fence, auto uses it \
                 and keeps them open; Codex installed from npm keeps its program out of ~/.codex \
                 once the standalone install is gone: ~/.codex/packages and the codex command it \
                 left on PATH.",
                listed(&self.apart, "keep")
            ));
        }
        told
    }
}

fn text(said: &Value) -> &str {
    said.as_str().unwrap_or_default()
}

impl Programs {
    /// Says, once of each session where it is placed, what its fence takes away: `here` by what
    /// this machine foresees of it. Refuses one that the machine of its work cannot put up.
    pub(super) async fn warns(
        &self,
        session: &str,
        composer: &Composer,
        here: Withheld,
    ) -> Result<(), Fault> {
        if composer.is_warned() {
            return Ok(());
        }
        let withheld = match composer.is_fenced_there() {
            true => here.and(self.withheld_there(composer).await?),
            false => here,
        };
        // Only once that machine answered: the next start asks one that did not again. Another
        // that was asked meanwhile may have said it.
        if !composer.warns() {
            return Ok(());
        }
        let told = withheld.told();
        if let Some(route) = self.routes.finds(session).filter(|_| !told.is_empty()) {
            route.warns(told);
        }
        Ok(())
    }

    /// What the machine of the work foresees, which draws the fence on its own paths.
    async fn withheld_there(&self, composer: &Composer) -> Result<Withheld, Fault> {
        let (session, target) = (self.session().await?, composer.target());
        let exports = composer.site.exports();
        let said = check(
            session,
            target,
            &exports,
            None,
            Some(composer.fence_there().told()),
        )
        .await;
        let said = said.map_err(|why| {
            let why = format!("{target} could not be asked what it can fence: {why}");
            ErrorKind::HarnessDropped.fault(why)
        })?;
        if let Some(why) = said["unheld"].as_str() {
            let why = match composer.place {
                Place::Mirror => format!("{target} cannot fence the commands of the agent: {why}"),
                _ => format!("{target} cannot fence the agent: {why}"),
            };
            return Err(ErrorKind::HarnessSandboxed.fault(why));
        }
        Ok(Withheld::of(&said))
    }
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;

    fn said(of: &Holder) -> Value {
        json!(of)
    }

    /// The commands of a CLI here whose work is elsewhere are fenced there: each way once, in the
    /// order they were first seen, and nothing is short of a fence that held none of them.
    #[test]
    fn what_fenced_its_commands_is_said_of_one_that_is_supervised_alone() {
        let all = |of: &[&str]| of.iter().map(|&one| one.to_owned()).collect::<Vec<_>>();
        let held = |kind: &str| {
            let limits = json!([{"code": "cli-sandbox", "where": "here"}, {"code": "cli-sandbox", "where": "there"}]);
            let of = json!({"kind": kind, "backend": "landlock", "limitations": limits});
            serde_json::from_value::<Holder>(of).unwrap()
        };
        let by = |kind, ran: &[&str]| said(&with(held(kind), all(ran).into_iter()));

        let none = by("supervised", &[]);
        assert_eq!(none, said(&held("supervised")));
        let some = by("supervised", &["landlock", "open", "landlock"]);
        assert_eq!(some["there"], json!(["landlock", "open"]));
        assert_eq!(some["limitations"], none["limitations"]);
        let open = by("supervised", &["open", "open"]);
        assert_eq!(open["there"], json!(["open"]));
        assert_eq!(open["limitations"], json!([none["limitations"][0]]));
        assert_eq!(by("fence", &["landlock"]), said(&held("fence")));
    }

    #[test]
    fn what_a_fence_takes_away_is_said_of_both_machines() {
        let here = json!({"readonly": {"/a": "/a/x", "/b": "/b/x"}, "apart": {"/c": "/c/x"}});
        let there = json!({"readonly": {"/a": "/a/y", "/b": "/b/x"}, "terminals": false});
        let told = Withheld::of(&here).and(Withheld::of(&there)).told();
        let [paths, terminals, apart] = &told[..] else {
            panic!("{told:?}")
        };
        let both = "/a (to protect /a/y, /a/x), /b (to protect /b/x).";
        assert!(paths.contains(both), "{paths}");
        assert!(terminals.contains("pseudo-terminals"), "{terminals}");
        // With what comes of it, and what to do.
        for word in ["/c (to keep /c/x).", "unable to resume", "bubblewrap"] {
            assert!(apart.contains(word), "{apart}");
        }
        for none in [json!({}), json!({"terminals": true, "readonly": null})] {
            assert!(Withheld::of(&none).told().is_empty(), "{none}");
        }
    }
}
