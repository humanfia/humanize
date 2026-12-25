//! `files.*`: files carried to and from a client a piece at a time.

use super::Ask;
use crate::rpc::RpcResult;

methods! {
    "files.create" => create,
    "files.write" => write,
    "files.read" => read,
    "files.close" => close,
}

async fn create(ask: Ask) -> RpcResult {
    ask.app
        .files
        .create(
            ask.params["name"].as_str().unwrap_or("file"),
            ask.params["size"].as_u64().unwrap_or(0),
        )
        .await
}

async fn write(ask: Ask) -> RpcResult {
    ask.app
        .files
        .write(
            ask.params["handle"].as_str().unwrap_or(""),
            ask.params["offset"].as_u64().unwrap_or(0),
            ask.params["data"].as_str().unwrap_or(""),
        )
        .await
}

async fn read(ask: Ask) -> RpcResult {
    ask.app
        .files
        .read(
            ask.params["handle"].as_str().unwrap_or(""),
            ask.params["offset"].as_u64().unwrap_or(0),
            ask.params["length"].as_u64().unwrap_or(65536) as usize,
        )
        .await
}

async fn close(ask: Ask) -> RpcResult {
    ask.app
        .files
        .close(ask.params["handle"].as_str().unwrap_or(""))
        .await
}
