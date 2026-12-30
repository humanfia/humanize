//! What one line of the callback socket holds: a call as it is read, and an error as it is written.

use crate::wire::blob::Blobs;
use crate::wire::fault::code;
use crate::wire::flow::{ErrorKind, RequestId, method};
use crate::wire::shape::Contract;
use crate::wire::{Fault, line};
use serde::Serialize;
use serde::de::DeserializeOwned;
use serde_json::{Map, Value, json};

/// What of a line is left to what goes around a call, a result or an error.
pub const AROUND: usize = 1024;

pub fn dumps(value: &Value) -> String {
    value.to_string()
}

/// Reads what a method takes.
pub fn read<T: DeserializeOwned>(params: Value) -> Result<T, Fault> {
    serde_json::from_value(params).map_err(|why| ErrorKind::InvalidParams.fault(why.to_string()))
}

/// Writes what a method answers.
pub fn written(result: impl Serialize) -> Result<Value, Fault> {
    serde_json::to_value(result).map_err(|why| ErrorKind::InternalError.fault(why.to_string()))
}

/// An error as its line, whole or, too long for one, without what it says besides its kind.
pub fn refusal(id: &Value, why: &Fault) -> Vec<u8> {
    let said = json!({"jsonrpc": "2.0", "id": id, "error": why.to_json()});
    line::encode(&said, line::longest::FLOW).unwrap_or_else(|| {
        let short = Fault::of(why.code, why.kind(), "The error is too long for a line.");
        let said = json!({"jsonrpc": "2.0", "id": null, "error": short.to_json()});
        line::encode(&said, line::longest::FLOW).unwrap_or_default()
    })
}

/// An answer as its line, and the blobs made for it.
pub fn answer(
    blobs: &Blobs,
    id: &RequestId,
    asked: &str,
    answered: Result<Value, Fault>,
) -> (Vec<u8>, Vec<String>) {
    let id = json!(id);
    let mut made = Vec::new();
    let room = (line::longest::FLOW - AROUND).saturating_sub(line::size(&id));
    let answered = answered.and_then(|mut result| {
        // Calls handed out fit as they are, and name their own blobs: moved into another, those
        // would be looked for by nobody.
        if asked != method::WORKER_TAKE {
            made = blobs.fit(&mut result, Contract::flow().result(asked), room, dumps);
        }
        if line::size(&result) > room {
            // Nobody hears of these, and so nobody would close them.
            made.drain(..).for_each(|id| blobs.close(&id));
            let why = format!("What {asked} answers is too long for a line.");
            return Err(ErrorKind::TooLarge.fault(why));
        }
        Ok(result)
    });
    let mut why = match answered {
        Ok(result) => {
            let said = json!({"jsonrpc": "2.0", "id": id, "result": result});
            let line = line::encode(&said, line::longest::FLOW);
            return (line.unwrap_or_default(), made);
        }
        Err(why) => why,
    };
    if why.kind().is_empty() {
        why = why.with("kind", "InternalError".into());
    }
    if let Some(data) = &mut why.data {
        // A message is at most 8192 characters, which are four times the bytes and, each a
        // control character, twelve times those.
        let room = room.saturating_sub(line::size(&json!(why.message)));
        made.extend(blobs.fit(data, Contract::flow().error(), room, dumps));
    }
    (refusal(&id, &why), made)
}

/// What a line too long to be read is answered with, before its connection closes.
pub fn too_long() -> Vec<u8> {
    let why = Fault::new(code::TOO_LARGE, "A line is at most 65536 bytes.");
    let said = json!({"jsonrpc": "2.0", "error": why.to_json()});
    line::encode(&said, line::longest::FLOW).unwrap_or_default()
}

/// What a line asks.
pub struct Request {
    pub id: Option<RequestId>,
    pub method: String,
    pub params: Value,
}

impl Request {
    /// Reads one, or says why it is none, with the id it is refused under.
    pub fn read(mut said: Map<String, Value>) -> Result<Self, (Value, &'static str)> {
        let id = said.shift_remove("id");
        let read = id
            .clone()
            .map(serde_json::from_value::<RequestId>)
            .transpose();
        let Ok(read) = read else {
            return Err((Value::Null, "The id of a call is text or an integer."));
        };
        let id = id.unwrap_or(Value::Null);
        if said.get("jsonrpc") != Some(&json!("2.0")) {
            return Err((id, "A call says jsonrpc 2.0."));
        }
        let Some(Value::String(method)) = said.shift_remove("method") else {
            return Err((id, "A call names its method."));
        };
        let params = said.shift_remove("params").unwrap_or_else(|| json!({}));
        if !params.is_object() {
            return Err((id, "What a call takes is an object."));
        }
        Ok(Self {
            id: read,
            method,
            params,
        })
    }
}
