//! What an agent nobody named is called: a codename out of Amphoreus.
//!
//! The Chrysos Heirs of *Honkai: Star Rail* are each a Greek word for what the heir was made to
//! be, and three digits: `NeiKos496` is strife, and 496 a perfect number. Every other signal the
//! experiment numbered is copied as the story spells it, and past those a word is built by the
//! heirs' own rule: morphemes joined at a capital, as `ApoRia` is.

use std::collections::HashSet;
use std::sync::{LazyLock, Mutex};

use rand::prelude::IndexedRandom;

use crate::session::lock;

/// Every designation the story says out loud, the heirs first.
const SAID: &[&str] = &[
    "NeiKos496",
    "PoleMos600",
    "SkeMma720",
    "EpieiKeia216",
    "HapLotes405",
    "KaLos618",
    "EleOs252",
    "HubRis504",
    "PhiLia093",
    "ApoRia432",
    "OreXis945",
    "SkoPeo365",
    "Leoreia300",
    "Minphia14",
    "Doril701",
    "Doril704",
    "Golem99",
    "Doril816",
    "Chaoz666",
    "Ortho102",
    "Eumyia03",
    "Dystop666",
    "Utop13",
    "Imora8",
    "Fovos032",
    "Nammou320",
    "HertA",
    "ScreW",
    "LykoS",
];

/// The heirs' words, which another number may be put under.
const HEIRS: &[&str] = &[
    "NeiKos",
    "PoleMos",
    "SkeMma",
    "EpieiKeia",
    "HapLotes",
    "KaLos",
    "EleOs",
    "HubRis",
    "PhiLia",
    "ApoRia",
    "OreXis",
    "SkoPeo",
];

/// Greek for things a person can be made to be, spelled as the heirs are.
const WORDS: &[&str] = &[
    "AgaPe",
    "AiDos",
    "AiOn",
    "AiTher",
    "AisThesis",
    "AletheIa",
    "AnamNesis",
    "AnanKe",
    "AndreIa",
    "AneMos",
    "ApeiRon",
    "ArChe",
    "AreTe",
    "ArithMos",
    "AsTer",
    "AtaraXia",
    "AthaNasia",
    "AutarKeia",
    "BiOs",
    "ChaRis",
    "ChroNos",
    "DaiMon",
    "DeiMos",
    "DemiOurgos",
    "DiKe",
    "DoLos",
    "DoXa",
    "DynaMis",
    "EidOs",
    "ElPis",
    "EnerGeia",
    "EpisTeme",
    "ErIs",
    "EtHos",
    "EudaiMonia",
    "GaIa",
    "GeneSis",
    "GnoSis",
    "HarmoNia",
    "HedoNe",
    "HeimarMene",
    "HeLios",
    "HemeRa",
    "HenoSis",
    "HoLos",
    "HorKos",
    "HyDor",
    "HyLe",
    "HypNos",
    "KaiRos",
    "KanOn",
    "KatharSis",
    "KenoMa",
    "KineSis",
    "KleOs",
    "KleRos",
    "KosMos",
    "KriSis",
    "KykLos",
    "LeThe",
    "LoGos",
    "LyPe",
    "MeLos",
    "MeTis",
    "MetRon",
    "MiasMa",
    "MimeSis",
    "MneMe",
    "MoiRa",
    "MonAs",
    "MorPhe",
    "NemeSis",
    "NoMos",
    "NosTos",
    "NoUs",
    "NykTos",
    "OiKos",
    "OrGe",
    "OuraNos",
    "OuSia",
    "ParrheSia",
    "PaThos",
    "PenThos",
    "PhaOs",
    "PhanTasia",
    "PhoBos",
    "PhosPhoros",
    "PhroNesis",
    "PhthoRa",
    "PisTis",
    "PleRoma",
    "PneuMa",
    "PoieSis",
    "PoiNe",
    "PoLis",
    "PoNos",
    "PraXis",
    "ProNoia",
    "PseuDos",
    "PsyChe",
    "RhythMos",
    "SeLene",
    "SoPhia",
    "SophroSyne",
    "SoTer",
    "StaSis",
    "StorGe",
    "SymBolon",
    "TechNe",
    "TeLos",
    "ThalasSa",
    "ThanaTos",
    "TheMis",
    "TheoRia",
    "ThyMos",
    "TiMai",
    "TriAs",
    "TyChe",
    "XeNia",
    "XeNos",
];

/// What a word may lead with.
const JOINS: &[&str] = &[
    "Amphi", "Ana", "Anti", "Apo", "Archi", "Auto", "Dia", "Dys", "Ek", "En", "Endo", "Epi", "Eu",
    "Exo", "Hemi", "Hetero", "Homo", "Hyper", "Hypo", "Iso", "Kata", "Makro", "Meso", "Meta",
    "Mikro", "Mono", "Neo", "Ortho", "Oxy", "Palin", "Pan", "Para", "Peri", "Poly", "Pro", "Proto",
    "Pseudo", "Syn", "Tele", "Tetra", "Tri",
];

/// What it may end on.
const STEMS: &[&str] = &[
    "Aion", "Arche", "Bios", "Chronos", "Doxa", "Genesis", "Gnosis", "Grapha", "Kosmos", "Kratos",
    "Krisis", "Latreia", "Lexis", "Logos", "Machia", "Mania", "Metron", "Moira", "Morphe", "Nomos",
    "Nous", "Odos", "Pathos", "Phonia", "Phora", "Pistis", "Pneuma", "Poiesis", "Praxis", "Psyche",
    "Rhythmos", "Skopos", "Soma", "Sophia", "Sphaira", "Stasis", "Taxis", "Techne", "Telos",
    "Thesis", "Thymos", "Tonos", "Topos", "Tropos", "Tyche",
];

/// How many draws before codes are counted out instead.
const TRIES: usize = 64;

/// The codes handed out in this process, and how far the counted ones have got.
static CALLED: LazyLock<Mutex<(HashSet<String>, usize)>> = LazyLock::new(Mutex::default);

/// A codename no agent of this process has been given.
pub fn codename() -> String {
    let mut called = lock(&CALLED);
    for _ in 0..TRIES {
        let one = drawn(&called.0);
        if called.0.insert(one.clone()) {
            return one;
        }
    }
    loop {
        called.1 += 1;
        let one = counted(called.1);
        if called.0.insert(one.clone()) {
            return one;
        }
    }
}

fn drawn(called: &HashSet<String>) -> String {
    let mut by = rand::rng();
    let mut one = |of: &[&'static str]| *of.choose(&mut by).expect("none is empty");
    if rand::random() {
        let free: Vec<&str> = SAID
            .iter()
            .copied()
            .filter(|one| !called.contains(*one))
            .collect();
        if !free.is_empty() {
            return one(&free).to_owned();
        }
    }
    let word = match (rand::random::<bool>(), rand::random::<bool>()) {
        (true, _) => one(HEIRS).to_owned(),
        (false, true) => one(WORDS).to_owned(),
        (false, false) => format!("{}{}", one(JOINS), one(STEMS)),
    };
    format!("{word}{:03}", rand::random_range(0..1000))
}

/// The code of a count, spelled in morphemes, the stem lowest: a word that grows by one each
/// time the shorter ones run out.
fn counted(count: usize) -> String {
    let (mut left, number) = (count / 1000, count % 1000);
    let mut word = STEMS[left % STEMS.len()].to_owned();
    left /= STEMS.len();
    loop {
        word.insert_str(0, JOINS[left % JOINS.len()]);
        left /= JOINS.len();
        if left == 0 {
            return format!("{word}{number:03}");
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn no_two_agents_are_given_one_name() {
        let all: HashSet<String> = (0..5000).map(|_| codename()).collect();
        assert_eq!(all.len(), 5000);
    }

    /// What the Python `_counted` answered.
    #[test]
    fn counts_are_spelled_as_they_were() {
        for (count, said) in [
            (1, "AmphiAion001"),
            (999, "AmphiAion999"),
            (1000, "AmphiArche000"),
            (45000, "AnaAion000"),
            (1844999, "TriTyche999"),
            (1845000, "AnaAmphiAion000"),
            (1890001, "AnaAnaAion001"),
            (75645000, "AnaAmphiAmphiAion000"),
            (99999999, "AnaExoEkKratos999"),
        ] {
            assert_eq!(counted(count), said);
        }
    }
}
