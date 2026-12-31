//! Property lists, as launchd reads them.

/// What a property list holds.
pub enum Plist {
    True,
    Text(String),
    List(Vec<Plist>),
    Table(Vec<(&'static str, Plist)>),
}

impl Plist {
    pub fn text(said: impl Into<String>) -> Self {
        Self::Text(said.into())
    }

    /// The file it is: XML, which a person can read, where that can say all of it.
    pub fn written(&self) -> Vec<u8> {
        if !self.is_plain() {
            return self.binary();
        }
        let mut said = String::from(
            "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n\
             <!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \
             \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">\n<plist version=\"1.0\">\n",
        );
        self.xml(&mut said, 0);
        said.push_str("</plist>\n");
        said.into_bytes()
    }

    /// Whether XML holds all its text, and a reader of XML leaves it as it is.
    fn is_plain(&self) -> bool {
        let is_plain = |one: char| !one.is_control() && !matches!(one, '\u{fffe}' | '\u{ffff}');
        match self {
            Self::True => true,
            Self::Text(said) => said.chars().all(is_plain),
            Self::List(all) => all.iter().all(Self::is_plain),
            Self::Table(all) => all.iter().all(|(_, one)| one.is_plain()),
        }
    }

    fn xml(&self, to: &mut String, deep: usize) {
        let tabs = "\t".repeat(deep);
        match self {
            Self::True => *to += &format!("{tabs}<true/>\n"),
            Self::Text(said) => *to += &format!("{tabs}<string>{}</string>\n", escaped(said)),
            Self::List(all) => {
                *to += &format!("{tabs}<array>\n");
                all.iter().for_each(|one| one.xml(to, deep + 1));
                *to += &format!("{tabs}</array>\n");
            }
            Self::Table(all) => {
                *to += &format!("{tabs}<dict>\n");
                for (name, one) in all {
                    *to += &format!("{tabs}\t<key>{}</key>\n", escaped(name));
                    one.xml(to, deep + 1);
                }
                *to += &format!("{tabs}</dict>\n");
            }
        }
    }

    /// The same as `bplist00`, which holds any text.
    fn binary(&self) -> Vec<u8> {
        let mut objects = Vec::new();
        self.adds(&mut objects);
        let mut said = b"bplist00".to_vec();
        let mut offsets = Vec::new();
        for one in &objects {
            offsets.extend((said.len() as u32).to_be_bytes());
            said.extend(one);
        }
        let table = said.len() as u64;
        said.extend(offsets);
        // Five bytes of nothing and a version, how long an offset and a reference are, how many
        // objects there are, which is the first of them, and where their offsets are.
        said.extend([0, 0, 0, 0, 0, 0, 4, 2]);
        for number in [objects.len() as u64, 0, table] {
            said.extend(number.to_be_bytes());
        }
        said
    }

    /// Adds this and all it holds to the objects of a binary one, and answers its number.
    fn adds(&self, to: &mut Vec<Vec<u8>>) -> u16 {
        let own = to.len();
        to.push(Vec::new());
        to[own] = match self {
            Self::True => vec![0x09],
            Self::Text(said) if said.is_ascii() => {
                let mut one = marked(0x50, said.len());
                one.extend(said.bytes());
                one
            }
            Self::Text(said) => {
                let units: Vec<u16> = said.encode_utf16().collect();
                let mut one = marked(0x60, units.len());
                one.extend(units.into_iter().flat_map(u16::to_be_bytes));
                one
            }
            Self::List(all) => {
                let mut one = marked(0xa0, all.len());
                let held = all.iter().flat_map(|one| one.adds(to).to_be_bytes());
                one.extend(held);
                one
            }
            Self::Table(all) => {
                let mut one = marked(0xd0, all.len());
                let names = all.iter().map(|(name, _)| Self::text(*name).adds(to));
                let mut held: Vec<u16> = names.collect();
                held.extend(all.iter().map(|(_, one)| one.adds(to)));
                one.extend(held.into_iter().flat_map(u16::to_be_bytes));
                one
            }
        };
        own as u16
    }
}

/// How an object of a binary list begins: its kind, and how long it is.
fn marked(kind: u8, long: usize) -> Vec<u8> {
    if long < 15 {
        return vec![kind | long as u8];
    }
    let mut said = vec![kind | 15, 0x12];
    said.extend((long as u32).to_be_bytes());
    said
}

fn escaped(said: &str) -> String {
    let said = said.replace('&', "&amp;");
    said.replace('<', "&lt;").replace('>', "&gt;")
}

#[cfg(test)]
mod tests {
    use std::io::Write;
    use std::process::{Command, Stdio};

    use serde_json::{Value, json};

    use super::*;

    /// What Python's own reader finds in one.
    fn read(written: &[u8]) -> Value {
        let reads = "import json, plistlib, sys\n\
                     print(json.dumps(plistlib.loads(sys.stdin.buffer.read())))";
        let mut asks = Command::new("python3");
        let asks = asks.args(["-Ic", reads]).stdin(Stdio::piped());
        let mut asks = asks.stdout(Stdio::piped()).spawn().unwrap();
        asks.stdin.take().unwrap().write_all(written).unwrap();
        serde_json::from_slice(&asks.wait_with_output().unwrap().stdout).unwrap()
    }

    #[test]
    fn a_reader_finds_what_was_written() {
        let long = "long & <long> ".repeat(40);
        for (word, is_xml) in [
            ("plain é", true),
            ("two\nlines\r\n", false),
            ("\u{1}", false),
            ("\u{1}é\u{1f980}", false),
        ] {
            let all = (0..20).map(|one| Plist::text(format!("{one}{word}")));
            let plist = Plist::Table(vec![
                ("Label", Plist::text(&long)),
                ("List", Plist::List(all.collect())),
                ("Table", Plist::Table(vec![("on", Plist::True)])),
            ]);
            let written = plist.written();
            assert_eq!(written.starts_with(b"<?xml"), is_xml, "{word:?}");
            let all: Vec<_> = (0..20).map(|one| format!("{one}{word}")).collect();
            let whole = json!({"Label": long, "List": all, "Table": {"on": true}});
            assert_eq!(read(&written), whole, "{word:?}");
        }
    }
}
