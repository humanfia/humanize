//! The messages of `protocol/harnessdriver/openrpc.json`: what `hmz-daemon`, the owner, and a
//! harness-driver process say to each other.
//!
//! A member that may be absent is an `Option` left out while `None`; its doc says what absent
//! stands for where that is not empty, false or null. One that is always there and may be null
//! is an `Option` written as null. What the document does not allow is refused as it is read, and
//! not as it is written; only that a time is one is not looked at. An integer is one of 64 bits.
//!
//! Blobs are put back before a message is read as one of these, and taken out after it is written
//! ([`crate::wire::blob::Blobs`]).

use std::collections::BTreeMap;
use std::fmt;
use std::str::FromStr;

use serde::de::{Error as _, Visitor, value};
use serde::{Deserialize, Deserializer, Serialize, Serializer};
use serde_json::{Map, Number, Value};

use crate::wire::Fault;
use crate::wire::fault::code;

/// The wire this speaks: `protocol` of `driver.hello` and of its answer.
pub const PROTOCOL: &str = "1";
/// The most bytes of a blob one `blob.write` or `blob.read` carries, and of its input one
/// `process.write`.
pub const PIECE: u64 = 8_388_608;
/// The most bytes one `process.output` carries.
pub const OUTPUT: usize = 262_144;

/// The names of the methods and the notifications.
pub mod method {
    // Owner to driver.
    pub const DRIVER_HELLO: &str = "driver.hello";
    pub const DRIVER_PREPARE: &str = "driver.prepare";
    pub const DRIVER_INFO: &str = "driver.info";
    pub const INSTALL_CHECK: &str = "install.check";
    pub const ACCOUNT_CHECK: &str = "account.check";
    pub const MODELS_LIST: &str = "models.list";
    pub const SKILLS_LIST: &str = "skills.list";
    pub const TRACES_COLLECT: &str = "traces.collect";
    pub const SESSIONS_ADOPT_LIST: &str = "sessions.adopt.list";
    pub const MIRROR_PROGRAMS: &str = "mirror.programs";
    pub const TALLY_PARSE: &str = "tally.parse";
    pub const AGENT_CHECK: &str = "agent.check";
    pub const SESSION_OPEN: &str = "session.open";
    pub const SESSION_MOVE: &str = "session.move";
    pub const SESSION_KEEP: &str = "session.keep";
    pub const SESSION_NATIVES: &str = "session.natives";
    pub const SESSION_FENCE: &str = "session.fence";
    pub const SESSION_CLOSE: &str = "session.close";
    pub const TURN_START: &str = "turn.start";
    pub const TURN_STEER: &str = "turn.steer";
    pub const PROCESS_OUTPUT: &str = "process.output";
    pub const PROCESS_EXITED: &str = "process.exited";

    // Driver to owner.
    pub const HOOK_INVOKE: &str = "hook.invoke";
    pub const TOOL_INVOKE: &str = "tool.invoke";
    pub const SESSION_RECORD: &str = "session.record";
    pub const HOME_OPEN: &str = "home.open";
    pub const HOME_WRITE: &str = "home.write";
    pub const HOME_CLOSE: &str = "home.close";
    pub const PROCESS_START: &str = "process.start";
    pub const PROCESS_RUN: &str = "process.run";
    pub const PROCESS_WRITE: &str = "process.write";
    pub const PROCESS_SIGNAL: &str = "process.signal";
    pub const PROCESS_STOP: &str = "process.stop";
    pub const PROCESS_LOOK: &str = "process.look";
    pub const WORK_READ: &str = "work.read";
    pub const BLOB_CREATE: &str = "blob.create";
    pub const BLOB_WRITE: &str = "blob.write";
    pub const BLOB_READ: &str = "blob.read";
    pub const BLOB_CLOSE: &str = "blob.close";

    // Notifications: the first of either side, the others of the driver.
    pub const RPC_CANCEL: &str = "rpc.cancel";
    pub const TURN_EVENT: &str = "turn.event";
    pub const TURN_USAGE: &str = "turn.usage";
    pub const TURN_PROCESS: &str = "turn.process";
    pub const TURN_PRINTED: &str = "turn.printed";
}

/// A member that may be absent but not null.
mod some {
    use serde::{Deserialize, Deserializer, Serialize, Serializer};

    pub fn serialize<S: Serializer, T: Serialize>(
        one: &Option<T>,
        to: S,
    ) -> Result<S::Ok, S::Error> {
        one.serialize(to)
    }

    pub fn deserialize<'de, D: Deserializer<'de>, T: Deserialize<'de>>(
        from: D,
    ) -> Result<Option<T>, D::Error> {
        T::deserialize(from).map(Some)
    }
}

/// Reads a member that may be null but not absent, which serde takes for null unless told.
fn nullable<'de, D: Deserializer<'de>, T: Deserialize<'de>>(
    from: D,
) -> Result<Option<T>, D::Error> {
    Option::deserialize(from)
}

/// Reads an integer, which `4.0` is too.
fn whole<'de, D: Deserializer<'de>, T: TryFrom<i128>>(from: D) -> Result<T, D::Error> {
    integer(&Number::deserialize(from)?)
}

fn integer<E: serde::de::Error, T: TryFrom<i128>>(said: &Number) -> Result<T, E> {
    let float = || said.as_f64().filter(|float| float.fract() == 0.0);
    said.as_i128()
        .or_else(|| float().map(|float| float as i128))
        .and_then(|read| T::try_from(read).ok())
        .ok_or_else(|| E::custom(format!("{said} is no integer that is taken here")))
}

/// [`whole`], of a member that may be absent but not null.
fn some_whole<'de, D, T>(from: D) -> Result<Option<T>, D::Error>
where
    D: Deserializer<'de>,
    T: TryFrom<i128>,
{
    whole(from).map(Some)
}

/// A list of integers that may be absent but not null.
fn some_wholes<'de, D, T>(from: D) -> Result<Option<Vec<T>>, D::Error>
where
    D: Deserializer<'de>,
    T: TryFrom<i128>,
{
    let said = Vec::<Number>::deserialize(from)?;
    said.iter().map(integer).collect::<Result<_, _>>().map(Some)
}

/// [`whole`], of a member that may be null but not absent.
fn nullable_whole<'de, D, T>(from: D) -> Result<Option<T>, D::Error>
where
    D: Deserializer<'de>,
    T: TryFrom<i128>,
{
    let said = Option::<Number>::deserialize(from)?;
    said.map(|one| integer(&one)).transpose()
}

/// Gives nothing but an object, where serde would take an array of the members too.
struct Object<D>(D);

impl<'de, D: Deserializer<'de>> Deserializer<'de> for Object<D> {
    type Error = D::Error;

    fn deserialize_any<V: Visitor<'de>>(self, to: V) -> Result<V::Value, D::Error> {
        self.0.deserialize_map(to)
    }

    serde::forward_to_deserialize_any! {
        bool i8 i16 i32 i64 i128 u8 u16 u32 u64 u128 f32 f64 char str string bytes byte_buf option
        unit unit_struct newtype_struct seq tuple tuple_struct map struct enum identifier
        ignored_any
    }
}

/// How each type is read and written: as serde derives it, from an object alone, whose members
/// are each as said here.
macro_rules! objects {
    ($($name:ident { $($member:ident: $is:expr),* $(,)? } $(=> $whole:expr)?;)*) => {$(
        impl Serialize for $name {
            fn serialize<S: Serializer>(&self, to: S) -> Result<S::Ok, S::Error> {
                Self::serialize(self, to)
            }
        }

        impl<'de> Deserialize<'de> for $name {
            fn deserialize<D: Deserializer<'de>>(from: D) -> Result<Self, D::Error> {
                let read = Self::deserialize(Object(from))?;
                $(if !$is(&read.$member) {
                    let why = concat!("`", stringify!($member), "` is not as the document has it");
                    return Err(D::Error::custom(why));
                })*
                $(if !$whole(&read) {
                    return Err(D::Error::custom(concat!(
                        stringify!($name), " has members that do not go together",
                    )));
                })?
                Ok(read)
            }
        }
    )*};
}

objects! {
    ErrorData {};
    Nothing {};
    Owner { pid: positive };
    Plugin { id: package, root: absolute }
        => |read: &Self| read.format != Format::Python || read.object.is_some();
    Blob {};
    BlobName { id: id, sha256: hash };
    Model { name: filled };
    Way {};
    Ask {};
    Account { name: filled, directory: some(absolute) };
    Profile { name: package, silence: some(|one: &f64| *one > 0.0) };
    Hooked {};
    Bundled {};
    Sign {};
    Launcher {};
    DriverInfo { counts: some(|all: &Vec<String>| distinct(all)) };
    Listing {};
    Accounting {};
    Mirroring {};
    Adoption {};
    Tallying {};
    Installing {};
    Agent {
        harness: filled,
        command: some(|one: &Vec<String>| !one.is_empty() && each(filled)(one)),
        memory_dir: some(absolute),
    };
    Placement { driver: package };
    Anchor { target: filled, shadow: some(absolute) }
        => |read: &Self| read.workspace.is_some() != read.remote_path.is_some();
    PlacedHarness {};
    Permission {};
    Grant {};
    Moment {};
    Verdict {};
    Kept { at: absolute };
    Usage { kinds: kinds, hour: some(counted), tiered: some(all_counted) };
    Charge { session_id: id, turn_id: id };
    Event { session_id: id, turn_id: id };
    TurnProcess { session_id: id, turn_id: id, pid: positive };
    Printed { session_id: id, turn_id: some(id), text: printed };
    TurnResult {};
    NativeCommand {};
    Holder {};
    Limitation {};
    Skill {};
    Action {};
    TraceSession { key: |one: &str| one.find(':').is_some_and(|at| at > 0) };
    Adoptable { log: absolute };
    TallyEntry { kinds: all_counted };
    Prediction {};
    Runs {
        kept: some(absolute),
        given: some(absolute),
        tools: |one: &Vec<String>| !one.is_empty(),
        hook: |one: &Vec<String>| !one.is_empty(),
    };
    Needs { listen: some(each(|one: &i64| (1..=65_535).contains(one))) };
    DriverHelloParams {};
    DriverHelloResult {};
    InstallCheckParams { workspace: absolute };
    InstallCheckResult {};
    AccountCheckParams {};
    AccountCheckResult {};
    ModelsListParams {};
    ModelsListResult {};
    SkillsListParams { workspace: absolute };
    SkillsListResult {};
    TracesCollectParams { home: absolute, workspace: some(absolute) };
    TracesCollectResult {};
    SessionsAdoptListParams { home: absolute, workspace: absolute };
    SessionsAdoptListResult {};
    MirrorProgramsParams {};
    MirrorProgramsResult { programs: each(absolute) };
    TallyParseParams {};
    TallyParseResult {};
    AgentCheckParams { dirs: each(absolute) };
    AgentCheckResult {};
    SessionOpenParams {
        session_id: id,
        hooks: distinct,
        clis: each(command),
        sessions: some(absolute),
        fork_of: some(id),
    };
    GivenSkill { at: absolute };
    ToolOffer {};
    SessionMoveParams { session_id: id };
    SessionMoveResult {};
    SessionKeepParams { session_id: id, sessions: absolute };
    SessionNativesParams { session_id: id };
    SessionNativesResult {};
    SessionFenceParams { session_id: id };
    SessionFenceResult {};
    SessionCloseParams { session_id: id };
    TurnStartParams { session_id: id, turn_id: id, hooks: distinct };
    TurnSteerParams { session_id: id, turn_id: id, text: filled };
    HookInvokeParams { session_id: id, turn_id: id };
    ToolInvokeParams { session_id: id, turn_id: id };
    ToolCall {} => |read: &Self| match read {
        Self::Mcp { tool, .. } | Self::Cli { tool, .. } => filled(tool),
    };
    ToolInvokeResult {};
    SessionRecordParams { session_id: id, conversation: filled };
    HomeOpenParams { session_id: some(id) };
    HomeOpenResult { home: id };
    HomeWriteParams { home: id };
    HomeFile {};
    HomeOwn {};
    HomeCopy {};
    HomeCloseParams { home: id };
    ProcessStartParams {
        session_id: some(id),
        argv: |one: &Vec<String>| !one.is_empty(),
        home: some(id),
    };
    ProcessStartResult { process: id };
    ProcessRunParams {
        session_id: some(id),
        argv: |one: &Vec<String>| !one.is_empty(),
        home: some(id),
        timeout_ms: some(positive),
    };
    ProcessRunResult {};
    ProcessWriteParams { process: id };
    ProcessWriteResult {};
    ProcessSignalParams { process: id, signal: |one: &i32| (1..=64).contains(one) };
    ProcessStopParams { process: id, grace_ms: some(|one: &u64| *one <= 15_000) };
    ProcessStopResult {};
    ProcessLookParams { process: id };
    ProcessLookResult {};
    Looked {};
    WorkReadParams { session_id: id };
    WorkReadResult {};
    ProcessOutputParams { process: id };
    ProcessExitedParams { process: id };
    BlobCreateParams { sha256: hash };
    BlobCreateResult { id: id };
    BlobWriteParams { blob: id };
    BlobReadParams { blob: id, length: |one: &u64| (1..=PIECE).contains(one) };
    BlobReadResult {};
    BlobCloseParams { blob: id };
    RpcCancelParams {};
}

/// Whether a member that is there is so.
fn some<T>(is: impl Fn(&T) -> bool) -> impl Fn(&Option<T>) -> bool {
    move |one| one.as_ref().is_none_or(&is)
}

fn each<T>(is: impl Fn(&T) -> bool) -> impl Fn(&Vec<T>) -> bool {
    move |all| all.iter().all(&is)
}

fn filled<T: AsRef<str> + ?Sized>(one: &T) -> bool {
    !one.as_ref().is_empty()
}

fn absolute<T: AsRef<str> + ?Sized>(one: &T) -> bool {
    one.as_ref().starts_with('/')
}

fn id<T: AsRef<str> + ?Sized>(one: &T) -> bool {
    (1..=128).contains(&one.as_ref().chars().count())
}

/// The id of a package: a-z, then a-z, 0-9 and `-`.
fn package(one: &str) -> bool {
    one.starts_with(|c: char| c.is_ascii_lowercase())
        && one
            .bytes()
            .all(|c| matches!(c, b'a'..=b'z' | b'0'..=b'9' | b'-'))
}

/// The name of a program put on a PATH.
fn command(one: &String) -> bool {
    let within = |c: u8| c.is_ascii_alphanumeric() || matches!(c, b'.' | b'_' | b'-');
    filled(one) && one.bytes().all(within)
}

/// A SHA-256 in lowercase hex.
fn hash(one: &str) -> bool {
    one.len() == 64 && one.bytes().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f'))
}

fn positive(one: &u64) -> bool {
    *one > 0
}

fn printed(one: &str) -> bool {
    one.chars().count() <= Printed::LONGEST
}

fn counted(one: &f64) -> bool {
    *one >= 0.0
}

fn all_counted(all: &BTreeMap<String, f64>) -> bool {
    all.values().all(counted)
}

/// Tokens by kind, a kind being of a-z and `_`.
fn kinds(all: &BTreeMap<String, f64>) -> bool {
    let named = |one: &String| filled(one) && one.bytes().all(|c| matches!(c, b'a'..=b'z' | b'_'));
    all_counted(all) && all.keys().all(named)
}

fn distinct<T: PartialEq>(all: &[T]) -> bool {
    all.iter()
        .enumerate()
        .all(|(at, one)| !all[..at].contains(one))
}

/// A closed set of words, each spelled on the wire as said here.
macro_rules! words {
    ($(
        $(#[$about:meta])*
        $name:ident { $($(#[$says:meta])* $one:ident = $word:tt,)* }
    )*) => {$(
        $(#[$about])*
        #[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize)]
        pub enum $name {
            $($(#[$says])* #[serde(rename = $word)] $one,)*
        }

        impl $name {
            /// Every one, in the document's order.
            pub const ALL: &'static [Self] = &[$(Self::$one,)*];

            pub fn as_str(self) -> &'static str {
                match self {
                    $(Self::$one => $word,)*
                }
            }
        }

        impl<'de> Deserialize<'de> for $name {
            fn deserialize<D: Deserializer<'de>>(from: D) -> Result<Self, D::Error> {
                String::deserialize(from)?.parse().map_err(D::Error::custom)
            }
        }

        impl fmt::Display for $name {
            fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str(self.as_str())
            }
        }

        impl FromStr for $name {
            type Err = value::Error;

            fn from_str(said: &str) -> Result<Self, Self::Err> {
                match said {
                    $($word => Ok(Self::$one),)*
                    _ => Err(value::Error::unknown_variant(said, &[$($word,)*])),
                }
            }
        }
    )*};
}

words! {
    /// The value of `protocol`, which has but one.
    Protocol {
        One = "1",
    }

    /// Who starts every CLI of a driver: the value of `starts`, which has but one.
    Starts {
        Owner = "owner",
    }

    /// Where a CLI runs: this machine, the machine of the work, or a third one.
    Whither {
        Here = "here",
        There = "there",
        Apart = "apart",
    }

    /// Whom a signal is for.
    Reach {
        Program = "program",
        Tree = "tree",
    }

    /// What a program writes to.
    Written {
        Stdout = "stdout",
        Stderr = "stderr",
    }

    /// What an error is, by which its caller decides. From [`ErrorKind::HarnessError`] on, the
    /// exception classes of `hmz.flows` of those names; the others are faults of the
    /// conversation itself.
    ErrorKind {
        ParseError = "ParseError",
        InvalidRequest = "InvalidRequest",
        MethodNotFound = "MethodNotFound",
        InvalidParams = "InvalidParams",
        InternalError = "InternalError",
        Cancelled = "Cancelled",
        TooLarge = "TooLarge",
        ProtocolMismatch = "ProtocolMismatch",
        NotFound = "NotFound",
        Conflict = "Conflict",
        HarnessError = "HarnessError",
        HarnessNotInstalled = "HarnessNotInstalled",
        HarnessContended = "HarnessContended",
        HarnessThrottled = "HarnessThrottled",
        HarnessRefused = "HarnessRefused",
        ModelUnavailable = "ModelUnavailable",
        HarnessMissing = "HarnessMissing",
        HarnessSandboxed = "HarnessSandboxed",
        HarnessKilled = "HarnessKilled",
        HarnessDropped = "HarnessDropped",
        HarnessUnrecoverable = "HarnessUnrecoverable",
        SessionError = "SessionError",
        UnsupportedOperation = "UnsupportedOperation",
    }

    /// What went wrong in a turn: `fault` of [`ErrorData`] and of a [`Sign`].
    Trouble {
        Contended = "contended",
        Spent = "spent",
        Throttled = "throttled",
        Refused = "refused",
        Unlisted = "unlisted",
        Retired = "retired",
        Missing = "missing",
        Sandboxed = "sandboxed",
        Unmirrored = "unmirrored",
        Fenced = "fenced",
        Killed = "killed",
        Dropped = "dropped",
    }

    /// Why `turn.steer` did not take a word.
    Refusal {
        /// The turn it names is not in flight. Nothing was sent.
        NoTurn = "no-turn",
        /// It is, but the CLI has none open to take a word. Nothing was sent.
        BetweenTurns = "between-turns",
        /// The CLI, or a strict cost cap, would not have it. Where the turn ended meanwhile, it
        /// may have reached the conversation all the same.
        Refused = "refused",
    }

    /// The format of a package.
    Format {
        /// A Python driver, which hmz's own host runs.
        Python = "0",
        /// A program that speaks this wire itself.
        Exec = "1",
    }

    /// How a CLI is handed its hooks.
    Seam {
        Flag = "flag",
        Env = "env",
        Config = "config",
    }

    /// Which ways of making an account a harness takes.
    Ways {
        Own = "own",
        Any = "any",
    }

    /// What puts up the fence around a CLI.
    FenceBackend {
        /// As this machine's settings choose.
        Chosen = "",
        Landlock = "landlock",
        Bwrap = "bwrap",
    }

    /// What the run's cost caps take: spending that is counted this well, or any.
    Strictness {
        Off = "off",
        Accounted = "accounted",
        Exact = "exact",
    }

    /// Where a harness runs.
    HarnessAt {
        /// On the work machine where the CLI is installed, fenceable and hook-compatible there,
        /// else here.
        Auto = "auto",
        /// On `on`, or on the work machine where that is null.
        Env = "env",
    }

    /// Where a harness ran whose placement left that to its driver.
    HarnessRan {
        /// On the machine of the work.
        Env = "env",
        /// On this one.
        Local = "local",
    }

    Preset {
        ReadOnly = "read-only",
        WorkspaceWrite = "workspace-write",
        DangerFullAccess = "danger-full-access",
    }

    Access {
        None = "none",
        Read = "read",
        Write = "write",
    }

    /// The hooks whose being hung decides how a CLI is started.
    HookKind {
        PreToolUse = "pre_tool_use",
        PermissionRequest = "permission_request",
        AskUser = "ask_user",
    }

    /// How well what was spent is known.
    Counting {
        /// Every token, at the model that served it.
        Exact = "exact",
        /// From the backend's own per-response records under controls verified for the session.
        Accounted = "accounted",
        /// Some of it cannot be said.
        Unknown = "unknown",
    }

    Billing {
        Metered = "metered",
        /// Verified to run under a subscription: its price is an API equivalent.
        Subscribed = "subscribed",
    }

    EventKind {
        /// Talking.
        Text = "text",
        /// Thinking aloud.
        Reasoning = "reasoning",
        /// Using a tool.
        Tool = "tool",
        /// A steered word, `text`, is now in front of the model.
        Took = "took",
        /// It asked its user something.
        Asks = "asks",
        /// An agent of its own began, `whose` being its id.
        Subagent = "subagent",
        /// That agent ended.
        SubagentEnds = "subagent-ends",
        /// The driver speaking.
        Notice = "notice",
    }

    /// What a line of native input begins with.
    Sigil {
        Slash = "/",
        Dollar = "$",
        Bang = "!",
        At = "@",
    }

    /// What becomes of a line of native input.
    How {
        /// Sent to the CLI as typed.
        Pass = "pass",
        /// Done by the driver through the CLI's interface.
        Call = "call",
        /// Done by hmz.
        Emulate = "emulate",
        /// Not possible as hmz drives the CLI.
        Refuse = "refuse",
    }

    /// What holds a session to its permission.
    HolderKind {
        None = "none",
        Native = "native",
        Fence = "fence",
        Supervised = "supervised",
    }

    /// What a fence does not hold.
    Limit {
        LocalEndpoints = "local-endpoints",
        HostNetwork = "host-network",
        CliSandbox = "cli-sandbox",
    }

    /// This machine, or the one a session works on.
    Side {
        Here = "here",
        There = "there",
    }

    /// Whose a skill is.
    Whose {
        Yours = "yours",
        Project = "this project",
    }

    /// What an action on a trace is.
    Category {
        Turn = "turn",
        Llm = "llm",
        Tool = "tool",
        Message = "message",
        Event = "event",
    }

    /// What would hold a session.
    Predicted {
        None = "none",
        Native = "native",
        Refused = "refused",
        /// The machine it is given decides.
        Placement = "placement",
        /// This machine decides as the session opens.
        Start = "start",
    }
}

#[expect(
    clippy::derivable_impls,
    reason = "`words!` derives alike for every set"
)]
impl Default for Protocol {
    fn default() -> Self {
        Self::One
    }
}

impl ErrorKind {
    /// The `code` an error of this kind carries.
    pub fn code(self) -> i64 {
        match self {
            Self::ParseError => code::PARSE,
            Self::InvalidRequest => code::INVALID_REQUEST,
            Self::MethodNotFound => code::METHOD_NOT_FOUND,
            Self::InvalidParams => code::INVALID_PARAMS,
            Self::InternalError => code::INTERNAL,
            Self::Cancelled => code::CANCELLED,
            Self::TooLarge => code::TOO_LARGE,
            Self::ProtocolMismatch => code::PROTOCOL_MISMATCH,
            Self::HarnessRefused => code::FORBIDDEN,
            Self::NotFound | Self::ModelUnavailable => code::NOT_FOUND,
            Self::Conflict
            | Self::HarnessContended
            | Self::HarnessSandboxed
            | Self::SessionError
            | Self::UnsupportedOperation => code::CONFLICT,
            Self::HarnessThrottled => code::UNAVAILABLE,
            Self::HarnessError
            | Self::HarnessNotInstalled
            | Self::HarnessMissing
            | Self::HarnessKilled
            | Self::HarnessDropped
            | Self::HarnessUnrecoverable => code::FAILED,
        }
    }

    pub fn fault(self, message: impl Into<String>) -> Fault {
        Fault::of(self.code(), self.as_str(), message)
    }
}

impl Trouble {
    /// The kind it gives an error, by what the CLI exited with where it exited.
    pub fn kind(self, returncode: Option<i64>) -> ErrorKind {
        match self {
            Self::Contended => ErrorKind::HarnessContended,
            Self::Throttled | Self::Spent => ErrorKind::HarnessThrottled,
            Self::Refused => ErrorKind::HarnessRefused,
            Self::Unlisted | Self::Retired => ErrorKind::ModelUnavailable,
            Self::Missing if returncode == Some(127) => ErrorKind::HarnessNotInstalled,
            Self::Missing => ErrorKind::HarnessMissing,
            Self::Sandboxed => ErrorKind::HarnessSandboxed,
            Self::Killed => ErrorKind::HarnessKilled,
            Self::Dropped => ErrorKind::HarnessDropped,
            Self::Unmirrored | Self::Fenced => ErrorKind::HarnessUnrecoverable,
        }
    }
}

/// The `data` of an error.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ErrorData {
    pub kind: ErrorKind,
    /// What went wrong in a turn; absent, it is unclassified.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub fault: Option<Trouble>,
    /// What the person can do about it, in one line.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub fix: Option<String>,
    /// What the CLI exited with, where it exited.
    #[serde(
        default,
        deserialize_with = "some_whole",
        skip_serializing_if = "Option::is_none"
    )]
    pub returncode: Option<i64>,
    /// Whether taking the turn again at the same route cannot help.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub r#final: Option<bool>,
    /// What the agent had said by then, in a turn that failed or was interrupted.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub said: Option<String>,
    /// Of `turn.steer` alone.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub refusal: Option<Refusal>,
    /// Of `turn.start` in a session that carries a conversation on: whether its CLI has no such
    /// conversation, so that no later turn can land either.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub lost: Option<bool>,
}

impl From<ErrorKind> for ErrorData {
    fn from(kind: ErrorKind) -> Self {
        Self {
            kind,
            fault: None,
            fix: None,
            returncode: None,
            r#final: None,
            said: None,
            refusal: None,
            lost: None,
        }
    }
}

impl ErrorData {
    /// The error that carries it.
    pub fn to_fault(&self, message: impl Into<String>) -> Fault {
        Fault {
            code: self.kind.code(),
            message: message.into(),
            data: serde_json::to_value(self).ok(),
        }
    }
}

/// Fails where the other end sent an error that is not as the document states.
impl TryFrom<&Fault> for ErrorData {
    type Error = serde_json::Error;

    fn try_from(fault: &Fault) -> Result<Self, Self::Error> {
        fault.data.as_ref().map_or_else(
            || Err(Self::Error::missing_field("data")),
            <Self as Deserialize>::deserialize,
        )
    }
}

/// The params, or the result, that say nothing.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Nothing {}

/// An id its sender chose, unused in the driver's process before: of 1 to 128 characters, to
/// which every message that has one is held.
pub type Id = String;

/// The process that started this one. Its death makes what it left behind sweepable.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Owner {
    #[serde(deserialize_with = "whole")]
    pub pid: u64,
    /// When that process started, UTC to the second, as its host record says it.
    pub started: String,
    /// The run it holds, where it holds one; for the driver's log.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub run: Option<String>,
}

/// The package a driver process serves.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Plugin {
    pub id: String,
    /// The directory holding hmz.toml.
    pub root: String,
    pub format: Format,
    /// `<module>:<attr>`, of format 0 alone, which always says it.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub object: Option<String>,
}

/// What stands in the place of a string or a JSON value too large for its line.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Blob {
    #[serde(rename = "$blob")]
    pub named: BlobName,
}

/// Which blob it is, and what it has to be.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct BlobName {
    pub id: Id,
    /// Bytes.
    #[serde(deserialize_with = "whole")]
    pub size: u64,
    pub sha256: String,
}

/// A model, and what may be asked of it.
#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Model {
    pub name: String,
    /// The rungs it takes, hardest first.
    pub efforts: Vec<String>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub swarms: Option<bool>,
}

/// One way an account is made.
#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Way {
    pub name: String,
    pub about: String,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub argv: Option<Vec<String>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub asks: Option<Vec<Ask>>,
    /// (variable, value) pairs.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub sets: Option<Vec<(String, String)>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub args: Option<Vec<String>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub stdin: Option<String>,
}

/// A variable a person is asked for as an account is made.
#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Ask {
    pub env: String,
    pub about: String,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub secret: Option<bool>,
    /// Absent, true.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub keep: Option<bool>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub fixed: Option<String>,
}

/// One account of the harness, as the owner's store holds it.
#[derive(Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Account {
    pub cli: String,
    pub name: String,
    /// Absent, `env`.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub way: Option<String>,
    /// May hold secrets, which are never logged: `Debug` names the variables alone.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub env: Option<BTreeMap<String, String>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub args: Option<Vec<String>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub made: Option<String>,
    /// The account's own directory, which holds its credential files.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub directory: Option<String>,
}

impl fmt::Debug for Account {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        let Self {
            cli,
            name,
            way,
            env,
            args,
            made,
            directory,
        } = self;
        f.debug_struct("Account")
            .field("cli", cli)
            .field("name", name)
            .field("way", way)
            .field("env", &env.as_ref().map(|env| env.keys()))
            .field("args", args)
            .field("made", made)
            .field("directory", directory)
            .finish()
    }
}

/// What the harness is, field by field as `hmz.harnessdrivers.profile.Profile` says.
#[derive(Debug, Clone, PartialEq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Profile {
    pub name: String,
    /// The id and every alias.
    pub aliases: Vec<String>,
    pub home_var: String,
    pub home_dir: String,
    pub logs: Vec<String>,
    /// Hardest first.
    pub efforts: Vec<String>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub home_in: Option<String>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub encodes: Option<bool>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub sessions: Option<Vec<String>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub told: Option<bool>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub skills: Option<Vec<String>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub shared: Option<Vec<String>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub config: Option<Vec<String>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub works: Option<Vec<String>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub rewrites: Option<Vec<String>>,
    /// (path under the CLI's home, path under the user's home) pairs.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub outside: Option<Vec<(String, String)>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub lodges: Option<String>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub secures: Option<String>,
    /// (database glob, table, column) triples.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub records: Option<Vec<(String, String, String)>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub home_flag: Option<String>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub beyond: Option<Vec<String>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub swarms: Option<bool>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub searches: Option<bool>,
    /// Seconds.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub silence: Option<f64>,
    /// Absent, true.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub restarts: Option<bool>,
    /// Absent, true.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub resumes: Option<bool>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub shares: Option<bool>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub forks: Option<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub hooks: Option<Hooked>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub preloads: Option<String>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub bundles: Option<Vec<Bundled>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub creds: Option<Vec<String>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub ways: Option<Vec<Way>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub ambient: Option<Vec<String>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub endpoint: Option<String>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub signs: Option<Vec<Sign>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub journal: Option<Vec<String>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub installs: Option<String>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub hosts: Option<Vec<String>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub launchers: Option<Vec<Launcher>>,
}

/// Where the CLI is handed its hooks.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Hooked {
    pub seam: Seam,
    pub name: String,
}

/// A file of the CLI's own that a preload changes.
#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Bundled {
    pub path: String,
    /// A regular expression over bytes, written in Latin-1.
    pub says: String,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub digest: Option<String>,
}

/// What a CLI prints as a turn fails, and what that means.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Sign {
    pub fault: Trouble,
    /// A regular expression.
    pub says: String,
}

/// A file that names the program a CLI is started by.
#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Launcher {
    pub path: String,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub keys: Option<Vec<String>>,
}

/// What the harness is and what else its driver answers. What is null, or false, is a capability
/// the driver lacks.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct DriverInfo {
    pub profile: Profile,
    /// `models.list`.
    #[serde(deserialize_with = "nullable")]
    pub models: Option<Listing>,
    /// `account.check`.
    #[serde(deserialize_with = "nullable")]
    pub accounts: Option<Accounting>,
    /// `mirror.programs`.
    #[serde(deserialize_with = "nullable")]
    pub mirror: Option<Mirroring>,
    /// `sessions.adopt.list`.
    #[serde(deserialize_with = "nullable")]
    pub adoption: Option<Adoption>,
    /// `tally.parse`.
    #[serde(deserialize_with = "nullable")]
    pub tally: Option<Tallying>,
    /// `install.check`.
    #[serde(deserialize_with = "nullable")]
    pub install: Option<Installing>,
    /// `traces.collect`.
    pub traces: bool,
    /// `skills.list`.
    pub skills: bool,
    /// The kinds of token its CLI reports, sorted. Empty or absent, that is not known.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub counts: Option<Vec<String>>,
}

#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Listing {
    /// The models offered before the harness has ever been asked.
    pub advisory: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Accounting {
    pub ways: Ways,
    pub local: String,
    pub unaccounted: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Mirroring {
    pub state_paths: Vec<String>,
    pub launched: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Adoption {
    /// Whether a session of it can be carried on in a chat.
    pub carried: bool,
    pub package: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Tallying {
    /// (kind, field of the log) pairs.
    pub kinds: Vec<(String, String)>,
    pub everywhere: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Installing {
    pub requirement: String,
    pub programless: bool,
}

/// The one route a turn is taken at.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Agent {
    /// What the run calls the agent.
    pub name: String,
    /// The CLI, by its id; for one added by hand, the name it was added under.
    pub harness: String,
    /// For a CLI added by hand alone: the command it was added with.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub command: Option<Vec<String>>,
    pub model: String,
    /// One of the harness's rungs; empty for its default.
    pub effort: String,
    /// Absent, `default`.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub service_tier: Option<String>,
    #[serde(deserialize_with = "nullable")]
    pub account: Option<Account>,
    /// Whether the harness's goal command is left on. Absent, true.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub goals: Option<bool>,
    /// Whether the CLI's own cross-session memory is left as its user set it up.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub memory: Option<bool>,
    /// Where the role's scoped memory lives; null keeps memory as `memory` says.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub memory_dir: Option<String>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub fence_backend: Option<FenceBackend>,
    pub strictness: Strictness,
    /// The models the owner last had for this account, or the advisory ones; null, it has none.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub offered: Option<Vec<Model>>,
}

/// Where a session works, as the env driver and coganchor resolved it.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Placement {
    /// The env driver's id.
    pub driver: String,
    /// Which of its machines; empty for this one.
    pub provider: String,
    /// Absolute, or `~` or `~/...` on that machine.
    pub workdir: String,
    /// Null for this machine.
    #[serde(deserialize_with = "nullable")]
    pub anchor: Option<Anchor>,
    /// The environment role of the flow, or empty.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub env: Option<String>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub harness: Option<PlacedHarness>,
    /// Whether the machine's runtime declares that it cannot fence; absent, it declares nothing.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub unfenced: Option<bool>,
    /// With uid, the machine's identity across routes.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub machine_id: Option<String>,
    #[serde(
        default,
        deserialize_with = "some_whole",
        skip_serializing_if = "Option::is_none"
    )]
    pub uid: Option<u64>,
}

/// What coganchor's `turns.start` is given of the machine. It has one of `workspace` and
/// `remote_path`, never both.
#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Anchor {
    /// A coganchor target.
    pub target: String,
    /// The directory there, mirrored here.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub workspace: Option<String>,
    /// The directory there, where its home is not known.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub remote_path: Option<String>,
    /// Where the mirror is kept here.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub shadow: Option<String>,
    /// Directories put ahead of the target's PATH for native CLIs.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub target_paths: Option<Vec<String>>,
}

/// Where the harness of a placement runs.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct PlacedHarness {
    pub kind: HarnessAt,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub on: Option<Box<Placement>>,
    /// Set in the CLI's environment; null unsets.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub env_vars: Option<BTreeMap<String, Option<String>>>,
}

/// What an agent may touch.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Permission {
    pub preset: Preset,
    pub network: bool,
    /// In order, after what the preset expands to; the deeper path decides.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub granular: Option<Vec<Grant>>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Grant {
    pub path: String,
    pub access: Access,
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
    PreToolUse {
        /// As the harness names it.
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
        /// What the agent offered; an answer is not held to them.
        options: Vec<String>,
    },
}

/// What a hook answered: the one of the same name as its [`Moment`].
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(
    remote = "Self",
    tag = "hook",
    rename_all = "snake_case",
    deny_unknown_fields
)]
pub enum Verdict {
    PreToolUse {
        block: bool,
        /// What the agent is told.
        reason: String,
    },
    PermissionRequest {
        allow: bool,
        reason: String,
    },
    Notification {},
    SubagentStart {
        context: String,
    },
    SubagentStop {
        block: bool,
        reason: String,
    },
    AskUser {
        /// Null: nobody answered.
        #[serde(deserialize_with = "nullable")]
        answer: Option<String>,
    },
}

/// A conversation on disk, for `session.open` to carry on.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Kept {
    pub harness: String,
    /// What the CLI called it.
    pub id: String,
    /// Where its files are, laid out as the CLI lays out its home.
    pub at: String,
}

/// Tokens by kind. A kind the CLI does not report is absent, which is not zero.
#[derive(Debug, Clone, PartialEq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Usage {
    /// input, output, cache_read, cache_write, reasoning, or a kind of the CLI's own.
    pub kinds: BTreeMap<String, f64>,
    /// How many of cache_write went to a one-hour cache.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub hour: Option<f64>,
    /// Which of the tokens a dearer price applies to, by the price list's names.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub tiered: Option<BTreeMap<String, f64>>,
}

/// Everything one attempt has been charged so far, in place of the charge sent before it for the
/// same `turn_id`: the params of `turn.usage`.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Charge {
    pub session_id: Id,
    pub turn_id: Id,
    /// By model, as the harness names it.
    pub models: BTreeMap<String, Usage>,
    pub counting: Counting,
    pub billing: Billing,
}

/// One thing the agent said, whole: the params of `turn.event`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Event {
    pub session_id: Id,
    pub turn_id: Id,
    pub kind: EventKind,
    /// Ready to be shown.
    pub text: String,
    /// The CLI's id of the subagent; empty for the rest.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub whose: Option<String>,
}

/// The process of this machine that a turn's CLI runs in, where another program started it: the
/// params of `turn.process`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct TurnProcess {
    pub session_id: Id,
    pub turn_id: Id,
    #[serde(deserialize_with = "whole")]
    pub pid: u64,
}

/// A line that a session's CLI wrote to its standard error: the params of `turn.printed`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Printed {
    pub session_id: Id,
    /// None for one written while no turn went.
    #[serde(deserialize_with = "nullable")]
    pub turn_id: Option<Id>,
    /// Without its line feed; with what says how much of it was left out, where any was.
    pub text: String,
}

impl Printed {
    /// The most characters of its `text`.
    pub const LONGEST: usize = 65_600;
}

/// How one attempt landed: the result of `turn.start`.
#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct TurnResult {
    /// The answer.
    pub text: String,
    /// Why the CLI cut the turn short of its own accord, or empty.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub cut: Option<String>,
    /// What the conversation runs at now, which its own command may have changed.
    pub model: String,
    /// The same; empty for the harness's default.
    pub effort: String,
}

/// One line the harness's own prompt takes.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct NativeCommand {
    pub sigil: Sigil,
    /// Empty for a sigil that takes anything.
    pub name: String,
    pub about: String,
    pub how: How,
}

/// What holds the session to its permission, as the run's record says it.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Holder {
    pub kind: HolderKind,
    /// What put up the fence around the CLI.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub backend: Option<String>,
    /// What fenced each command on the work machine, in the order first said.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub there: Option<Vec<String>>,
    pub limitations: Vec<Limitation>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Limitation {
    pub code: Limit,
    #[serde(rename = "where")]
    pub side: Side,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Skill {
    pub name: String,
    /// On one line.
    pub about: String,
    pub whose: Whose,
}

/// One thing done in a [`TraceSession`].
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Action {
    pub name: String,
    pub category: Category,
    /// Epoch seconds.
    pub start: f64,
    /// Epoch seconds.
    pub end: f64,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub args: Option<Map<String, Value>>,
    /// The key of the session it started.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub spawn: Option<String>,
}

/// One conversation on a trace, or one of its subagents'.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct TraceSession {
    /// `<harness>:<id>`.
    pub key: String,
    pub backend: String,
    pub ident: String,
    pub label: String,
    pub title: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub parent: Option<String>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub agent: Option<String>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub args: Option<Map<String, Value>>,
    pub actions: Vec<Action>,
}

/// A session a person had of the CLI outside Humanize.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Adoptable {
    pub ident: String,
    pub title: String,
    /// Epoch seconds.
    pub began: f64,
    /// Epoch seconds.
    pub updated: f64,
    pub cwd: String,
    /// Empty where it is not said.
    pub model: String,
    /// Its log or database.
    pub log: String,
}

/// One row of the harness's log.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct TallyEntry {
    #[serde(deserialize_with = "nullable")]
    pub model: Option<String>,
    /// 0: the row is no request.
    #[serde(deserialize_with = "whole")]
    pub tokens: u64,
    pub kinds: BTreeMap<String, f64>,
    /// Which request it is.
    #[serde(deserialize_with = "nullable")]
    pub request: Option<String>,
    /// Epoch seconds.
    #[serde(deserialize_with = "nullable")]
    pub written: Option<f64>,
    /// One-hour cache writes among them; 0 where the log never says.
    #[serde(deserialize_with = "whole")]
    pub hour: u64,
    /// Empty for the standard tier.
    pub tier: String,
}

/// What would hold a session, as far as it is known without probing this machine.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Prediction {
    pub holder: Predicted,
    /// Why the CLI refuses the permission; else empty.
    pub why: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct DriverHelloParams {
    pub protocol: Protocol,
    pub owner: Owner,
    pub plugin: Plugin,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct DriverHelloResult {
    pub protocol: Protocol,
    /// Who starts its CLIs. Absent, the driver itself, through coganchor.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub starts: Option<Starts>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct InstallCheckParams {
    pub workspace: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct InstallCheckResult {
    pub installed: bool,
    /// What is missing, in words; empty where nothing is.
    pub missing: String,
    /// Whether it may be chosen without anybody choosing it.
    pub ready: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct AccountCheckParams {
    pub account: Account,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct AccountCheckResult {
    pub usable: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ModelsListParams {
    /// Null: as the CLI is signed in outside Humanize.
    #[serde(deserialize_with = "nullable")]
    pub account: Option<Account>,
    /// Whether the owner has an answer of this account already.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub kept: Option<bool>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ModelsListResult {
    /// Each name once. Null only with `kept`: what the owner has stands.
    #[serde(deserialize_with = "nullable")]
    pub models: Option<Vec<Model>>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct SkillsListParams {
    pub workspace: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct SkillsListResult {
    /// In the harness's order.
    pub skills: Vec<Skill>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct TracesCollectParams {
    /// The CLI's home, its links followed.
    pub home: String,
    /// Only sessions of it; null for every one.
    #[serde(deserialize_with = "nullable")]
    pub workspace: Option<String>,
    /// Only these `<harness>:<id>` keys; null for every one.
    #[serde(deserialize_with = "nullable")]
    pub sessions: Option<Vec<String>>,
    /// Epoch seconds, both ends included.
    pub window: (f64, f64),
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct TracesCollectResult {
    pub sessions: Vec<TraceSession>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct SessionsAdoptListParams {
    /// The CLI's home.
    pub home: String,
    /// Matched as named and as its links resolve.
    pub workspace: String,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct SessionsAdoptListResult {
    pub sessions: Vec<Adoptable>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct MirrorProgramsParams {
    /// The program's resolved path, or empty.
    pub program: String,
    /// The command its `#!` line names.
    pub shebang: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct MirrorProgramsResult {
    pub programs: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct TallyParseParams {
    pub rows: Vec<Map<String, Value>>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct TallyParseResult {
    /// In the order of `rows`, one for each.
    pub entries: Vec<TallyEntry>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct AgentCheckParams {
    pub agent: Agent,
    pub permission: Permission,
    /// The directories of this machine it may work in.
    pub dirs: Vec<String>,
    /// Whether it may work on another machine.
    pub elsewhere: bool,
    /// Whether every machine it may work on says it cannot fence.
    pub fenceless: bool,
    /// Whether to ask this machine what it can put up.
    pub probe: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct AgentCheckResult {
    /// How well what its turns spend can be known, before any is taken.
    pub counting: Counting,
    /// Why the agent's strictness cannot take that, or empty.
    pub uncounted: String,
    /// Why nothing could hold a session of it to the permission, or empty.
    pub unheld: String,
    /// Null where something other than its holder refuses the session first.
    #[serde(deserialize_with = "nullable")]
    pub prediction: Option<Prediction>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct SessionOpenParams {
    pub session_id: Id,
    pub agent: Agent,
    pub placement: Placement,
    pub permission: Permission,
    /// What the session is given beside the user's own.
    pub skills: Vec<GivenSkill>,
    /// Which of these the owner has hooks hung at, each once.
    pub hooks: Vec<HookKind>,
    /// The role's mcp-mode tools.
    pub tools: Vec<ToolOffer>,
    /// The names of the role's cli-mode tools, put on the agent's PATH.
    pub clis: Vec<String>,
    /// Where the run keeps its sessions, a directory per CLI; null where it keeps none.
    #[serde(deserialize_with = "nullable")]
    pub sessions: Option<String>,
    /// The price list the run is priced by. Sent as a [`Blob`].
    pub prices: Map<String, Value>,
    /// An open session of the driver's process that has landed a turn. Never with `carry_on`.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub fork_of: Option<Id>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub carry_on: Option<Kept>,
    /// Whether `carry_on` is this session's own conversation, whose driver process is gone: it is
    /// gone on with in its place, and not in a copy. Absent, false.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub regain: Option<bool>,
    /// Always sent to a driver that says `starts`, and to no other.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub runs: Option<Runs>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct GivenSkill {
    pub name: String,
    /// The directory holding its SKILL.md.
    pub at: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ToolOffer {
    pub name: String,
    pub about: String,
    /// The JSON Schema of its arguments.
    pub takes: Map<String, Value>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct SessionMoveParams {
    pub session_id: Id,
    pub placement: Placement,
    /// Always sent to a driver that says `starts`, and to no other.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub runs: Option<Runs>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct SessionMoveResult {
    /// Whether the conversation there is a new one, which the CLI has yet to name.
    pub renamed: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct SessionKeepParams {
    pub session_id: Id,
    pub sessions: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct SessionNativesParams {
    pub session_id: Id,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct SessionNativesResult {
    pub commands: Vec<NativeCommand>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct SessionFenceParams {
    pub session_id: Id,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct SessionFenceResult {
    /// What coganchor's `turns.start` takes as `fence`; null where the agent is held to nothing.
    #[serde(deserialize_with = "nullable")]
    pub fence: Option<Map<String, Value>>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct SessionCloseParams {
    pub session_id: Id,
}

#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct TurnStartParams {
    pub session_id: Id,
    pub turn_id: Id,
    pub prompt: String,
    /// The prompt is the objective of the harness's own goal command.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub goal: Option<bool>,
    /// The prompt is a line a person typed in a chat, read as the harness's own prompt reads it.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub native: Option<bool>,
    /// It goes on with the turn before it: a steer that cut that one off, or a retry.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub onward: Option<bool>,
    /// This turn's rung, empty for the harness's default; null for the session's.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub effort: Option<String>,
    /// As in [`SessionOpenParams`], in place of those said before.
    pub hooks: Vec<HookKind>,
    /// The JSON Schema the agent is asked to answer in.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub output_schema: Option<Map<String, Value>>,
    /// A strict cost cap is on.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub strictly_capped: Option<bool>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct TurnSteerParams {
    pub session_id: Id,
    /// The turn the word is for: it never lands in a later one.
    pub turn_id: Id,
    pub text: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct HookInvokeParams {
    pub session_id: Id,
    pub turn_id: Id,
    pub moment: Moment,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ToolInvokeParams {
    pub session_id: Id,
    pub turn_id: Id,
    pub call: ToolCall,
}

/// A tool of the role's the agent called, or a program of it the agent ran.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(
    remote = "Self",
    tag = "mode",
    rename_all = "snake_case",
    deny_unknown_fields
)]
pub enum ToolCall {
    Mcp {
        tool: String,
        arguments: Map<String, Value>,
    },
    Cli {
        tool: String,
        /// After the program's name, unparsed.
        argv: Vec<String>,
    },
}

/// What came of a [`ToolCall`]: the one of the same name.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", untagged, deny_unknown_fields)]
pub enum ToolInvokeResult {
    Mcp {
        text: String,
        /// The tool raised, `text` saying why.
        failed: bool,
    },
    Cli {
        #[serde(deserialize_with = "whole")]
        code: i64,
        out: String,
        err: String,
    },
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct SessionRecordParams {
    pub session_id: Id,
    /// What the CLI calls it.
    pub conversation: String,
    /// Null while it cannot be said.
    #[serde(deserialize_with = "nullable")]
    pub holder: Option<Holder>,
    /// Where the CLI runs, where its placement left that to the driver; absent until it is known.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub harness: Option<HarnessRan>,
}

/// Where and how the owner runs the CLI of a session. It removes `given`, `unpacked` and `skills`
/// with the session.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Runs {
    #[serde(rename = "where")]
    pub whither: Whither,
    /// The directory the CLI works in, as its machine names it.
    pub cwd: String,
    /// The CLI's own home on that machine; null where it has none.
    #[serde(deserialize_with = "nullable")]
    pub home: Option<String>,
    /// The directory of this machine the conversation's files are in; null where the CLI keeps
    /// none.
    #[serde(deserialize_with = "nullable")]
    pub kept: Option<String>,
    /// A directory of this machine the driver writes and the CLI only reads; null unless it runs
    /// here.
    #[serde(deserialize_with = "nullable")]
    pub given: Option<String>,
    /// A directory on the CLI's machine, of the session's own, that the CLI may write.
    #[serde(deserialize_with = "nullable")]
    pub unpacked: Option<String>,
    /// A directory on the CLI's machine holding `<name>/SKILL.md` of each skill it may read.
    #[serde(deserialize_with = "nullable")]
    pub skills: Option<String>,
    /// Whether `process.start` takes `answered` there.
    pub answers: bool,
    /// Whether the permission holds the CLI to anything there.
    pub fenced: bool,
    /// Whether the CLI's own sandbox was chosen to hold it.
    pub native: bool,
    /// The command that is the MCP server of the session's tools.
    pub tools: Vec<String>,
    /// The command a CLI's hook table runs.
    pub hook: Vec<String>,
}

/// What a program reaches beyond the permission of its session.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Needs {
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub read: Option<Vec<String>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub write: Option<Vec<String>>,
    /// Loopback ports it may bind.
    #[serde(
        default,
        deserialize_with = "some_wholes",
        skip_serializing_if = "Option::is_none"
    )]
    pub listen: Option<Vec<i64>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub hosts: Option<Vec<String>>,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct HomeOpenParams {
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub session_id: Option<Id>,
    /// Said, null or not, where there is no session.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub account: Option<Option<Account>>,
    /// Files under the home to answer.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub reads: Option<Vec<String>>,
    /// Files copied beside those the profile's `rewrites` names.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub rewrites: Option<Vec<String>>,
    /// Globs neither linked nor made.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub without: Option<Vec<String>>,
    /// A name under the home, and the absolute directory it is.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub scoped: Option<Vec<(String, String)>>,
    /// Nothing linked, the home variable still naming the user's.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub bare: Option<bool>,
    /// Whether the session's skills are put in it. Absent, they are.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub lodges: Option<bool>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct HomeOpenResult {
    pub home: Id,
    /// Null where it is built as its process starts on another machine.
    #[serde(deserialize_with = "nullable")]
    pub at: Option<String>,
    /// Per `reads`; null where missing or not to be read.
    pub files: BTreeMap<String, Option<String>>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct HomeWriteParams {
    pub home: Id,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub files: Option<Vec<HomeFile>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub own: Option<Vec<HomeOwn>>,
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub copies: Option<Vec<HomeCopy>>,
    /// Directories made in the user's home where missing.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub makes: Option<Vec<String>>,
}

/// A file written into a home.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct HomeFile {
    pub path: String,
    pub text: String,
}

/// A linked directory that becomes the home's own, a link per entry.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct HomeOwn {
    /// A glob.
    pub path: String,
    /// Whether what is new or changed goes back as the home closes.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub back: Option<bool>,
}

/// What of the user's home is copied into this one.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct HomeCopy {
    /// A glob.
    pub path: String,
    /// Globs of what is left out.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub less: Option<Vec<String>>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct HomeCloseParams {
    pub home: Id,
}

/// `process.start` and `process.run`, which share all but what they end with.
macro_rules! starting {
    ($(#[$about:meta])* $name:ident { $($rest:tt)* }) => {
        $(#[$about])*
        #[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
        #[serde(remote = "Self", deny_unknown_fields)]
        pub struct $name {
            /// Without one, a program of this machine, held to nothing, with no callbacks.
            #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
            pub session_id: Option<Id>,
            /// Said, null or not, where there is no session, and only there.
            #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
            pub account: Option<Option<Account>>,
            pub argv: Vec<String>,
            #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
            pub cwd: Option<String>,
            /// Set after the account's, and before the home's.
            #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
            pub env: Option<BTreeMap<String, String>>,
            /// Removed last.
            #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
            pub unset: Option<Vec<String>>,
            /// What `home.open` answered; one process at a time.
            #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
            pub home: Option<Id>,
            #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
            pub needs: Option<Needs>,
            /// What the program opens at the first is served from the second.
            #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
            pub answered: Option<Vec<(String, String)>>,
            /// Whether the CLI's own sandbox holds it, and no fence.
            #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
            pub native: Option<bool>,
            /// Absent, whether there is a session.
            #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
            pub callbacks: Option<bool>,
            $($rest)*
        }
    };
}

starting! {
    ProcessStartParams {
        /// Whether its standard input stays open. Absent, it does.
        #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
        pub input: Option<bool>,
    }
}

starting! {
    ProcessRunParams {
        /// In base64.
        #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
        pub stdin: Option<String>,
        #[serde(
            default,
            deserialize_with = "some_whole",
            skip_serializing_if = "Option::is_none"
        )]
        pub timeout_ms: Option<u64>,
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ProcessStartResult {
    pub process: Id,
    /// Of this machine.
    #[serde(deserialize_with = "nullable_whole")]
    pub pid: Option<i64>,
    #[serde(deserialize_with = "nullable")]
    pub holder: Option<Holder>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ProcessRunResult {
    #[serde(deserialize_with = "nullable_whole")]
    pub code: Option<i64>,
    #[serde(deserialize_with = "nullable_whole")]
    pub signal: Option<i64>,
    /// In base64, as `err` is.
    pub out: String,
    pub err: String,
    pub timed_out: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ProcessWriteParams {
    pub process: Id,
    /// At most [`PIECE`] bytes, in base64.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub data: Option<String>,
    /// Whether the input ends after `data`.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub eof: Option<bool>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ProcessWriteResult {
    /// False once the program has ended, as far as the owner was told.
    pub open: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ProcessSignalParams {
    pub process: Id,
    #[serde(deserialize_with = "whole")]
    pub signal: i32,
    /// Absent, the program.
    #[serde(default, with = "some", skip_serializing_if = "Option::is_none")]
    pub to: Option<Reach>,
    /// Of those `process.look` answers, in place of `to`.
    #[serde(
        default,
        deserialize_with = "some_wholes",
        skip_serializing_if = "Option::is_none"
    )]
    pub pids: Option<Vec<i64>>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ProcessStopParams {
    pub process: Id,
    /// Absent, 5000.
    #[serde(
        default,
        deserialize_with = "some_whole",
        skip_serializing_if = "Option::is_none"
    )]
    pub grace_ms: Option<u64>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ProcessStopResult {
    #[serde(deserialize_with = "nullable_whole")]
    pub code: Option<i64>,
    #[serde(deserialize_with = "nullable_whole")]
    pub signal: Option<i64>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ProcessLookParams {
    pub process: Id,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ProcessLookResult {
    pub running: bool,
    /// The callbacks of it the owner has not answered.
    #[serde(deserialize_with = "whole")]
    pub waiting: u64,
    /// Null on another machine.
    #[serde(deserialize_with = "nullable")]
    pub tree: Option<Vec<Looked>>,
}

/// One process of a program.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Looked {
    #[serde(deserialize_with = "whole")]
    pub pid: i64,
    #[serde(deserialize_with = "whole")]
    pub parent: i64,
    /// Seconds since the epoch.
    pub started: f64,
    #[serde(deserialize_with = "whole")]
    pub cpu_ms: i64,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct WorkReadParams {
    pub session_id: Id,
    /// Absolute, or relative to `runs.cwd`.
    pub path: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct WorkReadResult {
    /// In base64; null where nothing is there.
    #[serde(deserialize_with = "nullable")]
    pub data: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ProcessOutputParams {
    pub process: Id,
    pub stream: Written,
    /// 1 to [`OUTPUT`] bytes, in base64.
    pub data: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ProcessExitedParams {
    pub process: Id,
    #[serde(deserialize_with = "nullable_whole")]
    pub code: Option<i64>,
    #[serde(deserialize_with = "nullable_whole")]
    pub signal: Option<i64>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct BlobCreateParams {
    /// Bytes.
    #[serde(deserialize_with = "whole")]
    pub size: u64,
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
    /// In base64.
    pub data: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct BlobReadParams {
    pub blob: Id,
    #[serde(deserialize_with = "whole")]
    pub offset: u64,
    #[serde(deserialize_with = "whole")]
    pub length: u64,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct BlobReadResult {
    /// In base64; shorter than `length` at the end alone.
    pub data: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct BlobCloseParams {
    pub blob: Id,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct RpcCancelParams {
    pub id: CallId,
}

/// The id of a JSON-RPC call.
#[derive(Debug, Clone, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(untagged)]
pub enum CallId {
    Number(#[serde(deserialize_with = "whole")] i64),
    Text(String),
}
