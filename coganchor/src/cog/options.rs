//! A turn's options: the options of a turn of the shared cog ([`CogArgs`]), given as a JSON
//! object whose keys are those options without their leading `--`.
//!
//! The controller's `turns.start` takes them as its `cog` object, and hands them on to the
//! cog as the `options` of its control channel's `turn.start`; both read them here, the same
//! way, into the same [`CogArgs`].

use std::ffi::OsString;

use clap::Parser;
use serde_json::{Map, Value};

use crate::cli::CogArgs;

/// The options of one turn, written out as words and parsed as `coganchor cog` once parsed
/// them.
#[derive(Debug, Parser)]
#[command(name = "cog", no_binary_name = true, disable_help_flag = true)]
struct Line {
    #[command(flatten)]
    cog: CogArgs,
}

/// A turn's options written out from their JSON object, and what the controller keeps of it
/// for itself.
#[derive(Debug, Default)]
pub struct Written {
    /// `--key[=value]`, in the order of the object.
    pub words: Vec<String>,
    /// `token`: the secret of a `tcp://` target, the controller's to reach it with.
    pub token: Option<String>,
    /// `harness`: where the cog is that runs the turn.
    pub harness: Option<String>,
}

/// Writes out `options`: each key is an option without its `--` (`_` read as `-`): a text or
/// a number is `--key=value`, `true` is `--key`, `false` and `null` are left out, an array
/// repeats the option once per item (a pair `[A, B]` as `A=B`), and an object is its JSON.
/// `token` and `harness` are kept apart, and a key of `refused` is refused, as one that is no
/// option is, with `-32602` and `<method> takes <prefix>.<key> as a cog option.`
pub fn written(
    method: &str,
    prefix: &str,
    options: &Map<String, Value>,
    refused: &[&str],
) -> Result<Written, String> {
    let wrong = |key: &str| format!("{method} takes {prefix}.{key} as a cog option.");
    let mut written = Written::default();
    for (key, value) in options {
        let key = key.replace('_', "-");
        let named = key.chars().next().is_some_and(|c| c.is_ascii_lowercase())
            && key
                .chars()
                .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '-');
        if !named || refused.contains(&key.as_str()) {
            return Err(wrong(&key));
        }
        if key == "token" || key == "harness" {
            let text = match value {
                Value::Null => continue,
                Value::String(text) => text.clone(),
                _ => return Err(wrong(&key)),
            };
            if key == "token" {
                written.token = Some(text);
            } else {
                written.harness = Some(text);
            }
            continue;
        }
        let items: Vec<&Value> = match value {
            Value::Array(items) => items.iter().collect(),
            one => vec![one],
        };
        for item in items {
            match item {
                Value::Null | Value::Bool(false) => {}
                Value::Bool(true) => written.words.push(format!("--{key}")),
                Value::String(text) => written.words.push(format!("--{key}={text}")),
                Value::Number(n) => written.words.push(format!("--{key}={n}")),
                Value::Object(_) => written.words.push(format!("--{key}={item}")),
                Value::Array(pair) => {
                    let words: Option<Vec<&str>> = pair.iter().map(Value::as_str).collect();
                    match words {
                        Some(words) if !words.is_empty() => {
                            written.words.push(format!("--{key}={}", words.join("=")));
                        }
                        _ => return Err(wrong(&key)),
                    }
                }
            }
        }
    }
    Ok(written)
}

/// The options `words` say, around the program `argv`; why not, as `coganchor cog` would
/// have refused them.
pub fn parsed(words: &[String], argv: &[OsString]) -> Result<CogArgs, String> {
    let mut line: Vec<OsString> = words.iter().map(OsString::from).collect();
    line.push("--".into());
    line.extend(argv.iter().cloned());
    let args = Line::try_parse_from(line)
        .map(|line| line.cog)
        .map_err(|e| e.render().to_string().trim().to_owned())?;
    // A word no option takes would have been read as the program's first.
    if args.command != argv {
        let stray = args
            .command
            .first()
            .map(|one| one.to_string_lossy().into_owned());
        return Err(format!(
            "error: unexpected argument '{}' found",
            stray.unwrap_or_default()
        ));
    }
    Ok(args)
}

/// The options a turn's JSON object says, around `argv`, as the cog reads them: `token` and
/// `harness` other than `local` are the controller's, and refused here.
pub fn of(
    method: &str,
    options: &Map<String, Value>,
    argv: &[OsString],
) -> Result<CogArgs, String> {
    let written = written(method, "options", options, &["token"])?;
    let mut words = written.words;
    if let Some(harness) = written.harness {
        words.push(format!("--harness={harness}"));
    }
    parsed(&words, argv)
}

/// Each relative path among `args`, taken against `cwd`: where a turn given a working
/// directory of its own names its paths from. Its workspace is `cwd` where it names none.
pub fn rooted(args: &mut CogArgs, cwd: &str) {
    use crate::cog::config::abspath_from;
    let root = |path: &mut String| {
        if !path.is_empty() && !path.starts_with('/') {
            *path = abspath_from(path, cwd);
        }
    };
    if args.workspace.as_deref().is_none_or(str::is_empty) {
        args.workspace = Some(cwd.to_owned());
    }
    for path in [
        &mut args.workspace,
        &mut args.remote_path,
        &mut args.shadow,
        &mut args.chdir,
    ]
    .into_iter()
    .flatten()
    {
        root(path);
    }
    for path in args.local_paths.iter_mut().chain(&mut args.local_execs) {
        root(path);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn object(value: Value) -> Map<String, Value> {
        value.as_object().unwrap().clone()
    }

    #[test]
    fn an_object_is_written_out_as_its_options() {
        let written = written(
            "turns.start",
            "cog",
            &object(serde_json::json!({
                "target": "ssh://box",
                "local-path": ["/a", "/b"],
                "redirect": [["/x", "/y"]],
                "force": true,
                "native": false,
                "net_allow": "h:1",
                "fence": {"fs": []},
                "token": "s3cret",
                "harness": "local",
            })),
            &[],
        )
        .unwrap();
        assert_eq!(
            written.words,
            [
                "--target=ssh://box",
                "--local-path=/a",
                "--local-path=/b",
                "--redirect=/x=/y",
                "--force",
                "--net-allow=h:1",
                "--fence={\"fs\":[]}",
            ]
        );
        assert_eq!(written.token.as_deref(), Some("s3cret"));
        assert_eq!(written.harness.as_deref(), Some("local"));
    }

    #[test]
    fn a_key_that_is_no_option_is_refused() {
        for key in ["", "-x", "Target", "a b", "plain"] {
            let mut options = Map::new();
            options.insert(key.into(), Value::Bool(true));
            assert!(
                written("turns.start", "cog", &options, &["plain"]).is_err(),
                "{key}"
            );
        }
        let said = written(
            "turn.start",
            "options",
            &object(serde_json::json!({"Bad": 1})),
            &[],
        )
        .unwrap_err();
        assert_eq!(said, "turn.start takes options.Bad as a cog option.");
        // Written out, but no option of a turn's.
        for key in ["control", "log-level", "check"] {
            let mut options = Map::new();
            options.insert(key.into(), Value::from("x"));
            assert!(
                of("turn.start", &options, &["true".into()]).is_err(),
                "{key}"
            );
        }
        let token = object(serde_json::json!({"token": "t"}));
        assert!(of("turn.start", &token, &["true".into()]).is_err());
    }

    #[test]
    fn options_are_parsed_as_the_command_line_was() {
        let args = of(
            "turn.start",
            &object(serde_json::json!({"plain": true, "map": ["/a=/b"], "sandbox": "bwrap"})),
            &["claude".into(), "--print".into()],
        )
        .unwrap();
        assert!(args.plain);
        assert_eq!(args.maps, ["/a=/b"]);
        assert_eq!(args.sandbox.as_deref(), Some("bwrap"));
        assert_eq!(args.target, "local");
        assert_eq!(args.command, ["claude", "--print"]);
        // A program's own options are its own, however they look.
        let args = of("turn.start", &Map::new(), &["--fence".into()]).unwrap();
        assert_eq!(args.command, ["--fence"]);
    }

    #[test]
    fn relative_paths_are_taken_against_the_turns_directory() {
        let mut args = of(
            "turn.start",
            &object(serde_json::json!({"shadow": "m", "local-path": ["/abs", "rel/x"]})),
            &["true".into()],
        )
        .unwrap();
        rooted(&mut args, "/w");
        assert_eq!(args.workspace.as_deref(), Some("/w"));
        assert_eq!(args.shadow.as_deref(), Some("/w/m"));
        assert_eq!(args.local_paths, ["/abs", "/w/rel/x"]);
    }
}
