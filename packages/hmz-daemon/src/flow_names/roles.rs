//! The places a flow declares, as clients are told of them, and the agents kept for them.

use crate::wire::flow::{AgentRole, Amounts, EnvRole, PoolRole};
use serde_json::{Map, Value, json};

use super::given::kept_agent;
use super::known::{Here, Known};
use crate::placement::{Nous, holds_agent};
use crate::plugins::is_of_a_machine;
use crate::rpc::RpcError;

/// The agent of each role as it is kept, once every role that needs one has it.
pub fn set_agents(
    known: &Here,
    flow: &str,
    roles: &[AgentRole],
    given: Map<String, Value>,
) -> Result<Map<String, Value>, RpcError> {
    let read = |role: &str, said: &Value| {
        let kept = said.as_str().and_then(|one| kept_agent(known, one));
        // A name alone is an agent only where a virtual nous of that name starts at one.
        let kept = kept.filter(|one| one.contains('/') || known.nous(one).is_ok());
        kept.map(Value::String).ok_or_else(|| {
            let said = said
                .as_str()
                .map_or_else(|| said.to_string(), str::to_owned);
            let why = format!("{role} is not given an agent as -a spells one: {said}.");
            RpcError::bad_request(why)
        })
    };
    let mut agents = Map::new();
    for (role, said) in given {
        let kept = match said.as_array() {
            None => read(&role, &said)?,
            Some(all) => {
                if roles.iter().any(|one| one.name == role && !one.multiple) {
                    let why = format!("{role} accepts a single agent, not a list.");
                    return Err(RpcError::bad_request(why));
                }
                let all = all.iter().map(|one| read(&role, one));
                Value::Array(all.collect::<Result<_, _>>()?)
            }
        };
        agents.insert(role, kept);
    }
    let is_left = |role: &&AgentRole| {
        let said = agents.get(&role.name);
        let is_given = said.is_some_and(|one| one.as_array().is_none_or(|all| !all.is_empty()));
        role.required && !role.outworlder && !is_given
    };
    let left = roles.iter().filter(is_left).map(|one| one.name.as_str());
    let left = left.collect::<Vec<_>>().join(", ");
    if left.is_empty() {
        return Ok(agents);
    }
    Err(RpcError::bad_request(format!(
        "{flow} needs an agent for {left}."
    )))
}

/// An agent's place, and which of the CLIs installed could fill it.
pub fn agent_role(role: &AgentRole, clis: &[(String, Nous)]) -> Value {
    let serves = clis
        .iter()
        .filter(|(_, one)| holds_agent(role, one).is_ok());
    json!({
        "name": role.name,
        "required": role.required,
        "auto": role.outworlder,
        "harness": role.harness.as_deref().unwrap_or(""),
        "permission": role.permission,
        "skills": role.skills,
        "clis": serves.map(|one| one.0.as_str()).collect::<Vec<_>>(),
        "multiple": role.multiple,
    })
}

/// An environment's place, and the least it is to have.
pub fn env_role(role: &EnvRole) -> Value {
    let least = role.amounts.clone().unwrap_or_default();
    // What it asks of the machine is said apart.
    let does = role.capabilities.iter().filter(|one| !is_of_a_machine(one));
    let mut capabilities: Vec<&String> = does.collect();
    capabilities.sort();
    json!({
        "name": role.name,
        "required": role.required,
        "auto": role.local,
        "cpu": least.cpu_count.unwrap_or(0),
        "memory": least.memory.unwrap_or(0),
        "gpu": least.gpu_count.unwrap_or(0),
        "gpu_memory": least.gpu_memory.unwrap_or(0),
        "capabilities": capabilities,
        "image": role.image.as_deref().unwrap_or(""),
        "driver": role.driver.as_deref().unwrap_or(""),
        "pool": false,
    })
}

/// A pool, as an environment role of what each acquire brings up, and the most it may ask for.
pub fn pool_role(role: &PoolRole) -> Value {
    let mut said = env_role(&role.env);
    let (max, total): (Amounts, Amounts) = (
        role.max.clone().unwrap_or_default(),
        role.total.clone().unwrap_or_default(),
    );
    for (name, one) in [
        ("name", json!(role.name)),
        ("required", json!(role.required)),
        ("auto", json!(false)),
        ("pool", json!(true)),
        ("max_cpu", json!(max.cpu_count)),
        ("total_cpu", json!(total.cpu_count)),
        ("max_memory", json!(max.memory)),
        ("total_memory", json!(total.memory)),
        ("max_gpu", json!(max.gpu_count)),
        ("total_gpu", json!(total.gpu_count)),
        ("max_gpu_memory", json!(max.gpu_memory)),
    ] {
        said[name] = one;
    }
    said
}
