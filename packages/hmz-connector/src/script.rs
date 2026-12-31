//! The one script that finds, puts and removes the programs of Humanize on a machine reached by a
//! command, as the SDK runs it too: `programs.sh` there says what it does. Humanize Desktop has
//! this module as well, and so it takes nothing but `std`.

/// The script.
pub const SCRIPT: &str = include_str!("../../hmz-sdk-python/src/hmz/sdk/programs.sh");

/// How much goes into one word: the csh of Debian and of BSD has room for no more than a few
/// thousand characters in each.
const WORD: usize = 400;

/// The script as it is sent for a mode, which its own first lines say the rule of.
fn text(mode: &str) -> String {
    let mut takes = true;
    let mut kept = Vec::new();
    for line in SCRIPT.lines().map(str::trim_start) {
        if let Some(modes) = line.strip_prefix("#@") {
            let mut modes = modes.split_whitespace().peekable();
            takes = modes.peek().is_none() || modes.any(|one| one == mode);
        } else if takes && !line.is_empty() && !line.starts_with('#') {
            kept.push(line);
        }
    }
    kept.join("\n")
}

/// The command that runs the script on the machine it is run on.
pub fn asks(mode: &str, arguments: &[&str]) -> Vec<String> {
    let text = text(mode);
    let asked = ["/bin/sh", "-c", "eval \"$1\"", "sh", &text, mode];
    let every = asked.iter().chain(arguments);
    every.map(ToString::to_string).collect()
}

/// The one string `ssh` hands the login shell of the user there to have `argv` run: every shell
/// there is reads it alike, however long it is and whatever it holds.
pub fn told(argv: &[String]) -> String {
    let mut line = "exec".to_owned();
    for one in argv {
        line += &format!(" '{}'", one.replace('\'', "'\"'\"'"));
    }
    let line: Vec<char> = line.chars().collect();
    let mut told = "exec /bin/sh -c 'eval \"$(printf %b \"$@\")\"' sh".to_owned();
    for word in line.chunks(WORD) {
        told += " '";
        for one in word {
            // What is not the same in every shell, though quoted: csh expands `!` and takes no
            // second line, and fish reads `\\` where others do not. `printf %b` says each again.
            match one {
                '\\' => told += r"\0134",
                '\'' => told += r"\0047",
                '\n' => told += r"\n",
                '!' => told += r"\0041",
                other => told.push(*other),
            }
        }
        told.push('\'');
    }
    told
}
