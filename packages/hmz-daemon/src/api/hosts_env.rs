//! `hosts.env.*`: the environments of an epic, for whoever is not attached.

use super::{Ask, unfinished};
use crate::desk::DeskState;
use crate::rpc::RpcResult;
use serde_json::{Value, json};
use std::path::PathBuf;

methods! {
    "hosts.env.list" => unfinished,
    "hosts.env.read" => read,
    "hosts.env.write" => write,
    "hosts.env.exec" => exec,
    "hosts.env.grep" => grep,
}

async fn read(ask: Ask) -> RpcResult {
    let root = PathBuf::from(ask.params["workspace"].as_str().unwrap_or("."));
    let offset = ask
        .params
        .get("offset")
        .and_then(Value::as_u64)
        .unwrap_or(0) as usize;
    let length = ask
        .params
        .get("length")
        .and_then(Value::as_u64)
        .map(|l| l as usize);
    ask.app.desk.env_read(
        &root,
        ask.params["path"].as_str().unwrap_or(""),
        offset,
        length,
    )
}

async fn write(ask: Ask) -> RpcResult {
    let root = PathBuf::from(ask.params["workspace"].as_str().unwrap_or("."));
    let text = ask.params["text"].as_str().unwrap_or("");
    ask.app.desk.env_write(
        &root,
        ask.params["path"].as_str().unwrap_or(""),
        text.as_bytes(),
        None,
    )?;
    Ok(json!({ "size": text.len() }))
}

async fn exec(ask: Ask) -> RpcResult {
    let root = PathBuf::from(ask.params["workspace"].as_str().unwrap_or("."));
    let argv: Vec<String> = ask.params["argv"]
        .as_array()
        .map(|a| {
            a.iter()
                .filter_map(Value::as_str)
                .map(ToOwned::to_owned)
                .collect()
        })
        .unwrap_or_default();
    DeskState::exec_argv(&root, &argv)
}

async fn grep(ask: Ask) -> RpcResult {
    let root = PathBuf::from(ask.params["workspace"].as_str().unwrap_or("."));
    ask.app.desk.env_search(
        &root,
        ask.params["pattern"].as_str().unwrap_or(""),
        true,
        true,
        ask.params
            .get("limit")
            .and_then(Value::as_u64)
            .unwrap_or(200) as usize,
    )
}
