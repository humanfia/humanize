//! How a machine is spelled to the controller.

use percent_encoding::{AsciiSet, NON_ALPHANUMERIC, utf8_percent_encode};

/// This machine.
pub const LOCAL: &str = "local";

/// What a word of a target is quoted by: everything a target gives a meaning to.
const QUOTED: AsciiSet = NON_ALPHANUMERIC
    .remove(b'_')
    .remove(b'.')
    .remove(b'-')
    .remove(b'~')
    .remove(b'/')
    .remove(b':')
    .remove(b'@')
    .remove(b',');

/// The machine a command reaches: everything run there is run by this command, given what to run
/// after its own words. With `joined`, that is one word, quoted for a shell.
///
/// The name says which machine it is: two machines are never given the same one.
pub fn exec(name: &str, argv: &[String], joined: bool) -> String {
    let words = argv.iter().map(|word| {
        let word = utf8_percent_encode(word, &QUOTED);
        format!("argv={word}")
    });
    let words: Vec<_> = words.chain(joined.then(|| "quote=1".to_owned())).collect();
    match words.is_empty() {
        true => format!("exec://{name}"),
        false => format!("exec://{name}?{}", words.join("&")),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_command_is_spelled_as_a_target() {
        let argv = |said: &[&str]| said.iter().map(|one| (*one).to_owned()).collect::<Vec<_>>();
        assert_eq!(exec("box", &[], false), "exec://box");
        let said = argv(&["/usr/bin/env", "A=b c", "x&y?#", "é%+\"'", "~-_.:@,"]);
        assert_eq!(
            exec("box", &said, true),
            "exec://box?argv=/usr/bin/env&argv=A%3Db%20c&argv=x%26y%3F%23\
             &argv=%C3%A9%25%2B%22%27&argv=~-_.:@,&quote=1"
        );
    }
}
