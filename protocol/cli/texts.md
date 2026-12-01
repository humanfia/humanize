# The Humanize Protocol: Command-Line Texts

## Abstract

This document specifies the catalog of texts of the program `hmz`: every text hmz shows, in each
language hmz is written in, held in one JSON file a language in the directory `texts/` beside this
document. It states the form of the catalog, how the command line shows a text and picks its plural
form, and the closed set of values it shows that are not in the catalog.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which the README of the protocol
lists. It is normative, and so are the files `texts/en.json`, `texts/zh-Hans.json` and
`texts/zh-Hant.json` beside it. It is cited by the tag [CLI-TEXTS].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. The Catalog](#3-the-catalog)
- [4. Showing a Text](#4-showing-a-text)
- [5. Languages](#5-languages)
- [6. Values Not in the Catalog](#6-values-not-in-the-catalog)
- [7. Security Considerations](#7-security-considerations)
- [8. References](#8-references)
  - [8.1. Normative References](#81-normative-references)

## 1. Introduction

One text is one English sentence wherever hmz shows it: a label one interface of hmz calls
`Archive` is `Archive` in a line of `hmz chat --help` too. This document specifies the catalog the
command line holds each of these texts in once, with what each is in every language hmz is written
in. The catalog of the command line holds every text of hmz, as a command of [HMZ] can write any of
them. A page of protocol/cli/ that quotes a text a command writes quotes it as its English key in
the catalog.

The following are out of scope of this document and are specified where cited:

- Where each command writes each text: [HMZ] and the page of each command.
- What the terminal interface `hmz` opens shows, which the documents of that component state.

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of the README of the protocol, and every term
of the shared glossary is that of [CONCEPTS].

## 2. Terminology

**2.1** A **text** is a sentence, label or phrase an interface of hmz shows that hmz itself wrote.

**2.2** A **key** is the English of a text as the catalog holds it. Where one English sentence is
two texts, the key is that English followed by `@@` and a note that tells the two apart, as
`Back@@history` and `Back@@present`; the note and its `@@` are no part of what is shown.

**2.3** A **placeholder** is a name in braces in a key, as `{n}` and `{name}`, which stands for a
value put in its place where the text is shown.

**2.4** A **plural category** is one of `zero`, `one`, `two`, `few`, `many` and `other`, as the
Unicode CLDR plural rules [CLDR] define them.

## 3. The Catalog

**3.1** The catalog MUST be the three files `texts/en.json`, `texts/zh-Hans.json` and
`texts/zh-Hant.json` beside this document, one a language, each named by the language tag [BCP47]
of its language.

**3.2** Each file MUST be one JSON object [RFC8259] in UTF-8, whose members are sorted by key, with
two spaces of indentation and one line feed at its end.

**3.3** Every file MUST hold the same keys: every text any interface of hmz shows, and no other.

**3.4** A member's value MUST be what the text is in that file's language: a JSON string, or, for a
text that counts with `{n}`, an object from plural categories to strings, which holds `other`.

**3.5** Every string of a value MUST hold the placeholders of its key and no other, each one or more
times.

**3.6** The value of a member of `texts/en.json` MUST be its key less any `@@` note, or an object
whose `other` is.

**3.7** A value of `texts/zh-Hans.json` or `texts/zh-Hant.json` that equals the value of the same key
in `texts/en.json` is a text hmz has no translation of in that language, and is shown in English.

## 4. Showing a Text

**4.1** A command MUST show a text exactly as the value of its key in the file of the language it is
written in (Section 5), with each placeholder replaced by the value the clause that cites the text
states, and MUST NOT show a text that is not in the catalog but for the values of Section 6.

**4.2** Where the value is an object, the command MUST show the string of the plural category that
the CLDR plural rules of version 46 [CLDR] give for the value of `{n}`: the rules of English where
the value is that of `texts/en.json` (Section 3.7), and the rules of the file's language otherwise.

**4.3** A placeholder the citing clause gives no value MUST be shown as it is written, braces
included.

## 5. Languages

**5.1** The languages of hmz MUST be exactly English (`en`), Simplified Chinese (`zh-Hans`) and
Traditional Chinese (`zh-Hant`).

**5.2** The command line MUST be written in English: every command MUST show the value of
`texts/en.json`, whatever language the terminal interface or the system is set to.

## 6. Values Not in the Catalog

**6.1** A command MAY show the following values, which come from outside the catalog, as they are
written, and MUST NOT translate them:

- What the user typed or chose: a name the user gave, the text of a task or of a message, a path, a
  file name, a host, a URL and a command line.
- What a harness, an agent or a model wrote: its output, its questions, and the sentence it fails
  with.
- What a flow or a flowverse declares: a flow's name, description, options and questions.
- An identifier: the id of a chat, an epic, an agent, a run, a device or a daemon, a command, a flag,
  a key name, a version and a hash.
- The name of a harness, of a model or of a vendor's product, and `Humanize`, `Ai-chan`, `Exomyth`
  and `EasyTier`.
- The name of each language in its own words: `English`, `简体中文` and `繁體中文`.
- The sentence a daemon refuses or fails with, and a name a daemon gives.
- What a program hmz runs writes: the output of `git`, `ssh`, `docker`, a shell and a terminal.
- A number, a date, a time of day, a duration and a size.
- The document a command writes under `--json`.

**6.2** A value of Section 6.1 MUST be shown only in a placeholder of a text, or alone where the
clause that shows it says so.

## 7. Security Considerations

This section states no requirement of its own. A value of Section 6.1 is shown as it was written,
so a name, an output or a sentence from outside hmz can read as a text of hmz's; a command tells the
two apart by where it shows each (Section 6.2).

## 8. References

### 8.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[RFC8259]** Bray, T., Ed., "The JavaScript Object Notation (JSON) Data Interchange Format", STD
  90, RFC 8259, December 2017, <https://www.rfc-editor.org/info/rfc8259>.
- **[BCP47]** Phillips, A., Ed., and M. Davis, Ed., "Tags for Identifying Languages", BCP 47, RFC
  5646, September 2009, <https://www.rfc-editor.org/info/rfc5646>.
- **[CLDR]** Unicode Consortium, "Unicode Locale Data Markup Language (LDML) Part 3: Numbers,
  Language Plural Rules", Unicode Technical Standard #35, CLDR version 46, October 2024,
  <https://www.unicode.org/reports/tr35/tr35-73/tr35-numbers.html#Language_Plural_Rules>.
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`../concepts.md`](../concepts.md).
- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
