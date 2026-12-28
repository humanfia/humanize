//! How often an agent was given a line, by what the double notes of it.

use serde_json::Value;

/// Those of the notes that hold a line, by its id, but for what counts as given to nobody.
///
/// A turn whose process died under it is had again in another, whose prompt is the same: that is
/// once. A word whose process died before it answered is refused and given back, which only
/// that process's notes and a refusal say: of those after which their process died before the line
/// was told again, as many are left out as were `lost`, and no more than leaves `least`.
pub fn told<'a>(notes: &'a [Value], ident: &str, mut lost: usize, least: usize) -> Vec<&'a Value> {
    let holds = |one: &Value| one["ids"].as_array().unwrap().iter().any(|id| id == ident);
    // Each with whether its process died before the next.
    let mut told: Vec<(&Value, bool)> = Vec::new();
    for one in notes {
        if one["how"] == "died" {
            if let Some((last, died)) = told.last_mut() {
                *died |= last["pid"] == one["pid"];
            }
            continue;
        }
        if !holds(one) {
            continue;
        }
        let is_same = |last: &Value| {
            last["text"] == one["text"] && [last, one].iter().all(|one| one["how"] == "prompt")
        };
        let again = |(last, died): &(&Value, bool)| *died && is_same(last);
        if told.last().is_some_and(again) {
            told.pop();
        }
        told.push((one, false));
    }
    while lost > 0
        && told.len() > least
        && let Some(at) = told
            .iter()
            .position(|(one, died)| *died && one["how"] == "word")
    {
        told.remove(at);
        lost -= 1;
    }
    told.into_iter().map(|one| one.0).collect()
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;

    /// How many are left of notes, each `<how> <pid> <text>`, where so many were lost.
    fn left(notes: &[&str], lost: usize, least: usize) -> usize {
        let note = |one: &&str| {
            let [how, pid, text] = one.split(' ').collect::<Vec<_>>()[..] else {
                panic!("{one}")
            };
            let ids = if how == "died" {
                json!([])
            } else {
                json!(["a"])
            };
            json!({"how": how, "pid": pid, "ids": ids, "text": text})
        };
        let notes: Vec<Value> = notes.iter().map(note).collect();
        told(&notes, "a", lost, least).len()
    }

    #[test]
    fn req_daemon_030_a_line_told_twice_is_told_twice_whatever_was_lost() {
        assert_eq!(left(&["died 1 -", "word 2 a", "word 2 a"], 1, 1), 2);
        assert_eq!(left(&["died 1 -", "word 2 a", "prompt 2 a+"], 1, 1), 2);
        assert_eq!(left(&["word 2 a", "word 2 a", "died 1 -"], 1, 1), 2);
        assert_eq!(left(&["word 1 a", "died 1 -", "prompt 2 a+"], 0, 1), 2);
        assert_eq!(left(&["prompt 1 a", "died 2 -", "prompt 1 a"], 0, 1), 2);
        // Nobody was told that the first was lost.
        assert_eq!(left(&["word 1 a", "died 1 -", "word 2 a"], 0, 1), 2);
        let twice = ["word 1 a", "died 1 -", "prompt 2 a+", "prompt 2 a+"];
        assert_eq!(left(&twice, 1, 1), 2);
    }

    #[test]
    fn req_daemon_030_a_word_whose_process_died_was_told_to_nobody() {
        assert_eq!(left(&["word 1 a", "died 1 -", "prompt 2 a+"], 1, 1), 1);
        assert_eq!(left(&["word 1 a", "died 1 -"], 1, 0), 0);
        let twice = ["word 1 a", "died 1 -", "word 2 a", "died 2 -"];
        assert_eq!(left(&twice, 2, 0), 0);
        // One that is said to be told was told by somebody.
        assert_eq!(left(&["word 1 a", "died 1 -"], 1, 1), 1);
        // The same turn, had again.
        assert_eq!(left(&["prompt 1 a", "died 1 -", "prompt 2 a"], 0, 1), 1);
    }
}
