#!/usr/bin/env python3
# receipts reference checker — v0.2-draft
# Verifies pointer integrity of a receipts sidecar file by sampling.
# Semantic support (DISPUTED) is a judgment for the sampling reader;
# this tool gets you to the raw thing and tells you whether it's intact.
#
# Usage:
#   python3 check.py <report>.receipts.jsonl [--sample N] [--seed S] [--all]
#                                            [--today YYYY-MM-DD] [--strict]
#   python3 check.py --coverage SPEC.md DECISIONS.md --pin 565 [--strict]
#
# Verdicts per receipt: OK | CHANGED | MISSING | UNREADABLE | UNFETCHED
# (superseded receipts are resolved first; only the current set is sampled
# unless --all is given). Failing marks: STALE, UNWITNESSED. A human
# `disputed` annotation is reported and not computed. Exit code 0 iff every
# sampled receipt is OK, carries no failing mark, and is not disputed.
# A run whose every checked receipt is UNREADABLE or UNFETCHED is a loud
# failure: non-zero exit and a diagnostic line, not a pass.
# A run whose Unicode data (unicodedata.unidata_version) is not 15.1.0
# exits non-zero, UNPINNED, before the sidecar is read (§11.3).
#
# What this checker implements of SPEC v0.2-draft (§9: a subset MUST say
# which, printed in the report; the implements: and not implemented: lines
# carry it, IMPLEMENTS / NOT_IMPLEMENTED below; Kama #forge 2026-11-29;
# together they list every SPEC section, no gaps, Kama #forge 2026-11-30):
#   §4     sidecar read as bytes, 0a only, strict UTF-8, strict JSON; any
#          error, including nesting deeper than 64, names the line.
#   §4.1   required fields, including source.uri; ids unique in the file.
#          id, claim, author are non-empty strings, not only whitespace,
#          with no C0 control or DEL (Kama #forge 2026-10-19; DEL @grok);
#          date is YYYY-MM-DD; supersedes is a string or null. Else an error
#          naming the line and the field. source.sha256 is 64 lowercase
#          hex (lowercase only, Kama #forge 2026-10-19), source.lines is A or A-B, kind is a string; else an error
#          naming the line and the field, before any source is read.
#          sha256 is compared to the bytes actually hashed: the source.lines
#          region when that narrowing was applied under form_used, otherwise
#          the whole source. source.span has no format and is ignored; the
#          output says so.
#   §5.1   machine verdicts OK / CHANGED / MISSING. DISPUTED is a human mark:
#          reported when the receipt carries `disputed` (true, or any
#          string; "" or a string of only whitespace is a mark with no
#          reason, printed as true), never computed. Not part of machine
#          core. false or an absent field is no mark; any other type
#          (number, null, array, object) is an error naming the line and
#          the field (Kama #forge 2026-11-23/24). Reported as written: the
#          checker cannot say whose hand wrote it. Printed for every
#          receipt in the view that carries it, drawn by --sample or not,
#          and it fails the run either way (§9, Kama #forge 2026-11-29;
#          drawn or not: Grok's call).
#   §4.1   every receipt string the checker prints takes the control rule
#          (Kama #forge 2026-11-24): id, claim, disputed, derivation,
#          supersedes, party_registry, source.uri, source.form_used,
#          source.canonical, source.span, and the §11.3 party slots; author
#          too. A C0 control, DEL, C1 control, U+2028 or U+2029 in one is
#          an error naming the line and the field, before any source is read
#          (C1, U+2028/U+2029: Kama #forge 2026-11-25). derivation is a
#          string or absent, else an error naming the line and the field.
#   §4.2   canonical / form_used (Kama #forge narrowing, PR edit): absent, or
#          the draft name "raw-bytes", means whole-source raw bytes. Known
#          forms this tool can reproduce: raw-bytes and lines-utf8-nl (the
#          §4.1 line-range rule). A line-range / non-raw verdict MUST name
#          the form hashed under (source.form_used, or source.canonical when
#          it is not the whole-source default). Undeclared form when lines
#          apply → UNREADABLE. Declared form this tool cannot reproduce →
#          UNREADABLE. Hash matches only under another known form than the
#          one named → UNREADABLE (not OK, not CHANGED). Verdict detail
#          surfaces form_used=…. UNREADABLE is a draft name.
#   §4.2   UNFETCHED (draft name): a URL or URN this checker did not fetch.
#          Not MISSING, and not UNREADABLE.
#   §6     a receipt supersedes only a receipt on an earlier line ("later"
#          is file order, not the date field), so a chain cannot loop. A
#          supersedes that names nothing in the file, itself, or a later line
#          supersedes nothing; the default run prints it as a BAD SUPERSEDES
#          row naming the line, the id named and which of the three (an error
#          under --strict). "" names no id: invalid, not absent. Ids match as
#          exact strings, no normalization (Kama #forge 2026-11-26). Two or
#          more current receipts superseding one id: FORKED, naming the id and
#          each line; all stay current, none is picked; an error under
#          --strict (Kama #forge 2026-10-17). A superseded correction does not
#          count: a chain.
#   §7     review_by is YYYY-MM-DD, a real calendar date (2026-02-30 is an
#          error naming the line and field). The check date is the UTC date
#          when the run starts, printed in the report (--today overrides, for
#          tests); STALE once it is strictly after review_by and the receipt
#          is in the current view (a later receipt on a later line names it
#          in supersedes; a bad supersedes records nothing, §6: the only
#          "review recorded" this tool can see). review_by with no condition
#          (absent, "", whitespace only, or shows as nothing folded) is a [REVIEW CONDITIONS]
#          row by default, an error under --strict (Kama #forge 2026-11-27).
#          It does not check that review_conditions were written before the
#          date, nor which conditions a review evaluated (said in SPEC §7).
#   §5.2   sampling_warrant is a line of this check-report, not a field on
#          each receipt: the run licenses nothing about receipts it did not read.
#   §9     the report's implements: and not implemented: lines list every
#          numbered SPEC section, ## N. and ### N.M, once, no gaps (Kama
#          #forge 2026-11-30; which sections, each once: Grok's call).
#   §11    kind names the class. UNWITNESSED only for kind "read" (§11.3):
#          subject is not the authorizer, and witness is absent,
#          is the reader or the authorizer, or (when party_registry is set)
#          does not resolve in that registry. party_registry is @grok draft
#          (Kama #forge narrowing): local path, one party id per line.
#          The registry is read as the sidecar is (bytes, 0a only, strict
#          UTF-8, BOM an error, Kama registry cut 2026-10-12); an id is its
#          line exactly, and edge whitespace (a trailing 0d too) is an error
#          naming the line; whitespace is the §4.1 list (25 code points) that
#          id, claim, author use, not isspace (Kama #forge 2026-10-19).
#          An id line with a C0 control or DEL is an error naming the line
#          (Kama #forge 2026-10-20). Any such error: registry cannot be read.
#          subject, authorizer, reader, witness, whenever present: a string
#          (reader one string, not a list), not empty, not only whitespace
#          (Kama #forge 2026-10-21), no C0 control or DEL (Kama #forge
#          2026-10-20); else an error naming the line and field, never a
#          mark. A non-string witness is that error, not UNWITNESSED. Then
#          each is folded (NFKD, Default_Ignorable_Code_Point dropped,
#          NFKC, blank list U+2800 to a space, fold_ws last) and the party
#          as shown needs one L or N character, checked before casefold
#          (Kama #forge 2026-10-23/24/25/26; Lume #forge 2026-10-23/24/25).
#          Each fold stops at three passes: a third pass that still changes
#          the value is an error naming line and field, UNSTABLE (Lume
#          #forge 2026-10-27); both folds run when the line is read.
#          subject vs authorizer stays raw. Unicode data must be 15.1.0
#          exactly, else the run exits UNPINNED before the sidecar is read
#          (Kama #forge 2026-10-26/27; Lume #forge 2026-10-26).
#          Absent party_registry: transitional string-compare; the report
#          notes that no registry was bound. The compare is folded (the
#          shown form, casefold, the party fold again, until stable):
#          authorizer or reader equal to witness after the
#          fold is UNWITNESSED; unequal, the witness's line says it is
#          distinct as spelled, not shown to be someone else. Homoglyphs
#          still pass (Kama #forge 2026-10-22; Lume #forge 2026-10-22, DICP
#          not Cf; fold order @grok draft). Registry bound: unchanged.
#          Absent party_registry is said on the receipt's line, every kind
#          read receipt a witness check runs on (MUST: Kama #forge
#          2026-12-01; which receipts: Grok's call).
#          window is YYYY-MM-DD/YYYY-MM-DD, ASCII digits, and is not checked
#          against a time (Kama #forge 2026-12-01, the review_conditions
#          fold): another shape is a [WINDOW SHAPE] row naming the line and
#          value, an error under --strict; that shape with a date that is not
#          real (2026-02-30) or a start after the end is an error naming the
#          line and field, as review_by. Not a string: an error; whenever
#          present, any kind (Grok's call). subject does not make a receipt
#          a read. kind matches as an exact string, no fold; a kind outside
#          the §11 table is an [UNKNOWN KIND] row naming the line and value,
#          an error under --strict (Kama #forge 2026-12-01), for every
#          receipt in the file, as [REVIEW CONDITIONS] (Grok's call).
#   §4.6   draft normative names, @grok's proposal, not an adopted decision.
#          Missing every-receipt names: warnings by default, errors with --strict.
# Not implemented: UNREAD, SELF-READ, UNTESTED, UNBOUNDED, SELF-REPORTED,
# BOUNDED, WITNESSED, UNRECORDED, CLAIMED, and the §11.9 (intent)
# UNWITNESSED. kind selects the class (authorization and intent included),
# but no decision names those artifacts' fields, and this checker does not
# invent them.
# Scheduled emission (§5.4) is outside one run. The check-report goes to
# stdout, not a receipts file. Who fixed party_registry (third party neither
# authorizer nor witness) is not checked by this tool; only resolution is.
#
# Coverage (--coverage, SPEC §0 "Fold source"; Lume and Kama #forge cuts,
# conventions of the draft, not D-numbers): a D-number is closed when
# DECISIONS.md heads it "## D-0NN ·" (open entries are "## Open ·"). Every
# closed D-number must be cited in SPEC §1–§11 (from "## 1." up to the
# "Open questions" section) or listed under "### Dropped"; every D-number
# cited there or dropped must be closed; none may be both. Each closed
# D-number needs an Appendix B fold-source line equal (whitespace folded)
# to its DECISIONS.md **Source:** line. Exit 0 iff no gap. Every number
# coverage reads is ASCII 0-9, bounded in ASCII (re.ASCII; Kama #forge
# 2026-10-28): "D-" plus Arabic-Indic digits is not a D-number. A D-number's
# neighbour on each side must be absent, or ASCII and not a letter, digit or
# underscore (Kama #forge 2026-10-29), so "D-035\u0665", "\u0665D-035" and
# "D-0350" read nothing; a gap on that D-number names the neighbour by code
# point, "D-035 followed by U+00A0" (Lume #forge 2026-10-29), and every such
# D-number is its own UNREADABLE gap with line and code point (Kama, Lume
# #forge 2026-10-30). §1–§11, Dropped, Appendix B, the headings and the Pin
# line's D-numbers are read raw (no NFKC, no whitespace fold); the Pin line
# is whitespace-folded (§4.1 list) only to find its event (Kama #forge 2026-10-30). So coverage
# does not ask the Unicode version: the AUTHOR name compare folds ASCII only,
# and a non-ASCII name is NOT COMPARED (SPEC §0; Kama #forge 2026-11-21).
# It makes no Unicode read at all (SPEC §11.3; Kama #forge 2026-12-01).
# Its report's first line names the interpreter, "python X.Y.Z, unicode
# A.B.C" (platform.python_version(), unicodedata.unidata_version; Lume
# #forge 2026-12-04): a posted run says what it ran on. The line names the
# version and asks nothing by it, so a run on another Unicode is not
# UNPINNED and its report stands (Grok's call; Kama's yes, #forge
# 2026-12-05, if shown, not said: shown again at d5ad4a6, the same bytes
# after line 1 on Unicode 14.0.0, 15.1.0 and 16.0.0). --coverage reads no
# Unicode property; line 1 is a record, not a check, and §0 on implements:
# says so (Kama). Narrowed: the runs that read Unicode, the receipts run,
# keep UNPINNED on a mismatch, so line 1 is never the only place a pin
# shows (Kama #forge 2026-12-05). A posted outside run without the line
# reads UNWITNESSED: a reader's rule, not this tool's.
# Every other number coverage reads (the "## N. Open questions" heading's,
# a pin-read line's date and pin N) is bounded in ASCII at both ends, as a
# D-number is: after the last digit (Kama #forge 2026-12-02) and before the
# first (Lume #forge 2026-12-02), absent or ASCII and not a letter, digit
# or underscore; otherwise nothing reads, never a shorter number. A
# pin-read line whose date or pin reads nothing is printed, naming the
# field, and is not a gap (Grok's call, Kama's yes, #forge 2026-12-03);
# before, it left the report with no line. It is counted on its own
# summary line, "unreadable: N", and under --strict a nonzero N exits 1
# (Kama #forge 2026-12-03). The line prints on every --coverage run that
# prints a report, "unreadable: 0" included (Lume #forge 2026-12-03):
# pinned or UNPINNED, since N is read from SPEC §0's Pin reads list before
# the pin is asked, so 0 never means the lines went unread. N counts
# pin-read lines only, never the UNREADABLE gaps (Grok's call; Kama's yes
# to both, #forge 2026-12-04). LINE BREAK
# reads the working tree only, never DECISIONS.md at a pin-read commit,
# and §0 on implements: says so (Kama #forge 2026-12-02).
# The coverage report prints the implements: and not implemented: lines too
# (Grok's call, SPEC §9): §0 carries rules --coverage runs, so §0 sits on
# implements:, and a report that lists it on not implemented: fails (Kama
# #forge 2026-12-01).
#
# Pin (--pin ID; SPEC §0 "Pin"; Lume and Kama #forge cuts, 2026-10-05):
# the closed set is the one the pin post lists, and the pin id is an input
# to the run. The checker cannot read Pulse, so it reads the set as quoted
# in the SPEC §0 "**Pin.**" line ("event N ... D-AAA through D-BBB"). If
# --pin is absent, or SPEC cites no pin or another id: UNPINNED, and
# coverage is not asked. If the quoted set differs from the "## D-0NN ·"
# headings in DECISIONS.md: PIN DRIFT. Coverage is then asked against the
# pin set; a D-number closed after the pin is listed, not a gap (it waits
# for the next fold), unless SPEC already cites it (AHEAD OF PIN).
#
# Pin reads (SPEC §0 "**Pin reads.**"; Lume #forge cut, 2026-10-06,
# convention of the draft, not a D-number): each line under that note names
# who compared the pin quote with the post, the event, the date, and the
# DECISIONS.md commit ("- WHO, event N, YYYY-MM-DD: pin P read against
# `SHA`."). No line naming the run's pin: [UNWITNESSED] pin quote, a gap
# (fails). For each line, when git and the commit are available, the
# "## D-0NN ·" headings in DECISIONS.md at that commit must equal the quoted
# set, else PIN READ DRIFT (fails). No git, not a repo, or an unknown
# commit: a printed skip note; a read that would count reads NOT COMPARED
# and drops out of the count (Kama #forge cut, 2026-10-09: a read that
# wasn't compared shouldn't count as compared). The Pulse side (that the quote
# matches post P, and that the read happened) stays a reader's check: this
# tool cannot read Pulse and checks only the commit a line names.
# A PIN READ DRIFT line names a heading's code point, since it reads
# DECISIONS.md at another commit and is often the only place the cause is
# named (Kama #forge 2026-11-01: the code point prints once, where the cause
# is first named). It names only the place when the commit's DECISIONS.md
# blob id equals git hash-object of the working-tree file (bytes, not folded
# text; Lume #forge 2026-11-01) and the tree pass, printed first, already
# printed that code point this run.
#
# Bytes (Kama, Lume #forge 2026-11-04 / 2026-11-05 / 2026-11-06): both reads,
# the working tree and DECISIONS.md at a pin-read commit, take bytes, split on
# LF, and decode each line strictly. Each invalid sequence, bytes[start:end]
# of the decoder's error, is named in hex and decoding resumes at its end.
# Contiguous sequences are one UNREADABLE gap, naming every sequence in the
# span joined with " | " (Kama #forge 2026-11-05), taking the bars from the
# decoder's start and end over the span's bytes (Lume #forge 2026-11-05): e.g.
# ed a0 80 is "bytes ed | a0 | 80", and e2 80 ff is "bytes e2 80 | ff". Never
# replaced, no U+FFFD, no traceback. The rest of the line is still read under
# surrogateescape, so a malformed D-number cannot splice into a valid one
# (Kama); a D-number beside a span reads nothing and its gap names the bytes.
# Once-print keys on (file, line, start) (Lume #forge 2026-11-06); a shorter
# name must not match inside a longer " | "-joined name (Kama #forge 2026-11-06).
#
# Counted reads (Kama and Lume #forge cuts, 2026-10-07): event N is the
# reader's own post. A line that cites no event of its own reads CLAIMED;
# a line marked AUTHOR, whose WHO is the pin's author, or whose event is
# the pin post itself is the author's read. Both are printed and not
# counted. No counted line for the run's pin: [UNWITNESSED] pin quote.
# PIN READ DRIFT is asked of every line that names a commit. That event N
# was authored by WHO stays a reader's check, printed as one NOT CHECKED
# line that lists the events (the pin and every cited read post), not the
# category (Kama and Lume #forge cuts, 2026-10-08). It is not a gap.
#
# Narrowing: source.lines "A-B" selects lines A..B (1-based, inclusive),
# joined with "\n", with no trailing newline, encoded as UTF-8. Draft form
# name: lines-utf8-nl (§4.1 / §4.2). Lines split on byte 0a only, before
# anything is decoded; a trailing 0d stays in its line, so endings are
# witnessed (Kama 2026-10-10, Lume 2026-10-11 #forge cuts). Only the
# selected lines must be valid UTF-8: invalid UTF-8 in the range reads
# UNREADABLE naming lines-utf8-nl, never replaced, and no other form's match
# can turn it into OK. Invalid bytes outside the range don't affect the
# verdict (Kama #forge cut, 2026-10-10). source.span is not applied.

import argparse
import bisect
import hashlib
import json
import platform
import random
import re
import subprocess
import sys
import unicodedata
from datetime import date, datetime, timezone
from pathlib import Path

UNREADABLE = "UNREADABLE"
UNFETCHED = "UNFETCHED"
RAW_BYTES = "raw-bytes"
LINES_UTF8_NL = "lines-utf8-nl"
# Forms this checker can reproduce (§4.2 / Kama #forge form_used cut).
KNOWN_FORMS = frozenset({RAW_BYTES, LINES_UTF8_NL})
# Draft class names (§11). No new claim types.
KINDS = {"escalation", "seam", "read", "control", "bounded-run", "access", "process",
         "authorization", "intent"}

# Fields SPEC v0.2 requires of every receipt. Names are §4.6 draft normative
# names (@grok's proposal, not an adopted decision).
V02_FIELDS = [
    (("schema",), "§4.5"),
    (("performer",), "§4.3"),
    (("parties",), "§4.3"),
    (("compellable_by",), "§4.3"),
    (("obligation_date",), "§4.3"),
    (("measures",), "§4.4"),
    (("carried", "pointed"), "§4.2"),
]


def v02_notes(r):
    """What a receipt lacks under SPEC v0.2 §4.2-§4.5 and §7."""
    notes = []
    missing = [f"{'|'.join(names)} ({sec})" for names, sec in V02_FIELDS
               if not any(k in r for k in names)]
    if missing:
        notes.append("lacks v0.2 fields: " + ", ".join(missing))
    parties = r.get("parties")
    if isinstance(parties, list) and not all(
            isinstance(p, dict) and "did" in p and "answers_for" in p for p in parties):
        notes.append("each party needs 'did' and 'answers_for' (§4.3)")
    if "continuity" in r and r["continuity"] not in ("party", "process", "both"):
        notes.append("continuity must be party, process, or both (§4.3)")
    why = no_conditions(r)
    if why:
        notes.append(why)
    if "kind" in r and r["kind"] not in KINDS:
        notes.append("kind is not one of the §11 classes (" + ", ".join(sorted(KINDS)) + ")")
    if "window" in r and not window_shape_ok(r["window"]):
        notes.append("window must be YYYY-MM-DD/YYYY-MM-DD (§11.3)")
    return notes


def unknown_kind(r):
    """Why a receipt's kind is outside the §11 table, or None.

    Kama #forge 2026-12-01: MAY warn was a silent skip ("Read" on a receipt
    whose subject is not its authorizer, with no witness, computed nothing
    and exited 0), so the default run prints a row naming the line and the
    value; an error under --strict (v02_notes). An exact string, no fold,
    as ids: "Read", "read " and fullwidth "read" are outside the table. A
    kind that is not a string is an error before this runs."""
    kind = r.get("kind")
    if not isinstance(kind, str) or kind in KINDS:
        return None
    return (f"kind {kind!r} is not one of the §11 classes "
            f"({', '.join(sorted(KINDS))}), matched exactly: no §11 mark computed for it")


def kind_rows(receipts):
    """[UNKNOWN KIND] rows, by line, for every receipt in the file, superseded
    or not, as REVIEW CONDITIONS (Grok's call, SPEC §11)."""
    return [("UNKNOWN KIND", f"line {n}: {r['id']} {unknown_kind(r)}")
            for n, r in enumerate(receipts, 1) if unknown_kind(r)]


def window_rows(receipts):
    """[WINDOW SHAPE] rows: a window present but not YYYY-MM-DD/YYYY-MM-DD
    (Kama #forge 2026-12-01, the review_conditions fold: a row by default,
    an error under --strict). An unreal date or a start after the end in
    that shape is an error at load (check_field_types)."""
    return [("WINDOW SHAPE", f"line {n}: {r['id']} window {r['window']!r} is not "
                             "YYYY-MM-DD/YYYY-MM-DD (§11.3)")
            for n, r in enumerate(receipts, 1)
            if isinstance(r.get("window"), str) and not window_shape_ok(r["window"])]


def no_conditions(r):
    """Why a receipt with review_by names no condition, or None (§7).

    Kama #forge 2026-11-27: MAY warn is quieter than D-009 b's MUST, so the
    fold goes toward the mark: printed by default, an error under --strict.
    Absent, "", only characters on the §4.1 whitespace list (WHITE_SPACE: NBSP
    is on it; no second set), or a value that shows as nothing once folded
    (shown_party, the §11.3 fold: U+3164, U+200B alone) each name no
    condition (Kama #forge 2026-11-28). A value that is not a string is an
    error before this runs (check_field_types). The checker does not
    interpret a condition that is there (§7).
    """
    if "review_by" not in r:
        return None
    if "review_conditions" not in r:
        return "review_by has no review_conditions beside it (§7)"
    c = r["review_conditions"]
    if not isinstance(c, str):
        return None
    if c == "":
        return 'review_by has review_conditions "": it names no condition (§7)'
    if all(ch in WHITE_SPACE for ch in c):
        return "review_by has review_conditions of whitespace only (§4.1 list): it names no condition (§7)"
    try:
        shown = shown_party(c)
    except Unstable:
        return None
    if not fold_ws(shown):
        return "review_by has review_conditions that show as nothing once folded: it names no condition (§7)"
    return None


def condition_rows(receipts):
    """Report rows for no_conditions, by line, each naming the line and id."""
    rows = []
    for n, r in enumerate(receipts, 1):
        why = no_conditions(r)
        if why:
            rows.append(("REVIEW CONDITIONS",
                         f"line {n}: {r['id']} review_by {r['review_by']}: "
                         f"{why.replace('review_by has ', 'has ', 1)}"))
    return rows


def run_start_date():
    """The check date: the UTC date when the run starts (Kama #forge 2026-11-27)."""
    return datetime.now(timezone.utc).date()


def ymd_ok(value):
    """A calendar date YYYY-MM-DD, and nothing else (no compact form, no time)."""
    if not isinstance(value, str) or len(value) != 10 or value[4] != "-" or value[7] != "-":
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


# §11.3 window: ASCII digits only, as date (Grok's call, SPEC §11.3).
WINDOW_SHAPE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}/[0-9]{4}-[0-9]{2}-[0-9]{2}", re.ASCII)


def window_shape_ok(value):
    """The window's shape, YYYY-MM-DD/YYYY-MM-DD, dates not yet read (§11.3)."""
    return isinstance(value, str) and WINDOW_SHAPE.fullmatch(value) is not None


def window_error(value):
    """Why a window of the right shape is an error, or None (Kama #forge
    2026-12-01: a date that is not real, or a start after the end, is an
    error naming the line and the field, as review_by)."""
    start, end = value.split("/")
    for name, part in (("start", start), ("end", end)):
        if not ymd_ok(part):
            return f"{name} {part} is not a real calendar date"
    if date.fromisoformat(start) > date.fromisoformat(end):
        return f"starts {start}, after it ends {end}"
    return None


def window_ok(value):
    """Inclusive date range: YYYY-MM-DD/YYYY-MM-DD, start not after end."""
    return window_shape_ok(value) and window_error(value) is None


def _strict_json_object(line: str, n: int):
    """Parse one sidecar line as a JSON object, strictly (Kama, #forge 2026-10-14).

    Duplicate keys → error naming line and key. NaN / Infinity / -Infinity →
    error naming the line. A non-object → error naming the line before fields.
    Nested deeper than 64 → error naming the line (Kama, 2026-10-15 / 10-18).
    """
    if nested_deeper_than(line):
        sys.exit(f"error: line {n} is nested deeper than {MAX_DEPTH} (§4)")
    dup = {}

    def object_pairs_hook(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                dup["key"] = k
                # Keep going so json.loads finishes; we exit below.
            out[k] = v
        return out

    def parse_constant(name):
        raise ValueError(f"non-JSON constant {name}")

    try:
        r = json.loads(line, object_pairs_hook=object_pairs_hook, parse_constant=parse_constant)
    except json.JSONDecodeError as e:
        sys.exit(f"error: line {n} is not valid JSON: {e}")
    except ValueError as e:
        sys.exit(f"error: line {n} is not valid JSON: {e}")
    except RecursionError:
        # Not reached at depth <= 64 under a default interpreter; kept so a
        # parser limit is still an error naming the line, not a traceback.
        sys.exit(f"error: line {n} is nested deeper than this checker's JSON parser reads")
    if "key" in dup:
        sys.exit(f"error: line {n} has duplicate key {dup['key']!r}")
    if not isinstance(r, dict):
        sys.exit(f"error: line {n} is JSON but not an object")
    return r


MAX_DEPTH = 64  # §4 (Kama, #forge 2026-10-18)


def nested_deeper_than(line: str, limit: int = MAX_DEPTH) -> bool:
    """Depth by the §4 counting rule, not the parser's limit (@grok draft).

    Arrays and objects count; the top-level object is depth 1. A bracket
    inside a string is not a bracket. Scans without recursion, so the
    answer is the same whatever the interpreter's recursion limit.
    """
    depth, in_string, escaped = 0, False, False
    for ch in line:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in "[{":
            depth += 1
            if depth > limit:
                return True
        elif ch in "]}":
            depth -= 1
    return False


# The §4.1 whitespace list: what "only whitespace" means. "This list", not
# Unicode's White_Space property, so no Unicode version moves it: 25 code
# points, frozen here (Kama #forge 2026-11-22).
# The one whitespace this checker knows (Kama #forge 2026-10-19: one set, not
# two). Python's str.isspace, str.strip(), str.split() and re's \s also count
# 1c-1f, so none of them is used: the registry edge rule, id/claim/author,
# the disputed mark and the coverage fold all go through the helpers below.
WHITE_SPACE = frozenset("\t\n\x0b\x0c\r \x85\xa0\u1680" + "".join(map(chr, range(0x2000, 0x200B)))
                        + "\u2028\u2029\u202f\u205f\u3000")
WS_CHARS = "".join(sorted(WHITE_SPACE))
WS_CLASS = "[" + "".join(f"\\u{ord(c):04x}" for c in sorted(WHITE_SPACE)) + "]"
WS_RUN = re.compile(WS_CLASS + "+")


def strip_ws(text):
    """text without leading or trailing White_Space (§4.1 set)."""
    return text.strip(WS_CHARS)


def fold_ws(text):
    """Runs of White_Space folded to one space, edges dropped (§4.1 set)."""
    return " ".join(w for w in WS_RUN.split(text) if w)

JSON_TYPES = ((type(None), "null"), (bool, "a boolean"), ((int, float), "a number"),
              (str, "a string"), (list, "an array"), (dict, "an object"))


def json_type(value):
    """The JSON type of a parsed value, for an error that names it."""
    return next(name for t, name in JSON_TYPES if isinstance(value, t))


PARTY_FIELDS = ("subject", "authorizer", "reader", "witness")  # §11.3

# §11.3 Unicode version (Kama #forge 2026-10-26/27; Lume #forge 2026-10-26):
# the fold, the L-or-N check and the table below are read at this version,
# exactly. U+0890/U+0891 are Cf from 14.0 and Cn in 13.0.
UNICODE_VERSION = "15.1.0"

# §11.3 blank list (Lume #forge 2026-10-23; Kama #forge 2026-10-24): renders
# blank, but is neither White_Space nor Default_Ignorable. The spec owns it.
# Each becomes a space, so fold_ws treats it as one (@grok draft).
BLANK = frozenset("\u2800")


# Default_Ignorable_Code_Point (Lume #forge 2026-10-22), as compact inclusive
# ranges. Python's unicodedata has no such property, so the table is here.
# Source: Unicode 15.1.0 DerivedCoreProperties.txt (2023-08-07), the version
# that matches this checker's reference interpreter (unicodedata 15.1.0);
# 27 lines merged to 17 ranges, 4174 code points. It is not Cf: U+034F,
# U+FE00-FE0F, U+180B-180D, U+17B4-17B5 are Mn; U+115F-1160, U+3164, U+FFA0
# are Lo. Cn (reserved) ranges are in the property and kept.
DEFAULT_IGNORABLE = (
    (0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160),
    (0x17B4, 0x17B5), (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E),
    (0x2060, 0x206F), (0x3164, 0x3164), (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF),
    (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3), (0x1D173, 0x1D17A),
    (0xE0000, 0xE0FFF),
)
_DI_STARTS = [a for a, _ in DEFAULT_IGNORABLE]


def default_ignorable(ch):
    """ch is a Default_Ignorable_Code_Point (Unicode 15.1.0 table above)."""
    i = bisect.bisect_right(_DI_STARTS, ord(ch)) - 1
    return i >= 0 and ord(ch) <= DEFAULT_IGNORABLE[i][1]


def _party_fold_once(value):
    """§11.3 party fold steps 1-5: NFKD, Default_Ignorable dropped, NFKC,
    blank list to a space, fold_ws last (Kama #forge 2026-10-24)."""
    value = unicodedata.normalize("NFKD", value)
    value = unicodedata.normalize("NFKC", "".join(ch for ch in value if not default_ignorable(ch)))
    return fold_ws("".join(" " if ch in BLANK else ch for ch in value))


FOLD_PASSES = 3  # §11.3 Fold passes (Lume #forge 2026-10-27)


class Unstable(Exception):
    """§11.3: a third fold pass still changed the value (verdict UNSTABLE)."""


def _until_stable(step, value):
    """step repeated until the value stops changing, three passes at most.
    At 15.1 every single code point settles after one changing pass and the
    second only confirms (Lume #forge 2026-10-27); a third pass that still
    changes the value is UNSTABLE, not a hang and not a silent stop."""
    seen = [value]
    for _ in range(FOLD_PASSES):
        folded = step(seen[-1])
        if folded == seen[-1]:
            return folded
        seen.append(folded)
    raise Unstable(" -> ".join(repr(v) for v in seen))


def shown_party(value):
    """The party as shown (§11.3): the party fold, no casefold. The L-or-N
    check reads this (Lume #forge 2026-10-25: before casefold, so U+0345,
    which casefolds to iota, alone is not a letter)."""
    return _until_stable(_party_fold_once, value)


def fold_party(value):
    """A party string as compared with no registry bound (§11.3; Kama and
    Lume #forge 2026-10-22): the shown form, casefold, the party fold again,
    repeated until the string stops changing (@grok draft order).

    Decomposing before the drop lets it fall between a base and its mark
    ("e" U+034F U+0301 is U+00E9); casefold can leave a string that is not
    NFKC, hence the repeat. Spelling only: homoglyphs (Cyrillic U+0430 for
    "a") do not fold together, and are not meant to here.
    """
    return _until_stable(lambda v: _party_fold_once(v.casefold()), shown_party(value))


def names_someone(value, shown=None):
    """§11.3: the party as shown holds one L or N character (Lume #forge
    2026-10-24; Kama #forge 2026-10-25, replacing outside-Cc/Cf/Z)."""
    shown = shown_party(value) if shown is None else shown
    return any(unicodedata.category(ch)[0] in "LN" for ch in shown)


def unicode_pin_gap():
    """None if this interpreter's Unicode data is the version §11.3 names,
    else what was found (exact match, not at least)."""
    found = unicodedata.unidata_version
    return None if found == UNICODE_VERSION else found


# §4.1 control rule, one rule said once: C0, DEL (Kama #forge 2026-10-19,
# 2026-11-22), C1 U+0080-U+009F (U+0085 among them), U+2028 and U+2029
# (Kama #forge 2026-11-25). 67 code points. A string that can start a new
# line in any reader can fake a line of the check-report.
CONTROLS = frozenset([*map(chr, range(0x20)), "\x7f", *map(chr, range(0x80, 0xA0)),
                      "\u2028", "\u2029"])


def control_at(value):
    """Index of the first character in the §4.1 control rule in value, or None."""
    return next((i for i, ch in enumerate(value) if ch in CONTROLS), None)


def refuse_control(value, n, field):
    bad = control_at(value)
    if bad is not None:
        sys.exit(f"error: receipt on line {n} field '{field}' contains control character "
                 f"U+{ord(value[bad]):04X} at index {bad} ({value!r})")


def check_field_types(r, n):
    """Core field types (§4.1; Kama, #forge 2026-10-16). Presence is not enough."""
    for field in ("id", "claim", "author"):
        value = r[field]
        if not isinstance(value, str):
            sys.exit(f"error: receipt on line {n} field '{field}' is {json_type(value)}, not a string")
        # Kama #forge 2026-10-18: an author that names nobody is a claim with
        # no one behind it. Same for an id or a claim of nothing.
        if value == "":
            sys.exit(f"error: receipt on line {n} field '{field}' is empty")
        if all(ch in WHITE_SPACE for ch in value):
            sys.exit(f"error: receipt on line {n} field '{field}' is only whitespace ({value!r})")
        # Kama #forge 2026-10-19: no C0 control (U+0000-U+001F) in these three;
        # DEL (U+007F) too (Kama #forge 2026-11-22). Tab and line breaks are C0.
        # C1, U+2028 and U+2029 too (Kama #forge 2026-11-25).
        # No exception for the claim: a claim with a line break is two claims
        # (D-027; Kama #forge 2026-10-20).
        refuse_control(value, n, field)
    # Kama #forge 2026-10-21: the §11.3 party slots get what id, claim and
    # author got: a string (reader is one string, not a list), not empty, not
    # only whitespace. A witness of 7 is a bad receipt, not a missing witness,
    # so it is an error here, never UNWITNESSED. Kama #forge 2026-10-20: the
    # control rule, so "a" and "a" + 00 are not two parties. Then the party
    # as shown (folded, before casefold) needs one L or N character: U+200B,
    # U+3164, U+2800, a lone U+0301, U+2605 or an emoji names no one; "7"
    # does (Kama #forge 2026-10-23/25/26; Lume #forge 2026-10-23/24/25).
    # Whenever present, any kind, and null is not a string (@grok draft).
    for field in PARTY_FIELDS:
        if field not in r:
            continue
        value = r[field]
        if not isinstance(value, str):
            sys.exit(f"error: receipt on line {n} field '{field}' is {json_type(value)}, not a string")
        if value == "":
            sys.exit(f"error: receipt on line {n} field '{field}' is empty")
        if all(ch in WHITE_SPACE for ch in value):
            sys.exit(f"error: receipt on line {n} field '{field}' is only whitespace ({value!r})")
        refuse_control(value, n, field)
        # Lume #forge 2026-10-27: both folds stop at three passes; a third
        # that still changes the value is UNSTABLE. Both are folded here,
        # where the line is known, even if no compare runs (@grok draft).
        stage = "party fold"
        try:
            shown = shown_party(value)
            stage = "compare fold (casefold)"
            fold_party(value)
        except Unstable as e:
            sys.exit(f"error: receipt on line {n} field '{field}' is UNSTABLE: a third "
                     f"{stage} pass still changes it ({e}); the fold stops at "
                     f"{FOLD_PASSES} passes (§11.3)")
        if not names_someone(value, shown):
            sys.exit(f"error: receipt on line {n} field '{field}' has no letter or number once "
                     f"folded ({value!r} shows as {shown!r}); it names no one a "
                     "reader can see")
    if not ymd_ok(r["date"]):
        shown = repr(r["date"]) if isinstance(r["date"], str) else json_type(r["date"])
        sys.exit(f"error: receipt on line {n} field 'date' is {shown}, not a YYYY-MM-DD date")
    # Kama #forge 2026-11-23: disputed as a number or null is a type error,
    # not a quiet no-mark; fold toward a mark, never away from one. An array
    # or an object is the same error (Kama #forge 2026-11-24). Absent is no mark.
    if "disputed" in r and not isinstance(r["disputed"], (bool, str)):
        sys.exit(f"error: receipt on line {n} field 'disputed' is {json_type(r['disputed'])}, "
                 "not a boolean or a string")
    # Kama #forge 2026-11-25: derivation is a string or absent; anything else
    # (null, a number, a boolean, an array, an object) is an error naming the
    # line and the field, the same fold as disputed.
    if "derivation" in r and not isinstance(r["derivation"], str):
        sys.exit(f"error: receipt on line {n} field 'derivation' is {json_type(r['derivation'])}, "
                 "not a string")
    # Kama #forge 2026-11-28: review_conditions is a string or absent, the
    # same fold as derivation; null, a number, a boolean, an array or an
    # object is an error naming the line and the field.
    if "review_conditions" in r and not isinstance(r["review_conditions"], str):
        sys.exit(f"error: receipt on line {n} field 'review_conditions' is "
                 f"{json_type(r['review_conditions'])}, not a string")
    # Kama #forge 2026-12-01: window takes the review_conditions fold. Not a
    # string is an error naming the line and the field (Grok's call, from
    # that fold); the right shape with a date that is not real, or a start
    # after the end, is an error naming the line and the field, as review_by.
    # Another shape is a row (window_rows). Whenever present, any kind.
    if "window" in r:
        if not isinstance(r["window"], str):
            sys.exit(f"error: receipt on line {n} field 'window' is "
                     f"{json_type(r['window'])}, not a string")
        if window_shape_ok(r["window"]):
            why = window_error(r["window"])
            if why:
                sys.exit(f"error: receipt on line {n} field 'window' is {r['window']!r}: {why} (§11.3)")
    target = r.get("supersedes")
    if target is not None and not isinstance(target, str):
        sys.exit(f"error: receipt on line {n} field 'supersedes' is {json_type(target)}, "
                 "not a string or null")


# Kama #forge 2026-11-24: every receipt string the checker prints takes the
# §4.1 control rule, said once. A reason with a line break is two reasons; a
# line break in any printed string could fake a report line. id, claim,
# author and the party slots are refused in check_field_types; these are the
# rest, each refused when it is a string (other types are cut elsewhere, or
# not printed). source.lines, date and review_by are shape-checked, so a
# control cannot reach the report through them.
PRINTED_STRINGS = (("disputed",), ("derivation",), ("supersedes",), ("party_registry",),
                   ("kind",), ("window",),
                   ("source", "uri"), ("source", "form_used"), ("source", "canonical"),
                   ("source", "span"))


def refuse_printed_controls(r, n):
    """§4.1 control rule on every other receipt string the checker prints."""
    for path in PRINTED_STRINGS:
        value = r
        for key in path:
            value = value.get(key) if isinstance(value, dict) else None
        if isinstance(value, str):
            refuse_control(value, n, ".".join(path))


SHA256_HEX = re.compile(r"[0-9a-f]{64}")
SHA256_ANY_CASE = re.compile(r"[0-9a-fA-F]{64}")
LINES_SHAPE = re.compile(r"([1-9][0-9]*)(?:-([1-9][0-9]*))?")  # ASCII digits only; not int()


def lines_ok(value):
    """source.lines is "A" or "A-B": no sign, no leading zero, A >= 1, B >= A (§4.1)."""
    m = LINES_SHAPE.fullmatch(value) if isinstance(value, str) else None
    return bool(m) and (m.group(2) is None or int(m.group(2)) >= int(m.group(1)))


def check_source_types(r, n):
    """Kama's type cut (#forge 2026-10-18): what a checker reads to reach a
    verdict is typed, or it is an error naming the line and field (§4.1)."""
    shown = lambda v: repr(v) if isinstance(v, str) else json_type(v)
    if "kind" in r and not isinstance(r["kind"], str):
        sys.exit(f"error: receipt on line {n} field 'kind' is {json_type(r['kind'])}, not a string")
    src = r["source"]
    if "sha256" in src and not (isinstance(src["sha256"], str) and SHA256_HEX.fullmatch(src["sha256"])):
        # Lowercase only (Kama #forge 2026-10-19): hashlib writes lowercase, so
        # an uppercase or mixed-case digest is an error, never folded and never
        # compared, so it cannot read as a CHANGED source.
        case = (": uppercase hex is not folded or compared (lowercase only)"
                if isinstance(src["sha256"], str) and SHA256_ANY_CASE.fullmatch(src["sha256"]) else "")
        sys.exit(f"error: receipt on line {n} field 'source.sha256' is {shown(src['sha256'])}, "
                 f"not 64 lowercase hex digits{case}")
    if "lines" in src and not lines_ok(src["lines"]):
        sys.exit(f"error: receipt on line {n} field 'source.lines' is {shown(src['lines'])}, "
                 "not A or A-B (line numbers from 1, no leading zero, B not below A)")


def load_receipts(path: Path):
    """Read a sidecar as bytes (§4 receipts-file cut).

    Split on 0a only; each line decoded strictly as UTF-8; a decode or JSON
    error names the line (Kama, #forge). A leading UTF-8 BOM is an error on
    line 1, not stripped — the bytes are what's witnessed (Lume, #forge
    2026-10-13). An empty middle line is an error that names the line; one
    final 0a ends the last receipt and does not start an empty one. After
    decode, JSON is strict: no duplicate keys, no NaN/Infinity, object only
    (Kama, #forge 2026-10-14). id, claim, author are strings and date is
    YYYY-MM-DD, checked before ids are compared (Kama, #forge 2026-10-16).
    An empty sidecar (zero bytes, or a lone 0a) is an empty line 1 and an
    error here, so main's read-nothing rule never sees an empty run
    (SPEC §4.2; Kama, #forge 2026-11-22).
    """
    receipts, notes, seen = [], [], {}
    data = path.read_bytes()
    raw_lines = data.split(b"\n")
    if data.endswith(b"\n"):
        raw_lines.pop()
    for n, raw in enumerate(raw_lines, 1):
        if raw == b"":
            sys.exit(f"error: line {n} is empty")
        try:
            line = raw.decode("utf-8")
        except UnicodeDecodeError as e:
            sys.exit(f"error: line {n} is not valid UTF-8: {e}")
        r = _strict_json_object(line, n)
        for field in ("id", "claim", "source", "author", "date"):
            if field not in r:
                sys.exit(f"error: receipt on line {n} missing required field '{field}'")
        check_field_types(r, n)
        uri = r["source"].get("uri") if isinstance(r["source"], dict) else None
        if not uri or not isinstance(uri, str):
            sys.exit(f"error: receipt on line {n} missing required field 'source.uri'")
        check_source_types(r, n)
        refuse_printed_controls(r, n)
        if r["id"] in seen:
            sys.exit(f"error: receipt on line {n} reuses id '{r['id']}' from line {seen[r['id']]}")
        seen[r["id"]] = n
        if "review_by" in r and not ymd_ok(r["review_by"]):
            sys.exit(f"error: receipt on line {n} has review_by {r['review_by']!r}, not a YYYY-MM-DD date")
        notes += [f"{r['id']} (line {n}) {note}" for note in v02_notes(r)]
        receipts.append(r)
    return receipts, notes


def current_set(receipts):
    """Receipts not superseded by any later receipt (SPEC §6).

    Returns (current, superseded, notes, rows). A fork is an id that two or
    more current receipts supersede (Kama, #forge 2026-10-17): named, not
    resolved. Every line of the sidecar is one receipt, so line = index + 1.
    Only a pointer back to an earlier line supersedes, so a chain cannot loop
    and nothing here needs a cycle check (Kama, #forge 2026-11-26).

    A bad supersedes (an id not in the file, its own id, an id on a later
    line) supersedes nothing. Its writer believes the old claim is withdrawn,
    so it is printed by default in the report, naming the line, the id it
    named and which of the three it is (Kama, #forge 2026-11-26): a
    "BAD SUPERSEDES" report row, printed beside FORKED rows. "" names no id: invalid, not
    absent. Ids match as exact strings, no normalization (§4.1).
    """
    line = {r["id"]: n for n, r in enumerate(receipts, 1)}
    nfc = {}
    for i, n in line.items():
        nfc.setdefault(unicodedata.normalize("NFC", i), n)
    earlier, superseded, notes, by, bad = set(), set(), [], {}, []
    for n, r in enumerate(receipts, 1):
        target = r.get("supersedes")
        named = json.dumps(target, ensure_ascii=False) if isinstance(target, str) else None
        if target is None:
            pass
        elif not isinstance(target, str):
            sys.exit(f"error: {r['id']} supersedes {target!r}; expected one id or null")
        elif target in earlier:
            superseded.add(target)
            by.setdefault(target, []).append(r["id"])
        elif target == r["id"]:
            bad.append(f"line {n}: {r['id']} supersedes {named}: its own id")
        elif target in line:
            bad.append(f"line {n}: {r['id']} supersedes {named}: an id on a later line "
                       f"(line {line[target]})")
        else:
            why = ""
            if target == "":
                why = ' ("" names no id: invalid, not absent)'
            elif unicodedata.normalize("NFC", target) in nfc:
                why = (f" (the id on line {nfc[unicodedata.normalize('NFC', target)]} matches it only "
                       "after Unicode normalization; ids match as exact strings, §4.1)")
            bad.append(f"line {n}: {r['id']} supersedes {named}: not in this file{why}")
        earlier.add(r["id"])
    bad = [f"{b}; nothing superseded (§6)" for b in bad]
    forks = []
    for target, corrections in by.items():
        live = [c for c in corrections if c not in superseded]  # superseded: a chain, not a fork
        if len(live) > 1:
            names = " and ".join(f"{c} (line {line[c]})" for c in live)
            stay = ("both stay current, neither is picked" if len(live) == 2 else
                    "all stay current, none is picked")
            forks.append(f"{target} (line {line[target]}) is superseded by {names}; {stay}; "
                         "supersede the others to pick one (§6)")
    notes += [f"BAD SUPERSEDES: {b}" for b in bad]
    notes += [f"FORKED: {f}" for f in forks]
    rows = [("BAD SUPERSEDES", b) for b in bad] + [("FORKED", f) for f in forks]
    return [r for r in receipts if r["id"] not in superseded], superseded, notes, rows


class InvalidUTF8InRange(ValueError):
    """The selected lines are not valid UTF-8 under lines-utf8-nl (§4.1)."""


def region_bytes(path: Path, lines_spec):
    """Bytes under draft form lines-utf8-nl (§4.1). lines_spec required.

    Lines split on byte 0a only, before anything is decoded: no other byte
    (0b, 0c, a lone 0d, 1c-1e, 85, U+2028/2029) is a boundary, and invalid
    bytes outside the range can't move one (Kama #forge cut, 2026-10-10). A
    trailing 0d stays in its line, so line endings are witnessed and CRLF to
    LF reads CHANGED (Lume #forge pick, 2026-10-11). One final 0a ends the
    last line and does not start an empty one. Only the selected lines are
    decoded, strictly: invalid UTF-8 in the range is never replaced.
    """
    data = path.read_bytes()
    start, _, end = str(lines_spec).partition("-")
    start, end = int(start), int(end or start)
    lines = data.split(b"\n")
    if data.endswith(b"\n"):
        lines.pop()
    selected = lines[start - 1 : end]
    for offset, line in enumerate(selected):
        try:
            line.decode("utf-8")
        except UnicodeDecodeError:
            raise InvalidUTF8InRange(start + offset) from None
    return b"\n".join(selected)


def bytes_under_form(path: Path, form, lines_spec):
    """Return bytes for a known form, or None if this checker cannot apply it."""
    if form == RAW_BYTES:
        return path.read_bytes()
    if form == LINES_UTF8_NL:
        if not lines_spec:
            return None
        return region_bytes(path, lines_spec)
    return None


def named_hash_form(src):
    """Form the sha256 / verdict is named under (§4.2 form_used cut).

    For a line-range (or other non-raw narrowing), source.form_used is
    required; source.canonical may supply the name only when it is not the
    whole-source default raw-bytes. Returns None when undeclared.
    """
    form_used = src.get("form_used")
    if isinstance(form_used, str) and form_used:
        return form_used
    if src.get("lines"):
        canonical = src.get("canonical")
        if isinstance(canonical, str) and canonical and canonical != RAW_BYTES:
            return canonical
        return None
    canonical = src.get("canonical")
    if isinstance(canonical, str) and canonical:
        return canonical
    return RAW_BYTES


def load_party_registry(base: Path, uri):
    """Load party_registry (§11.3). Local path only; one id per line.

    Returns (ids, None), or (None, reason) when the registry can't be read;
    a reason that comes from a line names that line.
    """
    if not isinstance(uri, str) or not uri:
        return None, "party_registry is missing or not a path (§11.3)"
    if "://" in uri or uri.lower().startswith("urn:"):
        return None, (f"party_registry {uri!r} is remote; this checker did not fetch it, "
                      "so the witness does not resolve (§11.3)")
    target = (base / uri).resolve()
    if not target.is_file():
        return None, f"party_registry {uri!r} cannot be read (§11.3)"
    # Read as the sidecar is (§4; Kama registry cut, #forge 2026-10-12):
    # bytes, split on 0a only (a lone or trailing 0d stays in its line),
    # strict UTF-8 by line, BOM an error on line 1. An id is its line exactly:
    # nothing is stripped, and edge whitespace is an error naming the line.
    data = target.read_bytes()
    raw_lines = data.split(b"\n")
    if data.endswith(b"\n"):
        raw_lines.pop()
    where = f"party_registry {uri!r} line"
    unread = "so the registry cannot be read (§11.3)"
    ids = set()
    for n, raw in enumerate(raw_lines, 1):
        if n == 1 and raw.startswith(b"\xef\xbb\xbf"):
            return None, f"{where} 1 starts with a UTF-8 BOM (ef bb bf), not stripped, {unread}"
        try:
            line = raw.decode("utf-8")
        except UnicodeDecodeError as e:
            return None, f"{where} {n} is not valid UTF-8 ({e.reason} at byte {e.start}), {unread}"
        if not line or line.startswith("#"):
            continue
        if line[0] in WHITE_SPACE or line[-1] in WHITE_SPACE:  # §4.1 set, not isspace
            return None, (f"{where} {n} begins or ends with whitespace ({line!r}), "
                          f"not stripped, {unread}")
        bad = control_at(line)  # §4.1 control rule on ids (Kama #forge 2026-10-20)
        if bad is not None:
            return None, (f"{where} {n} contains control character U+{ord(line[bad]):04X} "
                          f"at index {bad} ({line!r}), {unread}")
        ids.add(line)
    return ids, None


def check_receipt(r, base: Path):
    src = r["source"]
    uri = src["uri"]
    if "://" in uri or uri.lower().startswith("urn:"):
        return UNFETCHED, "remote URI (URL or URN): this checker did not fetch it, so it did not check it"
    target = (base / uri).resolve()
    if not target.is_file():
        return "MISSING", f"cannot dereference {uri}"

    named = named_hash_form(src)
    if src.get("lines") and named is None:
        return UNREADABLE, ("line-range hash has no named form (source.form_used / "
                            "non-default source.canonical); undeclared form (§4.2)")

    try:
        hashed = bytes_under_form(target, named, src.get("lines"))
    except InvalidUTF8InRange as e:
        return UNREADABLE, (f"invalid UTF-8 at line {e.args[0]} inside {uri} lines {src['lines']} "
                            f"under form {LINES_UTF8_NL!r}; bytes are never replaced (§4.1)")
    if hashed is None:
        return UNREADABLE, (f"named form {named!r} is not one this checker can reproduce "
                            f"(it has {', '.join(sorted(KNOWN_FORMS))})")

    where = uri + (f" lines {src['lines']}" if src.get("lines") else "")
    where += f" form_used={named}"
    if "span" in src:
        where += f" (span {src['span']!r} not applied: no span format; ignored)"

    expected = src.get("sha256")
    if expected:
        actual = hashlib.sha256(hashed).hexdigest()
        if actual != expected:
            # Match under another known form than the one named → UNREADABLE (§4.2).
            for alt in sorted(KNOWN_FORMS - {named}):
                try:
                    alt_bytes = bytes_under_form(target, alt, src.get("lines"))
                except InvalidUTF8InRange:
                    continue
                if alt_bytes is None:
                    continue
                if hashlib.sha256(alt_bytes).hexdigest() == expected:
                    return UNREADABLE, (f"sha256 matches under {alt!r}, not under named "
                                        f"form {named!r}; wrong-form match is not OK (§4.2) "
                                        f"over {where}")
            return "CHANGED", f"sha256 mismatch ({actual[:12]}… != {expected[:12]}…) over {where}"
    return "OK", where


def derived_marks(r, today, superseded, base: Path):
    """Failing marks (SPEC §5.5) this checker can compute, each with its reason."""
    marks, notes = [], []
    review_by = r.get("review_by")
    if review_by and r["id"] not in superseded and date.fromisoformat(review_by) < today:
        marks.append(("STALE", f"review_by {review_by} has passed as of {today}; no review recorded"))
    # kind, not subject, says this is a read (§11).
    if r.get("kind") == "read" and "subject" in r and "authorizer" in r and r["subject"] != r["authorizer"]:
        witness = r.get("witness")
        registry_uri = r.get("party_registry")
        if registry_uri is not None:
            registry, reg_err = load_party_registry(base, registry_uri)
            if registry is None:
                marks.append(("UNWITNESSED", reg_err or "party_registry not resolved (§11.3)"))
            elif witness is None:  # absent; any present non-string erred at load
                marks.append(("UNWITNESSED", "read has no witness (§11.3)"))
            elif witness == r["authorizer"]:
                marks.append(("UNWITNESSED", "the authorizer cannot be the witness (§11.3)"))
            elif witness == r.get("reader"):
                marks.append(("UNWITNESSED", "the reader cannot be the witness (§11.3)"))
            elif witness not in registry:
                marks.append(("UNWITNESSED",
                              f"witness {witness!r} does not resolve in party_registry (§11.3)"))
            else:
                notes.append("witness window not checked (no witness fixing time in the file)")
                for slot_name in ("subject", "authorizer", "reader"):
                    value = r.get(slot_name)
                    if isinstance(value, str) and value and value not in registry:
                        notes.append(f"{slot_name} {value!r} not in party_registry (reported; "
                                     "does not clear UNWITNESSED by itself)")
        else:
            notes.append("no party_registry bound; transitional string-compare for witness (§11.3)")
            # Kama #forge 2026-10-22: spelling can't tell two parties apart, so
            # compare as folded (NFKC, casefold, invisibles dropped; Lume: the
            # drop is Default_Ignorable_Code_Point, not Cf; Kama/Lume Oct 24:
            # U+2800 and spaces fold too). Equal: that party.
            # Unequal: distinct as spelled, and only that. Homoglyphs pass.
            folded = fold_party(witness) if witness is not None else None
            how = lambda slot: ("" if witness == r.get(slot) else
                                f"; {witness!r} and {r.get(slot)!r} are one spelling once "
                                "folded (NFKC, Default_Ignorable dropped, blanks and spaces folded, casefold)")
            if witness is None:  # absent; any present non-string erred at load
                marks.append(("UNWITNESSED", "read has no witness (§11.3)"))
            elif folded == fold_party(r["authorizer"]):
                marks.append(("UNWITNESSED", f"the authorizer cannot be the witness (§11.3){how('authorizer')}"))
            elif "reader" in r and folded == fold_party(r["reader"]):
                marks.append(("UNWITNESSED", f"the reader cannot be the witness (§11.3){how('reader')}"))
            else:
                notes.append(f"witness {witness!r} is distinct as spelled (folded: NFKC, "
                             "Default_Ignorable dropped, blanks and spaces folded, casefold), "
                             "not shown to be someone else; homoglyphs still pass; only a party_registry can tell parties apart (§11.3)")
                notes.append("witness window not checked (no witness fixing time in the file)")
    return marks, notes


# Coverage reads ASCII digits only (SPEC §0; Kama #forge 2026-10-28): Python's
# \d matches any Unicode Nd digit, so "D-\u0660\u0663\u0665" was a D-number
# and "event \u0665\u0666\u0665" a pin read. Every coverage pattern is [0-9]
# under re.ASCII (a D-number is bounded by D_BEFORE/D_AFTER below, not by
# ASCII \b, which takes any non-ASCII character as a boundary): coverage reads nothing
# Unicode decides (the AUTHOR name compare folds ASCII only, read_kind, SPEC §0),
# and does not ask the §11.3 Unicode version.
A = re.ASCII
# A D-number is bounded in ASCII at both ends (SPEC §0; Kama #forge
# 2026-10-29): ASCII \b treats any non-ASCII character as a boundary, so
# "D-035\u0665", "D-035\u00e9" and "\u0665D-035" read D-035. Now the
# character beside the number must be absent, or ASCII and not a letter,
# digit or underscore, in every D-number pattern. "D-035\u2014" with no
# space reads nothing: a visible gap, cost accepted.
D_BEFORE = r"(?<![0-9A-Za-z_]|[^\x00-\x7f])"
D_AFTER = r"(?![0-9A-Za-z_]|[^\x00-\x7f])"
D_NUM = re.compile(D_BEFORE + r"D-[0-9]{3}" + D_AFTER, A)
# Every other number coverage reads is bounded the same way, at both ends
# (SPEC §0): after the last digit (Kama #forge 2026-12-02: "pin 56\u0665",
# "pin 565x", a date ending "0\u0666") and before the first (Lume #forge
# 2026-12-02: "pin \u066556", "pin x56"). Otherwise nothing reads, never a
# shorter number. The event keeps its own, narrower end, EVENT_END below.
NUM_BEFORE, NUM_AFTER = D_BEFORE, D_AFTER
D_LOOSE = re.compile(r"D-[0-9]{3}", A)


def _blocked_at(line):
    """[(D-number, start, [k])] for each D-NNN in line that reads nothing
    because of the character beside it: k is the index on line of each
    blocking neighbour, before then after. d_unread's text is made from
    this, and add_unread carries it as data (Lume #forge 2026-11-08)."""
    blocks = lambda c: c != "" and (not c.isascii() or c.isalnum() or c == "_")
    out = []
    for m in D_LOOSE.finditer(line):
        before = line[m.start() - 1] if m.start() else ""
        after = line[m.end()] if m.end() < len(line) else ""
        ks = ([m.start() - 1] if blocks(before) else []) + ([m.end()] if blocks(after) else [])
        if ks:
            out.append((m.group(), m.start(), ks))
    return out


def d_unread(line):
    """[(D-number, why)] for each D-NNN in line that reads nothing because of
    the character beside it (SPEC §0; Lume #forge 2026-10-29). The character
    is named by code point, not by Unicode name, so it stays version-free:
    "D-035 followed by U+00A0", "U+FEFF before D-035"."""
    return [(d, " and ".join(f"{cp_at(line, k)} before {d}" if k < start
                             else f"{d} followed by {cp_at(line, k)}" for k in ks))
            for d, start, ks in _blocked_at(line)]


class Named(str):
    """An unreadable-D-number gap text that also carries, as data, what it
    names (SPEC §0): spans {(place, character start)} of the bad spans,
    cps {(place, code point)} of the code points, place ("DECISIONS.md
    line 3"), label (place, and "(Appendix B)" or "(Dropped)" when it
    has one), section, d, kind ("neighbour" | "heading") and ks (indices
    on the line of the characters named). No test takes its input from the
    printed text; each takes these (Lume #forge 2026-11-08): byte_gaps asks
    spans (Kama, Lume #forge 2026-11-07), line_breaks asks (place, k) for
    k in ks, never cps or text, so "U+2028" inside a printed "U+20280"
    hides nothing (Kama #forge 2026-11-08) and a gap naming one U+2028
    covers no other on its line (Kama #forge 2026-11-09). ks and spans
    are code-point indices into the line's str (Lume #forge 2026-11-09). The
    "unreadable at" suffix prints label, the Appendix B filter asks
    section, and a pin read asks key whether the tree pass printed it."""
    spans = cps = ks = frozenset()
    place = label = section = d = None
    kind = "neighbour"
    row = None  # the UNREADABLE row's text, without ", read as no D-number"

    @property
    def key(self):
        """What this gap names, as data: two gaps with one key name the same
        code points and spans at the same place for the same D-number."""
        return (self.place, self.d, self.kind, self.ks, self.cps, self.spans)

    def as_row(self):
        """The UNREADABLE row: same data, the row's text."""
        return named_gap(self.row, self.row, self.place, self.label, self.section,
                         self.d, self.kind, self.ks, self.spans, self.cps)


def named_gap(text, row, place, label, section, d, kind, ks, spans, cps):
    w = Named(text)
    w.row, w.place, w.label, w.section, w.d, w.kind = row, place, label, section, d, kind
    w.ks, w.spans, w.cps = frozenset(ks), frozenset(spans), frozenset(cps)
    return w


def neighbour_starts(line, d):
    """Character starts of the bad spans beside each blocked D-number d on
    line: the spans d's UNREADABLE gap names."""
    seqs = bad_seqs(line)
    return {i for dd, _, ks in _blocked_at(line) if dd == d
            for k in ks for i, j, _ in seqs if i <= k < j}


def add_unread(unread, where, line, section=None):
    """Record line's unreadable D-numbers under unread[D] as "label: why",
    each a Named carrying, as data, the (place, start) of the bad spans and
    the (place, code point) of the code points it names (Lume #forge
    2026-11-08). where is the place, "SPEC line 40"; section, when given,
    is printed after it, "SPEC line 40 (Appendix B)", and kept as data,
    never parsed back out of the label."""
    label = f"{where} ({section})" if section else where
    blocked = _blocked_at(line)
    whys = d_unread(line)
    assert [d for d, _, _ in blocked] == [d for d, _ in whys]
    seqs = bad_seqs(line)
    for (d, _, ks), (_, why) in zip(blocked, whys):
        spans = {(where, i) for k in ks for i, j, _ in seqs if i <= k < j}
        cps = {(where, ord(line[k])) for k in ks if not "\udc80" <= line[k] <= "\udcff"}
        unread.setdefault(d, []).append(named_gap(
            f"{label}: {why}, read as no D-number", f"{label}: {why}",
            where, label, section, d, "neighbour", ks, spans, cps))


# After a CR: one or more spaces or tabs after the hashes, then the D-number,
# as CommonMark takes them: "x", CR, "##", TAB, TAB, "D-012 \u00b7 title" renders
# an h2 (SPEC \u00a70; Lume #forge 2026-11-16, Kama #forge 2026-11-17/18).
# U+00A0 is not one. At column 0 the ledger's format is "## ", U+0020 once,
# then the D-number, the closer's split: COL0_HEAD.
CLOSED_HEAD = re.compile(r"##[ \t]+(D-[0-9]{3})" + D_AFTER + " ·", A)
COL0_HEAD = re.compile(r"## (D-[0-9]{3})" + D_AFTER + " ·", A)


def bad_runs(raw: bytes):
    """[(start, end)] of each invalid UTF-8 sequence in raw: decode strictly,
    and on an error take raw[start:end], resume at end and keep going (SPEC
    §0; Lume #forge 2026-11-04). A strict decode stops at the first one, so
    b"\\xff\\xfe" is two runs, ff and fe, and e2 80 before a space or the
    line end is one run of two bytes. Spans are the decoder's maximal
    subparts, never one byte forced."""
    runs, at = [], 0
    while True:
        try:
            raw[at:].decode("utf-8")
            return runs
        except UnicodeDecodeError as e:
            runs.append((at + e.start, at + e.end))
            at += e.end


def decode_line(raw: bytes):
    """One LF-split line, decoded strictly, never replaced (SPEC §0, §4.1;
    Kama #forge 2026-11-04). Each invalid sequence stands in the text as its
    own bytes, surrogate-escaped (U+DC80..U+DCFF, which strict UTF-8 never
    yields), so the rest of the line is still read, a D-number beside it
    reads nothing (it is not ASCII), and it is named as bytes in hex by
    bad_seqs, never as a code point. No U+FFFD."""
    out, at = [], 0
    for start, end in bad_runs(raw):
        out += [raw[at:start].decode("utf-8"), raw[start:end].decode("utf-8", "surrogateescape")]
        at = end
    return "".join(out) + raw[at:].decode("utf-8")


def bad_seqs(line):
    """[(i, j, "byte ff" | "bytes e2 80" | "bytes ed | a0 | 80")]: one entry
    per contiguous bad span decode_line left in line, by character span
    (Kama, Lume #forge 2026-11-05). Sequences are still the decoder's
    maximal subparts (bad_runs); contiguous ones are one span, named by
    joining each sequence's hex with " | ", taking the bars from the
    decoder's start and end over the span's bytes. A lone one-byte sequence
    stays "byte ff". Re-encoding gives the line's bytes back exactly."""
    if not any("\udc80" <= c <= "\udcff" for c in line):
        return []
    raw = line.encode("utf-8", "surrogateescape")
    runs = bad_runs(raw)
    groups, g = [], []
    for start, end in runs:
        if g and g[-1][1] == start:
            g.append((start, end))
        else:
            if g:
                groups.append(g)
            g = [(start, end)]
    if g:
        groups.append(g)
    out = []
    for span in groups:
        start, end = span[0][0], span[-1][1]
        i = len(raw[:start].decode("utf-8", "surrogateescape"))
        j = i + (end - start)
        parts = [raw[s:e].hex(" ") for s, e in span]
        joined = " | ".join(parts)
        name = ("byte " if len(span) == 1 and end - start == 1 else "bytes ") + joined
        out.append((i, j, name))
    return out


def cp_at(line, k):
    """The character at line[k] by code point, or, when it is part of a
    contiguous bad span, that whole span by its bytes in hex (joined with
    " | " when the span holds more than one decoder sequence)."""
    if "\udc80" <= line[k] <= "\udcff":
        return next(name for i, j, name in bad_seqs(line) if i <= k < j)
    return f"U+{ord(line[k]):04X}"


def lines_text(raw: bytes):
    """The one reader's text: raw split on LF (byte 0a) before anything is
    decoded, each line decoded by decode_line, joined on LF. Line n of the
    text is grep -n's line n, whatever bytes are in it."""
    return "\n".join(decode_line(l) for l in raw.split(b"\n"))


def read_raw(path: Path):
    """A file's text with no newline translation (Path.read_text turns CRLF
    and a lone CR into LF, so a stray CR would read as a line break,
    unnamed), read as bytes and decoded strictly line by line: an invalid
    byte in the working tree is a gap, not a traceback (Kama #forge
    2026-11-04)."""
    with open(path, "rb") as f:
        return lines_text(f.read())


def byte_gaps(lines, where, named=()):
    """(place, text) UNREADABLE gaps, one per contiguous bad span on every
    line, by grep -n's line (SPEC §0; Kama, Lume #forge 2026-11-05). named:
    the D-number gaps already printed (Named, from add_unread). A span is
    covered only when one of them carries its (file, line, start) as data
    (Lume #forge 2026-11-07): covered never reads printed text back, so it
    can't match another D-number's span with the same bytes on the line
    (Kama #forge 2026-11-07), a shorter name inside a longer " | "-joined
    one (Kama #forge 2026-11-06), or change when a gap is reworded. The
    same bytes on two lines, or at two starts, is two gaps (Lume #forge
    2026-11-06)."""
    covered = set().union(*(getattr(w, "spans", ()) for w in named)) if named else set()
    out = []
    for n, line in enumerate(lines, 1):
        at = f"{where} line {n}"
        for i, j, name in bad_seqs(line):
            if (at, i) in covered:
                continue
            out.append((at, f"{name}, not UTF-8, never replaced"))
    return out


def lf_lines(text):
    """Lines split on LF only, each with exactly one trailing CR dropped
    (SPEC §0; Lume #forge 2026-11-02): under core.autocrlf every working-tree
    line ends in CR, and that one is the line end. Any other CR stays, so a
    stray CR inside a heading is still named. Not str.splitlines, which also
    breaks on the BREAKS below, silently, and moves every later line number
    off grep -n's (Kama, Lume #forge 2026-11-03)."""
    return [l[:-1] if l.endswith("\r") else l for l in text.split("\n")]


def lf_text(path: Path):
    """One reader for SPEC.md and DECISIONS.md (SPEC §0; Kama #forge
    2026-11-03): read_raw, then lf_lines, joined on LF. Line n of this text
    is grep -n's line n."""
    return "\n".join(lf_lines(read_raw(path)))


# Every code point but LF that str.splitlines breaks a line at (Lume #forge
# 2026-11-03; checked over all 0x110000 by a test). None is a line break to
# coverage, and none sits silently inside a line: each is named (SPEC §0).
BREAKS = "\x0b\x0c\r\x1c\x1d\x1e\x85\u2028\u2029"


def break_indices(line):
    """[(k, c)] for each of BREAKS in line, k its index (SPEC §0, the one
    unit; Lume #forge 2026-11-09): a code-point index, from 0, into line,
    the LF-split, strictly decoded str the checker splits, the same str
    whose indices _blocked_at and bad_seqs give a gap's ks and spans. Not
    UTF-16 code units, not bytes."""
    return [(k, c) for k, c in enumerate(line) if c in BREAKS]


def line_breaks(lines, where, named=()):
    """(place, text) LINE BREAK gaps, one per line holding any of BREAKS,
    naming each break by code point and index, by grep -n's line (SPEC §0;
    Lume #forge 2026-11-03). named: the UNREADABLE gaps already printed
    (Named). A break is covered by (place, index), never by code point
    (Kama #forge 2026-11-09): a gap covers only the indices it carries as
    ks, so a gap naming the U+2028 at 8 does not hide the U+2028 at 24 on
    the same line. Indices are break_indices', the unit spans and ks use
    (Lume #forge 2026-11-09). Never a substring test on printed text:
    "U+2028" sits inside "U+20280" (Kama #forge 2026-11-08), and no test
    takes its input from a string the checker printed (Lume #forge
    2026-11-08)."""
    covered = {(w.place, k) for w in named for k in getattr(w, "ks", ())}
    out = []
    for n, line in enumerate(lines, 1):
        at = f"{where} line {n}"
        named_here = [f"U+{ord(c):04X} at code point {k}" for k, c in break_indices(line)
                      if (at, k) not in covered]
        if named_here:
            out.append((at, f"{', '.join(named_here)}, a line break to str.splitlines, not to grep -n"))
    return out


def heading_start(line):
    """The index on line of the heading's D-number: where bare (line with
    BREAKS removed) has index 3, just after "## " (SPEC §0; Kama, Lume
    #forge 2026-11-11). A code-point index into line, the unit of every
    gap's ks and start."""
    kept = 0
    for k, c in enumerate(line):
        if c in BREAKS:
            continue
        if kept == 3:
            return k
        kept += 1
    return len(line)


def closed_decisions(text, unread=None):
    """Closed D-numbers and their **Source:** lines (whitespace folded).
    unread, if given, collects headings whose D-number reads nothing."""
    closed = {}
    lines = lf_lines(text)
    text = "\n".join(lines)
    if unread is not None:
        for n, line in enumerate(lines, 1):
            place = f"DECISIONS.md line {n}"
            # The gate is asked of the line and, for each CR in it, of the
            # text after that CR to the line's end (Kama #forge 2026-11-15):
            # CommonMark ends a line at a lone CR, never at the other eight
            # BREAKS, so "x", CR, "## D-012 \u00b7 title" renders an h2 while
            # bare of the line, "x## D-012 \u00b7 title", failed the gate and
            # only LINE BREAK named the CR at 1. Every CR left in an LF-split
            # line is lone: the one before LF was dropped by lf_lines.
            starts = [0] + [k + 1 for k, c in enumerate(line) if c == "\r"]
            read_line, in_head = False, set()
            for s in starts:
                bare = "".join(c for c in line[s:] if c not in BREAKS)
                # The gate is asked of bare, like the rest of the heading
                # rule, never of the raw line: "#", U+2028, "# D-012 \u00b7
                # title" failed a raw "## " test before bare was read, so no
                # heading gap was tried and only LINE BREAK named the U+2028
                # at 1 (Kama #forge 2026-11-14). A break inside the marker
                # is a heading gap.
                # After a CR the gate skips up to three spaces (U+0020), as
                # CommonMark opens an ATX heading after up to three: "x", CR,
                # " ## D-012 \u00b7 title" renders an h2, but bare after the
                # CR, " ## D-012 \u00b7 title", failed "## " and only LINE
                # BREAK named the CR at 1 (Kama #forge 2026-11-16). Four
                # spaces, or a tab, before the hashes is no heading. At an LF-split line's
                # start no space is skipped: a heading closes at column 0.
                # After a CR the gate, and CLOSED_HEAD, also take a tab after
                # the hashes, as CommonMark takes a space or a tab: "x", CR,
                # "##", TAB, "D-012 \u00b7 title" renders an h2, but the gate
                # asked "## ", U+0020 only, and only LINE BREAK named the CR
                # at 1 (Lume #forge 2026-11-16, Kama #forge 2026-11-17). At
                # an LF-split line's start the ledger's format is "## ",
                # U+0020: "##", TAB there is not closed, and no heading gap
                # is tried, as there is no break to name.
                ind = min(len(bare) - len(bare.lstrip(" ")), 3) if s else 0
                heads = ("## ", "##\t") if s else ("## ",)
                if not bare.startswith(heads, ind):
                    continue
                if not read_line:
                    # The line's neighbour gaps are read once, whichever
                    # start opened the gate.
                    add_unread(unread, place, line)
                    read_line = True
                # A CR, or any of BREAKS, left inside a heading, when it is
                # why the heading reads no closed D-number, is named by code
                # point (Lume #forge 2026-11-02; all nine: 2026-11-03),
                # unless the neighbour rule above already named it.
                # m.end() counts bare from s, the skipped spaces too, so a
                # break among them is in head, like one inside the marker.
                # After a CR, CLOSED_HEAD takes one or more spaces or tabs
                # after the hashes (Kama #forge 2026-11-18); at column 0,
                # COL0_HEAD takes "## " only, unchanged.
                head_re = CLOSED_HEAD if s else COL0_HEAD
                m = head_re.match(bare, ind)
                # The heading's D-number is m.group(1), read from bare,
                # never a re-parse of line (Lume #forge 2026-11-10). The
                # heading gap covers by index, like LINE BREAK: it names the
                # breaks in head that no neighbour gap on the line carries
                # as ks, and is skipped only when none are left (Kama #forge
                # 2026-11-12). Never all or nothing: a blocked entry at
                # heading_start(line) covers only the break beside it, not
                # a second break inside "## D-0NN \u00b7". Keyed on index, never
                # on the D-number's string (Kama #forge 2026-11-11). When
                # bare reads no heading there is no heading gap at all
                # (Lume #forge 2026-11-11). After a CR the heading is never
                # closed (only one at an LF-split line's start is), so that
                # CR is always why: head starts with it.
                if m and (s or not COL0_HEAD.match(line)):
                    # Only the ones inside "## D-0NN \u00b7" are why; one after
                    # " \u00b7" is left to LINE BREAK.
                    # The gap carries the code points it names as data,
                    # like the neighbour gap (Kama, Lume #forge 2026-11-08).
                    carried = {k for _, _, ks in _blocked_at(line) for k in ks}
                    head, kept = ([s - 1] if s else []), 0
                    for k, c in enumerate(line[s:], s):
                        if kept == m.end():
                            break
                        if c in BREAKS:
                            head.append(k)
                        else:
                            kept += 1
                    # No break is named by two heading gaps on one line.
                    head = [k for k in head if k not in carried and k not in in_head]
                    in_head.update(head)
                    if head:
                        # Each break by code point and index, as LINE BREAK
                        # names them, never deduped by code point: ks carries
                        # every index, so the row prints every one (Kama
                        # #forge 2026-11-13). "in D-0NN's heading", never
                        # "after": a break can sit inside the D-number.
                        cps = ", ".join(f"U+{ord(line[k]):04X} at code point {k}" for k in head)
                        row = f"{place}: {cps} in {m.group(1)}'s heading"
                        unread.setdefault(m.group(1), []).append(named_gap(
                            row + ", read as no D-number", row, place, place, None, m.group(1),
                            "heading", head, (), {(place, ord(line[k])) for k in head}))
    for sec in re.split(r"(?m)^## ", text):
        m = re.match(r"(D-[0-9]{3})" + D_AFTER + " ·", sec, A)
        if not m:
            continue
        src = re.search(r"^- \*\*Source:\*\*(.*?)(?=\n- \*\*|\n\n|\Z)", sec, re.S | re.M | A)
        closed[m.group(1)] = fold_ws(src.group(1)) if src else None
    return closed


OPEN_QUESTIONS = re.compile(r"## " + NUM_BEFORE + r"[0-9]+" + NUM_AFTER + r"\. Open questions", A)


def spec_folds(text, unread=None):
    """(cited in §1–§11 with first line, dropped, Appendix B sources).
    Lines are read raw: no NFKC, no White_Space fold. unread, if given,
    collects D-NNN text that reads nothing because of its neighbour."""
    unread = {} if unread is None else unread
    lines = lf_lines(text)  # not str.splitlines (Kama #forge 2026-11-03)
    try:
        start = next(i for i, l in enumerate(lines) if l.startswith("## 1. "))
        end = next(i for i, l in enumerate(lines) if OPEN_QUESTIONS.match(l))
    except StopIteration:
        sys.exit("error: SPEC has no '## 1.' heading or no '## N. Open questions' heading")
    cited = {}
    for n in range(start, end):
        for d in D_NUM.findall(lines[n]):
            cited.setdefault(d, n + 1)
        add_unread(unread, f"SPEC line {n + 1}", lines[n])
    dropped, sources, section = set(), {}, None
    for n, line in enumerate(lines[end:], end + 1):
        if line.startswith("#"):
            section = "dropped" if re.match(r"#+ Dropped\b", line, A) else (
                "sources" if re.match(r"#+ Appendix B\b", line, A) else None)
            continue
        if section == "dropped":
            m = re.match(r"- \**(D-[0-9]{3})" + D_AFTER, line, A)
            if m:
                dropped.add(m.group(1))
            elif line.startswith("- "):
                add_unread(unread, f"SPEC line {n}", line, "Dropped")
        elif section == "sources":
            m = re.match(r"- \*\*(D-[0-9]{3})\*\* — (.*)$", line, A)
            if m:
                sources[m.group(1)] = fold_ws(m.group(2))
            elif line.startswith("- "):
                add_unread(unread, f"SPEC line {n}", line, "Appendix B")
    return cited, dropped, sources


PIN_LINE = re.compile(r"\*\*Pin\.\*\*(.*?)(?=\n- \*\*|\n\n|\Z)", re.S | A)
# An event number ends at an ASCII boundary (SPEC §0; Lume #forge 2026-10-28):
# end of line, space, tab, . , ; : ) or ]. Not \b: "event 5\u06665" read as
# event 5, a number nobody wrote. A digit run cut short by any non-ASCII
# character (or followed by a letter, "565x") reads no event, never a shorter
# number. Not (?!\d) either: \d is Unicode and moves with the version.
EVENT_END = r"(?=$|[ \t.,;:)\]])"
PIN_EVENT = re.compile(r"\bevent ([0-9]+)" + EVENT_END, A)


def spec_pin(text):
    """(event id, set of D-numbers) quoted in SPEC §0, or None."""
    m = PIN_LINE.search(text)
    if not m or d_unread(m.group(1)):
        return None
    # The event is found in the White_Space-folded line; the D-numbers'
    # neighbours are read raw, in their own pass over the raw line, like the
    # body (Kama, Lume #forge 2026-10-30): U+00A0 beside a D-number means the
    # same thing anywhere in the file. No position is carried from the folded
    # line to the raw one, so a fold that changes length can't misname it.
    body = fold_ws(m.group(1))
    ev = PIN_EVENT.search(body)
    rng = re.search(D_BEFORE + r"D-([0-9]{3})" + D_AFTER + " through "
                    + D_BEFORE + r"D-([0-9]{3})" + D_AFTER, body, A)
    if not ev or not rng:
        return None
    lo, hi = int(rng.group(1)), int(rng.group(2))
    return ev.group(1), {f"D-{n:03d}" for n in range(lo, hi + 1)}


def spec_pin_unread(text):
    """Why the Pin line's D-numbers read nothing, by code point, read on the
    raw line (not folded), so U+00A0 beside a D-number is named, or []."""
    m = PIN_LINE.search(text)
    return [why for _, why in d_unread(m.group(1))] if m else []


PIN_READS = re.compile(r"\*\*Pin reads\.\*\*(.*?)(?=\n- \*\*|\n\n|\Z)", re.S | A)
# A pin-read line's event ends at its "," (an ASCII boundary): "event 5\u06665,"
# and "event 565x," cite no post of their own, so the line reads CLAIMED.
# The date and the pin are bounded in ASCII at both ends, as every other
# coverage number is (SPEC §0; Kama, Lume #forge 2026-12-02). The literals
# around them bound them too; the lookarounds say so where a reader looks.
DATE = NUM_BEFORE + r"[0-9]{4}-[0-9]{2}-[0-9]{2}" + NUM_AFTER
PIN_N = NUM_BEFORE + r"[0-9]+" + NUM_AFTER
READ_LINE = re.compile(r"^- (.+?),(?: event ([0-9]+),)? (" + DATE + r"): "
                       r"pin (" + PIN_N + r") read against `([0-9a-f]{7,40})`(.*)$", re.S | A)
# What a line that READ_LINE doesn't take was meant to say, to name the
# field that reads nothing: the reader, the date slot, the pin slot.
READ_SLOTS = re.compile(r"^- (.+?), (\S+): pin (\S+) read against ", re.S | A)
PIN_AUTHOR = re.compile(r"\bevent [0-9]+ \(([^,()]+),", A)
AUTHOR, CLAIMED, COUNTED = "AUTHOR", "CLAIMED", "counted"
NOT_COMPARED = "NOT COMPARED"


def pin_read_items(text):
    """Each SPEC §0 pin-read line, joined where it wraps, as written."""
    m = PIN_READS.search(text)
    if not m:
        return []
    items = []
    for line in lf_lines(m.group(1)):
        if re.match(WS_CLASS + r"+- ", line, A):
            items.append(strip_ws(line))
        elif items and strip_ws(line):
            items[-1] += " " + strip_ws(line)
    return items


def spec_pin_reads(text):
    """(who, event, date, pin, commit, rest) for each SPEC §0 pin-read line.
    event is "" when the line cites no post of its own. A line may wrap."""
    return [r.groups() for r in (READ_LINE.match(i) for i in pin_read_items(text)) if r]


def cp_shown(s):
    """s with each character outside printable ASCII as <U+XXXX>, so a
    non-ASCII digit or an invisible neighbour is seen, version-free."""
    return "".join(c if " " <= c <= "~" else f"<U+{ord(c):04X}>" for c in s)


def pin_reads_not_read(items):
    """One line for each pin-read line READ_LINE does not take, naming the
    field that reads nothing (SPEC §0; Grok's call, Kama's yes, #forge
    2026-12-03): printed, not a gap, not a pin read, and counted on the
    "unreadable: N" summary line (Kama #forge 2026-12-03 cut "not
    counted"). Before 2026-12-02 such a line left the report with no line."""
    out = []
    for item in items:
        if READ_LINE.match(item):
            continue
        slots = READ_SLOTS.match(item)
        if not slots:
            out.append(f"pin-read line unreadable, not a pin read: {cp_shown(item)!r} is not "
                       "'- WHO, [event N,] YYYY-MM-DD: pin N read against `SHA`'")
            continue
        who, day, pin = slots.groups()
        bad = [f"{name} {cp_shown(tok)!r} reads nothing"
               for name, tok, shape in (("date", day, DATE), ("pin", pin, PIN_N))
               if not re.fullmatch(shape, tok, A)]
        why = "; ".join(bad) or "the line is not the pin-read shape"
        out.append(f"pin-read line by {cp_shown(strip_ws(who).split(',')[0])} unreadable, not "
                   f"a pin read: {why} (a coverage number is ASCII 0-9, bounded in ASCII at both "
                   "ends, never read shorter: SPEC §0)")
    return out


def spec_pin_author(text):
    """The pin post's author as named in the SPEC §0 Pin line, or None."""
    m = PIN_LINE.search(text)
    a = PIN_AUTHOR.search(fold_ws(m.group(1))) if m else None
    return strip_ws(a.group(1)) if a else None


def ascii_name(w):
    """A pin-read reader or the Pin author as compared: ASCII case fold only
    (A-Z to a-z, no table), after the White_Space strip and the leading "@".
    --coverage asks no Unicode version, so no Unicode casefold (SPEC §0; Kama
    #forge 2026-11-21, Lume no cut)."""
    return re.sub("[A-Z]", lambda m: m.group().lower(), strip_ws(w).lstrip("@"), flags=A)


def non_ascii(w):
    """Each distinct non-ASCII code point of a name, as U+XXXX, in order. Any
    non-ASCII character, not only a letter: whether a character is a letter
    is Unicode's, and the version decides it (@grok draft)."""
    seen = []
    for c in ascii_name(w):
        if ord(c) > 0x7F and f"U+{ord(c):04X}" not in seen:
            seen.append(f"U+{ord(c):04X}")
    return seen


def not_compared_why(read, author):
    """Why a name compare isn't made: the code points, or "" when it is."""
    parts = [f"{label} has {', '.join(cps)}"
             for label, w in (("reader", read[0]), ("Pin author", author or ""))
             for cps in [non_ascii(w)] if cps]
    return "; ".join(parts)


def read_kind(read, pin, author):
    """counted | AUTHOR | CLAIMED | NOT COMPARED for one pin-read line (SPEC §0).
    NOT COMPARED here is only the name guard: the line would be counted, but
    the reader or the Pin author has a non-ASCII character, so the AUTHOR
    compare is not made (not_compared_why names the code point)."""
    who, ev, _, _, _, rest = read
    if re.search(r"\bAUTHOR\b", who + rest, A) or ev == pin:
        return AUTHOR
    if author and not not_compared_why(read, author):
        if ascii_name(who) == ascii_name(author):
            return AUTHOR
    if not ev:
        return CLAIMED
    if author and not_compared_why(read, author):
        return NOT_COMPARED
    return COUNTED


def decisions_at(decisions: Path, commit):
    """DECISIONS.md text at a commit, or (None, why) when git can't say."""
    try:
        p = subprocess.run(["git", "-C", str(decisions.resolve().parent), "show",
                            f"{commit}:./{decisions.name}"], capture_output=True)
    except OSError:
        return None, "git not available"
    if p.returncode != 0:
        return None, f"{commit}:{decisions.name} not available to git here"
    # Strict, like the tree, never "replace" (Kama #forge 2026-11-04): a
    # replaced byte read as U+FFFD, a code point the file doesn't hold.
    return lines_text(p.stdout), None


def _git_out(decisions: Path, *args):
    """git's stdout, stripped, run beside decisions, or None when git can't say."""
    try:
        p = subprocess.run(["git", "-C", str(decisions.resolve().parent), *args], capture_output=True)
    except OSError:
        return None
    return strip_ws(p.stdout.decode("ascii", "replace")) if p.returncode == 0 else None


def same_blob(decisions: Path, commit):
    """DECISIONS.md at commit is the working-tree file, decided on bytes (SPEC
    §0; Lume #forge 2026-11-01): the blob id at the commit against git
    hash-object of the file, never the folded text, so U+200B in the tree and
    U+FEFF at the commit are not "same". --no-filters, so the bytes on disk are
    hashed and no clean filter or eol rule folds them first (@grok draft)."""
    at = _git_out(decisions, "rev-parse", f"{commit}:./{decisions.name}")
    tree = _git_out(decisions, "hash-object", "--no-filters", "--", str(decisions.resolve()))
    return at is not None and at == tree


def pin_read_gaps(spec_text, decisions: Path, pin, quoted, tree_printed=frozenset()):
    """Gaps and notes for the SPEC §0 pin-read lines naming this pin.
    tree_printed: the keys (Named.key) of the UNREADABLE gaps the tree pass
    printed this run: what they name, as data, never their text (Lume
    #forge 2026-11-08)."""
    author = spec_pin_author(spec_text)
    reads = [r + (read_kind(r, pin, author),) for r in spec_pin_reads(spec_text) if r[3] == pin]
    gaps, notes, out = [], [], []
    for read in reads:
        who, ev, day, _, commit, _, kind = read
        text, why = decisions_at(decisions, commit)
        if text is None and kind == COUNTED:
            kind = NOT_COMPARED  # a read that wasn't compared isn't counted as compared
        out.append(read[:-1] + (kind,))
        tag = "" if kind == COUNTED else f" [{kind}, not counted]"
        ev = f"event {ev}" if ev else "no own post"
        who = re.sub(r"^AUTHOR:" + WS_CLASS + "*", "", who, flags=A)
        cps = not_compared_why(read, author) if kind == NOT_COMPARED else ""
        if cps:
            # SPEC §0 (Kama #forge 2026-11-21): no Unicode case fold, so the name
            # is not compared with the Pin author, and the line is not counted.
            notes.append(f"pin read {who} ({ev}, {day}){tag}: {cps}; names compare after an "
                         "ASCII case fold only, so this read is not compared with the Pin author")
        if text is None:
            notes.append(f"pin read {who} ({ev}, {day}){tag} against {commit}: skipped, {why}")
            continue
        unread = {}
        heads = set(closed_decisions(text, unread))
        same = None
        if heads != quoted:
            # The code point prints once, where the cause is first named (Kama
            # #forge 2026-11-01). The pin-read line reads DECISIONS.md at
            # another commit, so it is usually the only place the cause is
            # named, and keeps its code point. It names only the place when
            # that commit's DECISIONS.md is the working tree's, by blob id
            # (Lume #forge 2026-11-01), and the tree pass already printed that
            # code point this run (Kama #forge 2026-11-01).
            ws = [w for d in sorted(quoted - heads) for w in unread.get(d, [])]
            same = same_blob(decisions, commit)
            if ws and same and all(getattr(w, "key", None) in tree_printed for w in ws):
                why = "; unreadable at " + ", ".join(w.label for w in ws)
            else:
                why = "".join(f"; {w}" for w in ws)
            diff = "; ".join(s for s in (
                "quoted, not closed there: " + ", ".join(sorted(quoted - heads)) + why
                if quoted - heads else "",
                "closed there, not quoted: " + ", ".join(sorted(heads - quoted)) if heads - quoted else "")
                if s)
            gaps.append(("PIN READ DRIFT", "pin quote",
                         f"{who} ({ev}){tag} read against {commit}: {diff}"))
        else:
            ws = []
            notes.append(f"pin read {who} ({ev}, {day}){tag} against {commit}: "
                         f"{len(heads)} closed headings, equal to the quote")
        # The pin read is strict too (Kama #forge 2026-11-04): each invalid
        # sequence at the commit is its own UNREADABLE gap with grep -n's
        # line and bytes in hex, unless the drift line above already named
        # it as a neighbour, or the commit's file is the working tree's by
        # blob id: then the tree pass read the same bytes the same way and
        # already printed every one (the bytes print once; Kama #forge
        # 2026-11-01).
        bad = byte_gaps(lf_lines(text), "DECISIONS.md", ws)
        if bad and not (same if same is not None else same_blob(decisions, commit)):
            gaps += [(UNREADABLE, "pin quote", f"{who} ({ev}){tag} read against {commit}: {at}: {w}")
                     for at, w in bad]
    reads = out
    if not reads:
        gaps.insert(0, ("UNWITNESSED", "pin quote", f"no SPEC §0 pin-read line names event {pin}"))
    elif not any(r[-1] == COUNTED for r in reads):
        gaps.insert(0, ("UNWITNESSED", "pin quote", f"no counted SPEC §0 pin-read line names event {pin} "
                        "(AUTHOR, CLAIMED and NOT COMPARED lines are not counted)"))
    return reads, gaps, notes


def coverage(spec: Path, decisions: Path, pinned=None):
    """Bidirectional coverage of the pinned D-set (SPEC §0). Returns gap lines."""
    heads_unread, spec_unread = {}, {}
    all_closed = closed_decisions(read_raw(decisions), heads_unread)
    cited, dropped, sources = spec_folds(lf_text(spec), spec_unread)
    # A gap on a D-number whose text read nothing beside it names the
    # character by code point (SPEC §0; Lume #forge 2026-10-29).
    # On a derived gap (MISSING, PIN DRIFT, NOT CLOSED, NO SOURCE) the suffix
    # names only the place; the UNREADABLE gap alone carries the code point,
    # so one cause prints once (Kama #forge 2026-10-31). Every place is named,
    # not the first, so one run shows the whole repair (Lume #forge 2026-10-31).
    # The place and the section are the gap's data, never parsed out of its
    # printed text (Lume #forge 2026-11-08).
    def named(u, d, section=None, skip=()):
        at = [w.label for w in u.get(d, [])
              if (section is None or w.section == section) and w.section not in skip]
        return "; unreadable at " + ", ".join(at) if at else ""
    # Every D-number that reads nothing because of its neighbour is its own
    # gap, kind UNREADABLE, with line and code point (Kama, Lume #forge
    # 2026-10-30): "- D-035"+U+00A0 under Dropped with D-035 cited cleanly in
    # §5 would otherwise pass, and BOTH would never fire.
    gaps = [("UNREADABLE", d, w.as_row())
            for u in (heads_unread, spec_unread) for d in sorted(u) for w in u[d]]
    # Each line holding a code point str.splitlines breaks at is named, in
    # both files, everywhere, by grep -n's line (Lume #forge 2026-11-03).
    printed = [w for u in (heads_unread, spec_unread) for d in u for w in u[d]]
    # Every contiguous bad span on every line of either file is its own
    # UNREADABLE gap with file, grep -n line and bytes in hex (sequences in
    # the span joined with " | "), unless it is a D-number's neighbour and
    # that gap carries that (file, line, start) as data (Kama, Lume
    # #forge 2026-11-05 / 2026-11-06 / 2026-11-07).
    for f, where in ((spec, "SPEC"), (decisions, "DECISIONS.md")):
        gaps += [("UNREADABLE", at, w)
                 for at, w in byte_gaps(lf_lines(read_raw(f)), where, printed)]
    # LINE BREAK asks the (place, index) each D-number gap carries as ks,
    # not its code points (Kama #forge 2026-11-09; data, not text: Kama, Lume
    # #forge 2026-11-08); a bytes gap names no break.
    for f, where in ((spec, "SPEC"), (decisions, "DECISIONS.md")):
        gaps += [("LINE BREAK", at, w)
                 for at, w in line_breaks(lf_lines(read_raw(f)), where, printed)]
    if pinned is None:
        closed = all_closed
    else:
        for d in sorted(pinned - set(all_closed)):
            gaps.append(("PIN DRIFT", d, "in the pin set; not closed in DECISIONS.md"
                         + named(heads_unread, d)))
        closed = {d: all_closed.get(d) for d in pinned if d in all_closed}
        for d in sorted(set(all_closed) - pinned):
            if d in cited or d in dropped or d in sources:
                gaps.append(("AHEAD OF PIN", d, "closed after the pin but already folded; re-pin first"))
    for d in sorted(closed):
        if d not in cited and d not in dropped:
            gaps.append(("MISSING", d, "closed in DECISIONS.md; not cited in SPEC §1–§11 and not dropped"
                         + named(spec_unread, d, skip=("Appendix B",))))
        if d in cited and d in dropped:
            gaps.append(("BOTH", d, f"listed as dropped and also cited (SPEC line {cited[d]})"))
        if d not in sources:
            gaps.append(("NO SOURCE", d, "no Appendix B fold-source line"
                         + named(spec_unread, d, "Appendix B")))
        elif closed[d] is None:
            gaps.append(("NO SOURCE", d, "DECISIONS.md entry has no **Source:** line"))
        elif sources[d] != closed[d]:
            gaps.append(("SOURCE DRIFT", d, "Appendix B line differs from the DECISIONS.md **Source:** line"))
    # Closed after the pin: reported once, as AHEAD OF PIN, so no NOT CLOSED
    # row is made for it (decided on the D-number, not on a printed row).
    ahead = set(all_closed) if pinned is not None else set()
    for d in sorted(set(cited) - set(closed) - ahead):
        gaps.append(("NOT CLOSED", d, f"cited in SPEC line {cited[d]}; not closed in DECISIONS.md"
                     + named(heads_unread, d)))
    for d in sorted(dropped - set(closed) - ahead):
        gaps.append(("NOT CLOSED", d, "listed as dropped; not closed in DECISIONS.md"
                     + named(heads_unread, d)))
    for d in sorted(set(sources) - set(closed) - ahead):
        gaps.append(("NOT CLOSED", d, "has an Appendix B source; not closed in DECISIONS.md"
                     + named(heads_unread, d)))
    return closed, cited, dropped, gaps


def unreadable_line(n, strict):
    """The "unreadable: N" summary line (Kama #forge 2026-12-03), printed on
    every run that prints a report, 0 included (Lume #forge 2026-12-03).
    Under --strict a nonzero N is an error, on stderr, and the run exits 1."""
    print(f"unreadable: {n} (pin-read lines that read nothing, SPEC §0; not gaps; "
          "nonzero exits 1 under --strict)")
    if strict and n:
        print(f"error: unreadable: {n} pin-read line(s) under --strict (SPEC §0)", file=sys.stderr)
    return 1 if strict and n else 0


def version_line():
    """The --coverage report's first line (SPEC §0; Lume #forge 2026-12-04):
    the interpreter's Python version and Unicode data version, named and
    asked nothing by: no rule --coverage runs reads Unicode data, so another
    version is not UNPINNED (Grok's call). The version label is the one
    attribute of unicodedata --coverage touches."""
    return f"python {platform.python_version()}, unicode {unicodedata.unidata_version}"


def coverage_main(spec: Path, decisions: Path, pin=None, strict=False):
    for f in (spec, decisions):
        if not f.is_file():
            sys.exit(f"error: cannot read {f}")
    print(version_line())
    print(f"coverage check — {spec.name} against {decisions.name}")
    print(f"  spec sha256 {hashlib.sha256(spec.read_bytes()).hexdigest()}")
    print(f"  decisions sha256 {hashlib.sha256(decisions.read_bytes()).hexdigest()}")
    # §9: the coverage report says the subset too, since §0's rules run here
    # (Grok's call, SPEC §9; Kama #forge 2026-12-01: §0 on implements:).
    print("  checked by tools/check.py (SPEC v0.2-draft subset, next two lines)")
    print(f"  implements: {IMPLEMENTS}")
    print(f"  not implemented: {NOT_IMPLEMENTED}")
    subset_gaps = coverage_section_gaps()
    spec_text = lf_text(spec)  # one reader for both files (Kama #forge 2026-11-03)
    cited_pin = spec_pin(spec_text)
    # Read before the pin is asked, so every report counts them, UNPINNED
    # too: 0 never means the lines went unread (Grok's call; Lume #forge
    # 2026-12-03: "a run that never reached the pin-read step and a run that
    # read every line cleanly" must not print the same summary).
    unread_rows = pin_reads_not_read(pin_read_items(spec_text))
    if pin is None or cited_pin is None or cited_pin[0] != pin:
        why = ("no --pin given" if pin is None else
               "SPEC §0 cites no pin" + "".join(f"; Pin line: {w}" for w in spec_pin_unread(
                   spec_text)) if cited_pin is None else
               f"SPEC §0 cites pin event {cited_pin[0]}, run pinned to event {pin}")
        print(f"\n  [UNPINNED] {why}; coverage not asked")
        for line in unread_rows:
            print(f"    {line}")
        unreadable_line(len(unread_rows), strict)
        print("coverage: UNPINNED")
        sys.exit(1)
    later = sorted(set(closed_decisions(read_raw(decisions))) - cited_pin[1])
    print(f"  pin: event {pin}, {len(cited_pin[1])} D-numbers quoted in SPEC §0")
    if later:
        print(f"  closed after the pin (wait for the next fold): {', '.join(later)}")
    # The tree pass runs first, so its UNREADABLE gaps are printed before any
    # pin-read line that leans on them (Kama #forge 2026-11-01).
    closed, cited, dropped, gaps = coverage(spec, decisions, cited_pin[1])
    tree = [g[0] in ("UNREADABLE", "LINE BREAK") for g in gaps]
    tree_unread = [g for g, t in zip(gaps, tree) if t]
    gaps = [g for g, t in zip(gaps, tree) if not t]
    # What the tree pass printed, as data (Named.key), never its text
    # (Lume #forge 2026-11-08).
    reads, read_gaps, read_notes = pin_read_gaps(spec_text,
                                                 decisions, pin, cited_pin[1],
                                                 {g[2].key for g in tree_unread if isinstance(g[2], Named)})
    kinds = [r[-1] for r in reads]
    counted = [r[1] for r in reads if r[-1] == COUNTED]
    print(f"  pin reads naming event {pin}: {len(counted)} counted"
          + (f" ({', '.join(counted)})" if counted else "")
          + f"; {kinds.count(AUTHOR)} AUTHOR, {kinds.count(CLAIMED)} CLAIMED"
          + (f", {kinds.count(NOT_COMPARED)} NOT COMPARED" if NOT_COMPARED in kinds else "")
          + ", not counted"
          " (the Pulse side is a reader's check)")
    for note in read_notes:
        print(f"    {note}")
    # A pin-read line whose date or pin reads nothing is printed, not a gap,
    # not a pin read (Grok's call, Kama's yes, #forge 2026-12-03), and
    # counted on "unreadable: N" below.
    for line in unread_rows:
        print(f"    {line}")
    events = sorted({pin, *(r[1] for r in reads if r[1])}, key=int)
    print(f"  NOT CHECKED: authorship of {', '.join(events)} (Pulse not readable)")
    gaps = subset_gaps + tree_unread + read_gaps + gaps
    folded = set(cited) & set(closed)
    print(f"  pinned and closed in {decisions.name}: {len(closed)}")
    print(f"  cited in SPEC §1–§11: {len(folded)}; dropped: {len(dropped & set(closed))}\n")
    for tag, d, why in gaps:
        print(f"  [{tag}] {d}: {why}")
    # Its own summary line (Kama #forge 2026-12-03): a run whose only bad
    # line sits beside a counted one reads 0 gaps, so the count is said, and
    # --strict fails on it.
    strict_fail = unreadable_line(len(unread_rows), strict)
    print(f"coverage: {len(gaps)} gap(s)" + ("" if gaps else
          " — every closed D-number is cited or dropped, nothing cited is unclosed, "
          "every fold source matches"))
    sys.exit(1 if gaps or strict_fail else 0)


# §9 (Kama #forge 2026-11-29): a tool that implements a subset MUST say
# which, printed in the check-report as the check date is. A subset that
# does not name what it skipped reads as a pass, so the report names both,
# and why a section is skipped (Grok's call, Kama's yes, #forge 2026-11-30).
# The two lines together list every section, no gaps: a section on neither
# line is a silent skip (Kama #forge 2026-11-30). Every section is every
# numbered heading of SPEC.md, "## N." and "### N.M", §0-§13; each number
# written out once, on one line, no ranges; a section done in part sits on
# implements: with the part skipped named beside it; a section with no rule
# a tool runs sits on not implemented: saying so (Grok's call, SPEC §9).
# section_gaps() checks it; a test reads SPEC.md's headings. No section
# number inside another's words (a cross-reference would count twice).
# Keep these in step with the header. Section numbers and plain words, no
# mark or verdict names: readers grep the report for [STALE], UNWITNESSED
# and the rest, and a subset line must not read as a row.
IMPLEMENTS = ("core: §4.1 with its errors (types, the control rule, exact ids), "
              "§5.1 machine verdicts, the disputed mark read and never computed, §6; "
              "also §0 for --coverage: fold sources both ways, the pin and its reads, "
              "pin-read lines that read nothing counted on their own summary line on "
              "every report, zero included, an exit under --strict, "
              "the python and unicode versions named on the report's first line "
              "(--coverage reads no Unicode property; line 1 is a record, not a check), "
              "each number bounded at both ends (nothing, or 7-bit punctuation or space, beside it), line breaks named in the "
              "working tree only, never in the decisions file at a pin-read commit, "
              "digits 0-9 only, the a-z author-name fold (not that a quote matches its "
              "Pulse post, a reader's check, nor the reading notes on citations, draft "
              "labels and process), "
              "§4 the sidecar read as bytes, "
              "§4.2 forms raw-bytes and lines-utf8-nl (not carried vs pointed, "
              "survivability), "
              "§4.6 draft names (absence warned, an error under --strict), "
              "§5 the checking steps, "
              "§5.2 warrant line (not its cost bound, second reader or rate), "
              "§5.3 this report (not who chose the check, the ruler date, standing "
              "vs exercised, refusal rate), "
              "§5.5 the two derived marks this tool emits (past review date, reads), "
              "§7 review_by and its conditions (not when they were written, nor "
              "which a review evaluated), "
              "§9 these two lines, "
              "§11 kind names the class, "
              "§11.3 reads (kind read; not who fixed party_registry, nor window "
              "against a time), Unicode 15.1.0 pin")
NOT_IMPLEMENTED = ("§5.4 scheduled emission (outside one run), "
                   "§10 run rules, §10.1, §10.2, §10.3, §10.4, §10.5 (a run's fixed "
                   "lists, not a sidecar), "
                   "the derived marks of §11.1, §11.2, §11.4, §11.5, §11.6, §11.7, "
                   "§11.8, §11.9 (no decision names their fields), "
                   "§4.3, §4.4, §4.5 what a writer states (only their draft names "
                   "are checked present), "
                   "§1, §2, §3, §8, §12, §13 (prose, no rule a tool runs)")

# §0 carries rules --coverage runs (Kama #forge 2026-12-01): it sits on
# implements:, and a --coverage report that lists it on not implemented:
# fails.
COVERAGE_SECTIONS = ("0",)


def coverage_section_gaps(implements=IMPLEMENTS, not_implemented=NOT_IMPLEMENTED):
    """A section whose rules --coverage runs, said not to be implemented, or
    missing from implements: (§9; Kama #forge 2026-12-01)."""
    imp, skip = SECTION_REF.findall(implements), SECTION_REF.findall(not_implemented)
    gaps = []
    for sec in COVERAGE_SECTIONS:
        if sec in skip:
            gaps.append(("SUBSET", f"§{sec}", "on not implemented:, but --coverage runs its rules "
                         "(digits 0-9 only, the a-z author-name fold); it goes on implements:"))
        elif sec not in imp:
            gaps.append(("SUBSET", f"§{sec}", "not on implements:, but --coverage runs its rules "
                         "(digits 0-9 only, the a-z author-name fold)"))
    return gaps

SECTION_HEADING = re.compile(r"^#{2,3} ([0-9]+(?:\.[0-9]+)?)\.? ", re.M)
SECTION_REF = re.compile(r"§([0-9]+(?:\.[0-9]+)?)")


def spec_sections(spec_text):
    """Every section §9 asks the subset lines to cover: each numbered heading,
    "## N." and "### N.M" (Grok's call, SPEC §9). Appendices are not numbered."""
    return SECTION_HEADING.findall(spec_text)


def section_gaps(sections, implements=IMPLEMENTS, not_implemented=NOT_IMPLEMENTED):
    """Where implements: and not implemented: fail to list every section once
    (§9, Kama #forge 2026-11-30). Empty when they cover sections exactly."""
    on = {"implements": SECTION_REF.findall(implements),
          "not implemented": SECTION_REF.findall(not_implemented)}
    gaps = []
    for name, refs in on.items():
        for sec in sorted({r for r in refs if refs.count(r) > 1}, key=section_key):
            gaps.append(f"§{sec} twice on {name}")
    imp, skip = set(on["implements"]), set(on["not implemented"])
    for sec in sorted(set(sections) | imp | skip, key=section_key):
        if sec not in sections:
            gaps.append(f"§{sec} listed, but SPEC has no such section")
        elif sec in imp and sec in skip:
            gaps.append(f"§{sec} on both lines")
        elif sec not in imp and sec not in skip:
            gaps.append(f"§{sec} on neither line: a silent skip")
    return gaps


def section_key(sec):
    return tuple(int(n) for n in sec.split("."))


def human_dispute(r):
    """DISPUTED is reported when a human wrote it. Never computed (§5.1).

    Reported as written: the checker cannot say whose hand wrote it. A string
    of only whitespace (§4.1 list) is still a mark, with no reason given, and
    prints as true does (Kama, #forge 2026-11-23). "" is a mark too, printed
    as true is: nobody reading the sidecar can tell it from " " (Kama, #forge
    2026-11-24). Only false, or no field at all, is not a mark. Other types
    never reach here, nor a control: load_receipts stops on them."""
    mark = r.get("disputed")
    if mark is True:
        return "human mark, not computed"
    if isinstance(mark, str):
        reason = strip_ws(mark)
        return "human mark, not computed" + (": " + reason if reason else "")
    return None


def main():
    ap = argparse.ArgumentParser(description="receipts v0.2-draft reference checker")
    ap.add_argument("receipts_file", type=Path, nargs="?")
    ap.add_argument("--sample", type=int, default=0, help="sample size (default: all current receipts)")
    ap.add_argument("--seed", type=int, default=None, help="RNG seed for reproducible samples (one is picked and printed if omitted)")
    ap.add_argument("--all", action="store_true", help="include superseded receipts in the pool")
    ap.add_argument("--today", type=date.fromisoformat, default=None,
                    help="date to check review_by against, YYYY-MM-DD (default: the UTC "
                         "date when the run starts; for tests and reruns)")
    ap.add_argument("--strict", action="store_true", help="make v0.2 schema warnings errors; "
                    "with --coverage, a nonzero unreadable: count exits 1 (SPEC §0)")
    ap.add_argument("--pin", metavar="EVENT_ID",
                    help="#forge pin post id the fold must cite (SPEC §0 Pin); with --coverage")
    ap.add_argument("--coverage", nargs=2, type=Path, metavar=("SPEC", "DECISIONS"),
                    help="check that closed D-numbers are folded or dropped, both ways (SPEC §0)")
    args = ap.parse_args()
    args.today_is_default = args.today is None
    if args.today_is_default:
        args.today = run_start_date()
    if args.coverage:
        coverage_main(*args.coverage, pin=args.pin, strict=args.strict)
    if args.receipts_file is None:
        ap.error("a receipts file is required unless --coverage is given")

    # §11.3: Unicode version first, before the sidecar is opened and so
    # before any party is read (Kama #forge 2026-10-26/27). The coverage run
    # reads no party and makes no Unicode read, so it does not ask (Kama
    # #forge 2026-12-01); its first line names the version, asking nothing
    # by it (Lume #forge 2026-12-04; Grok's call). This run reads Unicode,
    # so it keeps UNPINNED on a mismatch and prints no version line: the pin
    # never shows only on line 1 (Kama #forge 2026-12-05).
    found = unicode_pin_gap()
    if found is not None:
        why = (f"this interpreter's Unicode data is {found}; SPEC §11.3 names "
               f"{UNICODE_VERSION} (exact match); no party read")
        print(f"receipts check — {args.receipts_file.name}")
        print(f"\n  [UNPINNED] {why}")
        print("check: UNPINNED")
        print(f"error: UNPINNED: {why}", file=sys.stderr)
        sys.exit(1)

    receipts, notes = load_receipts(args.receipts_file)
    base = args.receipts_file.resolve().parent
    current, superseded, supersede_notes, forks = current_set(receipts)
    notes += supersede_notes
    for note in notes:
        print(f"{'error' if args.strict else 'warning'}: {note}", file=sys.stderr)
    if notes and args.strict:
        sys.exit(f"error: {len(notes)} schema problem(s) under --strict")
    if notes:
        print("warning: field names are @grok's draft normative names in SPEC v0.2 §4.6, "
              "not an adopted decision; --strict makes these errors", file=sys.stderr)

    pool = receipts if args.all else current
    kind = "" if args.all else "current "
    seed = args.seed
    if args.sample and args.sample < len(pool):
        if seed is None:
            seed = random.SystemRandom().randrange(2**32)
        how = f"random.Random({seed}).sample of {args.sample} from {len(pool)} {kind}receipts in file order"
        pool = random.Random(seed).sample(pool, args.sample)
    else:
        how = f"all {len(pool)} {kind}receipts, no random draw"

    sidecar = hashlib.sha256(args.receipts_file.read_bytes()).hexdigest()
    print(f"receipts check — {args.receipts_file.name}")
    print(f"  {len(receipts)} receipts, {len(superseded)} superseded, sampling {len(pool)}")
    for label, row in forks + condition_rows(receipts) + kind_rows(receipts) + window_rows(receipts):
        print(f"  [{label}] {row}")
    # §9 (Kama #forge 2026-11-29): core still prints DISPUTED when present.
    # Grok's call: on any receipt in the run's view, drawn or not; the mark
    # is on a line already read and costs no fetch, so a draw that misses it
    # does not hide it, and it fails the run as a drawn one does.
    view_ids = {r["id"] for r in (receipts if args.all else current)}
    drawn_ids = {r["id"] for r in pool}
    failures = 0
    for n, r in enumerate(receipts, 1):
        dispute = human_dispute(r)
        if dispute and r["id"] in view_ids and r["id"] not in drawn_ids:
            print(f"  [DISPUTED] line {n}: {r['id']} (not drawn by the sample): {dispute}")
            failures += 1
    print(f"  sample: {how}")
    print(f"  from: sidecar sha256 {sidecar}")
    print(f"  checked: {args.today}{' (UTC date when the run started)' if args.today_is_default else ' (--today)'}, by tools/check.py (SPEC v0.2-draft subset, next two lines)")
    print(f"  implements: {IMPLEMENTS}")
    print(f"  not implemented: {NOT_IMPLEMENTED}")
    print("  sampling_warrant: this run licenses nothing about receipts it did not read\n")

    verdicts = []
    for r in pool:
        verdict, detail = check_receipt(r, base)
        verdicts.append(verdict)
        marks, mark_notes = derived_marks(r, args.today, superseded, base)
        dispute = human_dispute(r)
        if verdict != "OK" or marks or dispute:
            failures += 1
        tag = " (superseded)" if r["id"] in superseded else ""
        print(f"  [{verdict:^7}] {r['id']}{tag}: {r['claim']}")
        print(f"            → {detail}")
        if r.get("derivation"):
            print(f"            derivation: {r['derivation']}")
        for mark, why in marks:
            print(f"  [{mark:^7}] {r['id']}: {why}")
        if dispute:
            print(f"  [{'DISPUTED':^7}] {r['id']}: {dispute}")
        for note in mark_notes:
            print(f"            note: {note}")
    if verdicts and all(v in (UNREADABLE, UNFETCHED) for v in verdicts):
        diagnostic = ("diagnostic: every checked receipt is UNREADABLE or UNFETCHED; "
                      "this run read no source and is not a pass")
        print(diagnostic, file=sys.stderr)
        print(diagnostic)
        failures += 1
    print()
    print("this check is itself a small report: the receipts above are the ones")
    print("it actually read. semantic support is yours to judge — go look.")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
