//! Something made once for however many ask for it at a time.

use std::future::Future;

use futures_util::FutureExt;
use futures_util::future::{BoxFuture, Shared};

use super::trouble::error;
use crate::seam::Failure;

/// What is being made, on a task of its own: whoever waits for it may go, and leaves it to be
/// made for the next to ask.
#[derive(Clone)]
pub struct Making<T: Clone>(Shared<BoxFuture<'static, Result<T, Failure>>>);

impl<T: Clone + Send + Sync + 'static> Making<T> {
    pub fn of(makes: impl Future<Output = Result<T, Failure>> + Send + 'static) -> Self {
        let made = tokio::spawn(makes);
        let made = made.map(|made| made.unwrap_or_else(|why| Err(error(why.to_string()))));
        Self(made.boxed().shared())
    }

    pub async fn wait(self) -> Result<T, Failure> {
        self.0.await
    }
}
