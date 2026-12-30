//! The whole numbers of a line of JSON, which are read as floats once they are past 64 bits.

/// Whether every whole number a line writes is read as itself, not as the float nearest to it.
pub fn is_exact(line: &[u8]) -> bool {
    let (mut at, mut quoted) = (0, false);
    while let Some(one) = line.get(at) {
        match one {
            b'\\' if quoted => at += 1,
            b'"' => quoted = !quoted,
            b'-' | b'0'..=b'9' if !quoted => {
                let rest = &line[at..];
                let is_of =
                    |one: &u8| matches!(one, b'0'..=b'9' | b'+' | b'-' | b'.' | b'e' | b'E');
                let end = rest.iter().position(|one| !is_of(one));
                let said = &rest[..end.unwrap_or(rest.len())];
                if !is_kept(said) {
                    return false;
                }
                at += said.len();
                continue;
            }
            _ => {}
        }
        at += 1;
    }
    true
}

fn is_kept(said: &[u8]) -> bool {
    // As long as the shortest there is no room for, which most are not.
    if said.len() < 19 || said.iter().any(|one| b".eE".contains(one)) {
        return true;
    }
    let said = std::str::from_utf8(said).unwrap_or("");
    said.parse::<i64>().is_ok() || said.parse::<u64>().is_ok()
}

#[cfg(test)]
mod tests {
    use super::is_exact;

    #[test]
    fn a_number_past_64_bits_is_seen_wherever_it_is() {
        for said in [
            r#"{"n":18446744073709551616}"#,
            "[-9223372036854775809]",
            r#"{"a\"":"\\","b":[{"c": 1},100000000000000000000 ]}"#,
            "18446744073709551616",
        ] {
            assert!(!is_exact(said.as_bytes()), "{said}");
        }
        for said in [
            r#"{"n":18446744073709551615,"m":-9223372036854775808,"é":0}"#,
            "[1e400, 18446744073709551616.0, 100000000000000000000E1, -0]",
            r#"{"18446744073709551616":"\"18446744073709551616"}"#,
            "",
        ] {
            assert!(is_exact(said.as_bytes()), "{said}");
        }
    }
}
