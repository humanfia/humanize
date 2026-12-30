//! What a run offers its agents: tools over MCP, and programs on their PATH.

use std::collections::BTreeSet;

use crate::wire::harness::{ToolCall, ToolInvokeResult, ToolOffer};
use serde_json::{Map, json};

use crate::seam::agent::Tool;

/// What a harness driver is told of each tool, and the names of the programs.
pub fn offers(tools: &[Tool]) -> (Vec<ToolOffer>, Vec<String>) {
    let (clis, tools): (Vec<_>, Vec<_>) = tools.iter().partition(|one| one.cli);
    let offers = tools.into_iter().map(|one| ToolOffer {
        name: one.name.clone(),
        about: one.description.clone(),
        takes: one.parameters.as_object().cloned().unwrap_or_default(),
    });
    let clis = clis.into_iter().map(|one| one.name.clone());
    (offers.collect(), clis.collect())
}

/// Whether a harness that takes tools in these modes takes every one of them.
pub fn takes(modes: &BTreeSet<String>, tools: &[Tool]) -> bool {
    let mode = |one: &Tool| if one.cli { "cli" } else { "mcp" };
    tools.iter().all(|one| modes.contains(mode(one)))
}

/// Carries a call out. One that fails is the agent's to read, and its turn goes on.
pub async fn calls(tools: &[Tool], call: ToolCall) -> ToolInvokeResult {
    match call {
        ToolCall::Mcp { tool, arguments } => {
            let Some(found) = tools.iter().find(|one| !one.cli && one.name == tool) else {
                return ToolInvokeResult::Mcp {
                    text: format!("there is no tool called '{tool}'"),
                    failed: true,
                };
            };
            match found.call.call(arguments).await {
                Ok(answer) => ToolInvokeResult::Mcp {
                    failed: answer.status != 0,
                    text: answer.out,
                },
                Err(why) => ToolInvokeResult::Mcp {
                    text: match why.message.trim() {
                        "" => why.kind,
                        said => format!("{}: {said}", why.kind),
                    },
                    failed: true,
                },
            }
        }
        ToolCall::Cli { tool, argv } => {
            let Some(found) = tools.iter().find(|one| one.cli && one.name == tool) else {
                return ToolInvokeResult::Cli {
                    code: 127,
                    out: String::new(),
                    err: format!("{tool}: command not found\n"),
                };
            };
            let mut given = Map::new();
            given.insert("argv".into(), json!(argv));
            match found.call.call(given).await {
                Ok(answer) => ToolInvokeResult::Cli {
                    code: answer.status.into(),
                    out: answer.out,
                    err: answer.err,
                },
                Err(why) => ToolInvokeResult::Cli {
                    code: 1,
                    out: String::new(),
                    err: format!("{tool}: {}: {}\n", why.kind, why.message),
                },
            }
        }
    }
}
