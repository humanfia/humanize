//! What a worker of an epic may ask, carried out.

use std::sync::Arc;

use crate::wire::Fault;
use crate::wire::flow::{
    AgentDeriveParams, AgentHookParams, AgentRunParams, AgentRunResult, AgentSteerParams,
    ArtifactAddParams, CallBeginParams, CallCheckParams, CallEndParams, CallProgressParams,
    CallStatusParams, CallStatusResult, DriverGetParams, EnvAmountParams, EnvAmountResult,
    EnvDeriveParams, EnvDestroyParams, EnvExecParams, EnvReadParams, EnvReadResult,
    EnvReleaseParams, EnvRewindParams, EnvSetenvParams, EnvSnapshotParams, EnvSnapshotResult,
    EnvSnapshotsParams, EnvSnapshotsResult, EnvStatusParams, EnvStatusResult, EnvWriteParams,
    ErrorKind, FlowResolveParams, Nothing, OutworlderOpenParams, OutworlderOpenResult,
    OutworlderRunParams, OutworlderShowParams, OutworlderStatusParams, OutworlderStatusResult,
    PoolAcquireParams, ProfileWriteParams, RequestId, SessionCloseParams, SessionKeepParams,
    SessionOpenParams, SessionOpenResult, SessionStatusParams, SessionStatusResult,
    StateDeleteParams, StateSetParams, method,
};
use async_trait::async_trait;
use serde_json::Value;

use super::budget;
use super::epic::{Agent, Epic};
use super::failing::fault;
use super::mixins;
use super::rewinding::rewinds;
use super::rpc::{read, written};
use super::talk::{Dispatch, Speaker};
use crate::seam::Failure;

const NOTHING: Nothing = Nothing {};

#[async_trait]
impl Dispatch for Epic {
    async fn call(
        &self,
        id: &RequestId,
        method: &str,
        params: Value,
        speaker: &Speaker,
    ) -> Result<Value, Fault> {
        tokio::select! {
            biased;
            said = self.carries(id, method, params, speaker) => said,
            // Dropped, a turn is interrupted and a wait given up.
            () = self.ending.cancelled() => {
                if matches!(method, method::CALL_END | method::SESSION_CLOSE) {
                    // Under way in a task of its own, which the end of the run waits for.
                    return written(NOTHING);
                }
                let why = format!("{}: the run has ended", self.canonical());
                Err(ErrorKind::FlowCancelled.fault(why))
            }
        }
    }
}

impl Epic {
    async fn carries(
        &self,
        id: &RequestId,
        method: &str,
        said: Value,
        speaker: &Speaker,
    ) -> Result<Value, Fault> {
        match method.split('.').next() {
            Some("call" | "state" | "artifact" | "profile" | "flow" | "driver") => {
                self.of_calls(method, said).await
            }
            Some("agent" | "session") => self.of_agents(method, said, speaker).await,
            Some("env" | "pool") => self.of_envs(method, said).await,
            Some("outworlder") => self.of_outworlders(id, method, said).await,
            _ => Err(unknown(method)),
        }
    }

    async fn of_calls(&self, method: &str, said: Value) -> Result<Value, Fault> {
        match method {
            method::FLOW_RESOLVE => {
                let said: FlowResolveParams = read(said)?;
                let resolved = self.installed.resolves(&said).await;
                for one in self.installed.fetched_there() {
                    self.notices(&one.notice());
                }
                written(resolved.map_err(fault)?)
            }
            method::DRIVER_GET => {
                let said: DriverGetParams = read(said)?;
                written(self.installed.driver(&said).await.map_err(fault)?)
            }
            method::CALL_BEGIN => {
                let said: CallBeginParams = read(said)?;
                written(self.begins(said).await.map_err(fault)?)
            }
            method::CALL_END => {
                let said: CallEndParams = read(said)?;
                self.ends(&said).await.map_err(fault)?;
                written(NOTHING)
            }
            method::CALL_STATUS => {
                let said: CallStatusParams = read(said)?;
                let call = self.call(&said.call).map_err(fault)?;
                written(CallStatusResult {
                    budget: call.budget(),
                    usage: budget::said(call.usage()),
                })
            }
            method::CALL_CHECK => {
                let said: CallCheckParams = read(said)?;
                let call = self.call(&said.call).map_err(fault)?;
                self.checks(&call, said.budget.as_ref()).map_err(fault)?;
                written(NOTHING)
            }
            method::CALL_PROGRESS => {
                let said: CallProgressParams = read(said)?;
                self.progresses(&said).map_err(fault)?;
                written(NOTHING)
            }
            method::STATE_SET => {
                let said: StateSetParams = read(said)?;
                let set = self.state(&said.call, said.key, Some(said.value));
                set.await.map_err(fault)?;
                written(NOTHING)
            }
            method::STATE_DELETE => {
                let said: StateDeleteParams = read(said)?;
                let deleted = self.state(&said.call, said.key, None);
                deleted.await.map_err(fault)?;
                written(NOTHING)
            }
            method::ARTIFACT_ADD => {
                let said: ArtifactAddParams = read(said)?;
                self.registers(said).await.map_err(fault)?;
                written(NOTHING)
            }
            method::PROFILE_WRITE => {
                let said: ProfileWriteParams = read(said)?;
                self.profiles(said).await.map_err(fault)?;
                written(NOTHING)
            }
            _ => Err(unknown(method)),
        }
    }

    async fn of_agents(
        &self,
        method: &str,
        said: Value,
        speaker: &Speaker,
    ) -> Result<Value, Fault> {
        match method {
            method::AGENT_DERIVE => {
                let said: AgentDeriveParams = read(said)?;
                let agent = self.agent(&said.agent).map_err(fault)?;
                let grant = agent.narrowed(said.permission, said.skills);
                let grant = self.grants.kept(grant.map_err(fault)?);
                let derived = self.hands_agent(|id| Agent {
                    id,
                    role: agent.role.clone(),
                    driver: agent.driver.clone(),
                    grant,
                    call: agent.call.clone(),
                    line: agent.line.clone(),
                    brought: agent.brought.clone(),
                });
                written(derived.handle())
            }
            method::AGENT_HOOK => {
                let said: AgentHookParams = read(said)?;
                let agent = self.agent(&said.agent).map_err(fault)?;
                self.hangs(&agent, said.hook, said.hung).map_err(fault)?;
                written(NOTHING)
            }
            method::AGENT_RUN => {
                let said: AgentRunParams = read(said)?;
                let text = self.runs(said, speaker).await.map_err(fault)?;
                written(AgentRunResult { text })
            }
            method::AGENT_STEER => {
                let said: AgentSteerParams = read(said)?;
                self.steers(&said).await.map_err(fault)?;
                written(NOTHING)
            }
            method::SESSION_OPEN => {
                let said: SessionOpenParams = read(said)?;
                let session = self.opens(&said).map_err(fault)?;
                written(SessionOpenResult { session })
            }
            method::SESSION_CLOSE => {
                let said: SessionCloseParams = read(said)?;
                if self.asking(&said.session).is_err() {
                    self.shuts(&said.session).await.map_err(fault)?;
                }
                written(NOTHING)
            }
            method::SESSION_STATUS => {
                let said: SessionStatusParams = read(said)?;
                let usage = if self.asking(&said.session).is_ok() {
                    Default::default()
                } else {
                    self.session(&said.session).map_err(fault)?.usage()
                };
                let usage = budget::said(usage);
                written(SessionStatusResult { usage })
            }
            method::SESSION_KEEP => {
                let said: SessionKeepParams = read(said)?;
                let kept = self.keeps(&said.call, &said.session);
                written(kept.await.map_err(fault)?)
            }
            _ => Err(unknown(method)),
        }
    }

    async fn of_envs(&self, method: &str, said: Value) -> Result<Value, Fault> {
        match method {
            method::ENV_STATUS => {
                let said: EnvStatusParams = read(said)?;
                let env = self.env(&said.env).map_err(fault)?;
                let available = env.view.place.driver.available();
                written(EnvStatusResult { available })
            }
            method::ENV_AMOUNT => {
                let said: EnvAmountParams = read(said)?;
                let amount = self.amount(&said.env, said.of).await.map_err(fault)?;
                written(EnvAmountResult { amount })
            }
            method::ENV_EXEC => {
                let said: EnvExecParams = read(said)?;
                written(self.executes(said).await.map_err(fault)?)
            }
            method::ENV_SETENV => {
                let said: EnvSetenvParams = read(said)?;
                self.sets(said).map_err(fault)?;
                written(NOTHING)
            }
            method::ENV_READ => {
                let said: EnvReadParams = read(said)?;
                let data = self.reads(&said.env, &said.path).await;
                let data = data.map_err(fault)?;
                written(EnvReadResult { data })
            }
            method::ENV_WRITE => {
                let said: EnvWriteParams = read(said)?;
                let wrote = self.writes(&said.env, &said.path, &said.data);
                wrote.await.map_err(fault)?;
                written(NOTHING)
            }
            method::ENV_DERIVE => {
                let said: EnvDeriveParams = read(said)?;
                let derived = self.derives(&said.env, said.how).await;
                written(derived.map_err(fault)?)
            }
            method::ENV_DESTROY => {
                let said: EnvDestroyParams = read(said)?;
                let destroyed = self.destroys(&said.env, said.kind, &said.id);
                destroyed.await.map_err(fault)?;
                written(NOTHING)
            }
            method::ENV_RELEASE => {
                let said: EnvReleaseParams = read(said)?;
                self.releases(&said.env).await.map_err(fault)?;
                written(NOTHING)
            }
            method::ENV_SNAPSHOT => {
                let said: EnvSnapshotParams = read(said)?;
                let taken = self.snapshot(&said.env, said.name.as_deref());
                let r#ref = taken.await.map_err(fault)?;
                written(EnvSnapshotResult { r#ref })
            }
            method::ENV_REWIND => {
                let said: EnvRewindParams = read(said)?;
                let env = self.granted(&said.env, mixins::GIT, "rewind");
                let env = env.map_err(fault)?;
                let driver = &env.view.place.driver;
                let rewound = rewinds(self.told.get(), driver, &said.r#ref);
                rewound.await.map_err(fault)?;
                written(NOTHING)
            }
            method::ENV_SNAPSHOTS => {
                let said: EnvSnapshotsParams = read(said)?;
                let env = self.granted(&said.env, mixins::GIT, "snapshots");
                let env = env.map_err(fault)?;
                let refs = env.view.place.driver.snapshots();
                let refs = refs.await.map_err(fault)?;
                written(EnvSnapshotsResult { refs })
            }
            method::POOL_ACQUIRE => {
                let said: PoolAcquireParams = read(said)?;
                let pool = self.pool(&said.pool).map_err(fault)?;
                if self.call(&said.call).map_err(fault)?.number != pool.call.number {
                    let why = format!("{}: the pool is of another call", pool.role.name);
                    return Err(ErrorKind::RequirementError.fault(why));
                }
                let acquired = self.acquires(&pool, &said.amounts).await;
                written(acquired.map_err(fault)?)
            }
            _ => Err(unknown(method)),
        }
    }

    async fn of_outworlders(
        &self,
        id: &RequestId,
        method: &str,
        said: Value,
    ) -> Result<Value, Fault> {
        match method {
            method::OUTWORLDER_OPEN => {
                let said: OutworlderOpenParams = read(said)?;
                let session = self.seats(said).map_err(fault)?;
                written(OutworlderOpenResult { session })
            }
            method::OUTWORLDER_RUN => {
                let said: OutworlderRunParams = read(said)?;
                written(self.asks(id, said).await.map_err(fault)?)
            }
            method::OUTWORLDER_SHOW => {
                let said: OutworlderShowParams = read(said)?;
                self.shows_person(&said).map_err(fault)?;
                written(NOTHING)
            }
            method::OUTWORLDER_STATUS => {
                let said: OutworlderStatusParams = read(said)?;
                let outside = self.outside(&said.outworlder).map_err(fault)?;
                let away = self.person.away_for(&outside.asked_as);
                written(OutworlderStatusResult { away })
            }
            _ => Err(unknown(method)),
        }
    }

    /// Closes a session the flow let go of, in a task its giving up does not stop.
    async fn shuts(&self, id: &str) -> Result<(), Failure> {
        let session = self.session(id)?;
        self.does(async move {
            session.closes().await;
            let held: Arc<dyn super::tree::Releasable> = session.clone();
            session.agent.call.drops(&held);
            Ok(())
        })
        .await
    }
}

fn unknown(method: &str) -> Fault {
    ErrorKind::MethodNotFound.fault(format!("There is no method {method}."))
}
