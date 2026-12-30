//! What the daemon goes by wherever it is started from: its `PATH`, and the environment of its
//! user's login shell.

mod login;

pub(crate) use login::{PLACES, answered};
pub use login::{home_kept, path_kept_absolute, takes_login};
