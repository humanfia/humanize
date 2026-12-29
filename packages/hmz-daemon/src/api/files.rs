//! `files.*`: files carried to and from a client a piece at a time.

use serde_json::{Value, json};

use super::Ask;
use crate::epic::numbered;
use crate::rpc::{RpcError, RpcResult};
use crate::session;
use crate::store::bundle::plain;
use crate::store::files::{CHUNK, LARGEST};

methods! {
    "files.create" => create,
    "files.write" => write,
    "files.read" => read,
    "files.close" => close,
}

/// Carries out what reads or writes a disk where it holds no other call up.
pub async fn aside<T: Send + 'static>(
    work: impl FnOnce() -> Result<T, RpcError> + Send + 'static,
) -> Result<T, RpcError> {
    let done = session::aside(work).await;
    // Why a thread panicked may quote what it was working on.
    done.unwrap_or_else(|why| Err(RpcError::internal(plain(&format!("{why}.")))))
}

/// A whole number a call says, or what it is where it says none: refused out of its range.
pub fn within(
    ask: &Ask,
    name: &str,
    or: u64,
    least: u64,
    most: Option<u64>,
) -> Result<u64, RpcError> {
    let said = ask
        .params
        .get(name)
        .map_or(Some(or), Value::as_u64)
        .filter(|said| *said >= least && most.is_none_or(|most| *said <= most));
    said.ok_or_else(|| {
        let upto = most.map(|most| format!(" to {most}")).unwrap_or_default();
        let method = &ask.method;
        RpcError::invalid_params(format!(
            "{method} takes {name} as integer from {least}{upto}."
        ))
    })
}

async fn create(ask: Ask) -> RpcResult {
    let size = within(&ask, "size", 0, 0, Some(LARGEST))?;
    aside(move || {
        let made = ask.app.files.create(&ask.session, ask.text("name"), size);
        let handle = made.map_err(|why| RpcError::internal(numbered(&why)))?;
        Ok(json!({"handle": handle}))
    })
    .await
}

async fn write(ask: Ask) -> RpcResult {
    let offset = within(&ask, "offset", 0, 0, None)?;
    aside(move || {
        let (handle, data) = (ask.text("handle"), ask.text("data"));
        let size = ask.app.files.write(&ask.session, handle, offset, data)?;
        Ok(json!({"size": size}))
    })
    .await
}

async fn read(ask: Ask) -> RpcResult {
    let length = within(&ask, "length", 0, 1, Some(CHUNK as u64))?;
    let offset = within(&ask, "offset", 0, 0, None)?;
    aside(move || {
        let handle = ask.text("handle");
        let files = &ask.app.files;
        let (data, eof) = files.read(&ask.session, handle, offset, length as usize)?;
        Ok(json!({"data": data, "eof": eof}))
    })
    .await
}

async fn close(ask: Ask) -> RpcResult {
    aside(move || {
        ask.app.files.close(&ask.session, ask.text("handle"))?;
        Ok(json!({}))
    })
    .await
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn what_a_panic_quotes_is_said_without_a_credential() {
        let went = aside::<()>(|| panic!("no such thing: glpat-ABCDEFGHIJKLMNOP")).await;
        let said = went.unwrap_err().message;
        assert!(said.contains("no such thing: [redacted]"), "{said}");
    }
}
