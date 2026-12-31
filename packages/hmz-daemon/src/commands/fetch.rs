//! Bringing what drivers and flows need here before anybody asks for it (REQ-DAEMON-091).

use serde_json::Value;

use super::control::waits;
use super::{Refused, Told};
use crate::flow;
use crate::places::Places;
use crate::plugins::{self, own};

/// Brings Humanize's own drivers, the Python they are hosted on and that of a flow which depends on
/// nothing, each where it is not there, and says where the drivers are.
pub fn fetch() -> Result<Told, Refused> {
    let places = Places::resolve().map_err(Refused::failed)?;
    places.ensure_dirs().map_err(Refused::failed)?;
    let at = own::brought(&places).map_err(Refused::failed)?;
    let hosted = plugins::python(&places).map_err(|lacks| Refused::failed(lacks.why));
    let brings = async { flow::prepared(&places).await.map_err(Refused::failed) };
    let done = hosted.and_then(|_| waits(brings));
    // What follows on the drivers would be left where it is as this process ends, however it does.
    own::settled(&places);
    done?;
    Ok(Told {
        text: at.display().to_string(),
        json: Value::Null,
        status: 0,
    })
}
