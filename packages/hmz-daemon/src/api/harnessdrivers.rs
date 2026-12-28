//! `harnessdrivers.*`: the harness drivers installed, each loaded to say whether it can be.

use serde_json::Value;

use super::Ask;
use super::envdrivers::{installed, listed, removed, shown};
use crate::plugins::Kind;
use crate::rpc::RpcResult;

methods! {
    "harnessdrivers.list" => list,
    "harnessdrivers.get" => get,
    "harnessdrivers.install" => install,
    "harnessdrivers.remove" => remove,
}

async fn list(ask: Ask) -> RpcResult {
    listed(&ask, Kind::Harness).await.map(Value::Object)
}

async fn get(ask: Ask) -> RpcResult {
    shown(&ask, Kind::Harness).await
}

async fn install(ask: Ask) -> RpcResult {
    installed(&ask, Kind::Harness).await
}

async fn remove(ask: Ask) -> RpcResult {
    removed(&ask, Kind::Harness).await
}
