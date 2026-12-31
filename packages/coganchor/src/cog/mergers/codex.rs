//! Codex's merger: an execpolicy file of Humanize's in the virtual home's `rules/`. Port of
//! `hmz.harnessdrivers.builtin.codex.codex_driver.agent._ruled`.

use std::io;
use std::path::Path;

use serde_json::Value;

use super::pyjson::{self, Layout};
use super::{May, owned, refused};

/// The execpolicy file of Humanize's in a virtual home's `rules/` (`codex._RULES`).
pub const RULES: &str = "hmz.rules";

/// `_ruled(home, names)`: lets Codex run each `cli`-mode tool named outside its sandbox.
pub fn ruled(home: &Path, said: &Value, may: &May<'_>) -> io::Result<()> {
    let names = said
        .as_array()
        .ok_or_else(|| refused("codex: the names to rule are not a list"))?;
    let into = home.join("rules");
    owned(&into, &[RULES.to_owned()], may)?;
    let text: String = names
        .iter()
        .map(|name| {
            format!(
                "prefix_rule(pattern=[{}], decision=\"allow\")\n",
                pyjson::dumps(name, Layout::Default)
            )
        })
        .collect();
    may.write(&into.join(RULES), text)
}
