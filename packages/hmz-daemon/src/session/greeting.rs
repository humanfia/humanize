//! How far a session's `session.hello` has come. What is sent right behind it waits until it is
//! answered, as a client it refuses calls nothing more.

use std::sync::Mutex;

use crate::wire::Call;

use super::lock;

/// What had become of the hello by the time a call's turn came.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Hello {
    Unsaid,
    Admitted,
    Refused,
}

enum State {
    Over(Hello),
    /// Being answered, with the calls sent behind it in their order.
    Answering(Vec<Call>),
}

pub struct Greeting(Mutex<State>);

impl Default for Greeting {
    fn default() -> Self {
        Self(Mutex::new(State::Over(Hello::Unsaid)))
    }
}

impl Greeting {
    /// Gives a call back with what became of the hello, or keeps it until that is known.
    pub fn meets(&self, call: Call) -> Option<(Call, Hello)> {
        match &mut *lock(&self.0) {
            State::Over(hello) => Some((call, *hello)),
            State::Answering(behind) => {
                behind.push(call);
                None
            }
        }
    }

    pub fn begins(&self) {
        *lock(&self.0) = State::Answering(Vec::new());
    }

    /// Settles what became of the hello, once nothing waits behind it: until then, what does,
    /// to be carried out before this is asked again.
    pub fn ends(&self, hello: Hello) -> Option<Vec<Call>> {
        let mut state = lock(&self.0);
        if let State::Answering(behind) = &mut *state
            && !behind.is_empty()
        {
            return Some(std::mem::take(behind));
        }
        *state = State::Over(hello);
        None
    }
}
