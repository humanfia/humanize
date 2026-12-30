//! The tools a flow's roles declare, each run in the flow's worker.

use std::sync::{Arc, Weak};

use crate::wire::flow::{
    CliRunParams, CliRunResult, ErrorKind, Mode, ToolCallParams, ToolCallResult, WorkerCall,
};
use async_trait::async_trait;
use serde::de::DeserializeOwned;
use serde_json::{Map, Value, json};

use super::epic::Epic;
use super::failing::{answered, failure};
use super::sessions::Session;
use crate::seam::Failure;
use crate::seam::agent::{Tool, ToolAnswer, ToolCall};

struct Offered {
    epic: Weak<Epic>,
    session: String,
    tool: String,
    cli: bool,
}

fn unread(why: impl ToString) -> Failure {
    failure(ErrorKind::FlowRuntimeError, why.to_string())
}

impl Offered {
    async fn asks<T: DeserializeOwned>(&self, call: WorkerCall) -> Result<T, Failure> {
        let epic = self.epic.upgrade();
        let epic = epic.ok_or_else(|| unread("The run of the tool is over."))?;
        let said = epic.talk().asks(call).await.map_err(answered)?;
        serde_json::from_value(said).map_err(unread)
    }
}

#[async_trait]
impl ToolCall for Offered {
    async fn call(&self, mut asked: Map<String, Value>) -> Result<ToolAnswer, Failure> {
        let (session, tool) = (self.session.clone(), self.tool.clone());
        if self.cli {
            let argv = asked.shift_remove("argv").unwrap_or_else(|| json!([]));
            let argv = serde_json::from_value(argv).map_err(unread)?;
            let said: CliRunResult = self
                .asks(WorkerCall::CliRun(CliRunParams {
                    session,
                    tool,
                    argv,
                }))
                .await?;
            return Ok(ToolAnswer {
                out: said.out,
                err: said.err,
                status: i32::try_from(said.code).unwrap_or(1),
            });
        }
        let said: ToolCallResult = self
            .asks(WorkerCall::ToolCall(ToolCallParams {
                session,
                tool,
                arguments: asked,
            }))
            .await?;
        Ok(ToolAnswer {
            out: said.text,
            err: String::new(),
            status: said.failed.into(),
        })
    }
}

/// The tools a session is offered.
pub fn offered(epic: &Epic, session: &Session) -> Vec<Tool> {
    let all = session.agent.grant.tools.iter().map(|one| {
        let cli = one.mode == Mode::Cli;
        Tool {
            name: one.name.clone(),
            description: one.about.clone(),
            parameters: one.takes.clone().map_or_else(|| json!({}), Value::Object),
            cli,
            call: Arc::new(Offered {
                epic: epic.me.clone(),
                session: session.id.clone(),
                tool: one.name.clone(),
                cli,
            }),
        }
    });
    all.collect()
}
