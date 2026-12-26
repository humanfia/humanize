//! What providers charge beyond the list: for a dearer service tier, and for where a request is
//! served from. Each figure is the provider's own, as published where and when it is said here.

use super::spelling::{keys, squashed};

/// What one model costs at one service tier.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Served {
    /// Of each rate the list gives it at the standard tier.
    pub multiple: f64,
    /// Whether, past a long-context line, it is that multiple of the line's rate, which is
    /// OpenAI's rule, rather than of the standard one across the whole window, Anthropic's.
    pub of_line: bool,
}

/// The one tier priced here.
const FAST: &str = "fast";

/// "Fast mode", platform.claude.com/docs/en/build-with-claude/fast-mode, read 2026-12-17:
/// "priced at a multiplier on standard rates across the full context window", each of these
/// twice.
const ANTHROPIC_FAST: &[&str] = &[
    "claude-opus-5-5",
    "claude-fable-5-2",
    "claude-mythos-5-2",
    "claude-opus-5",
];

/// Each model's own page under developers.openai.com/api/docs/models/, read 2026-12-17: twice
/// the standard rate "for the same context length". The GPT-5.6 models and GPT-5.5 say nothing
/// of Fast, so a fast request of theirs is not known.
const OPENAI_FAST: &[&str] = &[
    "gpt-6.3-astra",
    "gpt-6.2-sol",
    "gpt-6.2-astra",
    "gpt-6.1-sol",
    "gpt-6.1-terra",
    "gpt-6-astra",
    "gpt-6-sol",
    "gpt-6-luna",
];

/// What a request of a model, as the list names it, costs at a tier; None where nothing here
/// says.
pub fn served(listed: &str, tier: &str) -> Option<Served> {
    if tier != FAST {
        return None;
    }
    let listed = squashed(listed);
    let among = |models: &[&str]| models.iter().any(|one| squashed(one) == listed);
    let of_line = among(OPENAI_FAST);
    (of_line || among(ANTHROPIC_FAST)).then_some(Served {
        multiple: 2.0,
        of_line,
    })
}

/// One of OpenAI's data-residency hosts: 10% more, "Data residency",
/// developers.openai.com/api/docs/guides/data-residency, read 2026-12-17.
pub const OPENAI_RESIDENCY: &str = "openai-residency";
/// US-only inference: 1.1 times every token, on Claude 4.6 and later, "Data residency",
/// platform.claude.com/docs/en/build-with-claude/data-residency, read 2026-12-17.
pub const ANTHROPIC_US: &str = "anthropic-us";
/// The regional endpoints of Amazon Bedrock and Google Vertex AI: 10% more from the 4.5 families
/// on, "Pricing", platform.claude.com/docs/en/about-claude/pricing, read 2026-12-17.
pub const CLOUD_REGIONAL: &str = "cloud-regional";
/// Microsoft Foundry's US Data Zone: as US-only inference, the same page.
pub const FOUNDRY_ZONE: &str = "foundry-us-zone";

const BEFORE_45: &[&str] = &[
    "claude-opus-4-1",
    "claude-opus-4",
    "claude-sonnet-4",
    "claude-3-7-sonnet",
    "claude-3-5-sonnet",
    "claude-3-5-haiku",
    "claude-3-opus",
    "claude-3-haiku",
];
const OF_45: &[&str] = &["claude-opus-4-5", "claude-sonnet-4-5", "claude-haiku-4-5"];

/// What everything a request of a model comes to is multiplied by, served from a place; None for
/// a place nothing here knows. A model released before a place's rule pays nothing more, and one
/// of a release not known here pays it: over rather than under.
pub fn placed(listed: &str, place: &str) -> Option<f64> {
    let before: &[&[&str]] = match place {
        OPENAI_RESIDENCY => &[],
        CLOUD_REGIONAL => &[BEFORE_45],
        ANTHROPIC_US | FOUNDRY_ZONE => &[BEFORE_45, OF_45],
        _ => return None,
    };
    let spellings = keys(listed);
    let mut before = before.iter().copied().flatten();
    let is_before = before.any(|one| spellings.contains(&squashed(one)));
    Some(if is_before { 1.0 } else { 1.1 })
}
