//! The Python that the worker of a flow of format 0 runs on, apart from that of the drivers
//! (REQ-DAEMON-093): the one the user names, as it is, or one that an environment is made on.

use std::path::PathBuf;
use std::sync::OnceLock;

use super::python::{self, Python};

/// A Python that has `hmz-flowrt`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FlowPython {
    pub program: PathBuf,
    /// The directory of the package `hmz.flows`, and those it looks for packages in, whether or not
    /// they are there: none where it did not say.
    pub flows: PathBuf,
    pub path: Vec<PathBuf>,
}

impl From<Python> for FlowPython {
    fn from(python: Python) -> Self {
        Self {
            program: python.program,
            flows: python.flows,
            path: python.path,
        }
    }
}

/// A Python that has it not, on which an environment that does is made.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Base {
    pub program: PathBuf,
    /// Its version, as `3.13`.
    pub version: String,
}

/// What the one the user names is.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Named {
    Has(FlowPython),
    Lacks(Base),
}

/// The one the user names once it said that it has `hmz-flowrt`, which stays so for as long as this
/// process runs. One that lacks it may be given it, and is asked again.
static HAS: OnceLock<FlowPython> = OnceLock::new();

/// The one the user names for flows, or None where they name none: refused where it runs no Python.
/// It is started to ask.
pub fn named() -> Result<Option<Named>, String> {
    let Some(program) = python::named() else {
        return Ok(None);
    };
    if let Some(python) = HAS.get() {
        return Ok(Some(Named::Has(python.clone())));
    }
    // The drivers' is this one or none, and is kept once it is found.
    if let Ok(python) = python::find() {
        return Ok(Some(Named::Has(python.into())));
    }
    let said = python::says(&program).map_err(|why| {
        let (at, why) = (program.display(), why.why);
        format!("{} names {at}, which is no Python: {why}", python::NAMED)
    })?;
    Ok(Some(match said.flows() {
        Ok(flows) => {
            let python = FlowPython {
                path: said.path(),
                program,
                flows,
            };
            Named::Has(HAS.get_or_init(|| python).clone())
        }
        Err(_) => {
            let version = said.version()?;
            let version = version.split('.').take(2).collect::<Vec<_>>().join(".");
            Named::Lacks(Base { program, version })
        }
    }))
}
