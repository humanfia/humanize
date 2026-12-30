//! The messages of `protocol/envdriver/openrpc.json`.
//!
//! A member that may be left out is None where it is; [`present`] has it refused where it is
//! null and the contract does not let it be. What the contract asks of a value is asked where it
//! is read, but that a time is one, and not where it is written. An integer is one of 64 bits.

use std::collections::BTreeMap;
use std::fmt;
use std::str::FromStr;

use serde::de::Error;
use serde::ser::SerializeMap;
use serde::{Deserialize, Deserializer, Serialize, Serializer};
use serde_json::{Map, Number, Value};

use crate::wire::fault::{Fault, code};

/// The protocol [`Protocol`] is, as text.
pub const PROTOCOL: &str = "1";

/// The calls an owner makes and the notifications either side sends.
pub mod method {
    pub const DRIVER_HELLO: &str = "driver.hello";
    pub const DRIVER_PREPARE: &str = "driver.prepare";
    pub const DRIVER_INFO: &str = "driver.info";
    pub const ENV_VALIDATE: &str = "env.validate";
    pub const ENV_OPEN: &str = "env.open";
    pub const ENV_CLOSE: &str = "env.close";
    pub const ENV_CHECK: &str = "env.check";
    pub const ENV_SWEEP: &str = "env.sweep";
    pub const ENV_DISCOVER: &str = "env.discover";
    pub const ENV_ADDRESS: &str = "env.address";
    pub const ENV_UNFENCED: &str = "env.unfenced";
    /// Owner to driver.
    pub const RPC_CANCEL: &str = "rpc.cancel";
    /// Driver to owner.
    pub const ENV_PROGRESS: &str = "env.progress";
}

/// Reads a member that is there: null is none only where `T` takes it.
fn present<'de, D, T>(from: D) -> Result<Option<T>, D::Error>
where
    D: Deserializer<'de>,
    T: Deserialize<'de>,
{
    T::deserialize(from).map(Some)
}

/// Has types read from one shape of JSON alone, beside what serde derives for them: that also
/// takes an array for a struct, and an object of one null for a word.
macro_rules! read_from {
    ($shape:ty: $($name:ident)+) => {$(
        impl Serialize for $name {
            fn serialize<S: Serializer>(&self, to: S) -> Result<S::Ok, S::Error> {
                Self::serialize(self, to)
            }
        }

        impl<'de> Deserialize<'de> for $name {
            fn deserialize<D: Deserializer<'de>>(from: D) -> Result<Self, D::Error> {
                let said = <$shape>::deserialize(from)?;
                Self::deserialize(Value::from(said)).map_err(D::Error::custom)
            }
        }
    )+};
}

read_from!(String: ErrorKind Protocol Capability SchemaType Need);
read_from!(Map<String, Value>: ErrorData Nothing Owner Plugin DriverInfo Resources Given Sandbox);
read_from!(Map<String, Value>: Check Details HelloParams HelloResult ConfigParams OpenParams);
read_from!(Map<String, Value>: CloseParams DiscoverParams DiscoverResult AddressParams);
read_from!(Map<String, Value>: UnfencedResult CancelParams ProgressParams);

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

fn positive<'de, D: Deserializer<'de>>(from: D) -> Result<u64, D::Error> {
    let read = whole(from)?;
    if read == 0 {
        return Err(D::Error::custom("0 is too low"));
    }
    Ok(read)
}

fn filled<'de, D: Deserializer<'de>>(from: D) -> Result<String, D::Error> {
    let read = String::deserialize(from)?;
    if read.is_empty() {
        return Err(D::Error::custom("an empty text"));
    }
    Ok(read)
}

/// Reads a driver's id: a-z, then a-z, 0-9 and `-`.
fn driver_id<'de, D: Deserializer<'de>>(from: D) -> Result<String, D::Error> {
    let read = String::deserialize(from)?;
    let within = |c: char| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '-';
    if read.starts_with(|c: char| c.is_ascii_lowercase()) && read.chars().all(within) {
        return Ok(read);
    }
    Err(D::Error::custom(format!("{read:?} is no driver's id")))
}

fn absolute<'de, D: Deserializer<'de>>(from: D) -> Result<String, D::Error> {
    let read = String::deserialize(from)?;
    if read.starts_with('/') {
        return Ok(read);
    }
    Err(D::Error::custom(format!("{read:?} is no absolute path")))
}

/// Reads directories that may stand in a PATH: absolute, `~` or `~/...`.
fn directories<'de, D: Deserializer<'de>>(from: D) -> Result<Option<Vec<String>>, D::Error> {
    let read = Vec::<String>::deserialize(from)?;
    let stands = |one: &String| {
        one == "~"
            || (one.starts_with('/') || one.starts_with("~/"))
                && !one.contains([':', '\n', '\r', '\0', '"'])
    };
    match read.iter().find(|one| !stands(one)) {
        Some(one) => Err(D::Error::custom(format!("{one:?} can be in no PATH"))),
        None => Ok(Some(read)),
    }
}

fn distinct<'de, D, T>(from: D) -> Result<Vec<T>, D::Error>
where
    D: Deserializer<'de>,
    T: Deserialize<'de> + PartialEq,
{
    let read = Vec::<T>::deserialize(from)?;
    let twice = |(at, one): (usize, &T)| read[..at].contains(one);
    if read.iter().enumerate().any(twice) {
        return Err(D::Error::custom("the same twice"));
    }
    Ok(read)
}

/// [`distinct`], where it is there.
fn present_distinct<'de, D, T>(from: D) -> Result<Option<Vec<T>>, D::Error>
where
    D: Deserializer<'de>,
    T: Deserialize<'de> + PartialEq,
{
    distinct(from).map(Some)
}

/// What a call failed as, `data.kind` of its error.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(remote = "Self")]
pub enum ErrorKind {
    ParseError,
    InvalidRequest,
    MethodNotFound,
    InvalidParams,
    Cancelled,
    TooLarge,
    ProtocolMismatch,
    EnvError,
    EnvUnavailable,
    EnvConnectionError,
    ResourceUnmet,
}

impl ErrorKind {
    pub const ALL: [Self; 11] = [
        Self::ParseError,
        Self::InvalidRequest,
        Self::MethodNotFound,
        Self::InvalidParams,
        Self::Cancelled,
        Self::TooLarge,
        Self::ProtocolMismatch,
        Self::EnvError,
        Self::EnvUnavailable,
        Self::EnvConnectionError,
        Self::ResourceUnmet,
    ];

    pub const fn as_str(self) -> &'static str {
        match self {
            Self::ParseError => "ParseError",
            Self::InvalidRequest => "InvalidRequest",
            Self::MethodNotFound => "MethodNotFound",
            Self::InvalidParams => "InvalidParams",
            Self::Cancelled => "Cancelled",
            Self::TooLarge => "TooLarge",
            Self::ProtocolMismatch => "ProtocolMismatch",
            Self::EnvError => "EnvError",
            Self::EnvUnavailable => "EnvUnavailable",
            Self::EnvConnectionError => "EnvConnectionError",
            Self::ResourceUnmet => "ResourceUnmet",
        }
    }

    pub const fn code(self) -> i64 {
        match self {
            Self::ParseError => code::PARSE,
            Self::InvalidRequest => code::INVALID_REQUEST,
            Self::MethodNotFound => code::METHOD_NOT_FOUND,
            Self::InvalidParams => code::INVALID_PARAMS,
            Self::Cancelled => code::CANCELLED,
            Self::TooLarge => code::TOO_LARGE,
            Self::ProtocolMismatch => code::PROTOCOL_MISMATCH,
            Self::EnvError => code::FAILED,
            Self::EnvUnavailable | Self::EnvConnectionError => code::UNAVAILABLE,
            Self::ResourceUnmet => code::CONFLICT,
        }
    }

    pub fn fault(self, message: impl Into<String>) -> Fault {
        Fault::of(self.code(), self.as_str(), message)
    }
}

impl fmt::Display for ErrorKind {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

/// A text that is no [`ErrorKind`].
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct UnknownKind(pub String);

impl fmt::Display for UnknownKind {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "there is no error kind {:?}", self.0)
    }
}

impl std::error::Error for UnknownKind {}

impl FromStr for ErrorKind {
    type Err = UnknownKind;

    fn from_str(said: &str) -> Result<Self, UnknownKind> {
        let known = Self::ALL.into_iter().find(|kind| kind.as_str() == said);
        known.ok_or_else(|| UnknownKind(said.to_owned()))
    }
}

/// `data` of an error.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ErrorData {
    pub kind: ErrorKind,
}

/// The empty object: the parameters of `driver.prepare` and `driver.info`, and the result of
/// what answers only that it is done.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Nothing {}

/// The one protocol these messages are of. Another is no message here.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self")]
pub enum Protocol {
    #[default]
    #[serde(rename = "1")]
    V1,
}

/// The process that started a driver process.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Owner {
    #[serde(deserialize_with = "positive")]
    pub pid: u64,
    /// When that process started: RFC 3339, UTC to the second.
    pub started: String,
    /// The run it holds, where it holds one.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub run: Option<String>,
}

/// The package a driver process serves, told apart by its `format`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", tag = "format", deny_unknown_fields)]
pub enum Plugin {
    /// A Python driver, which hmz's driver host loads.
    #[serde(rename = "0")]
    Python {
        #[serde(deserialize_with = "driver_id")]
        id: String,
        /// The directory holding `hmz.toml`.
        #[serde(deserialize_with = "absolute")]
        root: String,
        /// `<module>:<attr>`.
        object: String,
    },
    /// A program that speaks this protocol itself.
    #[serde(rename = "1")]
    Exec {
        #[serde(deserialize_with = "driver_id")]
        id: String,
        /// The directory holding `hmz.toml`.
        #[serde(deserialize_with = "absolute")]
        root: String,
    },
}

/// What a driver can do beyond opening and closing.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(remote = "Self", rename_all = "lowercase")]
pub enum Capability {
    Sweep,
    Discover,
    Address,
    Unfenced,
    Exec,
}

/// What a driver is.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct DriverInfo {
    #[serde(deserialize_with = "driver_id")]
    pub id: String,
    pub config_schema: ConfigSchema,
    #[serde(deserialize_with = "distinct")]
    pub capabilities: Vec<Capability>,
}

/// The JSON Schema of a driver's settings, which is the form a machine is edited in.
#[derive(Debug, Clone, PartialEq, Default, Serialize, Deserialize)]
pub struct ConfigSchema {
    #[serde(rename = "type")]
    pub kind: SchemaType,
    pub properties: Fields,
    /// Its other keywords.
    #[serde(flatten)]
    pub rest: Map<String, Value>,
}

/// What a [`ConfigSchema`] describes.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", rename_all = "lowercase")]
pub enum SchemaType {
    #[default]
    Object,
}

/// The fields of a [`ConfigSchema`] by name, in the order declared, which is the order they are
/// drawn in.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct Fields(pub Vec<(String, Hints)>);

impl Serialize for Fields {
    fn serialize<S: Serializer>(&self, to: S) -> Result<S::Ok, S::Error> {
        let mut members = to.serialize_map(Some(self.0.len()))?;
        for (name, hints) in &self.0 {
            members.serialize_entry(name, hints)?;
        }
        members.end()
    }
}

impl<'de> Deserialize<'de> for Fields {
    fn deserialize<D: Deserializer<'de>>(from: D) -> Result<Self, D::Error> {
        let members = Map::<String, Value>::deserialize(from)?;
        let fields = members.into_iter().map(|(name, field)| {
            let hints = serde_json::from_value(field)
                .map_err(|why| D::Error::custom(format!("{name}: {why}")))?;
            Ok((name, hints))
        });
        fields.collect::<Result<_, _>>().map(Self)
    }
}

/// How one field is drawn, beside the JSON Schema of its values.
#[derive(Debug, Clone, PartialEq, Default, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Hints {
    /// Shown instead of the field's name.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub label: Option<String>,
    /// Fields with one come first, ascending.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present_whole"
    )]
    pub order: Option<i64>,
    /// Masked, and never sent back to a reader of the settings.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub secret: Option<bool>,
    /// A path on the reader's machine.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub file: Option<bool>,
    /// Text of many lines.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub textarea: Option<bool>,
    /// Hidden until asked for or set.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub advanced: Option<bool>,
    /// Set by hmz, not by the user.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub read_only: Option<bool>,
    /// The field's own JSON Schema keywords.
    #[serde(flatten)]
    pub rest: Map<String, Value>,
}

/// One machine's settings.
#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
pub struct Config {
    /// "" for the driver's defaults and for a machine that is not saved.
    pub name: String,
    /// The driver's own settings.
    #[serde(flatten)]
    pub rest: Map<String, Value>,
}

/// What a machine may hand out, all told.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Resources {
    /// Logical CPUs.
    #[serde(deserialize_with = "whole")]
    pub cpu_count: u64,
    /// Bytes.
    #[serde(deserialize_with = "whole")]
    pub memory: u64,
    #[serde(deserialize_with = "whole")]
    pub gpu_count: u64,
    /// Bytes of the smallest GPU; 0 with none.
    #[serde(deserialize_with = "whole")]
    pub gpu_memory: u64,
}

/// What a sandbox was given. An amount that is None is not 0 but what the machine is found to
/// have.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Given {
    /// Logical CPUs.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present_whole"
    )]
    pub cpu_count: Option<u64>,
    /// Bytes.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present_whole"
    )]
    pub memory: Option<u64>,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present_whole"
    )]
    pub gpu_count: Option<u64>,
    /// Bytes of the smallest GPU; 0 with none.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present_whole"
    )]
    pub gpu_memory: Option<u64>,
}

/// What a machine's processes must be able to do.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(remote = "Self", rename_all = "lowercase")]
pub enum Need {
    /// Trace each other.
    Ptrace,
}

/// The sandbox a role asks for. An amount that is None or 0 asks for none.
///
/// Its `machine` is also read from the legacy `runtime`, which is never written.
#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct OpenRequest {
    /// The sandbox's own name, which opening is idempotent by.
    #[serde(deserialize_with = "filled")]
    pub name: String,
    /// The machine's name; "" for the driver's defaults and for one that is not saved.
    pub machine: String,
    /// The flow's role; "" for the run's own workspace.
    pub role: String,
    /// Absolute, or `~` or `~/...` on the machine.
    pub workdir: String,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present_whole"
    )]
    pub cpu_count: Option<u64>,
    /// Bytes.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present_whole"
    )]
    pub memory: Option<u64>,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present_whole"
    )]
    pub gpu_count: Option<u64>,
    /// Bytes each GPU must have.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present_whole"
    )]
    pub gpu_memory: Option<u64>,
    /// None or "" for the machine's own.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub image: Option<String>,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present_distinct"
    )]
    pub needs: Option<Vec<Need>>,
    /// Marks to put on the machine, where the platform has marks.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub labels: Option<BTreeMap<String, String>>,
}

impl Serialize for OpenRequest {
    fn serialize<S: Serializer>(&self, to: S) -> Result<S::Ok, S::Error> {
        Self::serialize(self, to)
    }
}

impl<'de> Deserialize<'de> for OpenRequest {
    fn deserialize<D: Deserializer<'de>>(from: D) -> Result<Self, D::Error> {
        let mut members = Map::deserialize(from)?;
        if let Some(runtime) = members.remove("runtime") {
            if !runtime.is_string() {
                return Err(D::Error::custom("runtime is no string"));
            }
            members.entry("machine").or_insert(runtime);
        }
        Self::deserialize(Value::Object(members)).map_err(D::Error::custom)
    }
}

/// A sandbox that is up.
#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Sandbox {
    /// What the driver finds the machine by, in any process of it.
    pub handle: String,
    /// How coganchor reaches the machine, `local` for this one.
    pub target: String,
    /// Absolute, or `~` or `~/...` on the machine.
    pub workdir: String,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub resources: Option<Given>,
    /// See [`Sandbox::is_managed`].
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub managed: Option<bool>,
    /// See [`Sandbox::is_mirrored`].
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub mirrored: Option<bool>,
    /// Directories put ahead of the target's PATH for native CLIs, in order.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "directories"
    )]
    pub path: Option<Vec<String>>,
}

impl Sandbox {
    /// Whether closing it takes the machine down, as it does where nothing is said.
    pub fn is_managed(&self) -> bool {
        self.managed.unwrap_or(true)
    }

    /// Whether an agent on an unmanaged machine works in a mirror of its own all the same.
    pub fn is_mirrored(&self) -> bool {
        self.mirrored.unwrap_or(false)
    }
}

/// Whether a machine is usable, and what it has.
#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct Check {
    /// Whether a sandbox can be brought up now.
    pub ok: bool,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub message: Option<String>,
    /// None, read from null too, where unknown.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub resources: Option<Resources>,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub details: Option<Details>,
}

/// What else a check found. A member of another name is ignored.
#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(remote = "Self")]
pub struct Details {
    /// The platform's own.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub version: Option<String>,
    /// What the machine is to hand out and has not got, a line each.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub short: Option<Vec<String>>,
    /// Every GPU listed, by id.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub gpus: Option<Vec<String>>,
    /// Those of `gpus` that answer; Some(None), which is null, where nobody could ask.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub usable: Option<Option<Vec<String>>>,
    /// What a sandbox may be run under, the default first.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub runtimes: Option<Vec<String>>,
    /// The hosts that may take a sandbox.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub nodes: Option<Vec<String>>,
    /// The login's home.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub home: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct HelloParams {
    pub protocol: Protocol,
    pub owner: Owner,
    pub plugin: Plugin,
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct HelloResult {
    pub protocol: Protocol,
}

/// The parameters of a call that takes a machine's settings and no more.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ConfigParams {
    pub config: Config,
}

pub type ValidateParams = ConfigParams;
pub type CheckParams = ConfigParams;
pub type SweepParams = ConfigParams;
pub type UnfencedParams = ConfigParams;

/// Answered with a [`Sandbox`].
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct OpenParams {
    pub config: Config,
    pub request: OpenRequest,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct CloseParams {
    /// As opening answered it.
    pub sandbox: Sandbox,
}

#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct DiscoverParams {
    /// Where to look, as the driver reads it; None or "" for its default.
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "present"
    )]
    pub source: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct DiscoverResult {
    pub machines: Vec<Config>,
}

/// Answered with a [`Config`].
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct AddressParams {
    /// What stood between the brackets of `-e <id>@[...]`.
    #[serde(deserialize_with = "filled")]
    pub address: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct UnfencedResult {
    /// Whether no machine of the settings can fence an agent; None, which is null, where that is
    /// not known.
    // Named so that leaving it out is refused, which serde lets an Option be by itself.
    #[serde(deserialize_with = "Option::deserialize")]
    pub unfenced: Option<bool>,
}

/// The id of a call.
#[derive(Debug, Clone, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(untagged)]
pub enum CallId {
    Number(#[serde(deserialize_with = "whole")] i64),
    Text(String),
}

/// Of `rpc.cancel`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct CancelParams {
    pub id: CallId,
}

/// Of `env.progress`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(remote = "Self", deny_unknown_fields)]
pub struct ProgressParams {
    /// The id of the `env.open` it is about.
    pub request_id: CallId,
    pub line: String,
}
