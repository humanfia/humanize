//! The messages of `protocol/flow/openrpc.json`: what a flow worker asks of the daemon, and what
//! the daemon asks of it through `worker.take` and `worker.done`.
//!
//! They are read once every blob is back in its place. Lengths, bounds and patterns the contract
//! states are for whoever uses a value to hold it to: an id of no length is one nobody made.
//! An integer is one of 64 bits.

use std::collections::HashMap;

use base64::{DecodeError, Engine, engine::general_purpose::STANDARD};
use serde::de::{Error as _, IntoDeserializer};
use serde::{Deserialize, Deserializer, Serialize, Serializer};
use serde_json::{Map, Number, Value};

use crate::wire::fault::{Fault, code};

/// What a worker names in its first `worker.take`.
pub const PROTOCOL: &str = "1";
/// How long a `worker.take` that does not say waits, in seconds.
pub const WAIT: u64 = 25;
/// The longest one may wait, in seconds.
pub const LONGEST_WAIT: u64 = 60;
/// The most bytes of a blob one `blob.write` or `blob.read` carries.
pub const PIECE: u64 = 45_056;
/// The most characters of an error's message; a longer one is whole in its data.
pub const LONGEST_MESSAGE: usize = 8192;

/// What the methods and notifications are called.
pub mod method {
    pub const CALLBACK_HELLO: &str = "callback.hello";
    pub const RPC_CANCEL: &str = "rpc.cancel";

    pub const WORKER_TAKE: &str = "worker.take";
    pub const WORKER_DONE: &str = "worker.done";
    pub const BLOB_CREATE: &str = "blob.create";
    pub const BLOB_WRITE: &str = "blob.write";
    pub const BLOB_READ: &str = "blob.read";
    pub const BLOB_CLOSE: &str = "blob.close";
    pub const FLOW_FETCH: &str = "flow.fetch";
    pub const DRIVER_GET: &str = "driver.get";
    pub const CALL_BEGIN: &str = "call.begin";
    pub const CALL_END: &str = "call.end";
    pub const CALL_STATUS: &str = "call.status";
    pub const CALL_CHECK: &str = "call.check";
    pub const CALL_PROGRESS: &str = "call.progress";
    pub const STATE_SET: &str = "state.set";
    pub const STATE_DELETE: &str = "state.delete";
    pub const ARTIFACT_ADD: &str = "artifact.add";
    pub const AGENT_DERIVE: &str = "agent.derive";
    pub const AGENT_HOOK: &str = "agent.hook";
    pub const SESSION_OPEN: &str = "session.open";
    pub const SESSION_CLOSE: &str = "session.close";
    pub const SESSION_STATUS: &str = "session.status";
    pub const SESSION_KEEP: &str = "session.keep";
    pub const AGENT_RUN: &str = "agent.run";
    pub const AGENT_STEER: &str = "agent.steer";
    pub const ENV_STATUS: &str = "env.status";
    pub const ENV_AMOUNT: &str = "env.amount";
    pub const ENV_EXEC: &str = "env.exec";
    pub const ENV_SETENV: &str = "env.setenv";
    pub const ENV_READ: &str = "env.read";
    pub const ENV_WRITE: &str = "env.write";
    pub const ENV_DERIVE: &str = "env.derive";
    pub const ENV_DESTROY: &str = "env.destroy";
    pub const ENV_RELEASE: &str = "env.release";
    pub const ENV_SNAPSHOT: &str = "env.snapshot";
    pub const ENV_REWIND: &str = "env.rewind";
    pub const ENV_SNAPSHOTS: &str = "env.snapshots";
    pub const POOL_ACQUIRE: &str = "pool.acquire";
    pub const OUTWORLDER_OPEN: &str = "outworlder.open";
    pub const OUTWORLDER_RUN: &str = "outworlder.run";
    pub const OUTWORLDER_SHOW: &str = "outworlder.show";
    pub const OUTWORLDER_STATUS: &str = "outworlder.status";
    pub const PROFILE_WRITE: &str = "profile.write";

    pub const FLOW_DESCRIBE: &str = "flow.describe";
    pub const FLOW_PARAMS: &str = "flow.params";
    pub const FLOW_RUN: &str = "flow.run";
    pub const HOOK_FIRE: &str = "hook.fire";
    pub const TOOL_CALL: &str = "tool.call";
    pub const CLI_RUN: &str = "cli.run";
    pub const ANSWER_CHECK: &str = "answer.check";
    pub const CALL_EXPIRE: &str = "call.expire";
}

/// Reads a member that may be left out and may not be null.
fn present<'de, D, T>(from: D) -> Result<Option<T>, D::Error>
where
    D: Deserializer<'de>,
    T: Deserialize<'de>,
{
    T::deserialize(from).map(Some)
}

/// Reads a member that may be null and may not be left out.
fn nullable<'de, D, T>(from: D) -> Result<Option<T>, D::Error>
where
    D: Deserializer<'de>,
    T: Deserialize<'de>,
{
    Option::deserialize(from)
}

/// Has types read as serde derives it, save for what that takes and the contract does not: an
/// array in place of an object, and an object of one null in place of a word.
macro_rules! read_unless {
    ($wrong:ident: $($name:ident)+) => {$(
        impl Serialize for $name {
            fn serialize<S: Serializer>(&self, to: S) -> Result<S::Ok, S::Error> {
                Self::serialize(self, to)
            }
        }

        impl<'de> Deserialize<'de> for $name {
            fn deserialize<D: Deserializer<'de>>(from: D) -> Result<Self, D::Error> {
                let said = Value::deserialize(from)?;
                if said.$wrong() {
                    return Err(D::Error::custom(concat!(stringify!($name), " is not written so")));
                }
                Self::deserialize(said).map_err(D::Error::custom)
            }
        }
    )+};
}

read_unless!(is_object: ErrorKind Mode Preset Access Hook DriverType EnvMixin);
read_unless!(is_object: Pool Destroyed Amount NotFinite Version Cause);
read_unless!(is_array: ErrorData Refused Nothing Blob BlobName Permission);
read_unless!(is_array: Grant Budget Graceful Usage Amounts Tool AgentRole);
read_unless!(is_array: EnvRole PoolRole FlowSpec AgentHandle OutworlderHandle);
read_unless!(is_array: EnvHandle PoolHandle Given Kept ExecResult Moment);
read_unless!(is_array: Verdict CallbackHelloParams RpcCancelParams);
read_unless!(is_array: WorkerTakeParams WorkerTakeResult HandedOut Done);
read_unless!(is_array: DoneError BlobCreateParams BlobCreateResult);
read_unless!(is_array: BlobWriteParams BlobReadParams BlobReadResult);
read_unless!(is_array: BlobCloseParams FlowFetchParams FlowFetchResult);
read_unless!(is_array: DriverGetParams DriverGetResult CallBeginParams);
read_unless!(is_array: CallBeginResult CallEndParams CallStatusParams);
read_unless!(is_array: CallStatusResult CallCheckParams CallProgressParams);
read_unless!(is_array: StateSetParams StateDeleteParams ArtifactAddParams);
read_unless!(is_array: AgentDeriveParams AgentHookParams SessionOpenParams);
read_unless!(is_array: SessionOpenResult SessionCloseParams);
read_unless!(is_array: SessionStatusParams SessionStatusResult);
read_unless!(is_array: SessionKeepParams AgentRunParams AgentRunResult);
read_unless!(is_array: AgentSteerParams EnvStatusParams EnvStatusResult);
read_unless!(is_array: EnvAmountParams EnvAmountResult);
read_unless!(is_array: EnvExecParams EnvSetenvParams EnvReadParams);
read_unless!(is_array: EnvReadResult EnvWriteParams EnvDeriveParams Derivation);
read_unless!(is_array: EnvDestroyParams EnvReleaseParams EnvSnapshotParams);
read_unless!(is_array: EnvSnapshotResult EnvRewindParams EnvSnapshotsParams);
read_unless!(is_array: EnvSnapshotsResult PoolAcquireParams);
read_unless!(is_array: OutworlderOpenParams Face OutworlderOpenResult);
read_unless!(is_array: OutworlderRunParams OutworlderRunResult);
read_unless!(is_array: OutworlderShowParams OutworlderStatusParams);
read_unless!(is_array: OutworlderStatusResult ProfileWriteParams Sample);
read_unless!(is_array: FlowDescribeParams FlowParamsParams FlowParamsResult);
read_unless!(is_array: FlowRunParams FlowRunResult HookFireParams);
read_unless!(is_array: ToolCallParams ToolCallResult CliRunParams CliRunResult);
read_unless!(is_array: AnswerCheckParams AnswerCheckResult CallExpireParams);

/// Reads an integer, which `4.0` is too.
fn whole<'de, D, T>(from: D) -> Result<T, D::Error>
where
    D: Deserializer<'de>,
    T: TryFrom<i128>,
{
    let said = Number::deserialize(from)?;
    let float = || said.as_f64().filter(|float| float.fract() == 0.0);
    let read = said
        .as_i128()
        .or_else(|| float().map(|float| float as i128));
    read.and_then(|read| T::try_from(read).ok())
        .ok_or_else(|| D::Error::custom(format!("{said} is no integer that is taken here")))
}

/// [`whole`], where it is there.
fn present_whole<'de, D, T>(from: D) -> Result<Option<T>, D::Error>
where
    D: Deserializer<'de>,
    T: TryFrom<i128>,
{
    whole(from).map(Some)
}

macro_rules! kinds {
    ($($kind:ident = $code:expr,)*) => {
        /// What an error is: an exception class of `hmz.flows`, one of Python's, or a fault of the
        /// conversation itself.
        #[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
        #[serde(remote = "Self")]
        pub enum ErrorKind {
            $($kind,)*
        }

        impl ErrorKind {
            pub const ALL: [Self; [$(Self::$kind),*].len()] = [$(Self::$kind),*];

            pub fn as_str(self) -> &'static str {
                match self {
                    $(Self::$kind => stringify!($kind),)*
                }
            }

            pub fn code(self) -> i64 {
                match self {
                    $(Self::$kind => $code,)*
                }
            }
        }
    };
}

kinds! {
    InvalidRequest = code::INVALID_REQUEST,
    MethodNotFound = code::METHOD_NOT_FOUND,
    InvalidParams = code::INVALID_PARAMS,
    InternalError = code::INTERNAL,
    Raised = code::INTERNAL,
    Cancelled = code::CANCELLED,
    FlowRefError = code::REFUSED,
    FlowDefinitionError = code::REFUSED,
    ParamsError = code::REFUSED,
    StateNotSerializable = code::REFUSED,
    OutputSchemaError = code::REFUSED,
    ValueError = code::REFUSED,
    TypeError = code::REFUSED,
    CapabilityNotGranted = code::FORBIDDEN,
    HarnessRefused = code::FORBIDDEN,
    EnvPermissionDenied = code::FORBIDDEN,
    NotFound = code::NOT_FOUND,
    FlowNotFound = code::NOT_FOUND,
    ModelUnavailable = code::NOT_FOUND,
    EnvFileNotFound = code::NOT_FOUND,
    Conflict = code::CONFLICT,
    FlowException = code::CONFLICT,
    FlowRuntimeError = code::CONFLICT,
    RequirementError = code::CONFLICT,
    MissingRole = code::CONFLICT,
    CapabilityMissing = code::CONFLICT,
    PermissionTooNarrow = code::CONFLICT,
    ResourceUnmet = code::CONFLICT,
    HarnessMismatch = code::CONFLICT,
    FlowDepthExceeded = code::CONFLICT,
    BudgetExceeded = code::CONFLICT,
    DurationExceeded = code::CONFLICT,
    CostExceeded = code::CONFLICT,
    OutputTokensExceeded = code::CONFLICT,
    CostUnknown = code::CONFLICT,
    FlowCancelled = code::CONFLICT,
    OutworlderAway = code::CONFLICT,
    HarnessContended = code::CONFLICT,
    HarnessSandboxed = code::CONFLICT,
    SessionError = code::CONFLICT,
    UnsupportedOperation = code::CONFLICT,
    WorktreeError = code::CONFLICT,
    TempCloneBusy = code::CONFLICT,
    RewindError = code::CONFLICT,
    TooLarge = code::TOO_LARGE,
    ProtocolMismatch = code::PROTOCOL_MISMATCH,
    HarnessError = code::FAILED,
    HarnessNotInstalled = code::FAILED,
    HarnessMissing = code::FAILED,
    HarnessKilled = code::FAILED,
    HarnessDropped = code::FAILED,
    HarnessUnrecoverable = code::FAILED,
    EnvError = code::FAILED,
    EnvCommandFailed = code::FAILED,
    EnvCommandTimeout = code::FAILED,
    ScratchError = code::FAILED,
    HarnessThrottled = code::UNAVAILABLE,
    EnvUnavailable = code::UNAVAILABLE,
    EnvConnectionError = code::UNAVAILABLE,
}

impl ErrorKind {
    /// An error of this kind with no more to it than its message.
    pub fn fault(self, message: impl Into<String>) -> Fault {
        ErrorData::new(self).fault(message)
    }
}

impl std::str::FromStr for ErrorKind {
    type Err = serde::de::value::Error;

    fn from_str(said: &str) -> Result<Self, Self::Err> {
        Self::deserialize(said.into_deserializer())
    }
}

/// `data` of an error: its kind, and what the exception of that kind holds.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ErrorData {
    pub kind: ErrorKind,
    /// The whole message, where the error's own was cut.
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub message: Option<String>,
    /// Of `Raised`: the qualified name of the exception's class.
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub r#type: Option<String>,
    /// Of `flow.run` failing by an `hmz.sdk.Refused`, whatever its kind: the class of `hmz.flows`
    /// outside `BudgetExceeded` it was raised from, or "".
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub refused: Option<String>,
    /// The worker's token for an exception it holds and is to raise again.
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub raised: Option<String>,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub traceback: Option<String>,
    /// Of `BudgetExceeded` and those under it.
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub own: Option<bool>,
    #[serde(default, deserialize_with = "present_whole")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub returncode: Option<i64>,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub stdout: Option<String>,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub stderr: Option<String>,
    /// Of `ParamsError`: each value refused.
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub errors: Option<Vec<Refused>>,
}

impl ErrorData {
    pub fn new(kind: ErrorKind) -> Self {
        Self {
            kind,
            message: None,
            r#type: None,
            refused: None,
            raised: None,
            traceback: None,
            own: None,
            returncode: None,
            stdout: None,
            stderr: None,
            errors: None,
        }
    }

    /// The error with this data. A message over [`LONGEST_MESSAGE`] goes whole into the data.
    pub fn fault(mut self, message: impl Into<String>) -> Fault {
        let mut message = message.into();
        if let Some((end, _)) = message.char_indices().nth(LONGEST_MESSAGE) {
            let cut = message[..end].to_owned();
            self.message = Some(std::mem::replace(&mut message, cut));
        }
        Fault {
            code: self.kind.code(),
            message,
            data: serde_json::to_value(self).ok(),
        }
    }
}

impl TryFrom<&Fault> for ErrorData {
    type Error = serde_json::Error;

    fn try_from(fault: &Fault) -> Result<Self, Self::Error> {
        Self::deserialize(fault.data.as_ref().unwrap_or(&Value::Null))
    }
}

/// The contract's `Fault`: one value refused, as pydantic states it.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Refused {
    pub path: Vec<Step>,
    pub message: String,
}

/// One step of the path to a value: a member's name, or an item's index.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(untagged)]
pub enum Step {
    Name(String),
    Index(#[serde(deserialize_with = "whole")] i64),
}

/// No answer beyond the fact of it.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Nothing {}

/// What stands in place of a string or JSON value kept as a blob.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Blob {
    #[serde(rename = "$blob")]
    pub blob: BlobName,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct BlobName {
    pub id: Id,
    #[serde(deserialize_with = "whole")]
    pub size: u64,
    /// In lowercase hex.
    pub sha256: String,
}

/// Bytes as they travel, in base64.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(transparent)]
pub struct Bytes(pub String);

impl Bytes {
    pub fn of(data: &[u8]) -> Self {
        Self(STANDARD.encode(data))
    }

    pub fn decode(&self) -> Result<Vec<u8>, DecodeError> {
        STANDARD.decode(&self.0)
    }
}

/// An opaque id the daemon made, good until the worker ends.
pub type Id = String;

/// One JSON value as the text the worker wrote, kept and given back byte for byte.
pub type JsonText = String;

/// A JSON Schema, draft 2020-12.
pub type Schema = Map<String, Value>;

/// A number. One JSON has no way to write travels as a string.
#[derive(Debug, Clone, Copy, PartialEq, PartialOrd, Serialize, Deserialize)]
#[serde(from = "Written", into = "Written")]
pub struct Num(pub f64);

#[derive(Serialize, Deserialize)]
#[serde(untagged)]
enum Written {
    Finite(f64),
    Not(NotFinite),
}

#[derive(Serialize, Deserialize)]
#[serde(remote = "Self")]
enum NotFinite {
    #[serde(rename = "Infinity")]
    Above,
    #[serde(rename = "-Infinity")]
    Below,
    #[serde(rename = "NaN")]
    Nan,
}

impl From<Written> for Num {
    fn from(written: Written) -> Self {
        Self(match written {
            Written::Finite(number) => number,
            Written::Not(NotFinite::Above) => f64::INFINITY,
            Written::Not(NotFinite::Below) => f64::NEG_INFINITY,
            Written::Not(NotFinite::Nan) => f64::NAN,
        })
    }
}

impl From<Num> for Written {
    fn from(Num(number): Num) -> Self {
        if number.is_finite() {
            Self::Finite(number)
        } else if number.is_nan() {
            Self::Not(NotFinite::Nan)
        } else if number > 0.0 {
            Self::Not(NotFinite::Above)
        } else {
            Self::Not(NotFinite::Below)
        }
    }
}

/// The id of a call, which whoever makes the call picks.
#[derive(Debug, Clone, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(untagged)]
pub enum RequestId {
    Text(String),
    Number(#[serde(deserialize_with = "whole")] i64),
}

/// An object whose members are all of one type, in the order they were written.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Members<T>(Vec<(String, T)>);

impl<T> Members<T> {
    pub fn get(&self, name: &str) -> Option<&T> {
        self.iter()
            .find(|(held, _)| *held == name)
            .map(|(_, one)| one)
    }

    pub fn iter(&self) -> impl Iterator<Item = (&str, &T)> {
        self.0.iter().map(|(name, one)| (name.as_str(), one))
    }
}

impl<T> Default for Members<T> {
    fn default() -> Self {
        Self(Vec::new())
    }
}

/// Of two members of one name, the later stands in the place of the first.
impl<T> FromIterator<(String, T)> for Members<T> {
    fn from_iter<I: IntoIterator<Item = (String, T)>>(all: I) -> Self {
        let mut held: Vec<(String, T)> = Vec::new();
        let mut places = HashMap::new();
        for (name, one) in all {
            match places.get(&name) {
                Some(&place) => held[place] = (name, one),
                None => {
                    places.insert(name.clone(), held.len());
                    held.push((name, one));
                }
            }
        }
        Self(held)
    }
}

impl<T> IntoIterator for Members<T> {
    type Item = (String, T);
    type IntoIter = std::vec::IntoIter<(String, T)>;

    fn into_iter(self) -> Self::IntoIter {
        self.0.into_iter()
    }
}

impl<T: Serialize> Serialize for Members<T> {
    fn serialize<S: Serializer>(&self, to: S) -> Result<S::Ok, S::Error> {
        to.collect_map(self.iter())
    }
}

impl<'de, T: serde::de::DeserializeOwned> Deserialize<'de> for Members<T> {
    fn deserialize<D: Deserializer<'de>>(from: D) -> Result<Self, D::Error> {
        Map::deserialize(from)?
            .into_iter()
            .map(|(name, one)| Ok((name, T::deserialize(one).map_err(D::Error::custom)?)))
            .collect()
    }
}

/// A member that is there to say `true` and is never `false`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(try_from = "bool", into = "bool")]
pub struct True;

impl TryFrom<bool> for True {
    type Error = &'static str;

    fn try_from(said: bool) -> Result<Self, Self::Error> {
        said.then_some(Self).ok_or("only true may be said")
    }
}

impl From<True> for bool {
    fn from(_: True) -> Self {
        true
    }
}

/// How an agent reaches a reflective tool.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(remote = "Self", rename_all = "snake_case")]
pub enum Mode {
    Mcp,
    Cli,
}

/// What an agent may touch: `hmz.flows.Permission`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Permission {
    pub preset: Preset,
    pub network: bool,
    pub granular: Vec<Grant>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(remote = "Self", rename_all = "kebab-case")]
pub enum Preset {
    ReadOnly,
    WorkspaceWrite,
    DangerFullAccess,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Grant {
    pub path: String,
    pub access: Access,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(remote = "Self", rename_all = "snake_case")]
pub enum Access {
    None,
    Read,
    Write,
}

/// `hmz.flows.Budget`. A limit left out is no limit.
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Budget {
    /// In seconds.
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub duration: Option<f64>,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub cost: Option<Num>,
    #[serde(default, deserialize_with = "present_whole")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub output_tokens: Option<u64>,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub graceful: Option<Graceful>,
}

/// Which limits let a turn under way end first.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Graceful {
    pub duration: bool,
    pub cost: bool,
    pub output_tokens: bool,
}

/// `hmz.flows.Usage`.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Usage {
    /// In seconds.
    pub duration: f64,
    pub cost: Num,
    #[serde(deserialize_with = "whole")]
    pub output_tokens: u64,
    pub cost_complete: bool,
    pub cost_accounted: bool,
    pub api_equivalent: Num,
}

/// Of a machine: memory in bytes, `gpu_memory` per GPU.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Amounts {
    #[serde(default, deserialize_with = "present_whole")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub cpu_count: Option<u64>,
    #[serde(default, deserialize_with = "present_whole")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub memory: Option<u64>,
    #[serde(default, deserialize_with = "present_whole")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub gpu_count: Option<u64>,
    #[serde(default, deserialize_with = "present_whole")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub gpu_memory: Option<u64>,
}

/// A reflective tool as a harness is told of it. Its function stays in the worker.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Tool {
    pub name: String,
    pub about: String,
    pub mode: Mode,
    /// Of an `mcp` tool: what it takes.
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub takes: Option<Schema>,
}

/// One role of an `AgentCollection`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct AgentRole {
    pub name: String,
    pub required: bool,
    /// Whether it takes a sequence of agents.
    pub multiple: bool,
    pub outworlder: bool,
    /// The harness it is bound to, where it is.
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub harness: Option<String>,
    /// The mixins it declares, by their class names.
    pub capabilities: Vec<String>,
    pub permission: Permission,
    pub skills: Vec<String>,
    pub tools: Vec<Tool>,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub default_agent: Option<String>,
}

/// One role of an `EnvCollection`, the env type of a pool, or a `flow_env`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct EnvRole {
    pub name: String,
    pub required: bool,
    pub local: bool,
    /// The driver it is bound to, where it is.
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub driver: Option<String>,
    /// The mixins it declares, by their class names.
    pub capabilities: Vec<String>,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub amounts: Option<Amounts>,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub image: Option<String>,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub default_env: Option<String>,
}

/// One role of an `EnvPoolCollection`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct PoolRole {
    pub name: String,
    pub required: bool,
    pub env: EnvRole,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub max: Option<Amounts>,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub total: Option<Amounts>,
}

/// What a flow declares.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct FlowSpec {
    /// Its place, `:` and its entry.
    pub r#ref: String,
    pub name: String,
    pub description: String,
    pub hidden: bool,
    pub resumable: bool,
    /// The directory of its files on the worker's machine.
    pub at: String,
    pub params: Schema,
    pub agents: Vec<AgentRole>,
    pub envs: Vec<EnvRole>,
    pub pools: Vec<PoolRole>,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub flow_env: Option<EnvRole>,
    /// The digest of the files of a package named by a path, as this load found them.
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub files: Option<String>,
}

/// An agent handed to one call.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct AgentHandle {
    pub agent: Id,
    pub role: String,
    pub harness: String,
    pub provider: String,
    pub model: String,
    pub effort: String,
    pub capabilities: Vec<String>,
    pub permission: Permission,
    pub skills: Vec<String>,
}

/// An outworlder handed to one call.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct OutworlderHandle {
    /// None for one the worker made.
    #[serde(deserialize_with = "nullable")]
    pub outworlder: Option<Id>,
    pub role: String,
    pub made: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(untagged)]
pub enum Handed {
    Agent(AgentHandle),
    Outworlder(OutworlderHandle),
}

/// What is handed to one agent role.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(untagged)]
pub enum HandedAgent {
    One(Handed),
    Many(Vec<Handed>),
}

/// An environment handed to one call, acquired or derived.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct EnvHandle {
    pub env: Id,
    pub role: String,
    pub workdir: String,
    /// Equal exactly where the machines are.
    pub machine: String,
    /// How it was derived and from what, as the digest of a call names it.
    pub chain: String,
    pub capabilities: Vec<String>,
}

/// A pool handed to one call.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct PoolHandle {
    pub pool: Id,
    pub role: String,
    /// What an environment of it is granted.
    pub capabilities: Vec<String>,
    pub max: Amounts,
    pub total: Amounts,
}

/// What a caller gives one role: an id of its own, or an outworlder the worker made.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", untagged, deny_unknown_fields)]
pub enum Given {
    Id(Id),
    Made { made: True },
}

/// What a caller gives one agent role.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(untagged)]
pub enum GivenAgent {
    One(Given),
    Many(Vec<Given>),
}

/// A conversation kept in a state.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Kept {
    pub harness: String,
    pub id: String,
    pub at: String,
    pub role: String,
}

/// What a command came to, its output decoded as UTF-8 with replacement.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ExecResult {
    #[serde(deserialize_with = "whole")]
    pub returncode: i64,
    pub stdout: String,
    pub stderr: String,
}

/// One context block of `hmz.flows`, as pydantic dumps it.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Block {
    pub r#type: String,
    #[serde(flatten)]
    pub rest: Map<String, Value>,
}

/// The moments a hook hangs on.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(remote = "Self", rename_all = "snake_case")]
pub enum Hook {
    SessionStart,
    UserPromptSubmit,
    PreToolUse,
    PermissionRequest,
    Notification,
    Stop,
    SessionEnd,
    SubagentStart,
    SubagentStop,
    AskUser,
}

/// What a hook is given.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(
    remote = "Self",
    tag = "hook",
    rename_all = "snake_case",
    deny_unknown_fields
)]
pub enum Moment {
    SessionStart {},
    UserPromptSubmit {
        prompt: String,
    },
    PreToolUse {
        tool: String,
        input: Map<String, Value>,
    },
    PermissionRequest {
        tool: String,
        input: Map<String, Value>,
    },
    Notification {
        message: String,
    },
    Stop {
        said: String,
        /// How often this turn went on already because a hook blocked its end.
        #[serde(deserialize_with = "whole")]
        again: u64,
    },
    SessionEnd {},
    SubagentStart {
        subagent: String,
        task: String,
    },
    SubagentStop {
        subagent: String,
        said: String,
    },
    AskUser {
        question: String,
        options: Vec<String>,
    },
}

/// What a hook returned.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(
    remote = "Self",
    tag = "hook",
    rename_all = "snake_case",
    deny_unknown_fields
)]
pub enum Verdict {
    SessionStart {
        context: String,
    },
    UserPromptSubmit {
        block: bool,
        reason: String,
        context: String,
    },
    PreToolUse {
        block: bool,
        reason: String,
    },
    PermissionRequest {
        allow: bool,
        reason: String,
    },
    Notification {},
    Stop {
        block: bool,
        reason: String,
    },
    SessionEnd {},
    SubagentStart {
        context: String,
    },
    SubagentStop {
        block: bool,
        reason: String,
    },
    AskUser {
        #[serde(deserialize_with = "nullable")]
        answer: Option<String>,
    },
}

macro_rules! hooks {
    ($of:ident: $($hook:ident)*) => {
        impl $of {
            pub fn hook(&self) -> Hook {
                match self {
                    $(Self::$hook { .. } => Hook::$hook,)*
                }
            }
        }
    };
    ($($of:ident)*) => {
        $(hooks! {
            $of: SessionStart UserPromptSubmit PreToolUse PermissionRequest Notification Stop
                SessionEnd SubagentStart SubagentStop AskUser
        })*
    };
}

hooks! { Moment Verdict }

/// The first line of a connection, which has no answer.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct CallbackHelloParams {
    pub token: String,
}

/// Either side gives up a call it made.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct RpcCancelParams {
    pub id: RequestId,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct WorkerTakeParams {
    /// Any text here, for one that is not [`PROTOCOL`] to be answered `ProtocolMismatch`.
    pub protocol: String,
    /// In seconds, up to [`LONGEST_WAIT`]; [`WAIT`] where left out.
    #[serde(default, deserialize_with = "present_whole")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub wait: Option<u64>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct WorkerTakeResult {
    pub calls: Vec<HandedOut>,
    pub stop: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self")]
enum Version {
    #[serde(rename = "2.0")]
    Two,
}

/// Reads a call whose method is text, where serde takes an object of one null for it too.
fn called<'de, D: Deserializer<'de>>(from: D) -> Result<WorkerCall, D::Error> {
    #[derive(Serialize, Deserialize)]
    struct Called {
        method: String,
        params: Map<String, Value>,
    }

    let called = serde_json::to_value(Called::deserialize(from)?).map_err(D::Error::custom)?;
    WorkerCall::deserialize(called).map_err(D::Error::custom)
}

/// One message of the daemon's, as `worker.take` hands it out.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct HandedOut {
    jsonrpc: Version,
    /// None for a notification.
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub id: Option<RequestId>,
    #[serde(flatten, deserialize_with = "called")]
    pub call: WorkerCall,
}

impl HandedOut {
    pub fn new(id: Option<RequestId>, call: WorkerCall) -> Self {
        Self {
            jsonrpc: Version::Two,
            id,
            call,
        }
    }
}

/// What the daemon asks of a worker. The last two are notifications.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "method", content = "params")]
pub enum WorkerCall {
    /// Answered with a [`FlowSpec`].
    #[serde(rename = "flow.describe")]
    FlowDescribe(FlowDescribeParams),
    #[serde(rename = "flow.params")]
    FlowParams(FlowParamsParams),
    #[serde(rename = "flow.run")]
    FlowRun(Box<FlowRunParams>),
    /// Answered with a [`Verdict`].
    #[serde(rename = "hook.fire")]
    HookFire(HookFireParams),
    #[serde(rename = "tool.call")]
    ToolCall(ToolCallParams),
    #[serde(rename = "cli.run")]
    CliRun(CliRunParams),
    #[serde(rename = "answer.check")]
    AnswerCheck(AnswerCheckParams),
    #[serde(rename = "rpc.cancel")]
    RpcCancel(RpcCancelParams),
    #[serde(rename = "call.expire")]
    CallExpire(CallExpireParams),
}

impl WorkerCall {
    pub fn method(&self) -> &'static str {
        match self {
            Self::FlowDescribe(_) => method::FLOW_DESCRIBE,
            Self::FlowParams(_) => method::FLOW_PARAMS,
            Self::FlowRun(_) => method::FLOW_RUN,
            Self::HookFire(_) => method::HOOK_FIRE,
            Self::ToolCall(_) => method::TOOL_CALL,
            Self::CliRun(_) => method::CLI_RUN,
            Self::AnswerCheck(_) => method::ANSWER_CHECK,
            Self::RpcCancel(_) => method::RPC_CANCEL,
            Self::CallExpire(_) => method::CALL_EXPIRE,
        }
    }
}

/// What a [`WorkerCall`] came to.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(try_from = "Done", into = "Done")]
pub struct WorkerDoneParams {
    pub id: RequestId,
    /// The result as the method of that call states it, or its error.
    pub outcome: Result<Value, DoneError>,
}

#[derive(Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
struct Done {
    id: RequestId,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    result: Option<Value>,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    error: Option<DoneError>,
}

impl TryFrom<Done> for WorkerDoneParams {
    type Error = &'static str;

    fn try_from(done: Done) -> Result<Self, Self::Error> {
        let outcome = match (done.result, done.error) {
            (Some(result), None) => Ok(result),
            (None, Some(error)) => Err(error),
            _ => return Err("exactly one of result and error is to be there"),
        };
        Ok(Self {
            id: done.id,
            outcome,
        })
    }
}

impl From<WorkerDoneParams> for Done {
    fn from(done: WorkerDoneParams) -> Self {
        let (result, error) = match done.outcome {
            Ok(result) => (Some(result), None),
            Err(error) => (None, Some(error)),
        };
        Self {
            id: done.id,
            result,
            error,
        }
    }
}

/// The error a worker answers a call with.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct DoneError {
    #[serde(deserialize_with = "whole")]
    pub code: i64,
    pub message: String,
    pub data: ErrorData,
}

impl From<DoneError> for Fault {
    fn from(error: DoneError) -> Self {
        Self {
            code: error.code,
            message: error.message,
            data: serde_json::to_value(error.data).ok(),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct BlobCreateParams {
    #[serde(deserialize_with = "whole")]
    pub size: u64,
    /// In lowercase hex.
    pub sha256: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct BlobCreateResult {
    pub id: Id,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct BlobWriteParams {
    pub blob: Id,
    #[serde(deserialize_with = "whole")]
    pub offset: u64,
    /// At most [`PIECE`] of them.
    pub data: Bytes,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct BlobReadParams {
    pub blob: Id,
    #[serde(deserialize_with = "whole")]
    pub offset: u64,
    /// From 1 to [`PIECE`].
    #[serde(deserialize_with = "whole")]
    pub length: u64,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct BlobReadResult {
    pub data: Bytes,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct BlobCloseParams {
    pub blob: Id,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct FlowFetchParams {
    /// An id, with its version where it has one and without an entry.
    pub id: String,
}

/// Where the files of a flow named by an id are on the worker's machine.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct FlowFetchResult {
    /// The directory of its package.
    pub at: String,
    /// That of its checkout, or of the copy its setup ran in.
    pub root: String,
    pub commit: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct DriverGetParams {
    pub r#type: DriverType,
    pub id: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(remote = "Self", rename_all = "snake_case")]
pub enum DriverType {
    Harness,
    Env,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", untagged, deny_unknown_fields)]
pub enum DriverGetResult {
    Harness {
        agent_mixins: Vec<String>,
        /// How it reaches reflective tools.
        reflective: Vec<Mode>,
        /// Whether its turns take an env.
        environment: bool,
    },
    Env {
        env_mixins: Vec<EnvMixin>,
        pool: Pool,
    },
}

/// What a driver states an environment with.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(remote = "Self", rename_all = "snake_case")]
pub enum EnvMixin {
    Cpu,
    Memory,
    Gpu,
    Image,
}

/// The pool a driver has.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(remote = "Self", rename_all = "snake_case")]
pub enum Pool {
    Accelerated,
    Compute,
    None,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct CallBeginParams {
    /// The calling call; of the top call, the one `flow.run` names.
    pub parent: Id,
    pub flow: FlowSpec,
    pub task: String,
    /// What a resumed call is found by. The top call has none.
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub digest: Option<String>,
    pub agents: Members<GivenAgent>,
    pub envs: Members<Id>,
    pub pools: Members<Id>,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub budget: Option<Budget>,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub flow_env: Option<Id>,
    pub default_env: Id,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct CallBeginResult {
    pub call: Id,
    pub resumed: bool,
    /// None for a flow that is not resumable.
    #[serde(deserialize_with = "nullable")]
    pub state: Option<Members<JsonText>>,
    pub agents: Members<HandedAgent>,
    pub envs: Members<EnvHandle>,
    pub pools: Members<PoolHandle>,
    pub default_env: EnvHandle,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct CallEndParams {
    pub call: Id,
    /// Whether it returned.
    pub ok: bool,
    /// What one that did not ended by.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub cause: Option<Cause>,
}

/// What a called flow that did not return ended by.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(remote = "Self", rename_all = "kebab-case")]
pub enum Cause {
    /// A `BudgetExceeded`.
    Spent,
    /// Its caller gave it up.
    Cancelled,
    Raised,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct CallStatusParams {
    pub call: Id,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct CallStatusResult {
    pub budget: Budget,
    pub usage: Usage,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct CallCheckParams {
    pub call: Id,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub budget: Option<Budget>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct CallProgressParams {
    pub call: Id,
    pub done: Num,
    /// Left out, the last one said stays.
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub total: Option<Num>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct StateSetParams {
    pub call: Id,
    pub key: String,
    pub value: JsonText,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct StateDeleteParams {
    pub call: Id,
    pub key: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ArtifactAddParams {
    pub call: Id,
    pub name: String,
    pub data: Bytes,
}

/// None keeps what the agent has.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct AgentDeriveParams {
    pub agent: Id,
    #[serde(deserialize_with = "nullable")]
    pub permission: Option<Permission>,
    #[serde(deserialize_with = "nullable")]
    pub skills: Option<Vec<String>>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct AgentHookParams {
    pub agent: Id,
    pub hook: Hook,
    pub hung: bool,
}

/// At most one of `fork_of` and `kept` may be there.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct SessionOpenParams {
    pub agent: Id,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub fork_of: Option<Id>,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub kept: Option<Kept>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct SessionOpenResult {
    pub session: Id,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct SessionCloseParams {
    pub session: Id,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct SessionStatusParams {
    pub session: Id,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct SessionStatusResult {
    pub usage: Usage,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct SessionKeepParams {
    /// The call whose state it goes in.
    pub call: Id,
    pub session: Id,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct AgentRunParams {
    pub agent: Id,
    pub session: Id,
    pub prompt: String,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub env: Option<Id>,
    /// What is used where `env` is left out.
    pub default_env: Id,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub harness_env: Option<Id>,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub output_schema: Option<Schema>,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub budget: Option<Budget>,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub effort: Option<String>,
}

/// The agent's last message.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct AgentRunResult {
    pub text: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct AgentSteerParams {
    pub agent: Id,
    pub session: Id,
    pub prompt: String,
    /// Whether the harness is left to come to it, and not cut off.
    pub queued: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct EnvStatusParams {
    pub env: Id,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct EnvStatusResult {
    pub available: bool,
}

/// One thing a machine has so much of.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", rename_all = "snake_case")]
pub enum Amount {
    CpuCount,
    /// In bytes.
    Memory,
    GpuCount,
    /// Of the smallest GPU, in bytes.
    GpuMemory,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct EnvAmountParams {
    pub env: Id,
    pub of: Amount,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct EnvAmountResult {
    #[serde(deserialize_with = "whole")]
    pub amount: u64,
}

/// Exactly one of `argv` and `script` is to be there.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct EnvExecParams {
    pub env: Id,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub argv: Option<Vec<String>>,
    /// Run as `bash -c`.
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub script: Option<String>,
    /// In seconds; 0 and left out are none.
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub timeout: Option<f64>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct EnvSetenvParams {
    pub env: Id,
    pub name: String,
    /// None unsets it.
    #[serde(deserialize_with = "nullable")]
    pub value: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct EnvReadParams {
    pub env: Id,
    pub path: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct EnvReadResult {
    pub data: Bytes,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct EnvWriteParams {
    pub env: Id,
    pub path: String,
    pub data: Bytes,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct EnvDeriveParams {
    pub env: Id,
    pub how: Derivation,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(
    remote = "Self",
    tag = "kind",
    rename_all = "snake_case",
    deny_unknown_fields
)]
pub enum Derivation {
    Subdir {
        subdir: String,
    },
    Worktree {
        #[serde(default, deserialize_with = "present")]
        #[serde(skip_serializing_if = "Option::is_none")]
        r#ref: Option<String>,
        #[serde(default, deserialize_with = "present")]
        #[serde(skip_serializing_if = "Option::is_none")]
        dir: Option<String>,
    },
    TempClone {
        id: String,
    },
    Scratch {
        id: String,
        /// The mixins of `as_`, where given.
        #[serde(default, deserialize_with = "present")]
        #[serde(skip_serializing_if = "Option::is_none")]
        capabilities: Option<Vec<String>>,
    },
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct EnvDestroyParams {
    pub env: Id,
    pub kind: Destroyed,
    pub id: String,
}

/// The derivations that are there to be destroyed.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(remote = "Self", rename_all = "snake_case")]
pub enum Destroyed {
    TempClone,
    Scratch,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct EnvReleaseParams {
    pub env: Id,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct EnvSnapshotParams {
    pub env: Id,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub name: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct EnvSnapshotResult {
    pub r#ref: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct EnvRewindParams {
    pub env: Id,
    pub r#ref: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct EnvSnapshotsParams {
    pub env: Id,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct EnvSnapshotsResult {
    pub refs: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct PoolAcquireParams {
    pub call: Id,
    pub pool: Id,
    pub amounts: Amounts,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct OutworlderOpenParams {
    pub outworlder: Id,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub face: Option<Face>,
}

/// The page an outworlder is shown.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Face {
    pub html: String,
    pub title: String,
    pub hash: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct OutworlderOpenResult {
    pub session: Id,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct OutworlderRunParams {
    pub outworlder: Id,
    pub session: Id,
    pub prompt: String,
    pub context: Vec<Block>,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub output_schema: Option<Schema>,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub budget: Option<Budget>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", untagged, deny_unknown_fields)]
pub enum OutworlderRunResult {
    /// The answer to an ask without an `output_schema`.
    Text {
        text: String,
    },
    /// The answer to one with it.
    Value {
        value: Value,
    },
    Away {
        away: True,
    },
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct OutworlderShowParams {
    pub outworlder: Id,
    pub session: Id,
    pub context: Vec<Block>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct OutworlderStatusParams {
    pub outworlder: Id,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct OutworlderStatusResult {
    pub away: bool,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ProfileWriteParams {
    pub samples: Vec<Sample>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Sample {
    /// When it began, in seconds since the epoch by the worker's clock.
    pub t: f64,
    /// How long it was, in seconds.
    pub dt: f64,
    /// Outermost first, each `<function> <file>:<line>`.
    pub stack: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct FlowDescribeParams {
    /// The directory of the flow's `hmz.toml` on the worker's machine.
    pub at: String,
    pub entry: String,
    /// The id without its version and entry, for a flow named by an id.
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub place: Option<String>,
    /// The directory of its checkout, for a flow named by an id.
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub root: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct FlowParamsParams {
    pub at: String,
    pub entry: String,
    /// The id without its version and entry, for a flow named by an id.
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub place: Option<String>,
    /// The directory of its checkout, for a flow named by an id.
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub root: Option<String>,
    pub params: Map<String, Value>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct FlowParamsResult {
    /// As the flow's model writes them.
    pub params: Map<String, Value>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct FlowRunParams {
    pub at: String,
    pub entry: String,
    /// The id without its version and entry, for a flow named by an id.
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub place: Option<String>,
    /// The directory of its checkout, for a flow named by an id.
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub root: Option<String>,
    /// The parent the top call names.
    pub call: Id,
    pub attempt: String,
    pub task: String,
    /// As they were given to the epic, not as `flow.params` answered them.
    pub params: Map<String, Value>,
    pub agents: Members<GivenAgent>,
    pub envs: Members<Id>,
    pub pools: Members<Id>,
    #[serde(default, deserialize_with = "present")]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub flow_env: Option<Id>,
    pub default_env: Id,
    /// Whether to sample the run.
    pub profile: bool,
}

/// What the flow returned.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct FlowRunResult {
    pub value: Value,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct HookFireParams {
    pub session: Id,
    pub moment: Moment,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ToolCallParams {
    pub session: Id,
    pub tool: String,
    pub arguments: Map<String, Value>,
}

/// What the agent reads.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ToolCallResult {
    pub text: String,
    pub failed: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct CliRunParams {
    pub session: Id,
    pub tool: String,
    pub argv: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct CliRunResult {
    #[serde(deserialize_with = "whole")]
    pub code: i64,
    pub out: String,
    pub err: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct AnswerCheckParams {
    /// The id of the `outworlder.run` it answers.
    pub ask: RequestId,
    pub value: Value,
}

/// None refused: the answer is taken.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct AnswerCheckResult {
    pub errors: Vec<Refused>,
}

/// The deadline of a flow call has passed.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct CallExpireParams {
    pub call: Id,
    pub message: String,
}
