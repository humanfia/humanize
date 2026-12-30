//! What an attempt that failed failed of, and what a person following the turn is told of it.

use std::time::Duration;

use serde_json::{Value, json};

use crate::nous::names::spec;
use crate::seam::Failure;
use crate::seam::reach::{Again, Offered, Route};

/// One kind of failure, as a person reads it.
struct Answer {
    fault: &'static str,
    /// What happened, as the clause a line of a recovery is built round.
    about: &'static str,
    /// What a person does about it, where the driver says nothing better.
    fix: &'static str,
    /// Whether the harness is started again before the next try.
    reopens: bool,
}

const fn answer(fault: &'static str, about: &'static str, fix: &'static str) -> Answer {
    Answer {
        fault,
        about,
        fix,
        reopens: false,
    }
}

const ANSWERS: &[Answer] = &[
    answer(
        "throttled",
        "is rate-limited",
        "the service asks it to slow down, with no quota spent; a wait is what answers it",
    ),
    answer(
        "spent",
        "has spent its quota",
        "this account has spent its quota; another one, or a wait, is what answers it",
    ),
    answer(
        "refused",
        "was refused the credentials",
        "that account needs signing in again",
    ),
    answer(
        "unlisted",
        "was refused that model",
        "that model is not this account's to name; ask it what it runs and name one of those",
    ),
    answer(
        "retired",
        "has no such model",
        "the model is gone or was never this account's; another nous is what answers it",
    ),
    answer(
        "contended",
        "found its own store busy",
        "two turns of it are sharing one database",
    ),
    Answer {
        reopens: true,
        ..answer("dropped", "lost the connection", "")
    },
    Answer {
        reopens: true,
        ..answer(
            "killed",
            "was killed rather than answered",
            "the machine it runs on may be out of memory",
        )
    },
    answer("missing", "is not installed here", ""),
    answer(
        "unmirrored",
        "could not keep its copy of the work here",
        "that path cannot be made here; use a workdir whose path you can create here, or pass \
         the turn's own env as harness_env",
    ),
    answer(
        "fenced",
        "was kept off a host by this run's fence",
        "the run's network fence keeps it off that host, which no sign-in answers; give the role \
         network=True to let it through",
    ),
    answer(
        "sandboxed",
        "could not start its sandbox",
        "this machine will not let it sandbox itself; run it without one, or somewhere it can",
    ),
];

/// What any other failure is.
const FAILED: Answer = answer("", "failed", "");

fn about(fault: &str) -> &'static Answer {
    let found = ANSWERS.iter().find(|one| one.fault == fault);
    found.unwrap_or(&FAILED)
}

/// The fault a failed attempt is walked on from, "" for one nothing tells; None for a failure
/// that no other try, here or elsewhere, could come out of.
pub fn fault_of(why: &Failure) -> Option<String> {
    if why.fields.get("final") == Some(&Value::Bool(true)) {
        return None;
    }
    if let Some(fault) = why.fields.get("fault").and_then(Value::as_str) {
        return Some(fault.to_owned());
    }
    let fault = match why.kind.as_str() {
        "HarnessContended" => "contended",
        "HarnessThrottled" => "throttled",
        "HarnessRefused" => "refused",
        "ModelUnavailable" => "retired",
        "HarnessMissing" | "HarnessNotInstalled" => "missing",
        "HarnessSandboxed" => "sandboxed",
        "HarnessKilled" => "killed",
        "HarnessDropped" => "dropped",
        "HarnessUnrecoverable" | "HarnessError" => "",
        _ => return None,
    };
    Some(fault.to_owned())
}

/// The same failure, saying what kind it was and what a person does about it.
pub fn answered(why: Failure, fault: &str, offered: impl FnOnce() -> Option<String>) -> Failure {
    if fault.is_empty() {
        return why;
    }
    let said = why.fields.get("fix").and_then(Value::as_str);
    let said = said.filter(|one| !one.is_empty()).map(str::to_owned);
    let fix = said.or_else(|| if fault == "unlisted" { offered() } else { None });
    let fix = fix.unwrap_or_else(|| about(fault).fix.to_owned());
    let why = why.with("fault", json!(fault));
    if fix.is_empty() {
        why
    } else {
        why.with("fix", json!(fix))
    }
}

/// What a person does about a model an account was refused, by the list it was last offered.
pub fn catalogue(model: &str, offered: Option<&Offered>) -> String {
    let held = offered.map_or(0, |one| one.models.len());
    let Some(offered) = offered.filter(|_| held > 0) else {
        return "this account has not been checked for models; the \"Refresh models\" button under \
                its models checks it"
            .to_owned();
    };
    let asked = if offered.asked.is_empty() {
        String::new()
    } else {
        format!(" (asked {})", offered.asked)
    };
    if offered.models.iter().any(|one| one.name == model) {
        return format!(
            "the {held} models this account was last offered{asked} still list it, so that list \
             is stale; the \"Refresh models\" button under its models checks again"
        );
    }
    format!(
        "it is not among the {held} models this account was last offered{asked}; the \"Refresh \
         models\" button under its models checks again, and lists what it can run"
    )
}

/// What went wrong with a harness, with what to do about it in brackets.
fn went(harness: &str, why: &Failure, fault: &str) -> String {
    let said = format!("{harness} {}", about(fault).about);
    match why.fields.get("fix").and_then(Value::as_str) {
        Some(fix) if !fix.is_empty() && !fault.is_empty() => format!("{said} ({fix})"),
        _ => said,
    }
}

/// The line that says a turn goes on at another route.
pub fn moves(harness: &str, why: &Failure, fault: &str, to: &str) -> String {
    let went = if fault.is_empty() {
        format!("{harness} has nowhere left to run")
    } else {
        went(harness, why, fault)
    };
    format!("{went}; carrying on as {to}")
}

/// The line that says a turn waits to be tried again.
pub fn waits(
    harness: &str,
    why: &Failure,
    fault: &str,
    conversation: Option<&str>,
    lasting: Duration,
    again: Option<Again>,
) -> String {
    let secs = lasting.as_secs_f64().round_ties_even();
    let count = match again {
        Some(Again::Nous { name, taken, goes }) => {
            return format!("{name} failed; walking it again in {secs}s ({taken} of {goes})");
        }
        Some(Again::Route { taken, goes }) => format!(" ({taken} of {goes})"),
        None => String::new(),
    };
    let mut said = went(harness, why, fault);
    if about(fault).reopens {
        let conversation = conversation.unwrap_or("the conversation");
        said.push_str(&format!("; reopening and resuming {conversation}"));
    }
    format!("{said}; trying again in {secs}s{count}")
}

/// What a turn whose nous comes to no agent at all fails with.
pub fn nowhere(nous: &str) -> Failure {
    let why = format!("{nous} names no agent that can take this turn");
    Failure::new("HarnessMissing", why).with("fault", json!("missing"))
}

/// A route as `-a` spells it, and as it is read back.
pub fn spelled(route: &Route) -> String {
    spec(&route.harness, &route.model, &route.provider, &route.effort)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::wire::harness::Model;

    #[test]
    fn a_fix_names_an_argument_a_turn_takes() {
        let fix = about("unmirrored").fix;
        assert!(
            fix.ends_with("or pass the turn's own env as harness_env"),
            "{fix}"
        );
    }

    #[test]
    fn a_failure_is_walked_on_from_by_its_fault_and_a_final_one_is_not() {
        let fault = |why: Failure| fault_of(&why);
        let failure = |kind: &str| Failure::new(kind, "x");
        assert_eq!(fault(failure("HarnessDropped")).as_deref(), Some("dropped"));
        assert_eq!(fault(failure("HarnessUnrecoverable")).as_deref(), Some(""));
        let spent = failure("HarnessThrottled").with("fault", json!("spent"));
        assert_eq!(fault(spent).as_deref(), Some("spent"));
        for kind in [
            "SessionError",
            "UnsupportedOperation",
            "Cancelled",
            "InternalError",
        ] {
            assert_eq!(fault(failure(kind)), None, "{kind}");
        }
        let last = failure("HarnessUnrecoverable").with("final", json!(true));
        assert_eq!(fault(last), None);
    }

    /// The lines the Python daemon says of the same failures.
    #[test]
    fn a_recovery_is_told_as_a_person_reads_it() {
        let said = |kind: &str, fault: &str| {
            answered(Failure::new(kind, "x"), fault, || Some("ask again".into()))
        };
        let throttled = said("HarnessThrottled", "throttled");
        assert_eq!(
            waits(
                "claude",
                &throttled,
                "throttled",
                Some("c-1"),
                Duration::from_secs(30),
                Some(Again::Route { taken: 1, goes: 1 })
            ),
            "claude is rate-limited (the service asks it to slow down, with no quota spent; a \
             wait is what answers it); trying again in 30s (1 of 1)"
        );
        let dropped = said("HarnessDropped", "dropped");
        let two = Some(Again::Route { taken: 1, goes: 2 });
        assert_eq!(
            waits(
                "codex",
                &dropped,
                "dropped",
                None,
                Duration::from_millis(1500),
                two
            ),
            "codex lost the connection; reopening and resuming the conversation; trying again in \
             2s (1 of 2)"
        );
        let whole = Again::Nous {
            name: "deep".into(),
            taken: 1,
            goes: 3,
        };
        let plain = said("HarnessUnrecoverable", "");
        assert_eq!(
            waits("codex", &plain, "", None, Duration::ZERO, Some(whole)),
            "deep failed; walking it again in 0s (1 of 3)"
        );
        assert_eq!(
            moves("codex", &plain, "", "claude/opus:high"),
            "codex has nowhere left to run; carrying on as claude/opus:high"
        );
        let unlisted = said("ModelUnavailable", "unlisted");
        assert_eq!(
            moves("codex", &unlisted, "unlisted", "claude/opus"),
            "codex was refused that model (ask again); carrying on as claude/opus"
        );
        let own = Failure::new("HarnessMissing", "x").with("fix", json!("npm i codex"));
        let own = answered(own, "missing", || None);
        assert_eq!(
            moves("codex", &own, "missing", "claude/opus"),
            "codex is not installed here (npm i codex); carrying on as claude/opus"
        );
    }

    #[test]
    fn a_refused_model_is_told_by_the_list_kept() {
        let offered = |asked: &str| Offered {
            models: vec![Model {
                name: "m".into(),
                efforts: Vec::new(),
                swarms: None,
            }],
            asked: asked.into(),
        };
        assert_eq!(
            catalogue("m", None),
            "this account has not been checked for models; the \"Refresh models\" button under \
             its models checks it"
        );
        assert_eq!(
            catalogue("m", Some(&offered("2026-09-09"))),
            "the 1 models this account was last offered (asked 2026-09-09) still list it, so \
             that list is stale; the \"Refresh models\" button under its models checks again"
        );
        assert_eq!(
            catalogue("n", Some(&offered(""))),
            "it is not among the 1 models this account was last offered; the \"Refresh models\" \
             button under its models checks again, and lists what it can run"
        );
    }
}
