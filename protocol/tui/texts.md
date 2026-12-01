# The Humanize Protocol: Terminal Interface Texts

## Abstract

This document specifies the catalog of texts of the terminal interface: every text hmz shows, in
each language hmz is written in, held in one JSON file a language under `texts/` beside this
document. It states how the interface picks a language, how it fills a text in and picks its plural
form, and the closed set of values it shows that are not in the catalog.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which README lists. It is
normative, and so are the files `texts/en.json`, `texts/zh-Hans.json` and `texts/zh-Hant.json`
beside it. It is cited by the tag [TUI-TEXTS].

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

One text is one English sentence wherever hmz shows it: a label called `Archive` is `Archive` in a
menu of the terminal interface and wherever else hmz shows it. The terminal interface can show any
text of hmz, so its catalog holds every text hmz shows, each once, and what each is in every
language hmz is written in. A clause of [TUI] that quotes a text the interface shows quotes it as
its English key in this catalog.

The following are out of scope of this document and are specified where cited:

- Where the interface shows each text: [TUI].
- The setting that keeps the interface's language: [TUI-RUNTIME].

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation are those of README.

## 2. Terminology

**2.1** A **text** is a sentence, label or phrase that hmz itself wrote and an interface of hmz
shows.

**2.2** A **key** is the English of a text as the catalog holds it. Where one English sentence is
two texts, the key is that English followed by `@@` and a note that tells the two apart, as
`Back@@history` and `Back@@present`; the note and its `@@` are no part of what is shown.

**2.3** A **placeholder** is a name in braces in a key, as `{n}` and `{name}`, which stands for a
value put in its place where the text is shown.

**2.4** A **plural category** is one of `zero`, `one`, `two`, `few`, `many` and `other`, as the
Unicode CLDR plural rules [CLDR] define them.

**2.5** The **interface** is the terminal interface of [TUI].

## 3. The Catalog

**3.1** The catalog MUST be the three files `en.json`, `zh-Hans.json` and `zh-Hant.json` of the
directory `texts/` beside this document, one a language, each named by the language tag [BCP47] of
its language.

**3.2** Each file MUST be one JSON object [RFC8259] in UTF-8, whose members are sorted by key, with
two spaces of indentation and one line feed at its end.

**3.3** Every file MUST hold the same keys: every text any interface of hmz shows, and no other.

**3.4** A member's value MUST be what the text is in that file's language: a JSON string, or, for a
text that counts with `{n}`, an object from plural categories to strings, which holds `other`.

**3.5** Every string of a value MUST hold the placeholders of its key and no other, each one or more
times.

**3.6** The value of a member of `en.json` MUST be its key less any `@@` note, or an object whose
`other` is.

**3.7** A value of `zh-Hans.json` or `zh-Hant.json` that equals the value of the same key in
`en.json` is a text hmz has no translation of in that language, and is shown in English.

## 4. Showing a Text

**4.1** The interface MUST show a text exactly as the value of its key in the file of the language
it is written in (Section 5), with each placeholder replaced by the value the clause that cites the
text states, and MUST NOT show a text that is not in the catalog but for the values of Section 6.

**4.2** Where the value is an object, the interface MUST show the string of the plural category
that the CLDR plural rules of version 46 [CLDR] give for the value of `{n}`: the rules of English
where the value is that of `en.json` (Section 3.7), and the rules of the file's language otherwise.

**4.3** A placeholder the citing clause gives no value MUST be shown as it is written, braces
included.

## 5. Languages

**5.1** The languages of hmz MUST be exactly English (`en`), Simplified Chinese (`zh-Hans`) and
Traditional Chinese (`zh-Hant`).

**5.2** The interface MUST be written in the language `tui.language` keeps ([TUI-RUNTIME]); where it
keeps `""`, in the language of the system, as Section 32.3.2 of [TUI] states.

## 6. Values Not in the Catalog

**6.1** The interface MAY show the following values, which come from outside the catalog, as they
are written, and MUST NOT translate them:

- What the user typed or chose: a name the user gave, the text of a task or of a message, a path, a
  file name, a host, a URL and a command line.
- What a harness, an agent or a model wrote: its output, its questions, and the sentence it fails
  with.
- What a flow or a flowverse declares: a flow's name, description, options and questions.
- An identifier: the id of a chat, an epic, an agent, a run, a device or a daemon, a command, a flag,
  a key name, a version and a hash.
- The name of a harness, of a model or of a vendor's product, as its vendor names it, and
  `Humanize`, `Ai-chan`, `Exomyth` and `EasyTier`.
- The name of each language in its own words: `English`, `简体中文` and `繁體中文`.
- The sentence a daemon refuses or fails with, and a name a daemon gives out of a closed set that
  the catalog holds no text for.
- What a program hmz runs writes: the output of `git`, `ssh`, `docker`, a shell and a terminal.
- A number, a date, a time of day, a duration and a size, written as the interface's language writes
  it.

**6.2** A value of Section 6.1 MUST be shown only in a placeholder of a text, or alone where the
clause that shows it says so.

## 7. Security Considerations

This section states no requirement of its own. A value of Section 6.1 is shown as it was written,
so a name, an output or a sentence from outside hmz can read as a text of hmz's; the interface tells
the two apart by where it shows each (Section 6.2).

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
- **[TUI]** "The Humanize Protocol: Terminal Interface", [`tui.md`](tui.md).
- **[TUI-RUNTIME]** "The Humanize Protocol: Terminal Interface Runtime", [`runtime.md`](runtime.md).
