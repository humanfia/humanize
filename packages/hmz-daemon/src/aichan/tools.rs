//! Her tools: each a call or two of the daemon's methods over her link, which holds them to her
//! reach. A call refused is the tool failing, and her turn goes on.

use std::sync::{Arc, OnceLock};

use async_trait::async_trait;
use hmz_wire::pyjson::{Style, dumps};
use serde::Deserialize;
use serde_json::{Map, Value, json};

use super::cli;
use super::link::{Link, outlasts, said};
use crate::seam::Failure;
use crate::seam::agent::{Tool, ToolAnswer, ToolCall};

/// The most characters of an answer she reads: more than a turn could hold, and what is cut says
/// so.
const MOST: usize = 200_000;

/// The same calls as her tools, as a program on her PATH.
const PROGRAM: &str = "hmz-ai";
const ABOUT: &str = "Operates hmz, as Ai-chan's tools do.";

/// One call: its name, what it is for, and the JSON Schema of what it takes.
#[derive(Deserialize)]
pub struct Offered {
    pub name: String,
    pub about: String,
    pub takes: Value,
}

pub fn calls() -> &'static [Offered] {
    static CALLS: OnceLock<Vec<Offered>> = OnceLock::new();
    CALLS.get_or_init(|| serde_json::from_str(include_str!("tools.json")).expect("embedded"))
}

/// One parameter of a call, read off its schema.
pub struct Param<'a> {
    pub name: &'a str,
    pub about: &'a str,
    pub required: bool,
    /// `string`, `integer`, `boolean`, `array` for a list of text, or `object`.
    pub kind: &'a str,
    /// Whether nothing at all may be said for it.
    nullable: bool,
    least: Option<i64>,
    most: Option<i64>,
    pub default: Option<&'a Value>,
}

pub fn params(takes: &Value) -> impl Iterator<Item = Param<'_>> {
    let named = takes["properties"].as_object().into_iter().flatten();
    named.map(|(name, one)| {
        let any = one["anyOf"].as_array();
        let is_null = |one: &&Value| one["type"] == "null";
        let nullable = any.is_some_and(|any| any.iter().any(|one| is_null(&one)));
        let of = any.and_then(|any| any.iter().find(|one| !is_null(one)));
        let of = of.unwrap_or(one);
        let required = takes["required"].as_array().into_iter().flatten();
        Param {
            name,
            about: one["description"].as_str().unwrap_or(""),
            required: required.into_iter().any(|one| one == name),
            // The one shape named by reference is a mapping, given as one or as JSON text.
            kind: of["type"].as_str().unwrap_or("object"),
            nullable,
            least: of["minimum"].as_i64(),
            most: of["maximum"].as_i64(),
            default: one.get("default"),
        }
    })
}

impl Param<'_> {
    /// What was given for it, as its call takes it. Words typed say numbers and mappings too.
    fn read(&self, given: Value) -> Result<Value, String> {
        if self.nullable && given.is_null() {
            return Ok(given);
        }
        let no = |what: &str| Err(format!("Input should be a valid {what}"));
        match (self.kind, given) {
            ("string", given @ Value::String(_)) => Ok(given),
            ("string", _) => no("string"),
            ("integer", given) => {
                let typed = given.as_str().and_then(|one| one.trim().parse().ok());
                let Some(read) = given.as_i64().or(typed) else {
                    return no("integer");
                };
                match (self.least, self.most) {
                    (Some(least), _) if read < least => {
                        Err(format!("Input should be greater than or equal to {least}"))
                    }
                    (_, Some(most)) if read > most => {
                        Err(format!("Input should be less than or equal to {most}"))
                    }
                    _ => Ok(json!(read)),
                }
            }
            ("boolean", given @ Value::Bool(_)) => Ok(given),
            ("boolean", given) => match given.as_str() {
                Some("true") => Ok(json!(true)),
                Some("false") => Ok(json!(false)),
                _ => no("boolean"),
            },
            ("array", Value::Array(given)) => {
                if given.iter().all(Value::is_string) {
                    return Ok(Value::Array(given));
                }
                no("list of strings")
            }
            ("array", _) => no("list"),
            (_, given @ Value::Object(_)) => Ok(given),
            (_, Value::String(typed)) => match serde_json::from_str(&typed) {
                Ok(read @ Value::Object(_)) => Ok(read),
                Ok(_) => no("dictionary"),
                Err(why) => Err(format!("Invalid JSON: {why}")),
            },
            _ => no("dictionary"),
        }
    }
}

/// What a call is given, whole: each of its parameters as given or by default. Refused with
/// every parameter it cannot take, and why.
pub fn taken(takes: &Value, mut given: Map<String, Value>) -> Result<Value, Vec<(String, String)>> {
    let mut whole = Map::new();
    let mut wrong = Vec::new();
    for one in params(takes) {
        let read = match given.shift_remove(one.name) {
            Some(given) => one.read(given),
            None if one.required => Err("Field required".to_owned()),
            None => Ok(one.default.cloned().unwrap_or_else(|| json!({}))),
        };
        match read {
            Ok(read) => {
                whole.insert(one.name.to_owned(), read);
            }
            Err(why) => wrong.push((one.name.to_owned(), why)),
        }
    }
    let extra = given.into_iter().map(|one| one.0);
    wrong.extend(extra.map(|one| (one, "Extra inputs are not permitted".to_owned())));
    if wrong.is_empty() {
        Ok(Value::Object(whole))
    } else {
        Err(wrong)
    }
}

/// An answer as she reads it: JSON, cut where it is longer than she could read.
fn told(answer: Value) -> String {
    let text = match answer {
        Value::String(text) => text,
        answer => dumps(&answer, Style::DEFAULT),
    };
    match text.char_indices().nth(MOST) {
        None => text,
        Some((at, _)) => {
            let cut = text[at..].chars().count();
            format!("{}\n... cut: {cut} more characters", &text[..at])
        }
    }
}

/// The methods there are to call, off the daemon's own document.
fn methods(document: &Value, prefix: &str) -> Value {
    let all = document["methods"].as_array().into_iter().flatten();
    let named = |one: &Value| one["name"].as_str().unwrap_or("").starts_with(prefix);
    let all = all.filter(|one| named(one) && one["x-hmz-reach"]["scope"] != "never");
    let or = |one: &Value, name: &str, or: Value| one.get(name).cloned().unwrap_or(or);
    let listed = all.map(|one| {
        let params = one["params"].as_array().into_iter().flatten();
        let params = params.map(|param| {
            let mut schema = or(param, "schema", json!({}));
            if param["required"] == true {
                schema["required"] = json!(true);
            }
            (param["name"].as_str().unwrap_or("").to_owned(), schema)
        });
        json!({
            "method": one["name"], "summary": or(one, "summary", json!("")),
            "writes": or(one, "x-hmz-writes", json!(false)),
            "reach": or(one, "x-hmz-reach", json!({})),
            "params": params.collect::<Map<_, _>>(),
        })
    });
    listed.collect()
}

/// A side question of one session, asked as `btw.ask` asks one, and its aside left.
async fn asks_session(link: &Arc<Link>, given: &Value) -> Result<Value, Failure> {
    let (workspace, slot) = (link.workspace(&given["workspace"]), &given["slot"]);
    let mut epic = String::new();
    if slot != "" {
        // Any host but the workspace's own is named by what it holds.
        let to = said(json!({"workspace": workspace, "slot": slot}));
        let held = link.call("hosts.status", to).await?;
        let named = ["epic", "chat"].iter().filter_map(|one| held[one].as_str());
        let named = named.into_iter().find(|one| !one.is_empty());
        let slot = slot.as_str().unwrap_or("");
        let why = format!("The host {slot} holds no epic to ask a session of.");
        epic = named
            .ok_or_else(|| Failure::new("LookupError", why))?
            .to_owned();
    }
    let key = given["key"].as_str().unwrap_or("");
    let aside = format!("ai-chan:{epic}:{key}");
    let asked = json!({
        "workspace": workspace, "epic": epic, "aside": aside, "to": key,
        "question": given["question"],
    });
    let left = said(json!({"workspace": workspace, "aside": aside}));
    let link = link.clone();
    let answered = outlasts(|given_up| async move {
        let answered = link.unless(&given_up, "btw.ask", said(asked)).await;
        // Left where her reach lets her leave it: one it does not is not the question failing. One
        // that was refused may be still answering another, and is not hers.
        if answered.is_ok() || given_up.is_cancelled() {
            let _ = link.call("btw.leave", left).await;
        }
        answered
    });
    let answered = answered.await?;
    Ok(answered.get("answer").cloned().unwrap_or(json!("")))
}

/// Carries out one of her calls, given all it takes.
pub async fn carried(link: &Arc<Link>, name: &str, mut given: Value) -> Result<String, Failure> {
    let workspace = given["workspace"].clone();
    let but = |given: &Value, names: &[&str]| {
        let mut given = said(given.clone());
        given.retain(|name, _| !names.contains(&name.as_str()));
        given
    };
    let placed = || match given.get("workspace") {
        Some(_) => {
            let mut given = given.clone();
            given["workspace"] = link.workspace(&workspace);
            said(given)
        }
        None => said(given.clone()),
    };
    let epic = |method: &'static str| {
        let asked = but(&given, &["workspace", "slot", "force"]);
        link.on_host(&workspace, &given["slot"], method, asked)
    };
    let answer = match name {
        "overview" => {
            let (running, workspaces) = tokio::join!(
                link.call("hosts.running", Map::new()),
                link.call("workspaces.list", Map::new()),
            );
            json!({"running": running?, "workspaces": workspaces?})
        }
        "epics_list" => link.call("runs.list", placed()).await?,
        "epic_view" => link.call("runs.get", placed()).await?,
        "transcript_read" => link.call("runs.trace", placed()).await?,
        "trace_read" => link.call("runs.timeline", placed()).await?,
        "usage" => link.call("runs.usage", placed()).await?,
        "ask_session" => asks_session(link, &given).await?,
        "say" => epic("epic.say").await?,
        "answer" => epic("epic.answer").await?,
        "start" => epic("epic.start").await?,
        "stop" if given["force"] == true => epic("epic.force").await?,
        "stop" => epic("epic.stop").await?,
        "env_list" => link.call("hosts.env.list", placed()).await?,
        "env_read" => link.call("hosts.env.read", placed()).await?,
        "env_write" => link.call("hosts.env.write", placed()).await?,
        "env_exec" => link.call("hosts.env.exec", placed()).await?,
        "env_grep" => link.call("hosts.env.grep", placed()).await?,
        "settings_get" => link.call("settings.get", placed()).await?,
        "nous_list" => link.call("nous.list", Map::new()).await?,
        "hmz_methods" => {
            let document = link.call("rpc.discover", Map::new()).await?;
            methods(&document, given["prefix"].as_str().unwrap_or(""))
        }
        // What was given is said whole from here on: a null says something.
        "settings_set" | "nous_set" | "hmz_call" => {
            let key = if name == "hmz_call" {
                "params"
            } else {
                "values"
            };
            let mut whole = match given[key].take() {
                Value::Object(whole) => whole,
                _ => Map::new(),
            };
            let method = match name {
                "settings_set" => "settings.set",
                "nous_set" => {
                    whole.insert("name".to_owned(), given["name"].take());
                    "nous.set"
                }
                _ => given["method"].as_str().unwrap_or(""),
            };
            link.call(method, whole).await?
        }
        name => {
            return Err(Failure::new(
                "LookupError",
                format!("There is no tool {name}."),
            ));
        }
    };
    Ok(told(answer))
}

/// One of her tools, or, of no name, all of them as one program.
struct Calls {
    link: Arc<Link>,
    of: Option<&'static Offered>,
}

#[async_trait]
impl ToolCall for Calls {
    async fn call(&self, asked: Map<String, Value>) -> Result<ToolAnswer, Failure> {
        let Some(of) = self.of else {
            return Ok(cli::ran(PROGRAM, ABOUT, &self.link, asked.get("argv")).await);
        };
        let said = match taken(&of.takes, asked) {
            Ok(given) => carried(&self.link, &of.name, given).await,
            Err(wrong) => {
                let wrong = wrong.iter().map(|(name, why)| format!("{name}: {why}"));
                let why = wrong.collect::<Vec<_>>().join("; ");
                Err(Failure::new("ValidationError", why))
            }
        };
        Ok(ToolAnswer {
            out: said?,
            ..ToolAnswer::default()
        })
    }
}

/// Her tools, and the same calls as a program, over one link: a harness takes whichever it can.
pub fn offered(link: Link) -> Vec<Tool> {
    let link = Arc::new(link);
    let tool = |name: &str, about: &str, takes: Value, of| Tool {
        name: name.to_owned(),
        description: about.to_owned(),
        parameters: takes,
        cli: of,
        call: Arc::new(Calls {
            link: link.clone(),
            of: None,
        }),
    };
    let tools = calls().iter().map(|one| Tool {
        call: Arc::new(Calls {
            link: link.clone(),
            of: Some(one),
        }),
        ..tool(&one.name, &one.about, one.takes.clone(), false)
    });
    let mut tools: Vec<Tool> = tools.collect();
    tools.push(tool(PROGRAM, ABOUT, json!({}), true));
    tools
}

#[cfg(test)]
mod tests {
    use super::*;

    /// REQ-DAEMON-001: an answer longer than a turn could hold is cut, and says by how much.
    #[test]
    fn a_long_answer_is_cut_and_says_so() {
        let whole = "\u{e9}".repeat(MOST);
        assert_eq!(told(json!(whole)), whole);
        let cut = told(json!(format!("{whole}abcde")));
        assert_eq!(cut, format!("{whole}\n... cut: 5 more characters"));
    }

    /// REQ-DAEMON-001: the setting she is shown how to write is one `settings.set` takes.
    #[test]
    fn the_setting_she_is_shown_to_write_can_be_written() {
        let all = offered(Link::new("/nowhere/ai-0.sock".into(), String::new()));
        let takes = &all
            .iter()
            .find(|one| one.name == "settings_set")
            .unwrap()
            .parameters;
        let told = &takes["properties"]["values"]["description"];
        let (_, shown) = told.as_str().unwrap().split_once("e.g. ").unwrap();
        let shown: Map<String, Value> = serde_json::from_str(shown.trim_end_matches('.')).unwrap();
        assert!(!shown.is_empty());
        let spec = &crate::rpc::catalog().methods["settings.set"];
        crate::rpc::validate_params(spec, &shown).unwrap();
    }

    /// REQ-DAEMON-001: a tool that fails is answered with the kind of failure it was.
    #[tokio::test]
    async fn a_tool_that_fails_says_how() {
        let all = offered(Link::new("/nowhere/ai-0.sock".into(), String::new()));
        let of = |name: &str| all.iter().find(|one| one.name == name).unwrap();
        let why = of("settings_get").call.call(Map::new()).await;
        assert_eq!(why.unwrap_err().kind, "ConnectionError");
        let why = of("say").call.call(Map::new()).await;
        assert_eq!(why.unwrap_err().kind, "ValidationError");
    }
}
