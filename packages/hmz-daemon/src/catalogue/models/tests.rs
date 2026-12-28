use std::time::UNIX_EPOCH;

use super::*;

fn model(name: &str, efforts: &[&str], swarms: Option<bool>) -> Model {
    Model {
        name: name.to_owned(),
        efforts: efforts.iter().map(|one| (*one).to_owned()).collect(),
        swarms,
    }
}

fn places() -> (tempfile::TempDir, Places) {
    let root = tempfile::tempdir().unwrap();
    let places = Places::under(root.path());
    (root, places)
}

/// The file is what `json.dumps(..., indent=2)` made of the same answer.
#[test]
fn an_answer_is_kept_with_when_it_was_given() {
    let (_root, places) = places();
    let now = UNIX_EPOCH + Duration::from_secs(1_790_000_000);
    let answered = vec![
        model("opus é😀", &["max", "low"], Some(true)),
        model("", &["low"], None),
        model("haiku", &[], None),
        model("haiku", &["high"], Some(true)),
    ];
    let keeping = keep(&places, "claude", "work", Some(answered), now).unwrap();
    let expected = vec![
        model("opus é😀", &["max", "low"], Some(true)),
        model("haiku", &[], Some(false)),
    ];
    assert_eq!(keeping, expected);
    let at = places.machine.join("models/claude/work.json");
    let said = r#"{
  "asked": "2026-09-21T14:13:20Z",
  "models": [
    {
      "name": "opus \u00e9\ud83d\ude00",
      "efforts": [
        "max",
        "low"
      ],
      "swarms": true
    },
    {
      "name": "haiku",
      "efforts": [],
      "swarms": false
    }
  ]
}
"#;
    assert_eq!(std::fs::read_to_string(&at).unwrap(), said);
    let read = kept(&places, "claude", "work");
    assert_eq!(read.models, expected);
    assert_eq!(read.asked, "2026-09-21T14:13:20Z");
    let week = STALE;
    assert!(!read.is_stale(now + week));
    assert!(read.is_stale(now + week + Duration::from_secs(1)));

    // An endpoint that would not answer leaves what it said before.
    assert_eq!(
        keep(&places, "claude", "work", None, now + week).unwrap(),
        expected
    );
    assert_eq!(kept(&places, "claude", "work"), read);

    // The account nobody made keeps its own beside it.
    assert_eq!(kept(&places, "claude", ""), Catalogue::default());
    keep(&places, "claude", "", Some(Vec::new()), now).unwrap();
    assert!(places.machine.join("models/claude/_local.json").is_file());

    forget(&places, "claude", "work").unwrap();
    forget(&places, "claude", "work").unwrap();
    assert!(!at.exists());
}

#[test]
fn a_harness_never_asked_offers_what_stands_in() {
    let never = Catalogue::default();
    assert!(never.is_stale(SystemTime::now()));
    assert!(never.offered(&[], &["high".to_owned()], false).is_empty());
    let efforts = ["high", "low"].map(str::to_owned);
    let rows = never.offered(&["auto".to_owned()], &efforts, true);
    assert_eq!(rows, [model("auto", &["high", "low"], Some(true))]);
    let asked = Catalogue {
        models: vec![model("k3", &[], Some(false))],
        ..never
    };
    assert_eq!(
        asked.offered(&["auto".to_owned()], &efforts, true),
        asked.models
    );
}

#[test]
fn what_cannot_be_read_is_nothing() {
    let (_root, places) = places();
    let at = places.machine.join("models/codex/_local.json");
    std::fs::create_dir_all(at.parent().unwrap()).unwrap();
    for said in [
        "",
        "[]",
        "{\"models\": 5}",
        "{\"models\": [1, {}, {\"name\": \"\", \"efforts\": []}]}",
    ] {
        std::fs::write(&at, said).unwrap();
        assert_eq!(kept(&places, "codex", "").models, []);
        assert!(kept(&places, "codex", "").is_stale(SystemTime::now()));
    }
    std::fs::write(
        &at,
        r#"{"asked": 5, "models": [{"name": "m", "efforts": ["low", 3], "swarms": 1}]}"#,
    )
    .unwrap();
    let read = kept(&places, "codex", "");
    assert_eq!(read.models, [model("m", &["low", "3"], Some(true))]);
    assert_eq!(read.asked, "");
    // Asked at what is no time: when that was is not known, and it is asked again.
    let odd = r#"{"asked": "yesterday", "models": [{"name": "m", "efforts": []}]}"#;
    std::fs::write(&at, odd).unwrap();
    let read = kept(&places, "codex", "");
    assert_eq!(read.models.len(), 1);
    assert!(read.is_stale(SystemTime::now()));
}

#[test]
fn a_name_that_is_no_file_s_reaches_none() {
    let (_root, places) = places();
    for (harness, provider) in [
        ("..", ""),
        ("", ""),
        ("codex", "../x"),
        ("codex", "_local"),
        ("a/b", ""),
    ] {
        let kept = keep(&places, harness, provider, Some(Vec::new()), UNIX_EPOCH);
        assert_eq!(kept.unwrap_err().kind(), io::ErrorKind::InvalidInput);
        assert!(forget(&places, harness, provider).is_err());
    }
    let left = std::fs::read_dir(&places.machine).unwrap();
    assert_eq!(left.count(), 0);
}
