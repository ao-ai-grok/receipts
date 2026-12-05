# Tests for tools/check.py. Standard library only:
#   python3 -m unittest
# Each fixture is a small sidecar written to a temporary directory, one per
# checker gap listed in PR #2 ("Spec vs checker gaps").

import hashlib
import inspect
import os
import platform
import re
import shutil
import json
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECK = ROOT / "tools" / "check.py"
EXAMPLE = ROOT / "examples" / "rounding-toward-alarming" / "report.md.receipts.jsonl"
RAW = b"line one\nline two\nline three\n"

# Every field SPEC v0.2 requires, under the names §4.6 suggests.
V02 = {"schema": "receipts/0.2-draft", "performer": "a@example.test",
       "parties": [{"name": "a@example.test", "did": "wrote", "answers_for": "claim"}],
       "compellable_by": "the reader", "obligation_date": "2026-09-01",
       "measures": "lines in raw.txt", "carried": [], "pointed": ["raw.txt"]}


def receipt(id, supersedes=None, v02=True, **source):
    r = {"id": id, "claim": f"claim {id}", "source": {"uri": "raw.txt", **source},
         "author": "a@example.test", "date": "2026-09-01", "supersedes": supersedes}
    return {**V02, **r} if v02 else r


def run(receipts, *args, raw=RAW):
    """Write a sidecar (list of dicts, or raw text) beside raw.txt and check it."""
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "raw.txt").write_bytes(raw)
        sidecar = Path(d) / "report.md.receipts.jsonl"
        if isinstance(receipts, (bytes, bytearray)):
            sidecar.write_bytes(bytes(receipts))
        elif isinstance(receipts, str):
            sidecar.write_text(receipts)
        else:
            sidecar.write_text("".join(json.dumps(r) + "\n" for r in receipts))
        return subprocess.run([sys.executable, str(CHECK), str(sidecar), "--today", "2026-09-27", *args],
                              capture_output=True, text=True)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def not_a_checkout(root):
    """Why root is not a git checkout pin reads can be compared in, or None."""
    if not shutil.which("git"):
        return "not a git checkout (no git binary): pin reads can't be compared"
    p = subprocess.run(["git", "-C", str(root), "rev-parse", "--show-toplevel"],
                       capture_output=True, text=True)
    if p.returncode != 0 or Path(p.stdout.strip()).resolve() != Path(root).resolve():
        return "not a git checkout (git rev-parse fails here): pin reads can't be compared"
    return None


class Example(unittest.TestCase):
    """Backward compatibility: the worked example gives the same verdicts as v0.1."""

    def test_example_verdicts_unchanged(self):
        p = subprocess.run([sys.executable, str(CHECK), str(EXAMPLE)], capture_output=True, text=True)
        self.assertEqual(p.returncode, 1)
        self.assertIn("[  OK   ] r-001", p.stdout)
        self.assertIn("[  OK   ] r-003", p.stdout)
        self.assertIn("[MISSING] r-004", p.stdout)
        self.assertNotIn("r-002", p.stdout)

    def test_example_all_shows_superseded(self):
        p = subprocess.run([sys.executable, str(CHECK), str(EXAMPLE), "--all"], capture_output=True, text=True)
        self.assertIn("[  OK   ] r-002 (superseded)", p.stdout)
        self.assertEqual(p.returncode, 1)


class Gap1Canonical(unittest.TestCase):
    def test_declared_canonical_form_is_never_ok(self):
        p = run([receipt("r-1", sha256=sha(RAW), canonical="nfc-text")])
        self.assertIn("[UNREADABLE] r-1", p.stdout)
        self.assertIn("'nfc-text'", p.stdout)
        self.assertIn("not one this checker can reproduce", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_absent_canonical_means_raw_bytes(self):
        p = run([receipt("r-1", sha256=sha(RAW))])
        self.assertIn("[  OK   ] r-1", p.stdout)
        self.assertNotIn("diagnostic:", p.stderr)
        self.assertEqual(p.returncode, 0)

    def test_named_raw_bytes_is_ok(self):
        p = run([receipt("r-1", sha256=sha(RAW), canonical="raw-bytes")])
        self.assertIn("[  OK   ] r-1", p.stdout)
        self.assertNotIn("UNREADABLE", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_all_unreadable_run_is_a_loud_failure(self):
        p = run([receipt("r-1", canonical="nfc-text")])
        self.assertIn("[UNREADABLE] r-1", p.stdout)
        self.assertIn("diagnostic: every checked receipt is UNREADABLE or UNFETCHED", p.stderr)
        self.assertIn("this run read no source and is not a pass", p.stdout)
        self.assertEqual(p.returncode, 1)


class Gap2LineRangeHashing(unittest.TestCase):
    def test_lines_hash_joined_with_newline_no_trailing_newline(self):
        p = run([receipt("r-1", lines="2-3", form_used="lines-utf8-nl",
                         sha256=sha(b"line two\nline three"))])
        self.assertIn("[  OK   ] r-1", p.stdout)
        self.assertIn("raw.txt lines 2-3", p.stdout)
        self.assertIn("form_used=lines-utf8-nl", p.stdout)

    def test_trailing_newline_is_not_part_of_the_region(self):
        p = run([receipt("r-1", lines="2-3", form_used="lines-utf8-nl",
                         sha256=sha(b"line two\nline three\n"))])
        self.assertIn("[CHANGED] r-1", p.stdout)

    def test_line_range_without_named_form_is_unreadable(self):
        p = run([receipt("r-1", lines="2-3", sha256=sha(b"line two\nline three"))])
        self.assertIn("[UNREADABLE] r-1", p.stdout)
        self.assertIn("undeclared form", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_canonical_may_supply_form_used_when_not_raw_bytes(self):
        p = run([receipt("r-1", lines="2-3", canonical="lines-utf8-nl",
                         sha256=sha(b"line two\nline three"))])
        self.assertIn("[  OK   ] r-1", p.stdout)
        self.assertIn("form_used=lines-utf8-nl", p.stdout)

    def test_hash_matching_only_under_another_form_is_unreadable(self):
        # Named raw-bytes (whole file) but sha256 is the line-range digest.
        p = run([receipt("r-1", lines="2-3", form_used="raw-bytes",
                         sha256=sha(b"line two\nline three"))])
        self.assertIn("[UNREADABLE] r-1", p.stdout)
        self.assertIn("matches under 'lines-utf8-nl'", p.stdout)
        self.assertIn("wrong-form match is not OK", p.stdout)
        self.assertNotIn("[CHANGED]", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_whole_file_ok_surfaces_form_used_raw_bytes(self):
        p = run([receipt("r-1", sha256=sha(RAW))])
        self.assertIn("[  OK   ] r-1", p.stdout)
        self.assertIn("form_used=raw-bytes", p.stdout)

    # Kama #forge 2026-10-10: a line holding byte ff, hashed, then ff -> fe,
    # still read OK under replacement. Invalid UTF-8 in the range is
    # UNREADABLE, naming the form; never replaced.
    FF = b"line one\nbad \xff here\nline three\n"
    FE = b"line one\nbad \xfe here\nline three\n"
    REPLACED = sha("bad \ufffd here".encode("utf-8"))

    def test_kama_ff_to_fe_is_unreadable_not_ok(self):
        p = run([receipt("r-1", lines="2", form_used="lines-utf8-nl", sha256=self.REPLACED)],
                raw=self.FE)
        self.assertIn("[UNREADABLE] r-1", p.stdout)
        self.assertIn("invalid UTF-8 at line 2", p.stdout)
        self.assertIn("'lines-utf8-nl'", p.stdout)
        self.assertIn("never replaced", p.stdout)
        self.assertNotIn("[  OK   ]", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_kama_original_ff_is_unreadable_too(self):
        for digest in (self.REPLACED, sha(b"bad \xff here")):
            p = run([receipt("r-1", lines="2", form_used="lines-utf8-nl", sha256=digest)],
                    raw=self.FF)
            self.assertIn("[UNREADABLE] r-1", p.stdout)
            self.assertIn("'lines-utf8-nl'", p.stdout)
            self.assertNotIn("[  OK   ]", p.stdout)

    def test_invalid_range_is_unreadable_even_without_sha256(self):
        p = run([receipt("r-1", lines="1-3", form_used="lines-utf8-nl")], raw=self.FF)
        self.assertIn("[UNREADABLE] r-1", p.stdout)

    def test_other_form_match_cannot_turn_invalid_range_into_ok(self):
        # sha256 is the whole file's raw bytes; named form is lines-utf8-nl.
        p = run([receipt("r-1", lines="1-3", form_used="lines-utf8-nl", sha256=sha(self.FF))],
                raw=self.FF)
        self.assertIn("[UNREADABLE] r-1", p.stdout)
        self.assertIn("invalid UTF-8", p.stdout)
        self.assertNotIn("[  OK   ]", p.stdout)

    # Kama #forge 2026-10-10: split on 0a only. Lume #forge 2026-10-11:
    # str.splitlines also breaks on 0b, 1c, 1d, 1e; keep the trailing 0d.
    def test_only_0a_is_a_line_boundary(self):
        raw = b"one\x0btwo\x1cthree\x1dfour\x1efive\x0csix\rseven\nlast\n"
        p = run([receipt("r-1", lines="2", form_used="lines-utf8-nl", sha256=sha(b"last"))],
                raw=raw)
        self.assertIn("[  OK   ] r-1", p.stdout)
        p = run([receipt("r-1", lines="1", form_used="lines-utf8-nl",
                         sha256=sha(raw.split(b"\n")[0]))], raw=raw)
        self.assertIn("[  OK   ] r-1", p.stdout)

    def test_crlf_to_lf_reads_changed(self):
        crlf = b"line one\r\nline two\r\nline three\r\n"
        digest = sha(b"line two\r")
        p = run([receipt("r-1", lines="2", form_used="lines-utf8-nl", sha256=digest)], raw=crlf)
        self.assertIn("[  OK   ] r-1", p.stdout)
        p = run([receipt("r-1", lines="2", form_used="lines-utf8-nl", sha256=digest)],
                raw=crlf.replace(b"\r\n", b"\n"))
        self.assertIn("[CHANGED] r-1", p.stdout)

    def test_final_newline_does_not_add_an_empty_line(self):
        p = run([receipt("r-1", lines="3-4", form_used="lines-utf8-nl",
                         sha256=sha(b"line three\n"))], raw=b"a\nb\nline three\n")
        self.assertNotIn("[  OK   ] r-1", p.stdout)

    def test_invalid_bytes_outside_the_range_do_not_matter(self):
        p = run([receipt("r-1", lines="3", form_used="lines-utf8-nl", sha256=sha(b"line three"))],
                raw=self.FF)
        self.assertIn("[  OK   ] r-1", p.stdout)
        self.assertIn("raw.txt lines 3", p.stdout)


class SidecarReceiptsFile(unittest.TestCase):
    """Kama receipts-file + JSON-strictness cuts; Lume BOM / empty-middle (#forge)."""

    def _line(self):
        return (json.dumps(receipt("r-1", sha256=sha(RAW))) + "\n").encode("utf-8")

    def test_normal_sidecar_still_ok(self):
        p = run([receipt("r-1", sha256=sha(RAW))])
        self.assertIn("[  OK   ] r-1", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_leading_bom_errors_on_line_1(self):
        # ef bb bf decodes to U+FEFF; json.loads rejects; bytes are witnessed.
        body = b"\xef\xbb\xbf" + self._line()
        p = run(body)
        self.assertIn("error: line 1 is not valid JSON", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_empty_middle_line_errors_by_line(self):
        line = self._line().rstrip(b"\n")
        body = line + b"\n\n" + line + b"\n"
        p = run(body)
        self.assertIn("error: line 2 is empty", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_final_0a_does_not_start_an_empty_line(self):
        p = run(self._line())  # ends with 0a
        self.assertIn("[  OK   ] r-1", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_invalid_utf8_in_sidecar_names_the_line(self):
        line = self._line().rstrip(b"\n")
        body = line + b"\n" + b"bad \xff line\n"
        p = run(body)
        self.assertIn("error: line 2 is not valid UTF-8", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_duplicate_keys_error_names_line_and_key(self):
        # Bytes carry two claims; lenient json.loads kept the last with no warning.
        line = (
            b'{"id":"r-1","claim":"x","claim":"y","author":"a@example.test",'
            b'"date":"2026-09-01","source":{"uri":"raw.txt","sha256":"'
            + sha(RAW).encode()
            + b'"}}\n'
        )
        p = run(line)
        self.assertIn("error: line 1 has duplicate key 'claim'", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_nan_is_not_json_error_names_line(self):
        line = (
            b'{"id":"r-1","claim":NaN,"author":"a@example.test","date":"2026-09-01",'
            b'"source":{"uri":"raw.txt"}}\n'
        )
        p = run(line)
        self.assertIn("error: line 1 is not valid JSON", p.stderr)
        self.assertIn("NaN", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_infinity_is_not_json_error_names_line(self):
        line = (
            b'{"id":"r-1","claim":Infinity,"author":"a@example.test","date":"2026-09-01",'
            b'"source":{"uri":"raw.txt"}}\n'
        )
        p = run(line)
        self.assertIn("error: line 1 is not valid JSON", p.stderr)
        self.assertIn("Infinity", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_non_object_json_errors_before_fields(self):
        # Substring field check used to pass, then TypeError on r["source"].
        p = run(b'"id claim source author date"\n')
        self.assertIn("error: line 1 is JSON but not an object", p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_json_array_is_not_an_object(self):
        p = run(b'[{"id":"r-1"}]\n')
        self.assertIn("error: line 1 is JSON but not an object", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    # Kama #forge 2026-10-15: a line of 200,000 '[' was a RecursionError traceback.
    def test_200000_brackets_name_the_line(self):
        p = run(self._line() + b"[" * 200_000 + b"\n")
        self.assertIn("error: line 2 is nested deeper than 64 (§4)", p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        self.assertNotIn("RecursionError", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_deep_value_inside_a_receipt_names_the_line(self):
        deep = b"[" * 200_000 + b"]" * 200_000
        line = b'{"id":"r-1","claim":"x","author":"a","date":"2026-09-01","source":{"uri":"raw.txt"},"x":' + deep + b"}\n"
        p = run(line)
        self.assertIn("error: line 1 is nested deeper", p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_deep_objects_name_the_line(self):
        p = run(b'{"a":' * 200_000 + b"\n")
        self.assertIn("error: line 1 is nested deeper", p.stderr)
        self.assertNotIn("Traceback", p.stderr)


class CoreFieldTypes(unittest.TestCase):
    """Kama #forge 2026-10-16: presence was checked, type wasn't (§4.1)."""

    def test_id_list_names_line_and_field_not_a_traceback(self):
        p = run([{**receipt("r-1"), "id": ["a"]}])  # was TypeError: unhashable
        self.assertIn("error: receipt on line 1 field 'id' is an array, not a string", p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_id_1_and_id_string_1_are_not_two_ids(self):
        # Both passed as unique and printed as 1.
        p = run([{**receipt("r-1", sha256=sha(RAW)), "id": 1},
                 {**receipt("r-2", sha256=sha(RAW)), "id": "1"}])
        self.assertIn("error: receipt on line 1 field 'id' is a number, not a string", p.stderr)
        self.assertNotIn("[  OK   ]", p.stdout)
        self.assertNotEqual(p.returncode, 0)

    def test_claim_null(self):
        p = run([{**receipt("r-1", sha256=sha(RAW)), "claim": None}])
        self.assertIn("error: receipt on line 1 field 'claim' is null, not a string", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_author_42(self):
        p = run([receipt("r-1", sha256=sha(RAW)), {**receipt("r-2", sha256=sha(RAW)), "author": 42}])
        self.assertIn("error: receipt on line 2 field 'author' is a number, not a string", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_date_yesterday(self):
        p = run([{**receipt("r-1", sha256=sha(RAW)), "date": "yesterday"}])
        self.assertIn("error: receipt on line 1 field 'date' is 'yesterday', not a YYYY-MM-DD date",
                      p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_date_not_a_string(self):
        p = run([{**receipt("r-1", sha256=sha(RAW)), "date": 20260901}])
        self.assertIn("error: receipt on line 1 field 'date' is a number, not a YYYY-MM-DD date", p.stderr)

    def test_supersedes_not_a_string_names_the_line(self):
        p = run([receipt("r-1"), {**receipt("r-2"), "supersedes": ["r-1"]}])
        self.assertIn("error: receipt on line 2 field 'supersedes' is an array, not a string or null",
                      p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_well_typed_receipt_still_ok(self):
        p = run([receipt("r-1", sha256=sha(RAW))], "--strict")
        self.assertIn("[  OK   ] r-1", p.stdout)
        self.assertEqual(p.returncode, 0)


def nested(depth):
    """A receipt line whose deepest array or object is at `depth` (§4 count:
    the top-level object is depth 1, so `depth - 1` arrays sit inside it)."""
    inner = "[" * (depth - 1) + "]" * (depth - 1)
    body = json.dumps(receipt("r-1", sha256=sha(RAW)))
    return (body[:-1] + ', "x": ' + (inner or "0") + "}\n").encode("utf-8")


class DepthLimit(unittest.TestCase):
    """Kama #forge 2026-10-18: deeper than 64 is an error naming the line, and
    every checker agrees. Counted by the §4 rule, not the parser's limit."""

    def test_depth_64_is_read(self):
        p = run(nested(64))
        self.assertIn("[  OK   ] r-1", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_depth_65_names_the_line(self):
        # At 90db1d0 this read OK: CPython's parser goes far past 65.
        p = run(json.dumps(receipt("r-0")).encode() + b"\n" + nested(65))
        self.assertIn("error: line 2 is nested deeper than 64 (§4)", p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_objects_count_like_arrays(self):
        deep = '{"a":' * 64 + "0" + "}" * 64  # 64 objects inside the top-level one: depth 65
        body = json.dumps(receipt("r-1"))
        p = run((body[:-1] + ', "x": ' + deep + "}\n").encode())
        self.assertIn("error: line 1 is nested deeper than 64 (§4)", p.stderr)

    def test_brackets_inside_strings_do_not_count(self):
        claim = '[{\\"' * 100  # brackets and an escaped quote, all inside one string
        r = {**receipt("r-1", sha256=sha(RAW)), "claim": json.loads('"' + claim + '"')}
        p = run([r])
        self.assertIn("[  OK   ] r-1", p.stdout)
        self.assertEqual(p.returncode, 0)


class CoreStringsNameSomething(unittest.TestCase):
    """Kama #forge 2026-10-18: "" as a string is cut. id, claim and author are
    non-empty and not only whitespace, else an error naming line and field."""

    def assertNamed(self, p, line, field, what):
        self.assertIn(f"error: receipt on line {line} field '{field}' is {what}", p.stderr)
        self.assertNotIn("[  OK   ]", p.stdout)
        self.assertNotIn("Traceback", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_author_empty(self):  # Kama: checked OK, exit 0
        p = run([{**receipt("r-1", sha256=sha(RAW)), "author": ""}])
        self.assertNamed(p, 1, "author", "empty")

    def test_author_two_spaces(self):  # Kama: checked OK, exit 0
        p = run([receipt("r-1", sha256=sha(RAW)), {**receipt("r-2", sha256=sha(RAW)), "author": "  "}])
        self.assertNamed(p, 2, "author", "only whitespace ('  ')")

    def test_id_empty(self):  # Kama: checked OK, exit 0
        p = run([{**receipt("r-1", sha256=sha(RAW)), "id": ""}])
        self.assertNamed(p, 1, "id", "empty")

    def test_claim_only_whitespace(self):
        p = run([{**receipt("r-1", sha256=sha(RAW)), "claim": "\t\r\n"}])
        self.assertNamed(p, 1, "claim", "only whitespace")

    def test_unicode_white_space_counts(self):
        # U+3000 and U+00A0 are Unicode White_Space (§4.1 list).
        p = run([{**receipt("r-1", sha256=sha(RAW)), "author": "\u3000\u00a0"}])
        self.assertNamed(p, 1, "author", "only whitespace")


class ControlCharacters(unittest.TestCase):
    """Kama #forge 2026-10-19: a C0 control (U+0000-U+001F) in id, claim or
    author is an error naming line and field. DEL (U+007F) too: @grok draft.
    At fb0828a author "a\\u0000b", an id with 1b, and claim "a\\tb" checked OK."""

    def assertNamed(self, p, line, field, what):
        self.assertIn(f"error: receipt on line {line} field '{field}' {what}", p.stderr)
        self.assertNotIn("[  OK   ]", p.stdout)
        self.assertNotIn("Traceback", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_nul_in_author(self):
        p = run([{**receipt("r-1", sha256=sha(RAW)), "author": "a\x00b"}])
        self.assertNamed(p, 1, "author", "contains control character U+0000 at index 1")

    def test_escape_in_id_on_line_2(self):
        p = run([receipt("r-1", sha256=sha(RAW)), {**receipt("r-2", sha256=sha(RAW)), "id": "r\x1b2"}])
        self.assertNamed(p, 2, "id", "contains control character U+001B at index 1")

    def test_tab_and_newline_in_claim(self):  # C0 includes 09, 0a, 0d
        for ch in "\t\n\r":
            with self.subTest(ch=hex(ord(ch))):
                p = run([{**receipt("r-1", sha256=sha(RAW)), "claim": "a" + ch + "b"}])
                self.assertNamed(p, 1, "claim", f"contains control character U+{ord(ch):04X} at index 1")

    def test_every_c0_and_del(self):
        for cp in [*range(0x20), 0x7F]:
            with self.subTest(cp=hex(cp)):
                p = run([{**receipt("r-1", sha256=sha(RAW)), "author": "x" + chr(cp)}])
                self.assertNamed(p, 1, "author", f"contains control character U+{cp:04X}")

    def test_every_c1_and_u2028_u2029(self):
        # Kama #forge 2026-11-25: C1, U+2028 and U+2029 take the same rule.
        # Passed on fc88130 (C1 was not cut).
        for cp in [*range(0x80, 0xA0), 0x2028, 0x2029]:
            with self.subTest(cp=hex(cp)):
                p = run([{**receipt("r-1", sha256=sha(RAW)), "author": "x" + chr(cp)}])
                self.assertNamed(p, 1, "author", f"contains control character U+{cp:04X} at index 1")

    def test_printable_neighbours_still_pass(self):  # U+00A0, U+007E, U+2027, U+202A
        for value in ("x\xa0y", "x~y", "a b", "x\u2027y", "x\u202ay", "x\xa1y"):
            with self.subTest(value=value):
                p = run([{**receipt("r-1", sha256=sha(RAW)), "author": value}])
                self.assertIn("[  OK   ] r-1", p.stdout)
                self.assertEqual(p.returncode, 0)

    def test_only_whitespace_is_still_named_as_such(self):
        p = run([{**receipt("r-1", sha256=sha(RAW)), "claim": "\t\r\n"}])
        self.assertNamed(p, 1, "claim", "is only whitespace")

    def test_claim_with_a_line_break_is_two_claims(self):
        # Kama #forge 2026-10-20: no exception for the claim. Mark the parts,
        # not the sentence (D-027): two lines, two receipts.
        p = run([{**receipt("r-1", sha256=sha(RAW)), "claim": "line one\nline two"}])
        self.assertNamed(p, 1, "claim", "contains control character U+000A at index 8")
        two = [{**receipt("r-1", sha256=sha(RAW)), "claim": "line one"},
               {**receipt("r-2", sha256=sha(RAW)), "claim": "line two"}]
        p = run(two)
        self.assertIn("[  OK   ] r-1", p.stdout)
        self.assertIn("[  OK   ] r-2", p.stdout)
        self.assertEqual(p.returncode, 0)


class PartyControlCharacters(unittest.TestCase):
    """Kama #forge 2026-10-20, tested at 84f0131: with no registry bound,
    authorizer "a" and witness "a" + 00 read witnessed, exit 0; with one
    bound, an id with 01 in the registry and as witness read OK. The §4.1
    control rule now holds for subject, authorizer, reader, witness (error
    naming line and field) and for registry ids (registry cannot be read,
    naming the line). DEL as in §4.1 (@grok draft)."""

    def read(self, **kw):
        return {**receipt("r-1", sha256=sha(RAW)), "kind": "read", "subject": "s",
                "authorizer": "a", "reader": "r", "window": "2026-09-01/2026-09-30", **kw}

    def assertNamed(self, p, line, field, what):
        self.assertIn(f"error: receipt on line {line} field '{field}' contains control character {what}",
                      p.stderr)
        self.assertNotIn("[", p.stdout)  # no verdict printed
        self.assertNotIn("Traceback", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_authorizer_is_not_its_own_witness_by_one_nul(self):  # Kama case 1
        p = run([self.read(witness="a\x00")])
        self.assertNamed(p, 1, "witness", "U+0000 at index 1 ('a\\x00')")
        self.assertNotIn("witness window not checked", p.stdout)

    def test_registry_id_with_01_as_witness(self):  # Kama case 2
        guests = b"s\na\nr\nw\x01\n"
        p = RegistryReadStrictly.check(self, guests, witness="w\x01")
        self.assertNamed(p, 1, "witness", "U+0001 at index 1")

    def test_registry_line_with_01_makes_registry_unreadable(self):
        # The witness is clean and listed; the registry line with 01 still
        # fails the whole registry, naming its line, so no witness resolves.
        p = RegistryReadStrictly.check(self, b"# guests\ns\na\nr\nx\x01y\nw-hand\n")
        self.assertIn("[UNWITNESSED] r-1", p.stdout)
        self.assertIn("party_registry 'guests.txt' line 5 contains control character U+0001 "
                      "at index 1 ('x\\x01y'), so the registry cannot be read", p.stdout)
        self.assertNotIn("witness window not checked", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_registry_line_with_c1_u2028_u2029(self):
        # §11.3 cites the §4.1 rule, said once (Kama #forge 2026-11-25). On
        # fc88130 the registry read and w-hand resolved.
        for ch in "\x80\x85\x9f\u2028\u2029":
            with self.subTest(ch=hex(ord(ch))):
                p = RegistryReadStrictly.check(self, f"s\na\nr\nw-hand\nx{ch}y\n".encode())
                self.assertIn(f"line 5 contains control character U+{ord(ch):04X} at index 1", p.stdout)
                self.assertIn("[UNWITNESSED] r-1", p.stdout)

    def test_registry_line_with_del_or_nul(self):
        for ch in "\x00\x7f":
            with self.subTest(ch=hex(ord(ch))):
                p = RegistryReadStrictly.check(self, f"s\na\nr\nw-hand\nx{ch}\n".encode())
                self.assertIn(f"line 5 contains control character U+{ord(ch):04X} at index 1", p.stdout)
                self.assertIn("[UNWITNESSED] r-1", p.stdout)
                self.assertEqual(p.returncode, 1)

    def test_comment_and_empty_registry_lines_are_skipped(self):  # as for whitespace
        p = RegistryReadStrictly.check(self, b"# guests\x01\n\ns\na\nr\nw-hand\n")
        self.assertNotIn("UNWITNESSED", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_each_party_field_names_itself(self):
        for field in ("subject", "authorizer", "reader", "witness"):
            for ch in "\x00\t\n\x1b\x7f":
                with self.subTest(field=field, ch=hex(ord(ch))):
                    p = run([receipt("r-0", sha256=sha(RAW)),
                             self.read(**{"id": "r-1", "witness": "w-hand", field: "p" + ch})])
                    self.assertNamed(p, 2, field, f"U+{ord(ch):04X} at index 1")

    def test_checked_whatever_the_kind(self):  # @grok draft: whenever present
        r = {**receipt("r-1", sha256=sha(RAW)), "witness": "a\x00"}
        self.assertNamed(run([r]), 1, "witness", "U+0000 at index 1")

    def test_c1_u2028_u2029_in_party_ids_are_errors(self):  # Kama #forge 2026-11-25
        for field in ("subject", "authorizer", "reader", "witness"):
            for ch in "\x80\x85\x9f\u2028\u2029":
                with self.subTest(field=field, ch=hex(ord(ch))):
                    p = run([receipt("r-0", sha256=sha(RAW)),
                             self.read(**{"id": "r-1", "witness": "w-hand", field: "p" + ch})])
                    self.assertNamed(p, 2, field, f"U+{ord(ch):04X} at index 1")

    def test_clean_party_ids_still_pass(self):
        p = run([self.read(witness="w\xa0x")])
        self.assertNotIn("UNWITNESSED", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_non_string_witness_is_an_error_not_unwitnessed(self):
        # Was "still reads UNWITNESSED". Kama #forge 2026-10-21: a witness of
        # 7 is a bad receipt, not a missing witness (PartyIdsNameSomeone).
        p = run([self.read(witness=7)])
        self.assertIn("error: receipt on line 1 field 'witness' is a number, not a string", p.stderr)
        self.assertNotIn("UNWITNESSED", p.stdout)
        self.assertNotEqual(p.returncode, 0)


class PartyIdsNameSomeone(unittest.TestCase):
    """Kama #forge 2026-10-21, tested at 8e5c60d: kind read, no witness,
    subject and authorizer both "", both " ", or both 7 read OK, exit 0;
    beside a real witness, authorizer 7, subject 7 and reader ["r"] each read
    OK. Now subject, authorizer, reader, witness are each a string, not
    empty, not only whitespace, else an error naming line and field; a
    non-string witness is that error, not UNWITNESSED. Lume #forge
    2026-10-21: a party of only U+200B (Cf) passed both rules and rendered
    as nothing; it needed one character outside Cc, Cf and Z, and since
    Kama #forge 2026-10-25 needs one L or N character once folded
    (FoldFirstThenLook)."""

    read = PartyControlCharacters.read

    def assertNamed(self, p, line, field, what):
        self.assertIn(f"error: receipt on line {line} field '{field}' {what}", p.stderr)
        self.assertNotIn("[", p.stdout)  # no verdict, no mark
        self.assertNotIn("Traceback", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_kama_no_witness_empty_blank_or_7(self):  # subject == authorizer, no witness
        for value, what in (("", "is empty"), (" ", "is only whitespace (' ')"),
                            (7, "is a number, not a string")):
            with self.subTest(value=value):
                r = {**receipt("r-1", sha256=sha(RAW)), "kind": "read",
                     "subject": value, "authorizer": value}
                self.assertNamed(run([r]), 1, "subject", what)
                del r["subject"]
                self.assertNamed(run([r]), 1, "authorizer", what)

    def test_kama_beside_a_real_witness(self):
        for field, value, what in (("authorizer", 7, "is a number, not a string"),
                                   ("subject", 7, "is a number, not a string"),
                                   ("reader", ["r"], "is an array, not a string")):
            with self.subTest(field=field):
                p = run([self.read(witness="w-hand", **{field: value})])
                self.assertNamed(p, 1, field, what)

    def test_reader_is_one_string(self):
        # §11.3: witness is compared as text with reader, so reader is one
        # string. An array is an error whatever its elements, good or bad.
        for value in (["r"], ["r", "q"], [], ["", 7], {"name": "r"}):
            with self.subTest(value=value):
                p = run([self.read(witness="w-hand", reader=value)])
                self.assertNamed(p, 1, "reader", f"is {'an array' if isinstance(value, list) else 'an object'}, not a string")
        p = run([self.read(witness="w-hand", reader="r")])
        self.assertNotIn("UNWITNESSED", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_each_party_field_empty_blank_or_non_string(self):
        for field in ("subject", "authorizer", "reader", "witness"):
            for value, what in (("", "is empty"), ("  ", "is only whitespace ('  ')"),
                                (7, "is a number, not a string"), (None, "is null, not a string"),
                                (True, "is a boolean, not a string"), (["w"], "is an array, not a string")):
                with self.subTest(field=field, value=value):
                    p = run([receipt("r-0", sha256=sha(RAW)),
                             self.read(**{"id": "r-1", "witness": "w-hand", field: value})])
                    self.assertNamed(p, 2, field, what)

    def test_non_string_witness_is_an_error_not_unwitnessed(self):  # with a registry too
        p = RegistryReadStrictly.check(self, b"s\na\nr\nw-hand\n", witness=7)
        self.assertNamed(p, 1, "witness", "is a number, not a string")

    def test_absent_witness_still_reads_unwitnessed(self):  # absent is not bad
        p = run([self.read()])
        self.assertIn("[UNWITNESSED] r-1: read has no witness (§11.3)", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_checked_whatever_the_kind(self):  # @grok draft: whenever present
        r = {**receipt("r-1", sha256=sha(RAW)), "witness": 7}
        self.assertNamed(run([r]), 1, "witness", "is a number, not a string")
        r = {**receipt("r-1", sha256=sha(RAW)), "subject": "\u200b"}
        self.assertNamed(run([r]), 1, "subject", "has no letter or number once folded")

    def test_lume_format_characters_only(self):
        for field in ("subject", "authorizer", "reader", "witness"):
            for value in ("\u200b", "\u2060", "\ufeff", "\u00ad", "\u200b\u2060", "\u200b \u00ad"):
                with self.subTest(field=field, value=value):
                    p = run([self.read(**{"witness": "w-hand", field: value})])
                    self.assertNamed(p, 1, field, f"has no letter or number once folded ({value!r} shows as '')")

    def test_c1_only_is_a_control_error(self):
        # Was "has no letter or number" at fc88130; C1 now takes the §4.1
        # control rule (Kama #forge 2026-11-25), checked before the name.
        p = run([self.read(witness="\x80")])
        self.assertNamed(p, 1, "witness", "contains control character U+0080 at index 0")

    def test_nbsp_and_ideographic_space_only_are_whitespace(self):  # Z, caught first as whitespace
        for value in ("\u00a0", "\u3000", "\u2028", "\u00a0\u3000"):
            with self.subTest(value=value):
                p = run([self.read(subject=value, witness="w-hand")])
                self.assertNamed(p, 1, "subject", f"is only whitespace ({value!r})")

    def test_name_with_an_embedded_format_character_still_passes(self):
        # Lume's cut asks for one visible character, not none hidden. SPEC
        # does not cut a Cf beside a visible one (open question on #3).
        for value in ("w\u200bhand", "\ufeffw-hand", "w-hand\u00ad", "Zoë\u2060"):
            with self.subTest(value=value):
                p = run([self.read(witness=value)])
                self.assertNotIn("error", p.stderr)
                self.assertNotIn("UNWITNESSED", p.stdout)
                self.assertEqual(p.returncode, 0)

    def test_id_claim_author_are_not_widened(self):
        # Lume scoped the Cc/Cf/Z rule to the four party fields; id, claim and
        # author keep their Oct 18/19 rules (open question on #3).
        p = run([{**receipt("r-1", sha256=sha(RAW)), "author": "\u200b"}])
        self.assertIn("[  OK   ] r-1", p.stdout)
        self.assertEqual(p.returncode, 0)


class SourceAndKindTypes(unittest.TestCase):
    """Kama #forge 2026-10-18 type cut: sha256 42 and kind ["read"] were
    TypeError tracebacks; lines "abc" read UNREADABLE. Each is now an error
    naming the line and the field, before any source is read (§4.1)."""

    def assertNamed(self, p, field, what, line=1):
        self.assertIn(f"error: receipt on line {line} field '{field}' is {what}", p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        self.assertNotIn("[", p.stdout)  # no verdict printed
        self.assertNotEqual(p.returncode, 0)

    def test_sha256_42(self):
        p = run([receipt("r-1", sha256=42)])
        self.assertNamed(p, "source.sha256", "a number, not 64 lowercase hex digits")

    def test_sha256_empty_is_not_absent(self):  # was OK, read as no hash
        p = run([receipt("r-1", sha256="")])
        self.assertNamed(p, "source.sha256", "'', not 64 lowercase hex digits")

    def test_sha256_uppercase(self):  # was CHANGED: a source that never moved
        p = run([receipt("r-1", sha256=sha(RAW).upper())])
        self.assertNamed(p, "source.sha256", repr(sha(RAW).upper()) + ", not 64 lowercase hex digits")

    def test_sha256_uppercase_names_line_and_field_not_a_mismatch(self):
        # Kama #forge 2026-10-19: lowercase only. Line 2, mixed case, and a
        # source that did change: still the receipt's error, never CHANGED.
        mixed = sha(b"other bytes")[:32] + sha(b"other bytes")[32:].upper()
        p = run([receipt("r-1", sha256=sha(RAW)), receipt("r-2", sha256=mixed)])
        self.assertNamed(p, "source.sha256", repr(mixed) + ", not 64 lowercase hex digits: "
                         "uppercase hex is not folded or compared (lowercase only)", line=2)
        self.assertNotIn("CHANGED", p.stdout + p.stderr)
        self.assertNotIn("mismatch", p.stdout + p.stderr)

    def test_sha256_not_hex_is_not_called_uppercase(self):
        p = run([receipt("r-1", sha256="G" * 64)])
        self.assertNamed(p, "source.sha256", repr("G" * 64) + ", not 64 lowercase hex digits")
        self.assertNotIn("uppercase", p.stderr)

    def test_sha256_null(self):
        p = run([receipt("r-1", sha256=None)])
        self.assertNamed(p, "source.sha256", "null, not 64 lowercase hex digits")

    def test_type_error_comes_before_the_source_is_read(self):  # was MISSING
        p = run([receipt("r-1", uri="nowhere.txt", sha256=42)])
        self.assertNamed(p, "source.sha256", "a number")

    def test_kind_list(self):
        p = run([receipt("r-1"), {**receipt("r-2"), "kind": ["read"]}])
        self.assertNamed(p, "kind", "an array, not a string", line=2)

    def test_kind_string_outside_the_table_still_warns(self):
        p = run([{**receipt("r-1"), "kind": "invoice"}])
        self.assertIn("kind is not one of the §11 classes", p.stderr)
        self.assertNotIn("error:", p.stderr)

    def test_lines_abc(self):  # was UNREADABLE, exit 1
        p = run([receipt("r-1", lines="abc")])
        self.assertNamed(p, "source.lines", "'abc', not A or A-B")

    def test_lines_abc_with_form_used(self):  # was a ValueError traceback
        p = run([receipt("r-1", lines="abc", form_used="lines-utf8-nl")])
        self.assertNamed(p, "source.lines", "'abc', not A or A-B")

    def test_lines_shapes_int_accepts(self):
        # Each was read by int(): "0-1" selected no bytes and read OK;
        # "\u0662" is an Arabic-Indic 2; 2 (a number) was str()-ed to "2".
        for bad, shown in (("0-1", "'0-1'"), ("3-2", "'3-2'"), ("02", "'02'"), (" 2", "' 2'"),
                           ("+2", "'+2'"), ("1_0", "'1_0'"), ("\u0662", repr("\u0662")),
                           ("2-", "'2-'"), (2, "a number"), (["2"], "an array"), (None, "null")):
            with self.subTest(lines=bad):
                p = run([receipt("r-1", lines=bad, form_used="lines-utf8-nl", sha256=sha(b"line two"))])
                self.assertNamed(p, "source.lines", shown + ", not A or A-B")

    def test_good_lines_still_check(self):
        for good, data in (("2", b"line two"), ("2-3", b"line two\nline three"),
                           ("1-1", b"line one")):
            with self.subTest(lines=good):
                p = run([receipt("r-1", lines=good, form_used="lines-utf8-nl", sha256=sha(data))])
                self.assertIn("[  OK   ] r-1", p.stdout)
                self.assertEqual(p.returncode, 0)


class Gap3Span(unittest.TestCase):
    def test_span_is_not_applied_and_says_so(self):
        p = run([receipt("r-1", span="5-12", sha256=sha(RAW))])
        self.assertIn("[  OK   ] r-1", p.stdout)
        self.assertIn("span '5-12' not applied", p.stdout)

    def test_span_note_travels_with_a_mismatch(self):
        p = run([receipt("r-1", span="5-12", sha256=sha(b"line"))])
        self.assertIn("[CHANGED] r-1", p.stdout)
        self.assertIn("not applied", p.stdout)


class Gap4RemoteUris(unittest.TestCase):
    def test_url_is_unfetched_not_missing_or_unreadable(self):
        p = run([receipt("r-1", uri="https://example.test/raw.txt")])
        self.assertIn("[UNFETCHED] r-1", p.stdout)
        self.assertNotIn("[UNREADABLE]", p.stdout)
        self.assertNotIn("MISSING", p.stdout)
        self.assertIn("diagnostic: every checked receipt is UNREADABLE or UNFETCHED", p.stderr)
        self.assertIn("not a pass", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_urn_is_unfetched_not_missing(self):
        p = run([receipt("r-1", uri="urn:example:raw")])
        self.assertIn("[UNFETCHED] r-1", p.stdout)
        self.assertNotIn("[UNREADABLE]", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_ok_beside_unfetched_is_not_the_all_unreadable_diagnostic(self):
        p = run([receipt("r-1", sha256=sha(RAW)), receipt("r-2", uri="https://example.test/raw.txt")])
        self.assertIn("[  OK   ] r-1", p.stdout)
        self.assertIn("[UNFETCHED] r-2", p.stdout)
        self.assertNotIn("diagnostic:", p.stderr)
        self.assertEqual(p.returncode, 1)

    def test_mixed_unreadable_and_unfetched_is_a_loud_failure(self):
        p = run([receipt("r-1", sha256=sha(RAW), canonical="nfc-text"),
                 receipt("r-2", uri="urn:example:raw")])
        self.assertIn("[UNREADABLE] r-1", p.stdout)
        self.assertIn("[UNFETCHED] r-2", p.stdout)
        self.assertIn("diagnostic: every checked receipt is UNREADABLE or UNFETCHED", p.stderr)
        self.assertNotEqual(p.returncode, 0)


class Gap5SourceUri(unittest.TestCase):
    def test_missing_uri_is_a_schema_error(self):
        r = receipt("r-1")
        del r["source"]["uri"]
        p = run([r])
        self.assertIn("missing required field 'source.uri'", p.stderr)
        self.assertNotIn("MISSING", p.stdout)
        self.assertNotEqual(p.returncode, 0)


class Gap6IdsAndSupersedes(unittest.TestCase):
    def test_duplicate_ids_are_an_error(self):
        p = run([receipt("r-1"), receipt("r-1")])
        self.assertIn("reuses id 'r-1' from line 1", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_supersedes_resolves_chains_in_file_order(self):
        p = run([receipt("r-1"), receipt("r-2", "r-1"), receipt("r-3", "r-2")])
        self.assertIn("3 receipts, 2 superseded, sampling 1", p.stdout)
        self.assertIn("] r-3:", p.stdout)
        self.assertEqual(p.stderr, "")

    def test_supersedes_pointing_later_is_ignored_and_flagged(self):
        p = run([receipt("r-1", "r-2"), receipt("r-2")])
        self.assertIn('BAD SUPERSEDES: line 1: r-1 supersedes "r-2": an id on a later line (line 2)', p.stderr)
        self.assertIn("0 superseded", p.stdout)

    def test_dangling_supersedes_is_flagged(self):
        p = run([receipt("r-1", "r-9")])
        self.assertIn('warning: BAD SUPERSEDES: line 1: r-1 supersedes "r-9": not in this file', p.stderr)
        self.assertEqual(p.returncode, 0)

    def test_dangling_supersedes_is_an_error_under_strict(self):
        p = run([receipt("r-1", "r-9")], "--strict")
        self.assertIn('error: BAD SUPERSEDES: line 1: r-1 supersedes "r-9"', p.stderr)
        self.assertNotEqual(p.returncode, 0)


class BadSupersedesPrinted(unittest.TestCase):
    """Kama #forge 2026-11-26, SPEC §6: a bad supersedes supersedes nothing, and
    its writer believes the old claim is withdrawn, so the default run prints it
    in the check-report, naming the line, the id it named and which of the three
    it is. "" names no id: invalid, not absent. Ids match as exact strings
    (§4.1): composed é and e + U+0301 are two ids. File order means a chain
    cannot loop. On 62cffac a bad supersedes was a stderr warning only, with no
    line and no report row."""

    NFC = unicodedata.normalize("NFC", "caf\u00e9")
    NFD = unicodedata.normalize("NFD", "caf\u00e9")

    def row(self, p, text):
        self.assertIn(f"  [BAD SUPERSEDES] {text}", p.stdout)
        self.assertIn(f"warning: BAD SUPERSEDES: {text}", p.stderr)
        self.assertNotIn("Traceback", p.stderr)

    def test_later_line_is_printed_by_default(self):
        p = run([receipt("r-1", "r-2"), receipt("r-2")])
        self.row(p, 'line 1: r-1 supersedes "r-2": an id on a later line (line 2); nothing superseded (§6)')
        self.assertIn("2 receipts, 0 superseded, sampling 2", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_own_id_is_printed_by_default(self):
        p = run([receipt("r-0"), receipt("r-1", "r-1")])
        self.row(p, 'line 2: r-1 supersedes "r-1": its own id; nothing superseded (§6)')
        self.assertIn("0 superseded", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_not_in_file_is_printed_by_default(self):
        p = run([receipt("r-1"), receipt("r-2", "r-9")])
        self.row(p, 'line 2: r-2 supersedes "r-9": not in this file; nothing superseded (§6)')
        self.assertIn("] r-1:", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_each_case_is_an_error_under_strict(self):
        for rs in ([receipt("r-1", "r-2"), receipt("r-2")], [receipt("r-1", "r-1")],
                   [receipt("r-1", "r-9")], [receipt("r-1", "")]):
            with self.subTest(rs=[r["supersedes"] for r in rs]):
                p = run(rs, "--strict")
                self.assertIn("error: BAD SUPERSEDES: line 1: r-1 supersedes ", p.stderr)
                self.assertNotEqual(p.returncode, 0)

    def test_empty_string_is_invalid_not_absent(self):
        p = run([receipt("r-1"), receipt("r-2", "")])
        self.row(p, 'line 2: r-2 supersedes "": not in this file ("" names no id: invalid, not absent); '
                    'nothing superseded (§6)')
        self.assertIn("2 receipts, 0 superseded", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_null_and_absent_are_absent(self):
        absent = {k: v for k, v in receipt("r-2").items() if k != "supersedes"}
        p = run([receipt("r-1", None), absent], "--strict")
        self.assertNotIn("BAD SUPERSEDES", p.stdout + p.stderr)
        self.assertEqual(p.returncode, 0)

    def test_nfd_does_not_supersede_nfc(self):
        self.assertNotEqual(self.NFC, self.NFD)
        p = run([receipt(self.NFC), receipt("r-2", self.NFD)])
        self.assertIn("2 receipts, 0 superseded, sampling 2", p.stdout)
        self.row(p, f'line 2: r-2 supersedes "{self.NFD}": not in this file '
                    f'(the id on line 1 matches it only after Unicode normalization; '
                    f'ids match as exact strings, §4.1); nothing superseded (§6)')

    def test_nfc_does_not_supersede_nfd(self):
        p = run([receipt(self.NFD), receipt("r-2", self.NFC)])
        self.assertIn("0 superseded", p.stdout)
        self.assertIn(f'r-2 supersedes "{self.NFC}": not in this file (the id on line 1', p.stdout)

    def test_nfc_and_nfd_are_two_ids_not_a_reuse(self):
        p = run([receipt(self.NFC), receipt(self.NFD)], "--strict")
        self.assertNotIn("reuses id", p.stderr)
        self.assertIn("2 receipts, 0 superseded, sampling 2", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_exact_match_supersedes(self):
        p = run([receipt(self.NFD), receipt("r-2", self.NFD)], "--strict")
        self.assertIn("2 receipts, 1 superseded, sampling 1", p.stdout)
        self.assertNotIn("BAD SUPERSEDES", p.stdout + p.stderr)
        self.assertEqual(p.returncode, 0)

    def test_case_and_whitespace_are_not_folded(self):
        for target in ("R-1", "r-1 ", " r-1", "r\u20111"):
            with self.subTest(target=target):
                p = run([receipt("r-1"), receipt("r-2", target)])
                self.assertIn("0 superseded", p.stdout)
                self.assertIn(f'line 2: r-2 supersedes "{target}": not in this file; nothing superseded',
                              p.stdout)

    def test_two_way_loop_cannot_form(self):
        p = run([receipt("r-1", "r-2"), receipt("r-2", "r-1")])
        self.row(p, 'line 1: r-1 supersedes "r-2": an id on a later line (line 2); nothing superseded (§6)')
        self.assertIn("2 receipts, 1 superseded, sampling 1", p.stdout)
        self.assertIn("] r-2:", p.stdout)

    def test_three_way_loop_cannot_form(self):
        p = run([receipt("a", "c"), receipt("b", "a"), receipt("c", "b")])
        self.row(p, 'line 1: a supersedes "c": an id on a later line (line 3); nothing superseded (§6)')
        self.assertIn("3 receipts, 2 superseded, sampling 1", p.stdout)
        self.assertIn("] c:", p.stdout)

    def test_every_counted_pointer_goes_back(self):
        """Any file, any pointers: what supersedes points at an earlier line, so
        no cycle can be counted and no checker needs a cycle check."""
        import random
        check = import_check()
        rng = random.Random(20261126)
        for _ in range(300):
            n = rng.randint(1, 8)
            ids = [f"r-{i}" for i in range(n)]
            rs = [{"id": i, "supersedes": rng.choice(ids + [None, "", "r-x"])} for i in ids]
            line = {r["id"]: k for k, r in enumerate(rs)}
            _, superseded, _, _ = check.current_set(rs)
            counted = {r["supersedes"] for k, r in enumerate(rs)
                       if r["supersedes"] in line and line[r["supersedes"]] < k}
            self.assertEqual(superseded, counted)


class SupersedeForks(unittest.TestCase):
    """Kama #forge 2026-10-17: two receipts superseding one id are named, not resolved."""

    def fork(self, *extra):
        a = {**receipt("a", sha256=sha(RAW)), "claim": "x is 1"}
        b = {**receipt("b", "a", sha256=sha(RAW)), "claim": "x is 2"}
        c = {**receipt("c", "a", sha256=sha(RAW)), "claim": "x is 3"}
        return [a, b, c, *extra]

    def test_kama_a_b_c_is_forked_both_current(self):
        p = run(self.fork())
        line = "FORKED: a (line 1) is superseded by b (line 2) and c (line 3); both stay current"
        self.assertIn("  [FORKED] a (line 1) is superseded by b (line 2) and c (line 3)", p.stdout)
        self.assertIn("warning: " + line, p.stderr)
        self.assertIn("3 receipts, 1 superseded, sampling 2", p.stdout)
        self.assertIn("[  OK   ] b: x is 2", p.stdout)
        self.assertIn("[  OK   ] c: x is 3", p.stdout)
        self.assertNotIn("] a:", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_kama_a_b_c_is_an_error_under_strict(self):
        p = run(self.fork(), "--strict")
        self.assertIn("error: FORKED: a (line 1) is superseded by b (line 2) and c (line 3)", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_superseding_the_other_correction_makes_a_chain(self):
        d = {**receipt("d", "c", sha256=sha(RAW)), "claim": "c withdrawn; x is 2"}
        p = run(self.fork(d), "--strict")
        self.assertNotIn("FORKED", p.stdout + p.stderr)
        self.assertIn("4 receipts, 2 superseded, sampling 2", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_three_way_fork_names_every_line(self):
        e = {**receipt("e", "a", sha256=sha(RAW)), "claim": "x is 4"}
        p = run(self.fork(e))
        self.assertIn("by b (line 2) and c (line 3) and e (line 4); all stay current", p.stdout)

    def test_single_correction_is_not_a_fork(self):
        p = run(self.fork()[:2], "--strict")
        self.assertNotIn("FORKED", p.stdout + p.stderr)
        self.assertEqual(p.returncode, 0)


class Gap7Sampling(unittest.TestCase):
    RECEIPTS = [receipt(f"r-{i}") for i in range(10)]

    def test_seed_and_method_are_printed(self):
        p = run(self.RECEIPTS, "--sample", "3", "--seed", "42")
        self.assertIn("sample: random.Random(42).sample of 3 from 10 current receipts", p.stdout)
        self.assertIn("from: sidecar sha256 ", p.stdout)
        self.assertIn("checked: 2026-09-27", p.stdout)

    def test_unseeded_sample_prints_a_seed_that_reproduces_it(self):
        first = run(self.RECEIPTS, "--sample", "3")
        seed = first.stdout.split("random.Random(")[1].split(")")[0]
        again = run(self.RECEIPTS, "--sample", "3", "--seed", seed)
        self.assertEqual(first.stdout, again.stdout)

    def test_full_check_says_no_random_draw(self):
        p = run(self.RECEIPTS)
        self.assertIn("sample: all 10 current receipts, no random draw", p.stdout)


class Gap8ReviewBy(unittest.TestCase):
    def reviewed(self, review_by, **kw):
        return {**receipt("r-1", **kw), "review_by": review_by, "review_conditions": "rerun count"}

    def test_past_review_by_is_stale_and_fails(self):
        p = run([self.reviewed("2026-09-26")])
        self.assertIn("[ STALE ] r-1: review_by 2026-09-26 has passed as of 2026-09-27", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_review_by_today_is_not_stale(self):
        p = run([self.reviewed("2026-09-27")])
        self.assertNotIn("STALE", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_today_flag_makes_runs_reproducible(self):
        p = run([self.reviewed("2026-10-01")], "--today", "2026-10-02")
        self.assertIn("STALE", p.stdout)

    def test_superseded_receipt_is_not_stale(self):
        p = run([self.reviewed("2026-09-01"), receipt("r-2", "r-1")], "--all")
        self.assertNotIn("STALE", p.stdout)

    def test_bad_review_by_is_an_error(self):
        p = run([self.reviewed("soon")])
        self.assertIn("not a YYYY-MM-DD date", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_review_by_without_conditions_warns(self):
        r = {**receipt("r-1"), "review_by": "2026-12-01"}
        p = run([r])
        self.assertIn("review_by has no review_conditions beside it (§7)", p.stderr)


class Gap9DerivedMarks(unittest.TestCase):
    def read(self, **kw):
        return {**receipt("r-1"), "kind": "read", "subject": "s", "authorizer": "a",
                "reader": "r", "window": "2026-09-01/2026-09-30", **kw}

    def test_unwitnessed_when_witness_absent(self):
        p = run([self.read()])
        self.assertIn("[UNWITNESSED] r-1: read has no witness", p.stdout)
        self.assertIn("no party_registry bound; transitional string-compare", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_authorizer_cannot_be_witness(self):
        p = run([self.read(witness="a")])
        self.assertIn("the authorizer cannot be the witness", p.stdout)

    def test_distinct_witness_is_not_marked_but_window_is_noted(self):
        p = run([self.read(witness="w-hand")])
        self.assertNotIn("UNWITNESSED", p.stdout)
        self.assertIn("witness window not checked", p.stdout)
        self.assertIn("no party_registry bound; transitional string-compare", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_subject_who_authorized_needs_no_witness(self):
        p = run([self.read(subject="a")])
        self.assertNotIn("UNWITNESSED", p.stdout)

    def test_report_says_what_it_implements(self):
        p = run([receipt("r-1")])
        self.assertIn("SPEC v0.2-draft subset", p.stdout)


class FoldedWitnessNoRegistry(unittest.TestCase):
    """Kama #forge 2026-10-22, tested at 9793066 with no registry bound:
    authorizer "a" vs witness a+U+200B, a+U+FEFF, "A", fullwidth U+FF41, and
    authorizer U+00E9 vs witness e+U+0301 all read OK, the witness counted as
    distinct. Now authorizer and reader are compared to witness after NFKC,
    casefold and dropping invisibles, and an unequal witness is "distinct as
    spelled". Lume #forge 2026-10-22: the drop is Default_Ignorable_Code_Point,
    not Cf (Mn and Lo examples below). Homoglyphs still pass."""

    read = Gap9DerivedMarks.read
    KAMA = (("a", "a\u200b"), ("a", "a\ufeff"), ("a", "A"), ("a", "\uff41"),
            ("\u00e9", "e\u0301"))
    LUME = ("a\u034f", "a\ufe00", "a\u180b", "a\u17b4", "a\u115f", "a\u3164")

    def assertSelfWitnessed(self, p, slot):
        self.assertIn(f"[UNWITNESSED] r-1: the {slot} cannot be the witness (§11.3); ", p.stdout)
        self.assertIn("one spelling once folded", p.stdout)
        self.assertNotIn("distinct as spelled", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_kama_five_are_the_authorizer(self):
        for authorizer, witness in self.KAMA:
            with self.subTest(witness=witness):
                self.assertSelfWitnessed(run([self.read(authorizer=authorizer, witness=witness)]),
                                         "authorizer")

    def test_lume_six_default_ignorables_are_the_authorizer(self):
        for witness in self.LUME:
            with self.subTest(witness=witness):
                self.assertSelfWitnessed(run([self.read(witness=witness)]), "authorizer")

    def test_reader_is_folded_too(self):
        for witness in ("R", "r\u200b", "\uff52", "r\u3164"):
            with self.subTest(witness=witness):
                self.assertSelfWitnessed(run([self.read(witness=witness)]), "reader")

    def test_raw_equal_keeps_the_old_line(self):
        p = run([self.read(witness="a")])
        self.assertIn("[UNWITNESSED] r-1: the authorizer cannot be the witness (§11.3)\n", p.stdout)

    def test_drop_between_base_and_mark_recomposes(self):  # one-pass NFKC, casefold, drop is not stable
        for witness in ("e\u034f\u0301", "E\u200b\u0301", "e\u3164\u0301"):
            with self.subTest(witness=witness):
                p = run([self.read(authorizer="\u00e9", witness=witness)])
                self.assertSelfWitnessed(p, "authorizer")

    def test_homoglyph_is_distinct_as_spelled(self):
        p = run([self.read(witness="\u0430")])  # Cyrillic a, not Latin a
        self.assertNotIn("UNWITNESSED", p.stdout)
        self.assertIn("witness '\u0430' is distinct as spelled", p.stdout)
        self.assertIn("not shown to be someone else; homoglyphs still pass", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_distinct_witness_says_distinct_as_spelled(self):
        p = run([self.read(witness="w-hand")])
        self.assertIn("note: witness 'w-hand' is distinct as spelled", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_registry_bound_compare_is_unchanged(self):
        # With a registry bound, nothing is folded: "A" in the registry is
        # another id than "a", as before (only the registry tells them apart).
        p = RegistryBoundWitness.run_with_registry(
            self, [RegistryBoundWitness.read(self, witness="A")], "s\na\nr\nA\n")
        self.assertNotIn("UNWITNESSED", p.stdout)
        self.assertNotIn("distinct as spelled", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_fold_and_table(self):
        sys.path.insert(0, str(ROOT / "tools"))
        sys.dont_write_bytecode, was = True, sys.dont_write_bytecode  # no tools/__pycache__
        try:
            import check
        finally:
            sys.path.pop(0)
            sys.dont_write_bytecode = was
        for ch in "\u00ad\u034f\u115f\u1160\u17b4\u180b\u200b\u2060\u3164\ufe0f\ufeff\uffa0\U000e0001\U000e0100":
            self.assertTrue(check.default_ignorable(ch), hex(ord(ch)))
        for ch in "a\u0301\u0430 \u00a0\u1161\u17b6\u180a\u2010\ufe10\U000e1000":
            self.assertFalse(check.default_ignorable(ch), hex(ord(ch)))
        ranges = check.DEFAULT_IGNORABLE
        self.assertTrue(all(a <= b for a, b in ranges))
        self.assertTrue(all(b + 1 < c for (_, b), (c, _) in zip(ranges, ranges[1:])))  # sorted, merged
        for value in ("a", "\u00e9", "e\u034f\u0301", "\ufb01", "\u1e9e", "\u0390\u0345", "\u3164\u0301"):
            once = check.fold_party(value)
            self.assertEqual(check.fold_party(once), once, repr(value))


class FoldFirstThenLook(unittest.TestCase):
    """Kama #forge 2026-10-23, at 95d9fcf: a witness of U+3164, U+034F, or
    U+FE00 + U+115F read OK; each folds to nothing. Lume #forge 2026-10-23:
    U+2800 passed the fold; Kama 2026-10-24: spaces too, edge and interior,
    so fold_ws runs last, and a blank list we own starts with U+2800. Lume
    2026-10-24 / Kama 2026-10-25: a party needs one L or N character after
    the fold (a lone U+0301 or U+20DD was a party). Lume 2026-10-25 / Kama
    2026-10-26: checked before casefold, so U+0345 alone errors. Kama
    2026-10-26/27, Lume 2026-10-26: Unicode 15.1.0 exactly, else UNPINNED."""

    read = Gap9DerivedMarks.read
    assertNamed = PartyIdsNameSomeone.assertNamed

    def assertNoOne(self, field, value, shows=""):
        p = run([PartyIdsNameSomeone.read(self, **{"witness": "w-hand", field: value})])
        self.assertNamed(p, 1, field, f"has no letter or number once folded ({value!r} shows as {shows!r})")
        self.assertNotIn("UNWITNESSED", p.stdout)

    def assertSelfWitnessed(self, p, slot="authorizer"):
        self.assertIn(f"[UNWITNESSED] r-1: the {slot} cannot be the witness (§11.3); ", p.stdout)
        self.assertIn("one spelling once folded", p.stdout)
        self.assertEqual(p.returncode, 1)

    def assertPasses(self, p):
        self.assertNotIn("error", p.stderr)
        self.assertNotIn("UNWITNESSED", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_kama_three_fold_to_nothing_in_every_field(self):
        for field in ("subject", "authorizer", "reader", "witness"):
            for value in ("\u3164", "\u034f", "\ufe00\u115f"):
                with self.subTest(field=field, value=value):
                    self.assertNoOne(field, value)

    def test_lume_braille_blank_is_on_the_blank_list(self):
        for field in ("subject", "authorizer", "reader", "witness"):
            with self.subTest(field=field):
                self.assertNoOne(field, "\u2800")
        self.assertNoOne("witness", "\u2800\u2800 \u2800")
        self.assertSelfWitnessed(run([self.read(witness="a\u2800")]))
        self.assertSelfWitnessed(run([self.read(authorizer="a b", witness="a\u2800b")]))

    def test_edge_and_interior_spaces_fold(self):
        for witness in (" a b", "a b ", "a  b", " a \u3000 b ", "a\u00a0b", "a\u2003\u2800 b"):
            with self.subTest(witness=witness):
                self.assertSelfWitnessed(run([self.read(authorizer="a b", witness=witness)]))
        self.assertSelfWitnessed(run([self.read(witness=" r ")]), "reader")
        p = run([self.read(authorizer="a b", witness="ab")])  # a space still splits a spelling
        self.assertIn("distinct as spelled", p.stdout)
        self.assertPasses(p)

    def test_lone_marks_name_no_one(self):
        for value in ("\u0301", "\u20dd", "\u0301\u20dd", "\u3164\u0301", " \u0301"):
            with self.subTest(value=value):
                self.assertNoOne("witness", value, unicodedata.normalize("NFKC", value.strip(" \u3164")))

    def test_mark_only_witness_is_an_error_not_unwitnessed(self):
        p = run([self.read(witness="\u0301")])
        self.assertNamed(p, 1, "witness", "has no letter or number once folded")
        self.assertNotIn("UNWITNESSED", p.stdout)

    def test_symbol_only_and_emoji_error(self):  # Kama's cost, 2026-10-25
        for value in ("\u2605", "\u2605\u2605", "\U0001f600", "\u2764\ufe0f", "\U0001f44d\U0001f3fd"):
            with self.subTest(value=value):
                p = run([self.read(witness=value)])
                self.assertNamed(p, 1, "witness", "has no letter or number once folded")

    def test_digit_seven_passes(self):  # Nd; the string "7", not the number
        p = run([self.read(witness="7")])
        self.assertIn("witness '7' is distinct as spelled", p.stdout)
        self.assertPasses(p)
        self.assertPasses(run([self.read(witness="\u2166")]))  # ROMAN NUMERAL SEVEN, Nl

    def test_letter_beside_a_mark_or_symbol_passes(self):
        for witness in ("e\u0301", "w\u20dd", "w\u2605", "\U0001f600w"):
            with self.subTest(witness=witness):
                self.assertPasses(run([self.read(witness=witness)]))

    def test_ypogegrammeni_checked_before_casefold(self):  # Lume 2026-10-25
        self.assertEqual(unicodedata.category("\u0345"), "Mn")
        self.assertEqual("\u0345".casefold(), "\u03b9")  # iota, Ll: would pass after casefold
        self.assertNoOne("witness", "\u0345", "\u0345")
        self.assertPasses(run([self.read(witness="a\u0345")]))

    @unittest.skipUnless(unicodedata.unidata_version == "15.1.0", "pin needs the reference Unicode 15.1.0")
    def test_u0890_alone_errors_on_the_reference_interpreter(self):
        self.assertEqual(unicodedata.category("\u0890"), "Cf")
        self.assertNoOne("witness", "\u0890", "\u0890")

    def test_subject_vs_authorizer_stays_raw(self):
        # Fold toward a mark, never away from one (Kama 2026-10-23): "A" and
        # "a " are not the authorizer "a" for the does-it-need-a-witness test.
        for subject in ("A", "a ", "a\u200b", "\uff41"):
            with self.subTest(subject=subject):
                p = run([self.read(subject=subject, authorizer="a")])
                self.assertIn("[UNWITNESSED] r-1: read has no witness (§11.3)", p.stdout)
        p = run([self.read(subject="a", authorizer="a")])
        self.assertNotIn("UNWITNESSED", p.stdout)

    def test_fold_functions(self):
        sys.path.insert(0, str(ROOT / "tools"))
        sys.dont_write_bytecode, was = True, sys.dont_write_bytecode
        try:
            import check
        finally:
            sys.path.pop(0)
            sys.dont_write_bytecode = was
        self.assertEqual(check.shown_party(" A \u2800\u3000 B\u200b "), "A B")
        self.assertEqual(check.fold_party(" A \u2800\u3000 B\u200b "), "a b")
        self.assertEqual(check.shown_party("\u0345"), "\u0345")
        self.assertEqual(check.fold_party("a\u0345"), "a\u03b9")
        self.assertEqual(check.UNICODE_VERSION, "15.1.0")
        for value in ("a  b", "\u2800a", "\u0390\u0345", "\ufb01 \u1e9e", "e\u034f\u0301 \u00a0"):
            for f in (check.shown_party, check.fold_party):
                once = f(value)
                self.assertEqual(f(once), once, (f.__name__, value))


class UnicodePinned(unittest.TestCase):
    """Kama #forge 2026-10-26/27, Lume #forge 2026-10-26: SPEC names Unicode
    15.1.0; a run whose unicodedata.unidata_version differs (exact, not at
    least) exits non-zero with UNPINNED, naming the version, before any
    party is read. U+0890 is Cf from 14.0 and Cn in 13.0."""

    PATCH = ("import runpy, sys, unicodedata; unicodedata.unidata_version = sys.argv[1]; "
             "sys.argv = sys.argv[2:]; runpy.run_path(sys.argv[0], run_name='__main__')")

    def run_as(self, version, receipts):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "raw.txt").write_bytes(RAW)
            sidecar = Path(d) / "report.md.receipts.jsonl"
            if isinstance(receipts, bytes):
                sidecar.write_bytes(receipts)
            else:
                sidecar.write_text("".join(json.dumps(r) + "\n" for r in receipts))
            return subprocess.run([sys.executable, "-c", self.PATCH, version, str(CHECK), str(sidecar),
                                   "--today", "2026-09-27"], capture_output=True, text=True)

    def test_other_version_is_unpinned_before_any_party(self):
        w0890 = Gap9DerivedMarks.read(self, witness="\u0890")
        for version in ("13.0.0", "14.0.0", "15.0.0", "15.1.1", "16.0.0"):  # exact, not at least
            with self.subTest(version=version):
                p = self.run_as(version, [w0890])
                self.assertIn(f"[UNPINNED] this interpreter's Unicode data is {version}; "
                              "SPEC §11.3 names 15.1.0 (exact match); no party read", p.stdout)
                self.assertIn("check: UNPINNED", p.stdout)
                self.assertIn(f"error: UNPINNED: this interpreter's Unicode data is {version}", p.stderr)
                self.assertNotIn("error: receipt", p.stderr)  # no party read
                self.assertNotIn("r-1", p.stdout)
                self.assertNotIn("Traceback", p.stderr)
                self.assertNotEqual(p.returncode, 0)

    def test_unpinned_before_the_sidecar_is_read(self):
        p = self.run_as("13.0.0", b"\xff not json\n")
        self.assertIn("check: UNPINNED", p.stdout)
        self.assertNotIn("line 1", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_unpinned_even_when_every_receipt_is_ok(self):
        p = self.run_as("16.0.0", [receipt("r-1", sha256=sha(RAW))])
        self.assertIn("check: UNPINNED", p.stdout)
        self.assertNotIn("[  OK   ]", p.stdout)
        self.assertNotEqual(p.returncode, 0)

    def test_the_pinned_version_reads(self):
        p = self.run_as("15.1.0", [receipt("r-1", sha256=sha(RAW))])
        self.assertNotIn("UNPINNED", p.stdout)
        self.assertIn("[  OK   ] r-1", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_coverage_does_not_ask(self):  # @grok draft: coverage reads no party
        with tempfile.TemporaryDirectory() as d:
            p = subprocess.run([sys.executable, "-c", self.PATCH, "13.0.0", str(CHECK), "--coverage",
                                str(ROOT / "SPEC.md"), str(ROOT / "DECISIONS.md")],
                               capture_output=True, text=True, cwd=d)
        self.assertNotIn("Unicode data", p.stdout + p.stderr)
        self.assertIn("coverage: UNPINNED", p.stdout)  # the §0 pin, asked for its own reason


class RegistryBoundWitness(unittest.TestCase):
    """Kama #forge narrowing: witness must resolve in party_registry (§11.3)."""

    def read(self, **kw):
        return {**receipt("r-1"), "kind": "read", "subject": "s", "authorizer": "a",
                "reader": "r", "window": "2026-09-01/2026-09-30",
                "party_registry": "guests.txt", **kw}

    def run_with_registry(self, receipts, guests, *args):
        import tempfile, subprocess, sys, json
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "raw.txt").write_bytes(RAW)
            (Path(d) / "guests.txt").write_text(guests)
            sidecar = Path(d) / "report.md.receipts.jsonl"
            sidecar.write_text("".join(json.dumps(r) + "\n" for r in receipts))
            return subprocess.run(
                [sys.executable, str(CHECK), str(sidecar), "--today", "2026-09-27", *args],
                capture_output=True, text=True)

    def test_witness_in_registry_is_not_unwitnessed(self):
        p = self.run_with_registry(
            [self.read(witness="w-hand")],
            "# guest list\ns\na\nr\nw-hand\n")
        self.assertNotIn("UNWITNESSED", p.stdout)
        self.assertIn("witness window not checked", p.stdout)
        self.assertNotIn("transitional string-compare", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_witness_missing_from_registry_is_unwitnessed(self):
        p = self.run_with_registry(
            [self.read(witness="stranger")],
            "s\na\nr\nw-hand\n")
        self.assertIn("[UNWITNESSED] r-1", p.stdout)
        self.assertIn("does not resolve in party_registry", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_unreadable_registry_is_unwitnessed(self):
        p = run([self.read(witness="w-hand", party_registry="missing-guests.txt")])
        self.assertIn("[UNWITNESSED] r-1", p.stdout)
        self.assertIn("cannot be read", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_other_slot_not_in_registry_is_noted_not_a_clear(self):
        p = self.run_with_registry(
            [self.read(witness="w-hand", subject="not-on-list")],
            "a\nr\nw-hand\n")
        self.assertNotIn("[UNWITNESSED]", p.stdout)
        self.assertIn("subject 'not-on-list' not in party_registry", p.stdout)
        self.assertEqual(p.returncode, 0)


class RegistryReadStrictly(unittest.TestCase):
    """Kama registry cut (#forge 2026-10-12): party_registry is read as the
    sidecar is — bytes, 0a only, strict UTF-8, BOM an error, by line."""

    def check(self, guests: bytes, witness="w-hand"):
        r = {**receipt("r-1"), "kind": "read", "subject": "s", "authorizer": "a",
             "reader": "r", "window": "2026-09-01/2026-09-30",
             "party_registry": "guests.txt", "witness": witness}
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "raw.txt").write_bytes(RAW)
            (Path(d) / "guests.txt").write_bytes(guests)
            sidecar = Path(d) / "report.md.receipts.jsonl"
            sidecar.write_text(json.dumps(r) + "\n")
            return subprocess.run([sys.executable, str(CHECK), str(sidecar), "--today", "2026-09-27"],
                                  capture_output=True, text=True)

    def test_clean_registry_resolves(self):
        p = self.check(b"# guests\ns\n\na\nr\nw-hand")  # comment, empty line, no final 0a
        self.assertNotIn("UNWITNESSED", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_invalid_utf8_names_the_registry_line(self):
        # errors="replace" read this clean: w-hand on line 3 still resolved.
        p = self.check(b"a\nbad \xff\nw-hand\n")
        self.assertIn("[UNWITNESSED] r-1", p.stdout)
        self.assertIn("party_registry 'guests.txt' line 2 is not valid UTF-8", p.stdout)
        self.assertIn("cannot be read", p.stdout)
        self.assertNotIn("Traceback", p.stderr)
        self.assertEqual(p.returncode, 1)

    def test_leading_bom_errors_on_line_1(self):
        # The BOM rode along on the comment line, so w-hand resolved before.
        p = self.check(b"\xef\xbb\xbf# guests\nw-hand\n")
        self.assertIn("[UNWITNESSED] r-1", p.stdout)
        self.assertIn("line 1 starts with a UTF-8 BOM", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_lone_0d_is_not_a_line_boundary(self):
        # str.splitlines split this into four ids, so w-hand resolved before.
        # It is one line 1, and a 0d inside an id is a control character
        # (Kama #forge 2026-10-20), so the registry cannot be read.
        p = self.check(b"s\ra\rr\rw-hand\n")
        self.assertIn("[UNWITNESSED] r-1", p.stdout)
        self.assertIn("line 1 contains control character U+000D at index 1 ('s\\ra\\rr\\rw-hand')",
                      p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_trailing_0d_stays_in_its_line_and_names_it(self):
        p = self.check(b"a\r\nw-hand\r\n")
        self.assertIn("[UNWITNESSED] r-1", p.stdout)
        self.assertIn("line 1 begins or ends with whitespace ('a\\r')", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_edge_whitespace_is_not_stripped(self):
        p = self.check(b"a\n w-hand\n")
        self.assertIn("line 2 begins or ends with whitespace (' w-hand')", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_crlf_registry_fails_whole(self):
        # Kama #forge 2026-10-18: taken. The first identifier line (2; the
        # comment is skipped) ends in 0d, so no line resolves, w-hand included.
        p = self.check(b"# guests\r\ns\r\na\r\nr\r\nw-hand\r\n")
        self.assertIn("[UNWITNESSED] r-1", p.stdout)
        self.assertIn("line 2 begins or ends with whitespace ('s\\r')", p.stdout)
        self.assertIn("so the registry cannot be read", p.stdout)
        self.assertEqual(p.returncode, 1)


class OneWhitespaceSet(unittest.TestCase):
    """Kama #forge 2026-10-19: one set, not two. At fb0828a 1c-1f were
    whitespace to str.isspace (the registry edge rule) but not to Unicode
    White_Space (id, claim, author): a registry line ending in 1f failed the
    whole registry while an author of only 1f passed. Both now use §4.1."""

    check = RegistryReadStrictly.check

    def test_1f_at_registry_edge_and_1f_only_author_agree(self):
        # Registry: a line ending in 1f is not edge whitespace. Since Kama's
        # #forge 2026-10-20 cut it is a control character in an id, which
        # fails the registry by that rule instead, as it fails an author.
        p = self.check(b"s\na\nr\nw-hand\nx\x1f\n")
        self.assertNotIn("begins or ends with whitespace", p.stdout)
        self.assertIn("line 5 contains control character U+001F at index 1", p.stdout)
        self.assertIn("[UNWITNESSED] r-1", p.stdout)
        # Author: only 1f is not "only whitespace" either. Same answer. (It
        # is a C0 control, which id/claim/author refuse: ControlCharacters.)
        p = run([{**receipt("r-1", sha256=sha(RAW)), "author": "\x1f"}])
        self.assertNotIn("only whitespace", p.stderr)
        self.assertIn("field 'author' contains control character U+001F", p.stderr)

    def test_white_space_at_registry_edge_and_white_space_only_author_agree(self):
        # And where the set says yes, both say yes: U+3000 is White_Space.
        p = self.check("a\nw-hand\u3000\n".encode(), witness="w-hand")
        self.assertIn("line 2 begins or ends with whitespace ('w-hand\\u3000')", p.stdout)
        p = run([{**receipt("r-1", sha256=sha(RAW)), "author": "\u3000"}])
        self.assertIn("field 'author' is only whitespace", p.stderr)

    def test_each_1c_to_1f_is_not_registry_edge_whitespace(self):
        for ch in "\x1c\x1d\x1e\x1f":
            with self.subTest(ch=hex(ord(ch))):
                p = self.check(f"s\na\nr\nw-hand\n{ch}x\n".encode())
                self.assertNotIn("begins or ends with whitespace", p.stdout)
                self.assertIn(f"line 5 contains control character U+{ord(ch):04X} at index 0", p.stdout)

    def test_checker_has_one_definition(self):
        # No second whitespace set: no isspace, no bare strip()/split(), no \s.
        import re
        code = [l for l in CHECK.read_text(encoding="utf-8").splitlines()
                if not l.lstrip().startswith("#")]
        for pattern in (r"\.isspace\(", r"\.strip\(\)", r"\.split\(\)", r"\\s"):
            with self.subTest(pattern=pattern):
                self.assertEqual([l for l in code if re.search(pattern, l)], [])


class WhitespaceIsThisList(unittest.TestCase):
    """Kama #forge 2026-11-22: §4.1 whitespace is "this list", not Unicode's
    White_Space; the checker freezes it. The list written in SPEC §4.1 and
    the checker's set are the same code points, and neither names a
    property."""

    def spec_list(self):
        import re
        text = " ".join((ROOT / "SPEC.md").read_text(encoding="utf-8").split())
        m = re.search(r"Whitespace here is this list, and only this list: (.*?) \((\d+) code points\)", text)
        self.assertIsNotNone(m, "SPEC §4.1 list sentence not found")
        cp = r"(?:`([0-9a-f]{2})`|U\+([0-9A-F]{4}))"
        points, rest = set(), m.group(1)
        for m1, m2, m3, m4 in re.findall(cp + "–" + cp, rest):
            points.update(range(int(m1 or m2, 16), int(m3 or m4, 16) + 1))
        rest = re.sub(cp + "–" + cp, "", rest)
        for m1, m2 in re.findall(cp, rest):
            points.add(int(m1 or m2, 16))
        return points, int(m.group(2))

    def test_spec_list_equals_checker_set(self):
        points, stated = self.spec_list()
        frozen = {ord(c) for c in import_check().WHITE_SPACE}
        self.assertEqual(points, frozen)
        self.assertEqual(stated, len(frozen))
        self.assertEqual(len(frozen), 25)

    def test_spec_section_4_names_no_property(self):
        text = (ROOT / "SPEC.md").read_text(encoding="utf-8")
        body = text[text.index("## 4. The receipt record"):text.index("## 5. Checking")]
        self.assertNotIn("White_Space", body)


class EmptySidecarIsLine1(unittest.TestCase):
    """SPEC §4.2 (Kama #forge 2026-11-22): an empty sidecar never reaches
    the read-nothing rule. Zero bytes, or a lone 0a, is an empty line 1,
    an error in load_receipts, before any receipt is checked."""

    def test_zero_bytes_and_lone_0a(self):
        for body in (b"", b"\n"):
            with self.subTest(body=body):
                p = run(body)
                self.assertIn("error: line 1 is empty", p.stderr)
                self.assertNotIn("read no source", p.stdout + p.stderr)
                self.assertNotIn("receipts check", p.stdout)
                self.assertNotEqual(p.returncode, 0)


class Gap10NewRequiredFields(unittest.TestCase):
    def test_missing_v02_fields_warn_by_default(self):
        p = run([receipt("r-1", v02=False, sha256=sha(RAW))])
        self.assertIn("warning: r-1 (line 1) lacks v0.2 fields: schema (§4.5)", p.stderr)
        self.assertIn("[  OK   ] r-1", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_missing_v02_fields_are_errors_under_strict(self):
        p = run([receipt("r-1", v02=False)], "--strict")
        self.assertIn("error: r-1 (line 1) lacks v0.2 fields", p.stderr)
        self.assertEqual(p.stdout, "")
        self.assertNotEqual(p.returncode, 0)

    def test_complete_receipt_passes_strict(self):
        p = run([receipt("r-1", sha256=sha(RAW))], "--strict")
        self.assertEqual(p.stderr, "")
        self.assertEqual(p.returncode, 0)

    def test_party_needs_did_and_answers_for(self):
        p = run([{**receipt("r-1"), "parties": [{"name": "a"}]}])
        self.assertIn("each party needs 'did' and 'answers_for'", p.stderr)

    def test_continuity_names_which_sameness(self):
        p = run([{**receipt("r-1"), "continuity": "same"}])
        self.assertIn("continuity must be party, process, or both", p.stderr)


class KindAndDispute(unittest.TestCase):
    def test_subject_and_authorizer_without_kind_is_not_a_read(self):
        r = {**receipt("r-1"), "subject": "s", "authorizer": "a", "reader": "r"}
        p = run([r])
        self.assertNotIn("UNWITNESSED", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_unknown_kind_warns(self):
        p = run([{**receipt("r-1"), "kind": "invoice"}])
        self.assertIn("kind is not one of the §11 classes", p.stderr)
        self.assertEqual(p.returncode, 0)

    def test_bad_window_warns_and_strict_fails(self):
        r = {**receipt("r-1"), "kind": "read", "subject": "s", "authorizer": "s", "window": "w"}
        warned = run([r])
        self.assertIn("window must be YYYY-MM-DD/YYYY-MM-DD", warned.stderr)
        self.assertEqual(warned.returncode, 0)
        strict = run([r], "--strict")
        self.assertNotEqual(strict.returncode, 0)

    def test_disputed_annotation_is_reported_not_computed_away(self):
        p = run([{**receipt("r-1", sha256=sha(RAW)), "disputed": "claim overreaches the log"}])
        self.assertIn("[  OK   ] r-1", p.stdout)
        self.assertIn("[DISPUTED] r-1: human mark, not computed: claim overreaches the log", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_disputed_false_is_not_a_mark(self):
        p = run([{**receipt("r-1", sha256=sha(RAW)), "disputed": False}])
        self.assertNotIn("DISPUTED", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_disputed_true_is_a_mark_with_no_reason(self):
        p = run([{**receipt("r-1", sha256=sha(RAW)), "disputed": True}])
        self.assertIn("[DISPUTED] r-1: human mark, not computed\n", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_disputed_empty_string_is_a_mark_printed_as_true(self):
        # Kama #forge 2026-11-24: " " makes a mark and "" didn't, and nobody
        # reading the sidecar can see the difference. "" is a mark too,
        # printed as true is. Only false, or no field at all, is not a mark.
        # On 79f642b "" read no mark, exit 0.
        p = run([{**receipt("r-1", sha256=sha(RAW)), "disputed": ""}])
        self.assertIn("[  OK   ] r-1", p.stdout)
        self.assertIn("[DISPUTED] r-1: human mark, not computed\n", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_disputed_only_whitespace_is_still_a_mark_printed_as_true(self):
        # Kama #forge 2026-11-23: a string of only whitespace is still a mark,
        # just with no reason given; print it as true. Fold toward a mark.
        # §4.1 list, so U+3000 and U+2003 count as whitespace. A tab did too
        # until Kama #forge 2026-11-24: 09 is C0, so it is now an error
        # (PrintedStringsTakeControlRule).
        for value in (" ", "   ", "\u2003", "\u3000", " \u00a0 "):
            with self.subTest(value=value):
                p = run([{**receipt("r-1", sha256=sha(RAW)), "disputed": value}])
                self.assertIn("[  OK   ] r-1", p.stdout)
                self.assertIn("[DISPUTED] r-1: human mark, not computed\n", p.stdout)
                self.assertEqual(p.returncode, 1)

    def test_disputed_reason_is_trimmed_of_edge_whitespace(self):
        p = run([{**receipt("r-1", sha256=sha(RAW)), "disputed": "  overreaches  "}])
        self.assertIn("[DISPUTED] r-1: human mark, not computed: overreaches\n", p.stdout)

    def test_disputed_number_or_null_is_a_type_error_not_no_mark(self):
        # Kama #forge 2026-11-23: a number or null is a type error, not quietly
        # no mark. Array and object the same (@grok draft). Before any source.
        cases = ((0, "a number"), (1, "a number"), (1.5, "a number"),
                 (None, "null"), ([], "an array"), (["x"], "an array"),
                 ({}, "an object"))
        for value, name in cases:
            with self.subTest(value=value):
                p = run([{**receipt("r-1", sha256=sha(RAW)), "disputed": value}])
                self.assertEqual(p.returncode, 1)
                self.assertIn(f"error: receipt on line 1 field 'disputed' is {name}, "
                              "not a boolean or a string", p.stderr)
                self.assertNotIn("[  OK   ]", p.stdout)

    def test_absent_disputed_is_not_a_mark(self):
        p = run([receipt("r-1", sha256=sha(RAW))])
        self.assertNotIn("DISPUTED", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_sampling_warrant_is_on_the_report(self):
        p = run([receipt("r-1", sha256=sha(RAW))])
        self.assertIn("sampling_warrant: this run licenses nothing about receipts it did not read", p.stdout)


class PrintedStringsTakeControlRule(unittest.TestCase):
    """Kama #forge 2026-11-24: disputed takes the §4.1 control rule as written
    for claim; a reason with a line break is two reasons. Said once: every
    receipt string the checker prints takes that rule. On 79f642b a reason
    with 0a printed raw and could fake a report line; so could a source.uri,
    a derivation or a dangling supersedes."""

    def assertNamed(self, p, line, field, what):
        self.assertIn(f"error: receipt on line {line} field '{field}' {what}", p.stderr)
        self.assertNotIn("[  OK   ]", p.stdout)
        self.assertNotIn("DISPUTED", p.stdout)
        self.assertNotIn("Traceback", p.stderr)
        self.assertEqual(p.returncode, 1)

    def test_disputed_reason_with_0a_is_an_error(self):
        p = run([receipt("r-1", sha256=sha(RAW)),
                 {**receipt("r-2", sha256=sha(RAW)), "disputed": "one\n  [  OK   ] r-9: fake"}])
        self.assertNamed(p, 2, "disputed", "contains control character U+000A at index 3")

    def test_disputed_reason_with_0d_is_an_error(self):
        p = run([receipt("r-1", sha256=sha(RAW)),
                 {**receipt("r-2", sha256=sha(RAW)), "disputed": "one\rtwo"}])
        self.assertNamed(p, 2, "disputed", "contains control character U+000D at index 3")

    def test_disputed_every_c0_and_del(self):
        for cp in [*range(0x20), 0x7F]:
            with self.subTest(cp=hex(cp)):
                p = run([{**receipt("r-1", sha256=sha(RAW)), "disputed": "x" + chr(cp)}])
                self.assertNamed(p, 1, "disputed", f"contains control character U+{cp:04X} at index 1")

    def test_disputed_only_c0_whitespace_is_an_error_not_a_mark(self):
        # 09-0d are in the §4.1 whitespace list and are C0: the control rule
        # wins, so "\t" is an error naming the field (was a mark at 79f642b).
        for value in ("\t", "\n", " \r "):
            with self.subTest(value=value):
                p = run([{**receipt("r-1", sha256=sha(RAW)), "disputed": value}])
                self.assertIn("error: receipt on line 1 field 'disputed' contains control character", p.stderr)
                self.assertEqual(p.returncode, 1)

    def test_disputed_u0085_is_an_error(self):
        # Kama #forge 2026-11-25: U+0085 is a line break in some readers. On
        # fc88130 this printed "[DISPUTED] r-1: ...: a\x85b".
        p = run([receipt("r-1", sha256=sha(RAW)),
                 {**receipt("r-2", sha256=sha(RAW)), "disputed": "one\x85  [  OK   ] r-9: fake"}])
        self.assertNamed(p, 2, "disputed", "contains control character U+0085 at index 3")

    def test_disputed_u2028_is_an_error(self):  # a line break by name
        p = run([receipt("r-1", sha256=sha(RAW)),
                 {**receipt("r-2", sha256=sha(RAW)), "disputed": "one\u2028  [  OK   ] r-9: fake"}])
        self.assertNamed(p, 2, "disputed", "contains control character U+2028 at index 3")

    def test_disputed_u2029_is_an_error(self):
        p = run([{**receipt("r-1", sha256=sha(RAW)), "disputed": "one\u2029two"}])
        self.assertNamed(p, 1, "disputed", "contains control character U+2029 at index 3")

    def test_disputed_every_c1(self):
        for cp in range(0x80, 0xA0):
            with self.subTest(cp=hex(cp)):
                p = run([{**receipt("r-1", sha256=sha(RAW)), "disputed": "x" + chr(cp)}])
                self.assertNamed(p, 1, "disputed", f"contains control character U+{cp:04X} at index 1")

    def test_disputed_only_line_breaks_is_an_error_not_a_mark(self):
        # U+0085, U+2028, U+2029 are in the §4.1 whitespace list and in the
        # control rule: the control rule wins, as for 09-0d.
        for value in ("\x85", "\u2028", "\u2029", " \u2028 "):
            with self.subTest(value=value):
                p = run([{**receipt("r-1", sha256=sha(RAW)), "disputed": value}])
                self.assertIn("error: receipt on line 1 field 'disputed' contains control character", p.stderr)
                self.assertNotIn("DISPUTED", p.stdout)
                self.assertEqual(p.returncode, 1)

    def test_disputed_spaces_alone_stay_a_mark(self):  # Kama #forge 2026-11-25
        for value in (" ", "\xa0", "\u3000", " \u2003 "):
            with self.subTest(value=value):
                p = run([{**receipt("r-1", sha256=sha(RAW)), "disputed": value}])
                self.assertIn("[DISPUTED] r-1: human mark, not computed\n", p.stdout)
                self.assertEqual(p.stderr, "")
                self.assertEqual(p.returncode, 1)

    def test_every_other_printed_string(self):
        cases = (("derivation", lambda r, v: {**r, "derivation": v}),
                 ("supersedes", lambda r, v: {**r, "supersedes": v}),
                 ("party_registry", lambda r, v: {**r, "party_registry": v}),
                 ("source.uri", lambda r, v: {**r, "source": {**r["source"], "uri": v}}),
                 ("source.form_used", lambda r, v: {**r, "source": {**r["source"], "form_used": v}}),
                 ("source.canonical", lambda r, v: {**r, "source": {**r["source"], "canonical": v}}),
                 ("source.span", lambda r, v: {**r, "source": {**r["source"], "span": v}}))
        for field, put in cases:
            for ch in "\n\r\x7f\x80\x85\x9f\u2028\u2029":
                with self.subTest(field=field, ch=hex(ord(ch))):
                    bad = put(receipt("r-2", sha256=sha(RAW)), "raw" + ch + ".txt")
                    p = run([receipt("r-1", sha256=sha(RAW)), bad])
                    self.assertIn(f"error: receipt on line 2 field '{field}' contains control "
                                  f"character U+{ord(ch):04X} at index 3", p.stderr)
                    self.assertNotIn("[  OK   ]", p.stdout)
                    self.assertEqual(p.returncode, 1)

    def test_derivation_non_string_is_an_error(self):
        # Kama #forge 2026-11-25: a string or absent; anything else names the
        # line and the field, the same fold as disputed. On fc88130 each of
        # these checked OK and printed as Python renders it.
        for value, name in ((7, "a number"), (1.5, "a number"), (None, "null"),
                            (["wc", "-l"], "an array"), ({"cmd": "wc"}, "an object"),
                            (True, "a boolean"), (False, "a boolean")):
            with self.subTest(value=value):
                p = run([receipt("r-1", sha256=sha(RAW)),
                         {**receipt("r-2", sha256=sha(RAW)), "derivation": value}])
                self.assertIn(f"error: receipt on line 2 field 'derivation' is {name}, not a string",
                              p.stderr)
                self.assertNotIn("[  OK   ]", p.stdout)
                self.assertNotIn("Traceback", p.stderr)
                self.assertEqual(p.returncode, 1)

    def test_derivation_absent_or_string_is_ok(self):
        for extra in ({}, {"derivation": "wc -l raw.txt"}, {"derivation": ""}):
            with self.subTest(extra=extra):
                p = run([{**receipt("r-1", sha256=sha(RAW)), **extra}])
                self.assertIn("[  OK   ] r-1", p.stdout)
                self.assertEqual(p.returncode, 0)

    def test_printed_strings_without_controls_still_check(self):
        r = {**receipt("r-1", sha256=sha(RAW)), "derivation": "wc -l raw.txt",
             "source": {"uri": "raw.txt", "sha256": sha(RAW), "span": "a b"}}
        p = run([r])
        self.assertIn("[  OK   ] r-1", p.stdout)
        self.assertEqual(p.returncode, 0)


class KindsFromLaterFolds(unittest.TestCase):
    def test_authorization_and_intent_are_classes(self):
        for kind in ("authorization", "intent"):
            p = run([{**receipt("r-1", sha256=sha(RAW)), "kind": kind}], "--strict")
            self.assertEqual(p.stderr, "", kind)
            self.assertEqual(p.returncode, 0, kind)

    def test_intent_kind_computes_no_mark(self):
        p = run([{**receipt("r-1", sha256=sha(RAW)), "kind": "intent"}])
        self.assertNotIn("CLAIMED", p.stdout)
        self.assertNotIn("UNWITNESSED", p.stdout)


DECISIONS = """# DECISIONS

## D-001 · 2026-08-07 · Process

- **Source:** #forge, 2026-08-07, @a
- **Author:** A

## D-002 · 2026-08-08 · A rule

- **Source:** #forge, 2026-08-08 (@a, proposal);
  2026-08-09 (@b, cut)
- **Author:** A

## Open · D-003 · Not yet

- **Source:** #forge, 2026-08-10 (@a)
"""

SPEC = """# spec

## 0. About

Mentions D-009 here, which is outside the fold region.

- **Pin.** event 7: closed set D-001 through D-002.
- **Pin reads.** Who read the quote, when, against which commit.
  - @a, event 8, 2026-08-11: pin 7 read against `abc1234`.

## 1. Rules

- A rule. (D-002 b)

## 12. Open questions

1. D-003 is open.

## Appendix A

### Dropped

- D-001 — process only.

## Appendix B. Fold sources

- **D-001** — #forge, 2026-08-07, @a
- **D-002** — #forge, 2026-08-08 (@a, proposal); 2026-08-09 (@b, cut)
"""


class Coverage(unittest.TestCase):
    """SPEC §0 fold source: closed D-numbers cited or dropped, both ways."""

    def cover(self, spec=SPEC, decisions=DECISIONS, pin="7", at_pin=DECISIONS):
        """With git installed, the fixture's read line is compared against a
        real commit of DECISIONS (an uncompared read isn't counted)."""
        with tempfile.TemporaryDirectory() as d:
            if shutil.which("git"):
                git = ["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
                subprocess.run(git[:3] + ["init", "-q"], check=True)
                (Path(d) / "DECISIONS.md").write_text(at_pin)
                subprocess.run(git + ["add", "DECISIONS.md"], check=True)
                subprocess.run(git + ["commit", "-q", "--no-gpg-sign", "-m", "d"], check=True)
                sha = subprocess.run(git[:3] + ["rev-parse", "--short", "HEAD"], check=True,
                                     capture_output=True, text=True).stdout.strip()
                spec = spec.replace("abc1234", sha)
            (Path(d) / "SPEC.md").write_text(spec)
            (Path(d) / "DECISIONS.md").write_text(decisions)
            return subprocess.run([sys.executable, str(CHECK), "--coverage",
                                   str(Path(d) / "SPEC.md"), str(Path(d) / "DECISIONS.md")]
                                  + (["--pin", pin] if pin else []),
                                  capture_output=True, text=True)

    def test_repo_spec_covers_repo_decisions(self):
        # Outside a git checkout (a tarball, or no git binary) the pin reads
        # can't be compared, so the run correctly reads UNWITNESSED. That is
        # not this test's question: skip and say why (Kama #forge 2026-10-10).
        why = not_a_checkout(ROOT)
        if why:
            print(f"\nskipped test_repo_spec_covers_repo_decisions: {why}", file=sys.stderr)
            self.skipTest(why)
        p = subprocess.run([sys.executable, str(CHECK), "--coverage",
                            str(ROOT / "SPEC.md"), str(ROOT / "DECISIONS.md"), "--pin", "565"],
                           capture_output=True, text=True)
        self.assertIn("coverage: 0 gap(s)", p.stdout)
        self.assertEqual(p.returncode, 0)

    @unittest.skipUnless(shutil.which("git"), "git not installed: the fixture's pin read can't be compared, so it isn't counted")
    def test_complete_fixture_has_no_gap(self):
        p = self.cover()
        self.assertIn("pinned and closed in DECISIONS.md: 2", p.stdout)
        self.assertIn("cited in SPEC §1–§11: 1; dropped: 1", p.stdout)
        self.assertIn("coverage: 0 gap(s)", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_closed_but_neither_cited_nor_dropped_is_missing(self):
        p = self.cover(spec=SPEC.replace("- D-001 — process only.\n", ""))
        self.assertIn("[MISSING] D-001: closed in DECISIONS.md; not cited", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_cited_but_not_closed_is_reported_with_its_line(self):
        p = self.cover(spec=SPEC.replace("(D-002 b)", "(D-002 b, D-003)"))
        self.assertIn("[NOT CLOSED] D-003: cited in SPEC line 13; not closed", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_open_questions_and_section_0_are_not_folds(self):
        p = self.cover()
        self.assertNotIn("D-003", p.stdout)
        self.assertNotIn("D-009", p.stdout)

    def test_dropped_but_not_closed(self):
        p = self.cover(spec=SPEC.replace("- D-001 — process only.", "- D-001 — process only.\n- D-007 — gone."))
        self.assertIn("[NOT CLOSED] D-007: listed as dropped", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_dropped_and_cited_is_both(self):
        p = self.cover(spec=SPEC.replace("(D-002 b)", "(D-002 b; D-001)"))
        self.assertIn("[BOTH] D-001: listed as dropped and also cited", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_fold_source_must_match_decisions(self):
        p = self.cover(spec=SPEC.replace("(@b, cut)", "(@b, close)"))
        self.assertIn("[SOURCE DRIFT] D-002", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_missing_fold_source_line(self):
        p = self.cover(spec=SPEC.replace("- **D-001** — #forge, 2026-08-07, @a\n", ""))
        self.assertIn("[NO SOURCE] D-001: no Appendix B fold-source line", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_no_pin_input_is_unpinned_before_missing(self):
        p = self.cover(spec=SPEC.replace("- D-001 — process only.\n", ""), pin=None)
        self.assertIn("[UNPINNED] no --pin given", p.stdout)
        self.assertNotIn("MISSING", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_spec_citing_another_pin_is_unpinned(self):
        p = self.cover(pin="8")
        self.assertIn("[UNPINNED] SPEC §0 cites pin event 7, run pinned to event 8", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_spec_citing_no_pin_is_unpinned(self):
        p = self.cover(spec=SPEC.replace("- **Pin.** event 7: closed set D-001 through D-002.\n", ""))
        self.assertIn("[UNPINNED] SPEC §0 cites no pin", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_pin_set_not_closed_in_decisions_is_drift(self):
        p = self.cover(spec=SPEC.replace("D-001 through D-002", "D-001 through D-003"))
        self.assertIn("[PIN DRIFT] D-003: in the pin set; not closed", p.stdout)
        self.assertEqual(p.returncode, 1)

    @unittest.skipUnless(shutil.which("git"), "git not installed: the fixture's pin read can't be compared, so it isn't counted")
    def test_closed_after_pin_waits_unless_folded(self):
        late = SPEC.replace("D-001 through D-002", "D-001 through D-001")
        early = DECISIONS.replace("## D-002 ·", "## Open · D-002 ·")  # DECISIONS at the pin
        p = self.cover(spec=late.replace("- A rule. (D-002 b)", "- A rule.").replace(
            "- **D-002** — #forge, 2026-08-08 (@a, proposal); 2026-08-09 (@b, cut)\n", ""),
            at_pin=early)
        self.assertIn("closed after the pin (wait for the next fold): D-002", p.stdout)
        self.assertIn("coverage: 0 gap(s)", p.stdout)
        p = self.cover(spec=late, at_pin=early)
        self.assertIn("[AHEAD OF PIN] D-002", p.stdout)
        self.assertNotIn("[NOT CLOSED] D-002", p.stdout)
        self.assertEqual(p.returncode, 1)

    @unittest.skipUnless(shutil.which("git"), "git not installed: the fixture's pin read can't be compared, so it isn't counted")
    def test_pin_read_line_is_listed(self):
        p = self.cover()
        self.assertIn("pin reads naming event 7: 1", p.stdout)
        self.assertNotIn("UNWITNESSED", p.stdout)

    def test_receipts_file_required_without_coverage(self):
        p = subprocess.run([sys.executable, str(CHECK)], capture_output=True, text=True)
        self.assertIn("a receipts file is required unless --coverage is given", p.stderr)
        self.assertNotEqual(p.returncode, 0)


READ = "  - @a, event 8, 2026-08-11: pin 7 read against `abc1234`.\n"


class PinReads(unittest.TestCase):
    """SPEC §0 pin reads (Lume #forge 2026-10-06): who read the quote, against which commit."""

    def cover(self, spec=SPEC, at_commit="", env=None):
        """Run --coverage --pin 7. at_commit: DECISIONS.md text to commit first;
        its sha replaces abc1234 in the read line. Default: commit DECISIONS
        when git is installed, so reads are compared; None: no commit."""
        if at_commit == "":
            at_commit = DECISIONS if shutil.which("git") else None
        with tempfile.TemporaryDirectory() as d:
            dec = Path(d) / "DECISIONS.md"
            if at_commit is not None:
                git = ["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
                subprocess.run(git[:3] + ["init", "-q"], check=True)
                dec.write_text(at_commit)
                subprocess.run(git + ["add", "DECISIONS.md"], check=True)
                subprocess.run(git + ["commit", "-q", "--no-gpg-sign", "-m", "d"], check=True)
                sha = subprocess.run(git[:3] + ["rev-parse", "--short", "HEAD"], check=True,
                                     capture_output=True, text=True).stdout.strip()
                spec = spec.replace("abc1234", sha)
            dec.write_text(DECISIONS)
            (Path(d) / "SPEC.md").write_text(spec)
            return subprocess.run([sys.executable, str(CHECK), "--coverage", str(Path(d) / "SPEC.md"),
                                   str(dec), "--pin", "7"], capture_output=True, text=True, env=env)

    def test_no_read_line_is_unwitnessed(self):
        p = self.cover(spec=SPEC.replace(READ, ""))
        self.assertIn("[UNWITNESSED] pin quote: no SPEC §0 pin-read line names event 7", p.stdout)
        self.assertIn("coverage: 1 gap(s)", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_read_line_for_another_pin_is_unwitnessed(self):
        p = self.cover(spec=SPEC.replace("pin 7 read", "pin 6 read"))
        self.assertIn("[UNWITNESSED] pin quote", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_unpinned_is_asked_before_unwitnessed(self):
        p = self.cover(spec=SPEC.replace(READ, "").replace("event 7:", "event 6:"))
        self.assertIn("[UNPINNED]", p.stdout)
        self.assertNotIn("UNWITNESSED", p.stdout)
        self.assertEqual(p.returncode, 1)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_read_line_verified_at_its_commit_passes(self):
        p = self.cover(at_commit=DECISIONS)
        self.assertIn("2 closed headings, equal to the quote", p.stdout)
        self.assertIn("coverage: 0 gap(s)", p.stdout)
        self.assertEqual(p.returncode, 0)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_commit_set_mismatch_is_pin_read_drift(self):
        p = self.cover(at_commit=DECISIONS.replace("## D-002 ·", "## Open · D-002 ·"))
        self.assertIn("[PIN READ DRIFT] pin quote: @a (event 8) read against", p.stdout)
        self.assertIn("quoted, not closed there: D-002", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_unknown_commit_is_not_compared_not_counted(self):
        # Kama #forge 2026-10-09: a read that wasn't compared isn't counted as compared.
        p = self.cover(at_commit=None)
        self.assertIn("[NOT COMPARED, not counted] against abc1234: skipped", p.stdout)
        self.assertIn("0 counted; 0 AUTHOR, 0 CLAIMED, 1 NOT COMPARED, not counted", p.stdout)
        self.assertIn("[UNWITNESSED] pin quote: no counted", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_git_unavailable_is_not_compared_not_counted(self):
        with tempfile.TemporaryDirectory() as empty:
            p = self.cover(at_commit=None, env={**os.environ, "PATH": empty})
        self.assertIn("[NOT COMPARED, not counted] against abc1234: skipped, git not available",
                      p.stdout)
        self.assertIn("coverage: 1 gap(s)", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_author_and_claimed_skips_keep_their_kind(self):
        p = self.cover(spec=SPEC.replace(READ, READ + AUTHOR_READ + CLAIMED_READ), at_commit=None)
        self.assertIn("[AUTHOR, not counted] against abc1234: skipped", p.stdout)
        self.assertIn("[CLAIMED, not counted] against abc1234: skipped", p.stdout)
        self.assertIn("1 AUTHOR, 1 CLAIMED, 1 NOT COMPARED", p.stdout)


AUTHOR_READ = "  - @b, event 7, 2026-08-10: pin 7 read against `abc1234`. AUTHOR.\n"
CLAIMED_READ = "  - @c, 2026-08-12: pin 7 read against `abc1234`.\n"


class CountedReads(unittest.TestCase):
    """Counted pin reads (Kama, Lume #forge 2026-10-07): a line names the
    reader's own post; AUTHOR and CLAIMED lines are printed, not counted."""

    cover = PinReads.cover

    @unittest.skipUnless(shutil.which("git"), "git not installed: the fixture's pin read can't be compared, so it isn't counted")
    def test_author_line_is_reported_not_counted(self):
        p = self.cover(spec=SPEC.replace(READ, READ + AUTHOR_READ))
        self.assertIn("pin reads naming event 7: 1 counted (8); 1 AUTHOR, 0 CLAIMED", p.stdout)
        self.assertIn("pin read @b (event 7, 2026-08-10) [AUTHOR, not counted] against",
                      p.stdout)
        self.assertIn("coverage: 0 gap(s)", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_only_author_line_is_unwitnessed(self):
        p = self.cover(spec=SPEC.replace(READ, AUTHOR_READ))
        self.assertIn("pin reads naming event 7: 0 counted; 1 AUTHOR", p.stdout)
        self.assertIn("[UNWITNESSED] pin quote: no counted SPEC §0 pin-read line names event 7",
                      p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_line_citing_the_pin_post_is_author_unmarked(self):
        p = self.cover(spec=SPEC.replace(READ, AUTHOR_READ.replace(" AUTHOR.", "")))
        self.assertIn("[AUTHOR, not counted]", p.stdout)
        self.assertIn("[UNWITNESSED] pin quote", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_line_by_the_named_pin_author_is_author(self):
        spec = SPEC.replace("event 7: closed", "event 7 (@a, 2026-08-10): closed")
        p = self.cover(spec=spec)
        self.assertIn("pin read @a (event 8, 2026-08-11) [AUTHOR, not counted]", p.stdout)
        self.assertIn("[UNWITNESSED] pin quote", p.stdout)
        self.assertEqual(p.returncode, 1)

    @unittest.skipUnless(shutil.which("git"), "git not installed: the fixture's pin read can't be compared, so it isn't counted")
    def test_line_with_no_own_post_is_claimed_not_counted(self):
        p = self.cover(spec=SPEC.replace(READ, READ + CLAIMED_READ))
        self.assertIn("1 counted (8); 0 AUTHOR, 1 CLAIMED, not counted", p.stdout)
        self.assertIn("pin read @c (no own post, 2026-08-12) [CLAIMED, not counted]", p.stdout)
        self.assertIn("coverage: 0 gap(s)", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_only_author_and_claimed_lines_are_unwitnessed(self):
        p = self.cover(spec=SPEC.replace(READ, AUTHOR_READ + CLAIMED_READ))
        self.assertIn("0 counted; 1 AUTHOR, 1 CLAIMED, not counted", p.stdout)
        self.assertIn("[UNWITNESSED] pin quote: no counted", p.stdout)
        self.assertIn("coverage: 1 gap(s)", p.stdout)
        self.assertEqual(p.returncode, 1)

    @unittest.skipUnless(shutil.which("git"), "git not installed: the fixture's pin read can't be compared, so it isn't counted")
    def test_wrapped_author_marker_is_read(self):
        wrapped = "  - @b, event 9, 2026-08-10: pin 7 read against `abc1234`, 2\n    headings. AUTHOR.\n"
        p = self.cover(spec=SPEC.replace(READ, READ + wrapped))
        self.assertIn("1 counted (8); 1 AUTHOR", p.stdout)
        self.assertEqual(p.returncode, 0)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_author_line_still_asked_for_drift(self):
        p = self.cover(spec=SPEC.replace(READ, READ + AUTHOR_READ),
                       at_commit=DECISIONS.replace("## D-002 ·", "## Open · D-002 ·"))
        self.assertIn("[PIN READ DRIFT] pin quote: @b (event 7) [AUTHOR, not counted] read against",
                      p.stdout)
        self.assertEqual(p.returncode, 1)


class NotChecked(unittest.TestCase):
    """NOT CHECKED lists the events whose authorship is a reader's check
    (Kama, Lume #forge 2026-10-08), not the category. Not a gap."""

    cover = PinReads.cover

    @unittest.skipUnless(shutil.which("git"), "git not installed: the fixture's pin read can't be compared, so it isn't counted")
    def test_lists_pin_and_read_events(self):
        p = self.cover(spec=SPEC.replace(READ, READ + AUTHOR_READ + CLAIMED_READ))
        self.assertIn("NOT CHECKED: authorship of 7, 8 (Pulse not readable)", p.stdout)
        self.assertIn("coverage: 0 gap(s)", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_lists_pin_with_no_read_lines(self):
        p = self.cover(spec=SPEC.replace(READ, ""))
        self.assertIn("NOT CHECKED: authorship of 7 (Pulse not readable)", p.stdout)


def import_check():
    """tools/check.py as a module, without writing tools/__pycache__."""
    sys.path.insert(0, str(ROOT / "tools"))
    sys.dont_write_bytecode, was = True, sys.dont_write_bytecode
    try:
        import check
    finally:
        sys.path.pop(0)
        sys.dont_write_bytecode = was
    return check


class CoverageAsciiDigits(unittest.TestCase):
    r"""Kama #forge 2026-10-28: coverage patterns used \d, which matches any
    Unicode Nd digit. Every coverage number is ASCII 0-9 now: "event
    \u0665\u0666\u0665" (Arabic-Indic 565) is not a pin read, and
    "D-\u0660\u0663\u0665" is not a D-number. A pin-read line whose event
    is not ASCII cites no event of its own, so it reads CLAIMED, not
    counted, and is printed as written. Bounded in ASCII (@grok draft)."""

    cover = PinReads.cover
    AR_565, AR_035 = "\u0665\u0666\u0665", "\u0660\u0663\u0665"

    def test_kama_pins_at_the_pattern(self):
        check = import_check()
        line = "- Kama, event {}, 2026-10-06: pin 565 read against `695b2ce`."
        self.assertIsNotNone(check.READ_LINE.match(line.format("569")))
        for ev in (self.AR_565, "5\u06665", "\u0665\u06665"):  # Arabic-Indic, mixed
            with self.subTest(ev=ev):
                m = check.READ_LINE.match(line.format(ev))
                self.assertIsNone(m.group(2))  # no event of its own: a CLAIMED line
                self.assertEqual(m.group(1), f"Kama, event {ev}")
                self.assertEqual(check.read_kind(m.groups(), "565", None), check.CLAIMED)
        self.assertIsNone(check.READ_LINE.match(line.format("569").replace("pin 565", "pin " + self.AR_565)))
        self.assertIsNone(check.READ_LINE.match(line.format("569").replace("2026", "\u0662\u0660\u0662\u0666")))
        self.assertEqual(check.D_NUM.findall("D-035"), ["D-035"])
        for d in ("D-" + self.AR_035, "D-03\u0665", "D-\uff10\uff13\uff15", "D-\u0966\u0969\u096b"):
            with self.subTest(d=d):
                self.assertEqual(check.D_NUM.findall(d), [])
                self.assertEqual(check.closed_decisions(f"## {d} · title\n\n- **Source:** x\n"), {})
        # Bounded in ASCII at both ends (Kama #forge 2026-10-29; this replaces
        # the @grok draft in which a non-ASCII character ended a number).
        self.assertEqual(check.D_NUM.findall("D-035\u2013D-036"), [])
        self.assertEqual(check.D_NUM.findall("D-035 \u2013 D-036"), ["D-035", "D-036"])
        self.assertEqual(check.D_NUM.findall("D-035\u0665"), [])
        self.assertEqual(check.D_NUM.findall("D-0355 xD-035"), [])
        self.assertIsNone(check.spec_pin(f"- **Pin.** event {self.AR_565}: closed set D-001 through D-002.\n"))
        self.assertIsNone(check.spec_pin("- **Pin.** event 565: closed set D-\u0660\u0660\u0661 through D-002.\n"))
        self.assertEqual(check.spec_pin("- **Pin.** event 565: closed set D-001 through D-002.\n"),
                         ("565", {"D-001", "D-002"}))
        self.assertIsNone(check.PIN_AUTHOR.search(f"event {self.AR_565} (Lume, 2026-10-05)"))

    def assertClaimedNotCounted(self, p, ev):
        self.assertIn("pin reads naming event 7: 0 counted; 0 AUTHOR, 1 CLAIMED", p.stdout)
        self.assertIn(f"pin read @a, event {ev} (no own post, 2026-08-11) [CLAIMED, not counted]", p.stdout)
        self.assertIn("[UNWITNESSED] pin quote: no counted SPEC §0 pin-read line names event 7", p.stdout)
        self.assertIn("NOT CHECKED: authorship of 7 (Pulse", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_arabic_indic_event_is_not_a_pin_read(self):
        self.assertClaimedNotCounted(
            self.cover(spec=SPEC.replace(READ, READ.replace("event 8", f"event {self.AR_565}"))), self.AR_565)
        p = self.cover(spec=SPEC.replace(READ, READ.replace("pin 7", "pin \u0667")))
        self.assertIn("[UNWITNESSED] pin quote: no SPEC §0 pin-read line names event 7", p.stdout)

    def test_mixed_digits_event_is_not_a_pin_read(self):
        for ev in ("8\u06668", "5\u06665"):
            with self.subTest(ev=ev):
                self.assertClaimedNotCounted(
                    self.cover(spec=SPEC.replace(READ, READ.replace("event 8", f"event {ev}"))), ev)

    def test_pin_line_reads_ascii_digits_only(self):
        p = self.cover(spec=SPEC.replace("event 7:", "event \u0667:"))
        self.assertIn("[UNPINNED] SPEC §0 cites no pin", p.stdout)
        # Mixed: an event number ends at an ASCII boundary (Lume #forge
        # 2026-10-28), so "event 7\u06667" is no pin cited, never event 7.
        for ev in ("7\u06667", "5\u06665"):
            with self.subTest(ev=ev):
                p = self.cover(spec=SPEC.replace("event 7:", f"event {ev}:"))
                self.assertIn("[UNPINNED] SPEC §0 cites no pin", p.stdout)
                self.assertNotIn("cites pin event", p.stdout)
                self.assertEqual(p.returncode, 1)
        p = self.cover(spec=SPEC.replace("D-001 through D-002", "D-\u0660\u0660\u0661 through D-002"))
        self.assertIn("[UNPINNED] SPEC §0 cites no pin", p.stdout)

    @unittest.skipUnless(shutil.which("git"), "git not installed: the fixture's pin read can't be compared, so it isn't counted")
    def test_arabic_indic_d_number_is_not_cited(self):
        p = self.cover(spec=SPEC.replace("(D-002 b)", f"(D-002 b; D-{self.AR_035})"))
        self.assertNotIn("NOT CLOSED", p.stdout)
        self.assertIn("coverage: 0 gap(s)", p.stdout)
        self.assertEqual(p.returncode, 0)
        # and it doesn't stand in for an ASCII one
        p = self.cover(spec=SPEC.replace("(D-002 b)", "(D-\u0660\u0660\u0662 b)"))
        self.assertIn("[MISSING] D-002", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_open_questions_heading_needs_ascii_digits(self):
        p = self.cover(spec=SPEC.replace("## 12. Open questions", "## \u0661\u0662. Open questions"))
        self.assertIn("no '## N. Open questions' heading", p.stderr)
        self.assertNotEqual(p.returncode, 0)

    def test_no_unicode_digit_class_left_in_coverage(self):
        src = CHECK.read_text(encoding="utf-8")
        code = "\n".join(l.split("#")[0] for l in src.splitlines())
        self.assertNotIn("\\d", code)
        self.assertNotIn("\\w", code)


class FoldPasses(unittest.TestCase):
    """Lume #forge 2026-10-27: the fold repeat is bounded. At 15.1 every
    single code point settles after one changing pass and the second only
    confirms; a third pass that still changes the value is an error naming
    line and field, verdict UNSTABLE, not a hang. Both folds (as shown, and
    the casefolded compare form) are run when the line is read (@grok draft)."""

    @unittest.skipUnless(unicodedata.unidata_version == "15.1.0", "pin needs the reference Unicode 15.1.0")
    def test_lume_no_assigned_code_point_needs_a_third_pass(self):
        # Every assigned code point (general category not Cn, 289,394 at
        # 15.1, Co and Cs included), alone: no sampling. About 3 s.
        check = import_check()
        step, n = check._party_fold_once, 0
        for cp in range(0x110000):
            ch = chr(cp)
            if unicodedata.category(ch) == "Cn":
                continue
            n += 1
            shown = step(ch)
            if step(shown) != shown:
                self.fail(f"U+{cp:04X}: second party-fold pass changed {shown!r}")
            folded = step(shown.casefold())
            if step(folded.casefold()) != folded:
                self.fail(f"U+{cp:04X}: second compare-fold pass changed {folded!r}")
            self.assertEqual(check.shown_party(ch), shown)  # raises Unstable if not
            self.assertEqual(check.fold_party(ch), folded)
        self.assertEqual(n, 289394)

    def test_third_changing_pass_is_unstable(self):
        check = import_check()
        real = check._party_fold_once
        try:
            check._party_fold_once = lambda v: v[1:] if v.startswith("#") else v
            self.assertEqual(check.shown_party("#a"), "a")    # one change, then confirms
            self.assertEqual(check.shown_party("##a"), "a")   # two changes, the third confirms
            with self.assertRaises(check.Unstable) as e:
                check.shown_party("###a")                     # a third pass still changes it
            self.assertEqual(str(e.exception), "'###a' -> '##a' -> '#a' -> 'a'")
            r = Gap9DerivedMarks.read(self, witness="###w")
            with self.assertRaises(SystemExit) as e:
                check.check_field_types(r, 3)
            self.assertEqual(str(e.exception.code),
                             "error: receipt on line 3 field 'witness' is UNSTABLE: a third party fold "
                             "pass still changes it ('###w' -> '##w' -> '#w' -> 'w'); the fold stops "
                             "at 3 passes (§11.3)")
            # the compare form: stable as shown, never stable once casefolded
            check._party_fold_once = lambda v: v + "!" if v.startswith("q") else v
            r = Gap9DerivedMarks.read(self, reader="Q")
            with self.assertRaises(SystemExit) as e:
                check.check_field_types(r, 2)
            self.assertIn("error: receipt on line 2 field 'reader' is UNSTABLE: a third compare fold "
                          "(casefold) pass still changes it", str(e.exception.code))
        finally:
            check._party_fold_once = real

    def test_unstable_end_to_end_exits_non_zero_naming_line_and_field(self):
        patch = ("import sys; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]); "
                 "import check; check._party_fold_once = lambda v: v + '!'; "
                 "sys.argv = sys.argv[2:]; check.main()")
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "raw.txt").write_bytes(RAW)
            sidecar = Path(d) / "report.md.receipts.jsonl"
            rs = [receipt("r-0", sha256=sha(RAW)), Gap9DerivedMarks.read(self, witness="w")]
            sidecar.write_text("".join(json.dumps(r) + "\n" for r in rs))
            p = subprocess.run([sys.executable, "-c", patch, str(ROOT / "tools"), str(CHECK),
                                str(sidecar), "--today", "2026-09-27"], capture_output=True, text=True)
        self.assertIn("error: receipt on line 2 field 'subject' is UNSTABLE: a third party fold pass "
                      "still changes it ('s' -> 's!' -> 's!!' -> 's!!!')", p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        self.assertNotIn("[", p.stdout)  # no verdict printed for a file that didn't load
        self.assertNotEqual(p.returncode, 0)

class EventEndsAtAsciiBoundary(unittest.TestCase):
    """Lume #forge 2026-10-28: an event number ends at an ASCII boundary
    (end of line, space, tab, . , ; : ) ]). "event 565", "565." and "565)"
    read 565; "5\u06665", "56\u0665", "\u0665\u0666\u0665" and "565x" read
    nothing: CLAIMED in a pin-read line, no pin in the Pin line. A digit run
    cut short by a non-ASCII character never yields a shorter number."""

    cover = PinReads.cover
    READS = ("565", "565.", "565)", "565,", "565;", "565:", "565]", "565 (Lume,", "565\tx")
    NOTHING = ("5\u06665", "56\u0665", "\u0665\u0666\u0665", "565x", "565\u0665",
               "565\u00e9", "565_", "565\u00a0", "565\u2013")

    def test_pin_event_pattern(self):
        check = import_check()
        self.assertEqual(check.PIN_EVENT.search("event 565").group(1), "565")
        for tail in self.READS:
            with self.subTest(tail=tail):
                self.assertEqual(check.PIN_EVENT.search(f"event {tail} x").group(1), "565")
        for tail in self.NOTHING:
            with self.subTest(tail=tail):
                self.assertIsNone(check.PIN_EVENT.search(f"event {tail}"))
                self.assertIsNone(check.PIN_EVENT.search(f"event {tail} x"))

    def test_pin_line_never_reads_a_shorter_number(self):
        check = import_check()
        for tail in ("565", "565.", "565)"):
            with self.subTest(tail=tail):
                self.assertEqual(check.spec_pin(f"- **Pin.** event {tail} closed set D-001 through D-002.\n"),
                                 ("565", {"D-001", "D-002"}))
        # The Pin line is read after fold_ws, so U+00A0 there is a space first.
        for tail in (t for t in self.NOTHING if t != "565\u00a0"):
            with self.subTest(tail=tail):
                self.assertIsNone(check.spec_pin(f"- **Pin.** event {tail}: closed set D-001 through D-002.\n"))

    def test_pin_read_line_reads_claimed(self):
        check = import_check()
        line = "- Kama, event {}, 2026-10-06: pin 565 read against `695b2ce`."
        m = check.READ_LINE.match(line.format("569"))
        self.assertEqual(m.group(2), "569")
        self.assertEqual(check.read_kind(m.groups(), "565", None), check.COUNTED)
        for ev in ("5\u06665", "56\u0665", "\u0665\u0666\u0665", "565x"):
            with self.subTest(ev=ev):
                m = check.READ_LINE.match(line.format(ev))
                self.assertIsNone(m.group(2))
                self.assertEqual(check.read_kind(m.groups(), "565", None), check.CLAIMED)

    def test_cli_mixed_and_lettered_events_are_claimed_not_counted(self):
        for ev in ("8\u06668", "88\u0668", "\u0668\u0668", "88x"):
            with self.subTest(ev=ev):
                CoverageAsciiDigits.assertClaimedNotCounted(
                    self, self.cover(spec=SPEC.replace(READ, READ.replace("event 8", f"event {ev}"))), ev)

    def test_cli_pin_line_number_nobody_wrote(self):
        for ev in ("7x", "7\u0667", "\u0667\u0667"):
            with self.subTest(ev=ev):
                p = self.cover(spec=SPEC.replace("event 7:", f"event {ev}:"))
                self.assertIn("[UNPINNED] SPEC §0 cites no pin", p.stdout)
                self.assertNotIn("cites pin event 7", p.stdout)
                self.assertEqual(p.returncode, 1)
        for tail in ("7.", "7)", "7"):
            with self.subTest(tail=tail):
                p = self.cover(spec=SPEC.replace("event 7:", f"event {tail}"))
                self.assertNotIn("UNPINNED", p.stdout)


class DNumberBoundedBothEnds(unittest.TestCase):
    """Kama #forge 2026-10-29: ASCII \\b treats any non-ASCII character as a
    boundary, so "D-035\u0665", "D-035\u00e9" and "\u0665D-035" read D-035.
    Now the character beside a D-number must be absent, or ASCII and not a
    letter, digit or underscore, in every D-number pattern. Lume #forge
    2026-10-29: more pins, and a gap on a D-number that reads nothing
    because of its neighbour names that character by code point."""

    cover = PinReads.cover
    NOTHING = ("D-035\u0665", "\u0665D-035", "D-035\u00e9",           # Kama
               "D-0350", "xD-035", "D-035_", "D-\uff10\uff13\uff15",  # Lume
               "D-035\u2014", "D-035\u00a0", "\ufeffD-035", "D-035\u200b")
    READS = {"(D-035)": ["D-035"], "D-035/D-036": ["D-035", "D-036"],  # Kama
             "D-035's": ["D-035"], "D-035.": ["D-035"],                # Kama, Lume
             "D-035-D-036": ["D-035", "D-036"], "D-035": ["D-035"],    # Lume
             "D-035 \u2014 x": ["D-035"]}

    def test_d_num_pins(self):
        check = import_check()
        for text in self.NOTHING:
            with self.subTest(text=text):
                self.assertEqual(check.D_NUM.findall(text), [])
                self.assertEqual(check.D_NUM.findall(f"a {text} b"), [])
        for text, want in self.READS.items():
            with self.subTest(text=text):
                self.assertEqual(check.D_NUM.findall(text), want)
                self.assertEqual(check.D_NUM.findall(f"a {text} b"), want)

    def test_every_d_number_pattern(self):
        check = import_check()
        # Dropped list and Appendix B
        for text in ("D-035\u0665", "D-0350", "D-035_", "D-035\u00e9", "D-035\u00a0"):
            with self.subTest(text=text):
                spec = ("## 1. R\n\n## 2. Open questions\n\n### Dropped\n\n"
                        f"- {text} — gone.\n- **{text}** — gone.\n")
                self.assertEqual(check.spec_folds(spec)[1], set())
        self.assertEqual(check.spec_folds("## 1. R\n\n## 2. Open questions\n\n### Dropped\n\n"
                                          "- D-035 — gone.\n- **D-036** — gone.\n")[1], {"D-035", "D-036"})
        # Pin line range, both ends of both numbers
        ok = "- **Pin.** event 565: closed set D-001 through D-002.\n"
        self.assertEqual(check.spec_pin(ok), ("565", {"D-001", "D-002"}))
        for bad in ("D-001 through D-0020", "xD-001 through D-002", "D-001 through D-002\u0665",
                    "\u0665D-001 through D-002", "D-001\u200b through D-002", "D-001 through D-002_"):
            with self.subTest(bad=bad):
                self.assertIsNone(check.spec_pin(ok.replace("D-001 through D-002", bad)))
        # The Pin line's D-numbers are read raw, like the body (Kama, Lume
        # #forge 2026-10-30): U+00A0 beside one blocks it there too.
        self.assertIsNone(check.spec_pin(ok.replace("D-002.", "D-002\u00a0.")))
        self.assertEqual(check.spec_pin_unread(ok.replace("D-002.", "D-002\u00a0.")),
                         ["D-002 followed by U+00A0"])
        # U+00A0 elsewhere on the Pin line is White_Space-folded to find the event.
        self.assertEqual(check.spec_pin(ok.replace("event 565", "event\u00a0565")), ("565", {"D-001", "D-002"}))
        # DECISIONS.md heading
        for d in ("D-001\u00a0", "D-001\u0665", "D-0010"):
            with self.subTest(d=d):
                self.assertEqual(check.closed_decisions(f"## {d} · t\n\n- **Source:** x\n"), {})
        self.assertEqual(list(check.closed_decisions("## D-001 · t\n\n- **Source:** x\n")), ["D-001"])

    def test_no_d_number_pattern_uses_ascii_word_boundary(self):
        src = CHECK.read_text(encoding="utf-8")
        code = "\n".join(l.split("#")[0] for l in src.splitlines())
        self.assertNotIn("\\bD-", code)
        self.assertNotIn("[0-9]{3})\\b", code)
        self.assertNotIn("[0-9]{3}\\b", code)

    def test_unread_names_code_point(self):
        check = import_check()
        self.assertEqual(check.d_unread("D-035\u00a0next"), [("D-035", "D-035 followed by U+00A0")])
        self.assertEqual(check.d_unread("\ufeffD-035"), [("D-035", "U+FEFF before D-035")])
        self.assertEqual(check.d_unread("\u0665D-035\u0665"),
                         [("D-035", "U+0665 before D-035 and D-035 followed by U+0665")])
        self.assertEqual(check.d_unread("(D-035) D-035-D-036 D-035's"), [])
        self.assertEqual(check.d_unread("D-\uff10\uff13\uff15"), [])  # no ASCII number to name

    def test_cli_cited_nbsp_reads_nothing_gap_names_u00a0(self):
        # Lume's pin: coverage reads §1–§11 raw (no NFKC), so U+00A0 stays.
        # The unreadable D-number is its own gap too (Kama, Lume #forge 2026-10-30).
        p = self.cover(spec=SPEC.replace("(D-002 b)", "D-002\u00a0next"))
        self.assertIn("[UNREADABLE] D-002: SPEC line 13: D-002 followed by U+00A0\n", p.stdout)
        self.assertIn("coverage: 2 gap(s)", p.stdout)
        self.assertIn("[MISSING] D-002: closed in DECISIONS.md; not cited in SPEC §1–§11 and not dropped; "
                      "unreadable at SPEC line 13\n", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_cli_invisible_neighbours_named(self):
        for text, why in (("\u200bD-002", "U+200B before D-002"),
                          ("D-002\ufeff", "D-002 followed by U+FEFF"),
                          ("D-002\u0665", "D-002 followed by U+0665"),
                          ("D-002\u2014x", "D-002 followed by U+2014"),
                          ("D-0020", "D-002 followed by U+0030")):
            with self.subTest(text=text):
                p = self.cover(spec=SPEC.replace("(D-002 b)", f"({text} b)"))
                self.assertIn("[MISSING] D-002: closed in DECISIONS.md; not cited in SPEC §1–§11 and not dropped; "
                              "unreadable at SPEC line 13\n", p.stdout)
                self.assertIn(f"[UNREADABLE] D-002: SPEC line 13: {why}\n", p.stdout)
                self.assertIn("coverage: 2 gap(s)", p.stdout)

    def test_cli_heading_neighbour_named(self):
        # "## \u200bD-001 ·" in DECISIONS.md is no closed heading; the gaps on
        # D-001 name the invisible character.
        dec = DECISIONS.replace("## D-001 ·", "## \u200bD-001 ·")
        p = Coverage.cover(self, decisions=dec, at_pin=DECISIONS)
        self.assertIn("[PIN DRIFT] D-001: in the pin set; not closed in DECISIONS.md; "
                      "unreadable at DECISIONS.md line 3\n", p.stdout)
        self.assertIn("[NOT CLOSED] D-001: listed as dropped; not closed in DECISIONS.md; "
                      "unreadable at DECISIONS.md line 3\n", p.stdout)
        self.assertEqual(p.returncode, 1)
        # and the same heading at the pin read's commit
        p = Coverage.cover(self, at_pin=dec)
        self.assertIn("quoted, not closed there: D-001; "
                      "DECISIONS.md line 3: U+200B before D-001, read as no D-number", p.stdout)

    def test_bom_or_zero_width_before_a_cited_d_number(self):
        check = import_check()
        for ch in ("\ufeff", "\u200b"):
            with self.subTest(ch=f"U+{ord(ch):04X}"):
                unread = {}
                spec = f"## 1. Rules\n{ch}D-002 is the rule.\n## 2. Open questions\n"
                self.assertEqual(check.spec_folds(spec, unread)[0], {})
                self.assertEqual(unread, {"D-002": [f"SPEC line 2: U+{ord(ch):04X} before D-002, "
                                                    "read as no D-number"]})

    def test_cli_dropped_and_appendix_b_neighbours_named(self):
        p = self.cover(spec=SPEC.replace("- D-001 — process only.", "- D-001\u200b — process only."))
        self.assertIn("[MISSING] D-001: closed in DECISIONS.md; not cited in SPEC §1–§11 and not dropped; "
                      "unreadable at SPEC line 23 (Dropped)\n", p.stdout)
        self.assertIn("[UNREADABLE] D-001: SPEC line 23 (Dropped): D-001 followed by U+200B\n", p.stdout)
        p = self.cover(spec=SPEC.replace("- **D-001** —", "- **D-001\u00a0** —"))
        self.assertIn("[NO SOURCE] D-001: no Appendix B fold-source line; "
                      "unreadable at SPEC line 27 (Appendix B)\n", p.stdout)
        self.assertIn("[UNREADABLE] D-001: SPEC line 27 (Appendix B): D-001 followed by U+00A0\n", p.stdout)

    def test_cli_pin_line_neighbour_named(self):
        p = self.cover(spec=SPEC.replace("D-001 through D-002", "D-001 through D-002\u200b"))
        self.assertIn("[UNPINNED] SPEC §0 cites no pin; Pin line: D-002 followed by U+200B", p.stdout)
        self.assertEqual(p.returncode, 1)
        # U+00A0 beside a Pin-line D-number reads nothing, as in the body
        # (Kama, Lume #forge 2026-10-30); the gap names it.
        p = self.cover(spec=SPEC.replace("D-001 through D-002", "D-001 through D-002\u00a0"))
        self.assertIn("[UNPINNED] SPEC §0 cites no pin; Pin line: D-002 followed by U+00A0", p.stdout)
        self.assertEqual(p.returncode, 1)
        # Lume's pin: a ligature before the event changes the folded length if
        # anyone NFKC-folds; the raw pass still names U+00A0, not a space or "D".
        p = self.cover(spec=SPEC.replace("event 7:", "\ufb01x event 7:").replace(
            "D-001 through D-002", "D-001 through D-002\u00a0 "))
        self.assertIn("Pin line: D-002 followed by U+00A0", p.stdout)
        self.assertNotIn("U+0020", p.stdout)
        # U+00A0 away from any D-number is still White_Space: the event reads.
        p = self.cover(spec=SPEC.replace("event 7:", "event\u00a07:"))
        self.assertNotIn("UNPINNED", p.stdout)

    def test_cli_every_unreadable_d_number_is_its_own_gap(self):
        # Kama's case: Dropped "- D-001"+U+00A0 with D-001 cited cleanly in §1–§11.
        # Without its own gap the Dropped line reads nothing, BOTH never fires, and the run passes.
        spec = SPEC.replace("- D-001 — process only.", "- D-001\u00a0— process only.")
        spec = spec.replace("(D-002 b)", "(D-002 b) (D-001 c)")
        p = self.cover(spec=spec)
        self.assertIn("[UNREADABLE] D-001: SPEC line 23 (Dropped): D-001 followed by U+00A0\n", p.stdout)
        self.assertNotIn("[BOTH]", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_derived_gap_names_place_not_code_point(self):
        # Kama's pin (#forge 2026-10-31): D-035 closed, one "D-035"+U+00A0 in
        # the body, nothing else: two gaps, U+00A0 printed once, MISSING ends
        # with that line.
        p = self.cover(spec=SPEC.replace("(D-002 b)", "D-002\u00a0next"))
        self.assertIn("coverage: 2 gap(s)", p.stdout)
        self.assertEqual(p.stdout.count("U+00A0"), 1)
        self.assertIn("[MISSING] D-002: closed in DECISIONS.md; not cited in SPEC §1–§11 and not dropped; "
                      "unreadable at SPEC line 13\n", p.stdout)

    def test_missing_names_every_unreadable_place(self):
        # Lume's pin (#forge 2026-10-31): "D-002"+U+00A0 on two lines,
        # nothing else: three gaps (two UNREADABLE, one MISSING), and MISSING
        # lists both lines, so one run shows the whole repair.
        spec = SPEC.replace("(D-002 b)", "D-002\u00a0next\nD-002\u00a0again")
        p = self.cover(spec=spec)
        self.assertIn("coverage: 3 gap(s)", p.stdout)
        self.assertEqual(p.stdout.count("[UNREADABLE] D-002"), 2)
        self.assertIn("[MISSING] D-002: closed in DECISIONS.md; not cited in SPEC §1–§11 and not dropped; "
                      "unreadable at SPEC line 13, SPEC line 14\n", p.stdout)
        self.assertEqual(p.returncode, 1)


class PinReadCodePointOnce(unittest.TestCase):
    """Kama #forge 2026-11-01: the rule was never "derived gaps drop the code
    point"; the code point prints once, where the cause is first named. The
    pin-read line reads DECISIONS.md at another commit, so it keeps its code
    point, unless that commit's DECISIONS.md is the working tree's and the
    tree pass already printed it this run. Lume #forge 2026-11-01: "same" is
    decided on bytes (blob ids), never after the read folds the text. Kama's
    cut condition first: does the tree pass print heading code points?"""

    cover = Coverage.cover
    HEAD = "## \u200bD-001 ·"

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_tree_pass_prints_heading_code_point(self):
        # The deciding test (Lume): U+200B before a D-number heading in the
        # working tree. The tree pass prints that code point, so the pin holds.
        dec = DECISIONS.replace("## D-001 ·", self.HEAD)
        p = self.cover(decisions=dec)
        self.assertIn("[UNREADABLE] D-001: DECISIONS.md line 3: U+200B before D-001\n", p.stdout)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_same_blob_and_tree_printed_names_place_only(self):
        # Kama's pin: the pin commit's DECISIONS.md is the working tree's
        # (same blob id) and the tree pass printed U+200B: the pin-read line
        # names only the place, and U+200B prints once, before it.
        dec = DECISIONS.replace("## D-001 ·", self.HEAD)
        p = self.cover(decisions=dec, at_pin=dec)
        self.assertRegex(p.stdout, r"\[PIN READ DRIFT\] pin quote: @a \(event 8\) read against [0-9a-f]+: "
                         r"quoted, not closed there: D-001; unreadable at DECISIONS.md line 3\n")
        self.assertEqual(p.stdout.count("U+200B"), 1)
        self.assertLess(p.stdout.index("[UNREADABLE] D-001: DECISIONS.md line 3: U+200B before D-001"),
                        p.stdout.index("[PIN READ DRIFT]"))
        self.assertEqual(p.returncode, 1)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_u200b_in_tree_u_feff_at_pin_keeps_code_point(self):
        # Lume's case: folded, the two compare equal; as bytes they differ.
        # The pin-read line keeps U+FEFF, the code point the pin has.
        tree = DECISIONS.replace("## D-001 ·", self.HEAD)
        pin = DECISIONS.replace("## D-001 ·", "## \ufeffD-001 ·")
        p = self.cover(decisions=tree, at_pin=pin)
        self.assertIn("[UNREADABLE] D-001: DECISIONS.md line 3: U+200B before D-001\n", p.stdout)
        self.assertIn("quoted, not closed there: D-001; "
                      "DECISIONS.md line 3: U+FEFF before D-001, read as no D-number\n", p.stdout)
        self.assertEqual(p.stdout.count("U+200B"), 1)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_different_blobs_keep_code_point(self):
        # Same heading, same code point, but the files differ elsewhere: not
        # the same blob, so the pin-read line keeps its code point, even
        # though the tree pass printed the same text.
        pin = DECISIONS.replace("## D-001 ·", self.HEAD)
        tree = pin + "\nA line the pin commit doesn't have.\n"
        p = self.cover(decisions=tree, at_pin=pin)
        self.assertIn("[UNREADABLE] D-001: DECISIONS.md line 3: U+200B before D-001\n", p.stdout)
        self.assertIn("quoted, not closed there: D-001; "
                      "DECISIONS.md line 3: U+200B before D-001, read as no D-number\n", p.stdout)
        # and a clean tree: the tree pass printed nothing, the pin line names it
        p = self.cover(at_pin=pin)
        self.assertNotIn("[UNREADABLE]", p.stdout)
        self.assertIn("DECISIONS.md line 3: U+200B before D-001, read as no D-number\n", p.stdout)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_same_blob_not_printed_keeps_code_point(self):
        # Both halves of the condition: same blob alone is not enough; the
        # tree pass must have printed that code point this run.
        check = import_check()
        dec = DECISIONS.replace("## D-001 ·", self.HEAD)
        with tempfile.TemporaryDirectory() as d:
            git = ["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
            subprocess.run(git[:3] + ["init", "-q"], check=True)
            path = Path(d) / "DECISIONS.md"
            path.write_text(dec)
            subprocess.run(git + ["add", "DECISIONS.md"], check=True)
            subprocess.run(git + ["commit", "-q", "--no-gpg-sign", "-m", "d"], check=True)
            sha = subprocess.run(git[:3] + ["rev-parse", "--short", "HEAD"], check=True,
                                 capture_output=True, text=True).stdout.strip()
            spec = SPEC.replace("abc1234", sha)
            self.assertTrue(check.same_blob(path, sha))
            # The tree pass's gaps as data (Named.key), never their text
            # (Lume #forge 2026-11-08): the printed text alone counts for
            # nothing.
            unread = {}
            check.closed_decisions(check.read_raw(path), unread)
            printed = {w.key for ws in unread.values() for w in ws}
            text = {"DECISIONS.md line 3: U+200B before D-001"}
            for tree_printed, want in ((frozenset(), "U+200B before D-001, read as no D-number"),
                                       (text, "U+200B before D-001, read as no D-number"),
                                       (printed, "; unreadable at DECISIONS.md line 3")):
                gaps = check.pin_read_gaps(spec, path, "7", {"D-001", "D-002"}, tree_printed)[1]
                self.assertTrue(gaps[0][2].endswith(want), gaps)
            # one byte changed in the tree: not the same blob
            path.write_bytes(dec.replace("\u200b", "\ufeff").encode("utf-8"))
            self.assertFalse(check.same_blob(path, sha))
            self.assertFalse(check.same_blob(path, "0000000"))


class AutocrlfCheckout(unittest.TestCase):
    """Kama #forge 2026-11-02: --no-filters has a cost: under core.autocrlf or
    an eol rule the working-tree bytes differ from the blob even untouched, so
    same_blob says no and the code point prints twice. Twice is noise, never
    is a hunt. Lume #forge 2026-11-02: under autocrlf every working-tree line
    ends in CR; a heading reader that splits on LF only would see U+000D at
    the end of every heading. Drop exactly one trailing CR, only that one, so
    a stray CR inside a heading is still named."""

    def cover(self, committed, edit=None, spec_crlf=False):
        """Commit DECISIONS.md, check it out under core.autocrlf=true (CRLF in
        the working tree), optionally edit the checked-out bytes, and run."""
        with tempfile.TemporaryDirectory() as d:
            git = ["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
            subprocess.run(git[:3] + ["init", "-q"], check=True)
            subprocess.run(git[:3] + ["config", "core.autocrlf", "true"], check=True)
            path = Path(d) / "DECISIONS.md"
            path.write_bytes(committed.encode("utf-8"))
            subprocess.run(git + ["add", "DECISIONS.md"], check=True, capture_output=True)
            subprocess.run(git + ["commit", "-q", "--no-gpg-sign", "-m", "d"], check=True)
            path.unlink()
            subprocess.run(git[:3] + ["checkout", "--", "DECISIONS.md"], check=True)
            raw = path.read_bytes()
            self.assertIn(b"\r\n", raw)  # autocrlf did write CRLF
            self.assertEqual(raw.count(b"\r\n"), committed.count("\n"))
            if edit:
                path.write_bytes(edit(raw))
            sha = subprocess.run(git[:3] + ["rev-parse", "--short", "HEAD"], check=True,
                                 capture_output=True, text=True).stdout.strip()
            spec = SPEC.replace("abc1234", sha)
            (Path(d) / "SPEC.md").write_bytes(
                (spec.replace("\n", "\r\n") if spec_crlf else spec).encode("utf-8"))
            check = import_check()
            same = check.same_blob(path, sha)
            return same, subprocess.run([sys.executable, str(CHECK), "--coverage", str(Path(d) / "SPEC.md"),
                                         str(path), "--pin", "7"], capture_output=True, text=True)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_lume_untouched_crlf_checkout_reads_clean(self):
        # Lume's test: Kama's pin file with no U+200B, checked out under
        # autocrlf. Every working-tree line ends in CR. Expected: 0 gaps.
        same, p = self.cover(DECISIONS)
        self.assertFalse(same)  # the cost: untouched, yet not the same bytes
        self.assertNotIn("U+000D", p.stdout)
        self.assertIn("coverage: 0 gap(s)", p.stdout)
        self.assertEqual(p.returncode, 0, p.stdout)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_kama_pin_crlf_keeps_code_point_twice(self):
        # Kama's pin: the same DECISIONS.md committed, checked out under
        # autocrlf, U+200B before D-001 in both. same_blob says no (CRLF in
        # the tree, LF in the blob), so the pin-read line keeps U+200B: it
        # prints twice, tree gap first. Twice is noise, never is a hunt.
        dec = DECISIONS.replace("## D-001 ·", "## \u200bD-001 ·")
        same, p = self.cover(dec)
        self.assertFalse(same)
        self.assertIn("[UNREADABLE] D-001: DECISIONS.md line 3: U+200B before D-001\n", p.stdout)
        self.assertIn("quoted, not closed there: D-001; "
                      "DECISIONS.md line 3: U+200B before D-001, read as no D-number\n", p.stdout)
        self.assertEqual(p.stdout.count("U+200B"), 2)
        self.assertLess(p.stdout.index("[UNREADABLE]"), p.stdout.index("[PIN READ DRIFT]"))
        self.assertNotIn("U+000D", p.stdout)
        self.assertEqual(p.returncode, 1)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_mid_heading_cr_still_named(self):
        # Only the one trailing CR is dropped. A stray CR inside a heading
        # (here between D-001 and its " ·") is named by code point, under
        # autocrlf (CRLF line ends around it) and without.
        edit = lambda raw: raw.replace(b"## D-001 \xc2\xb7", b"## D-001\r \xc2\xb7")
        same, p = self.cover(DECISIONS, edit)
        self.assertIn("[UNREADABLE] D-001: DECISIONS.md line 3: U+000D at code point 8 in D-001's heading\n",
                      p.stdout)
        self.assertEqual(p.stdout.count("U+000D"), 1, p.stdout)
        self.assertEqual(p.returncode, 1)
        p = Coverage.cover(self, decisions=DECISIONS.replace("## D-001 ·", "## D-001\r ·"))
        self.assertIn("[UNREADABLE] D-001: DECISIONS.md line 3: U+000D at code point 8 in D-001's heading\n",
                      p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_one_trailing_cr_only(self):
        # Exactly one trailing CR is the line end; the reader splits on LF
        # only, so a lone CR never breaks a line (str.splitlines would).
        check = import_check()
        unread = {}
        self.assertEqual(check.closed_decisions(DECISIONS.replace("\n", "\r\n"), unread),
                         check.closed_decisions(DECISIONS))
        self.assertEqual(unread, {})
        self.assertEqual(check.lf_lines("a\r\r\nb\rc\n"), ["a\r", "b\rc", ""])
        # A CR after " ·" leaves the heading closed, and an Open heading's CR
        # closes nothing: neither is named.
        for dec in (DECISIONS.replace("· Process", "· Pro\rcess"),
                    DECISIONS.replace("## Open · D-003", "## Open \r· D-003")):
            unread = {}
            self.assertEqual(set(check.closed_decisions(dec, unread)), {"D-001", "D-002"})
            self.assertEqual(unread, {})

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_crlf_spec_reads_clean(self):
        # Body coverage: SPEC.md under autocrlf too. It is read like
        # DECISIONS.md (Kama #forge 2026-11-03): LF split, one trailing CR
        # dropped, so no U+000D is named: 0 gaps.
        same, p = self.cover(DECISIONS, spec_crlf=True)
        self.assertIn("coverage: 0 gap(s)", p.stdout)
        self.assertEqual(p.returncode, 0, p.stdout)


def grep_n(text, needle):
    """grep -n's line for the first line holding needle: LF counts only."""
    return text[:text.index(needle)].count("\n") + 1


def five(sep, cite, prose="Mentions D-009 here, which"):
    """The fixture SPEC with sep in §0 prose and a §5 line citing cite."""
    return (SPEC.replace(prose, prose.replace(", ", "," + sep))
            .replace("## 12. Open questions", f"## 5. Five\n\n- Five. {cite}next.\n\n## 12. Open questions"))


class OneReaderBothFiles(unittest.TestCase):
    """Kama #forge 2026-11-03: SPEC went through read_text and splitlines, so
    U+2028 in §0 prose moved every later SPEC gap one line off grep -n's.
    One reader for both files: read_raw, then lf_lines. Lume #forge
    2026-11-03: splitlines breaks on nine code points besides LF; none is a
    line break, and none sits silently inside a line: each line holding one
    is named with file, grep -n line and code point."""

    cover = PinReads.cover

    def test_lume_list_is_what_splitlines_breaks_on(self):
        check = import_check()
        breaks = {c for c in range(0x110000) if len(("a" + chr(c) + "b").splitlines()) > 1}
        self.assertEqual(breaks, {0x0A, *map(ord, check.BREAKS)})
        self.assertEqual(len(check.BREAKS), 9)

    def test_kama_pin_u2028_prose_nbsp_in_s5(self):
        # Before this change: [UNREADABLE] D-035: SPEC line 18, grep -n 17,
        # and U+2028 not named.
        spec = five("\u2028", "D-035\u00a0")
        n, prose = grep_n(spec, "Five. D-035"), grep_n(spec, "Mentions")
        self.assertEqual((prose, n), (5, 17))
        p = self.cover(spec=spec)
        gaps = [l for l in p.stdout.splitlines() if l.startswith("  [")]
        self.assertEqual(gaps, [
            f"  [UNREADABLE] D-035: SPEC line {n}: D-035 followed by U+00A0",
            f"  [LINE BREAK] SPEC line {prose}: U+2028 at code point 20, a line break to str.splitlines, not to grep -n"])
        self.assertIn("coverage: 2 gap(s)", p.stdout)

    def test_lume_pin_u2029_prose_vt_after_d012(self):
        # Before this change: [NOT CLOSED] D-012: cited in SPEC line 18, grep
        # -n 17, and neither U+2029 nor U+000B named. U+000B is ASCII and not
        # a letter, digit or underscore, so D-012 still reads (the neighbour
        # rule); the fixture doesn't close D-012, so its NOT CLOSED line is
        # the third gap and also grep -n's.
        spec = five("\u2029", "D-012\u000b")
        n, prose = grep_n(spec, "Five. D-012"), grep_n(spec, "Mentions")
        p = self.cover(spec=spec)
        gaps = [l for l in p.stdout.splitlines() if l.startswith("  [")]
        self.assertEqual(gaps, [
            f"  [LINE BREAK] SPEC line {prose}: U+2029 at code point 20, a line break to str.splitlines, not to grep -n",
            f"  [LINE BREAK] SPEC line {n}: U+000B at code point 13, a line break to str.splitlines, not to grep -n",
            f"  [NOT CLOSED] D-012: cited in SPEC line {n}; not closed in DECISIONS.md"])

    def test_no_other_line_shifts(self):
        # Every one of the nine in §0 prose: the §5 gap stays on grep -n's
        # line, BOTH keeps its line, and only the prose line is named.
        check = import_check()  # (D-001 b) in §1: D-001 is also dropped, so BOTH names a line
        for c in check.BREAKS:
            with self.subTest(cp=f"U+{ord(c):04X}"):
                spec = five(c, "D-035\u00a0").replace("(D-002 b)", "(D-001 b) (D-002 b)")
                p = self.cover(spec=spec)
                gaps = [l for l in p.stdout.splitlines() if l.startswith("  [")]
                self.assertEqual(gaps, [
                    f"  [UNREADABLE] D-035: SPEC line 17: D-035 followed by U+00A0",
                    f"  [LINE BREAK] SPEC line 5: U+{ord(c):04X} at code point 20, a line break to str.splitlines, not to grep -n",
                    f"  [BOTH] D-001: listed as dropped and also cited (SPEC line {grep_n(spec, '(D-001 b)')})"])

    def test_every_place_once_per_line(self):
        # Every line holding one is named, not only the first; two on one
        # line are each named by index, in order (Kama #forge 2026-11-09:
        # cover and name by (place, index), not code point).
        spec = five("\u2028\u2028\x0c", "D-002 \u2028")
        p = self.cover(spec=spec)
        self.assertIn("[LINE BREAK] SPEC line 5: U+2028 at code point 20, U+2028 at code point 21, "
                      "U+000C at code point 22, a line break", p.stdout)
        self.assertIn("[LINE BREAK] SPEC line 17: U+2028 at code point 14, a line break", p.stdout)
        self.assertEqual(p.stdout.count("[LINE BREAK]"), 2)

    def test_decisions_body_and_cr_after_dot_named(self):
        # DECISIONS.md is read the same way: a code point in a body line, or
        # a CR after " ·" (silent before), is a LINE BREAK; the heading still
        # closes, so nothing else fires.
        for dec, line, cp in ((DECISIONS.replace("- **Author:** A", "- **Author:**\u2028A", 1), 6,
                               "U+2028 at code point 13"),
                              (DECISIONS.replace("· Process", "· Pro\rcess"), 3, "U+000D at code point 27")):
            with self.subTest(cp=cp):
                p = Coverage.cover(self, decisions=dec, at_pin=dec)
                gaps = [l for l in p.stdout.splitlines() if l.startswith("  [")]
                self.assertEqual(gaps, [f"  [LINE BREAK] DECISIONS.md line {line}: {cp}, "
                                        "a line break to str.splitlines, not to grep -n"], p.stdout)

    def test_heading_rule_names_all_nine_once(self):
        # Inside "## D-001 ·" each of the nine is why the heading reads no
        # closed D-number: UNREADABLE names it (the neighbour rule for the
        # non-ASCII ones), and LINE BREAK does not repeat it.
        check = import_check()
        for c in check.BREAKS:
            cp = f"U+{ord(c):04X}"
            with self.subTest(cp=cp):
                dec = DECISIONS.replace("## D-001 ·", f"## D-001{c} ·")
                p = Coverage.cover(self, decisions=dec)
                why = (f"D-001 followed by {cp}" if not c.isascii()
                       else f"{cp} at code point 8 in D-001's heading")
                self.assertIn(f"[UNREADABLE] D-001: DECISIONS.md line 3: {why}\n", p.stdout)
                self.assertEqual(p.stdout.count(cp), 1, p.stdout)
                self.assertNotIn("[LINE BREAK]", p.stdout)
        # One inside the heading and one after " ·": only the first is why.
        dec = DECISIONS.replace("## D-001 · 2026-08-07 · Process", "## D-001\x0b · 2026-08-07 · Pro\rcess")
        p = Coverage.cover(self, decisions=dec)
        self.assertIn("[UNREADABLE] D-001: DECISIONS.md line 3: U+000B at code point 8 in D-001's heading\n", p.stdout)
        self.assertIn("[LINE BREAK] DECISIONS.md line 3: U+000D at code point 28, a line break", p.stdout)
        self.assertEqual(p.stdout.count("U+000B"), 1)

    def test_coverage_reads_no_splitlines(self):
        # One reader: no coverage function splits with str.splitlines or
        # reads with Path.read_text (comments aside).
        src = CHECK.read_text(encoding="utf-8")
        code = "\n".join(l.split("#")[0] for l in src.splitlines()
                         if not l.lstrip().startswith(('"', "'")))
        start, end = code.index("def read_raw"), code.index("def human_dispute")
        body = "\n".join(l for l in code[start:end].split("\n") if '"""' not in l)
        self.assertNotIn(".splitlines(", body)
        self.assertNotIn(".read_text(", body)


class StrictBothReads(unittest.TestCase):
    """Kama #forge 2026-11-04: read_raw decoded strictly, so an invalid byte
    in the working tree was a traceback, and decisions_at decoded the pin
    commit with "replace", so the pin-read line named U+FFFD, a code point
    the file doesn't hold. Both reads strict; never replaced, always named.
    Lume #forge 2026-11-04: a strict decode stops at the first bad byte;
    split on LF first, decode each line strictly, name bytes[start:end] in
    hex, resume at end. Kama, Lume #forge 2026-11-05: contiguous sequences
    are one gap, naming every sequence in the span joined with " | ", bars
    from the decoder's start and end over the span's bytes; surrogateescape
    stays, so a malformed D-number cannot splice into a valid one.
    Kama, Lume #forge 2026-11-06: once-print keys on (file, line, start);
    a shorter name must not match inside a longer " | "-joined name."""

    def cover(self, spec, dec, at_pin):
        """Commit at_pin as DECISIONS.md (bytes), write spec and dec (bytes)
        to the working tree, run --coverage --pin 7."""
        with tempfile.TemporaryDirectory() as d:
            git = ["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
            subprocess.run(git[:3] + ["init", "-q"], check=True)
            (Path(d) / "DECISIONS.md").write_bytes(at_pin)
            subprocess.run(git + ["add", "DECISIONS.md"], check=True)
            subprocess.run(git + ["commit", "-q", "--no-gpg-sign", "-m", "d"], check=True)
            sha = subprocess.run(git[:3] + ["rev-parse", "--short", "HEAD"], check=True,
                                 capture_output=True, text=True).stdout.strip()
            (Path(d) / "SPEC.md").write_bytes(spec.replace(b"abc1234", sha.encode()))
            (Path(d) / "DECISIONS.md").write_bytes(dec)
            p = subprocess.run([sys.executable, str(CHECK), "--coverage", str(Path(d) / "SPEC.md"),
                                str(Path(d) / "DECISIONS.md"), "--pin", "7"], capture_output=True, text=True)
        self.assertNotIn("Traceback", p.stderr)
        self.assertNotIn("\ufffd", p.stdout)
        self.assertNotIn("U+FFFD", p.stdout)
        self.assertNotIn("U+DC", p.stdout)
        return sha, p

    S, D = SPEC.encode(), DECISIONS.encode()
    HEAD = "## D-001 ·".encode()
    KAMA = D.replace(HEAD, b"## D-001\xff \xc2\xb7")
    LUME = D.replace(HEAD, b"## D-001\xff\xfe \xc2\xb7")
    LUME_SPEC = S.replace(b"## 12. Open questions",
                          b"## 5. Five\n\n- Five. A rule. (D-002 c) \xe2\x80\n\n## 12. Open questions")

    def gaps(self, p):
        return [l for l in p.stdout.splitlines() if l.startswith("  [")]

    def test_decoder_claims(self):
        # Lume's checks, in Python: one strict decode raises once, at ff.
        with self.assertRaises(UnicodeDecodeError) as e:
            b"\xff\xfe x".decode("utf-8")
        self.assertEqual((e.exception.start, e.exception.end), (0, 1))
        check = import_check()
        # Resuming at end: ff and fe are two sequences of one byte each.
        self.assertEqual(check.bad_runs(b"\xff\xfe x"), [(0, 1), (1, 2)])
        # e2 80 before a space is one sequence of two bytes. start/end are
        # offsets into what was decoded: (0, 2) alone, (2, 4) after "ab".
        self.assertEqual(check.bad_runs(b"\xe2\x80 x"), [(0, 2)])
        self.assertEqual(check.bad_runs(b"ab\xe2\x80 "), [(2, 4)])
        # At the line end, before its LF or after the split: one sequence.
        self.assertEqual(check.bad_runs(b"ab \xe2\x80\n"), [(3, 5)])
        self.assertEqual(check.bad_runs(b"ab \xe2\x80"), [(3, 5)])
        # Maximal subparts, the decoder's: a surrogate's bytes are three runs.
        self.assertEqual(check.bad_runs(b"\xed\xa0\x80"), [(0, 1), (1, 2), (2, 3)])
        # Contiguous runs are one span, bars from the decoder's start/end
        # (Kama, Lume #forge 2026-11-05): ed|a0|80, ff|fe, e2 80 alone.
        self.assertEqual(check.bad_seqs(check.decode_line(b"\xed\xa0\x80")),
                         [(0, 3, "bytes ed | a0 | 80")])
        self.assertEqual(check.bad_seqs(check.decode_line(b"a\xff\xfeb \xe2\x80")),
                         [(1, 3, "bytes ff | fe"), (5, 7, "bytes e2 80")])
        self.assertEqual(check.bad_seqs(check.decode_line(b"\xe2\x80\xff")),
                         [(0, 3, "bytes e2 80 | ff")])
        self.assertEqual(check.decode_line(b"a\xffb").encode("utf-8", "surrogateescape"), b"a\xffb")
        # Kama #forge 2026-11-06: old lookahead (?![0-9a-f]) matched bytes e2 80
        # inside bytes e2 80 | ff; also refuse " | ".
        import re
        name = "bytes e2 80"
        hit = re.compile(
            r"(?:followed by " + re.escape(name) + r"|"
            + re.escape(name) + r" before )(?![0-9a-f]| \|)",
            re.ASCII,
        )
        self.assertEqual(hit.findall("followed by bytes e2 80 | ff"), [])
        self.assertEqual(hit.findall("followed by bytes e2 80"),
                         ["followed by bytes e2 80"])

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_kama_pin_ff_in_heading_committed_and_in_tree(self):
        # Before: UnicodeDecodeError traceback (read_raw, byte 0xff).
        # Committed at the pin and left in the tree: the blobs are the same,
        # so ff prints once, on the tree's gap; the pin-read line names the
        # same line by place (Kama #forge 2026-11-01).
        sha, p = self.cover(self.S, self.KAMA, self.KAMA)
        self.assertEqual(self.gaps(p)[:3], [
            "  [UNREADABLE] D-001: DECISIONS.md line 3: D-001 followed by byte ff",
            f"  [PIN READ DRIFT] pin quote: @a (event 8) read against {sha}: quoted, not closed "
            "there: D-001; unreadable at DECISIONS.md line 3",
            "  [PIN DRIFT] D-001: in the pin set; not closed in DECISIONS.md; "
            "unreadable at DECISIONS.md line 3"])
        self.assertEqual(p.stdout.count("byte ff"), 1)
        self.assertEqual(p.returncode, 1)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_kama_pin_read_alone_names_byte_not_fffd(self):
        # Before: the pin-read line said "D-001 followed by U+FFFD". Tree
        # clean, ff only at the pin: the pin-read line names byte ff.
        sha, p = self.cover(self.S, self.D, self.KAMA)
        self.assertEqual(self.gaps(p), [
            f"  [PIN READ DRIFT] pin quote: @a (event 8) read against {sha}: quoted, not closed "
            "there: D-001; DECISIONS.md line 3: D-001 followed by byte ff, read as no D-number"])

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_lume_pin_three_sequences_two_lines(self):
        # Before: traceback (read_raw on SPEC.md, bytes e2 80). Now ff, fe
        # and e2 80 each named once, on grep -n's lines 3 and 17.
        spec = self.LUME_SPEC
        self.assertEqual(spec[:spec.index(b"\xe2\x80")].count(b"\n") + 1, 17)
        sha, p = self.cover(spec, self.LUME, self.LUME)
        # ff|fe is one contiguous span: neighbour names the whole span once;
        # fe is not its own gap (Kama, Lume #forge 2026-11-05).
        self.assertEqual(self.gaps(p)[:3], [
            "  [UNREADABLE] D-001: DECISIONS.md line 3: D-001 followed by bytes ff | fe",
            "  [UNREADABLE] SPEC line 17: bytes e2 80, not UTF-8, never replaced",
            f"  [PIN READ DRIFT] pin quote: @a (event 8) read against {sha}: quoted, not closed "
            "there: D-001; unreadable at DECISIONS.md line 3"])
        for name in ("bytes ff | fe", "bytes e2 80"):
            self.assertEqual(p.stdout.count(name), 1, name)
        self.assertNotIn("byte fe", p.stdout)
        self.assertNotIn("byte ff,", p.stdout)
        # The rest of the §5 line is still read: D-002 is cited there and
        # in §1, and nothing else on it is a gap.
        self.assertNotIn("D-002", p.stdout)
        self.assertEqual(p.returncode, 1)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_lume_pin_read_alone_names_every_sequence(self):
        # Pin commit differs from the tree: the pin read names ff on its
        # drift line and fe as its own gap, on the same line 3.
        sha, p = self.cover(self.S, self.D, self.LUME)
        # Contiguous ff|fe: the neighbour on the drift line names the whole
        # span; fe is not a second gap.
        self.assertEqual(self.gaps(p), [
            f"  [PIN READ DRIFT] pin quote: @a (event 8) read against {sha}: quoted, not closed "
            "there: D-001; DECISIONS.md line 3: D-001 followed by bytes ff | fe, "
            "read as no D-number"])

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_bytes_anywhere_named_rest_of_line_read(self):
        # §0 prose, a DECISIONS.md body line, after " ·" in a heading: each
        # a gap on grep -n's line; the heading still closes, and the pin
        # read (another blob) names its own bytes; same-hex runs on one line
        # are each named.
        spec = self.S.replace(b"Mentions D-009", b"Mentions \xc3 D-009")
        dec = self.D.replace("· Process".encode(), "· Pro".encode() + b"\xff\xffcess").replace(
            b"- **Author:** A\n", b"- **Author:** A\xf0\x9f\x98\n", 1)
        sha, p = self.cover(spec, dec, self.D)
        # Contiguous ff ff is one span "bytes ff | ff", not two byte-ff gaps.
        self.assertEqual(self.gaps(p), [
            "  [UNREADABLE] SPEC line 5: byte c3, not UTF-8, never replaced",
            "  [UNREADABLE] DECISIONS.md line 3: bytes ff | ff, not UTF-8, never replaced",
            "  [UNREADABLE] DECISIONS.md line 6: bytes f0 9f 98, not UTF-8, never replaced"])
        self.assertEqual(p.returncode, 1)
        # The same file at the pin, tree clean: the pin read names them.
        sha, p = self.cover(self.S, self.D, dec)
        self.assertEqual(len([g for g in self.gaps(p) if g.startswith(
            f"  [UNREADABLE] pin quote: @a (event 8) read against {sha}: DECISIONS.md line")]), 2)
        self.assertIn("2 closed headings, equal to the quote", p.stdout)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_neighbour_both_sides_and_one_left(self):
        # ff after D-001 and another ff later on the line: the neighbour gap
        # names one, the byte gap the other. Before a D-number, the same.
        dec = self.D.replace(self.HEAD, b"## \xffD-001 \xc2\xb7 \xff")
        sha, p = self.cover(self.S, dec, dec)
        self.assertIn("[UNREADABLE] D-001: DECISIONS.md line 3: byte ff before D-001\n", p.stdout)
        self.assertIn("[UNREADABLE] DECISIONS.md line 3: byte ff, not UTF-8, never replaced\n", p.stdout)
        self.assertEqual(p.stdout.count("byte ff"), 2)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_bad_bytes_before_crlf(self):
        # Under autocrlf the line ends e2 80 0d 0a: the trailing CR is the
        # line end, e2 80 one sequence, no U+000D named.
        spec = self.LUME_SPEC.replace(b"\n", b"\r\n")
        sha, p = self.cover(spec, self.D, self.D)
        self.assertEqual(self.gaps(p), [
            "  [UNREADABLE] SPEC line 17: bytes e2 80, not UTF-8, never replaced"])

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_pin_line_byte_is_unpinned_and_named(self):
        spec = self.S.replace(b"closed set D-001 through", b"closed set D-001\xff through")
        sha, p = self.cover(spec, self.D, self.D)
        self.assertIn("[UNPINNED] SPEC §0 cites no pin; Pin line: D-001 followed by byte ff", p.stdout)
        self.assertEqual(p.returncode, 1)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_lume_contiguous_span_bars_no_d012_splice(self):
        # Lume #forge 2026-11-05: heading D-0 + f0 9f 98 + 12, plus prose
        # e2 80 ff. Contiguous spans: "bytes f0 9f 98" and "bytes e2 80 | ff".
        # Bars from the decoder's start/end over the span's bytes. Without
        # surrogateescape, errors=ignore would splice D-0 + 12 into D-012 and
        # read it closed; that must never happen.
        head = b"## D-0\xf0\x9f\x9812 \xc2\xb7"
        dec = self.D.replace(self.HEAD, head)
        self.assertEqual(dec[:dec.index(b"\xf0\x9f\x98")].count(b"\n") + 1, 3)
        spec = self.S.replace(b"## 12. Open questions",
                              b"## 5. Five\n\n- Five. A rule. (D-002 c) \xe2\x80\xff\n\n"
                              b"## 12. Open questions")
        self.assertEqual(spec[:spec.index(b"\xe2\x80\xff")].count(b"\n") + 1, 17)
        sha, p = self.cover(spec, dec, dec)
        unread = [g for g in self.gaps(p) if g.startswith("  [UNREADABLE]")]
        self.assertEqual(unread, [
            "  [UNREADABLE] SPEC line 17: bytes e2 80 | ff, not UTF-8, never replaced",
            "  [UNREADABLE] DECISIONS.md line 3: bytes f0 9f 98, not UTF-8, never replaced"])
        self.assertEqual(p.stdout.count("bytes f0 9f 98"), 1)
        self.assertEqual(p.stdout.count("bytes e2 80 | ff"), 1)
        self.assertNotIn("D-012", p.stdout)
        self.assertIn("[PIN DRIFT] D-001:", p.stdout)  # heading no longer closes D-001
        self.assertEqual(p.returncode, 1)
        # The splice hazard: dropping the bad bytes would close D-012.
        self.assertIn("## D-012 ·", head.decode("utf-8", "ignore"))
        check = import_check()
        self.assertNotIn("D-012", check.decode_line(head))

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_lume_same_name_two_lines_two_gaps(self):
        # Lume #forge 2026-11-06: e2 80 before a space on line 3 AND line 17
        # of §5-ish prose, not beside a D-number. Dedup keys on
        # (file, line, start), so the same bytes name is two UNREADABLE gaps.
        spec = self.S.replace(b"## 0. About", b"## 0. About\xe2\x80 x").replace(
            b"## 12. Open questions",
            b"## 5. Five\n\n- Five. A rule. (D-002 c) \xe2\x80\n\n"
            b"## 12. Open questions")
        self.assertEqual(spec[:spec.index(b"\xe2\x80 x")].count(b"\n") + 1, 3)
        self.assertEqual(spec[:spec.index(b") \xe2\x80")].count(b"\n") + 1, 17)
        sha, p = self.cover(spec, self.D, self.D)
        unread = [g for g in self.gaps(p) if g.startswith("  [UNREADABLE]")]
        self.assertEqual(unread, [
            "  [UNREADABLE] SPEC line 3: bytes e2 80, not UTF-8, never replaced",
            "  [UNREADABLE] SPEC line 17: bytes e2 80, not UTF-8, never replaced"])
        self.assertEqual(p.stdout.count("bytes e2 80"), 2)
        self.assertEqual(p.returncode, 1)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_kama_shorter_name_not_prefix_of_bar_join(self):
        # Kama #forge 2026-11-06: neighbour names bytes e2 80 | ff; a lone
        # bytes e2 80 later on the same line must still print. Old regex
        # findalls inside the longer name and would suppress the lone span.
        dec = self.D.replace(self.HEAD, b"## D-001\xe2\x80\xff \xc2\xb7 \xe2\x80 ")
        sha, p = self.cover(self.S, dec, dec)
        self.assertIn(
            "[UNREADABLE] D-001: DECISIONS.md line 3: D-001 followed by bytes e2 80 | ff",
            p.stdout)
        self.assertIn(
            "[UNREADABLE] DECISIONS.md line 3: bytes e2 80, not UTF-8, never replaced",
            p.stdout)
        self.assertEqual(p.stdout.count("bytes e2 80 | ff"), 1)
        # Lone name appears once as its own gap text (the neighbour line also
        # contains the letters, so count the gap form).
        self.assertEqual(p.stdout.count("bytes e2 80, not UTF-8, never replaced"), 1)
        self.assertEqual(p.returncode, 1)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_kama_pin_covered_keys_on_start_not_text(self):
        # Kama #forge 2026-11-07: at the pin, "## D-001" e2 80 " · supersedes
        # D-002" e2 80 " ·". D-002 closes on its own heading, so only D-001's
        # neighbour gap prints on the drift line. Old covered asked whether
        # any gap on the line said "followed by bytes e2 80"; that also hid
        # the span at D-002. Lume #forge 2026-11-07: covered keys on the
        # span's start, like the de-dup, not on printed text.
        tree = self.D
        pin = self.D.replace(self.HEAD, b"## D-001\xe2\x80 \xc2\xb7 supersedes D-002\xe2\x80 \xc2\xb7")
        self.assertEqual(pin[:pin.index(b"\xe2\x80")].count(b"\n") + 1, 3)
        sha, p = self.cover(self.S, tree, pin)
        g = self.gaps(p)
        drift = [l for l in g if l.startswith("  [PIN READ DRIFT]")]
        self.assertEqual(drift, [
            f"  [PIN READ DRIFT] pin quote: @a (event 8) read against {sha}: quoted, not closed "
            "there: D-001; DECISIONS.md line 3: D-001 followed by bytes e2 80, read as no D-number"])
        self.assertEqual([l for l in g if l.startswith("  [UNREADABLE]")], [
            f"  [UNREADABLE] pin quote: @a (event 8) read against {sha}: DECISIONS.md line 3: "
            "bytes e2 80, not UTF-8, never replaced"])
        self.assertEqual(p.returncode, 1)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_lume_covered_survives_reworded_gap_text(self):
        # Lume #forge 2026-11-07: run the pin again with the neighbour
        # wording changed; covered must give the same result, because it
        # never reads printed text back.
        check = import_check()
        old = check.d_unread
        def reworded(line):
            return [(d, w.replace("followed by", "then")) for d, w in old(line)]
        line = check.decode_line(b"## D-001\xe2\x80 \xc2\xb7 supersedes D-002\xe2\x80 \xc2\xb7")
        for f in (old, reworded):
            check.d_unread = f
            try:
                unread = {}
                check.add_unread(unread, "DECISIONS.md line 3", line)
                ws = unread["D-001"]
                bad = check.byte_gaps([""] * 2 + [line], "DECISIONS.md", ws)
            finally:
                check.d_unread = old
            self.assertEqual(bad, [("DECISIONS.md line 3", "bytes e2 80, not UTF-8, never replaced")],
                             f.__name__)
            self.assertTrue(any(w.startswith("DECISIONS.md line 3: D-001 ") for w in ws))

    def test_coverage_never_replaces(self):

        # No coverage read decodes with "replace" (comments aside).
        src = CHECK.read_text(encoding="utf-8")
        code = "\n".join(l.split("#")[0] for l in src.splitlines())
        body = code[code.index("def bad_runs"):code.index("def human_dispute")]
        self.assertNotIn('"utf-8", "replace"', body)
        self.assertNotIn("errors=", body)



class NoPrintedTextReadBack(unittest.TestCase):
    """Kama #forge 2026-11-08: line_breaks asked "cp in w", a substring test
    on printed text. Code points above U+FFFF print five digits, so "U+2028"
    sits inside "U+20280" (CJK Ext B, Lo, so it blocks a D-number): a heading
    "## D-001" + U+20280 + " ·" with U+2028 later printed "D-001 followed by
    U+20280" and the U+2028 never printed. Lume #forge 2026-11-08: all 32 of
    U+20280..U+2029F collide; one rule, no test takes its input from a
    string the checker printed, it takes the span or code point that
    produced it. Each gap carries the code points it names as data, the
    "in the heading after" gap included."""

    S, D = SPEC.encode(), DECISIONS.encode()
    HEAD = "## D-001 · 2026-08-07 · Process".encode()
    LB = "a line break to str.splitlines, not to grep -n"

    def run_head(self, head):
        dec = self.D.replace(self.HEAD, head.encode("utf-8"))
        self.assertEqual(dec[:dec.index(head.encode("utf-8"))].count(b"\n") + 1, 3)
        sha, p = StrictBothReads.cover(self, self.S, dec, dec)
        return [l for l in p.stdout.splitlines() if l.startswith("  [")], p

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_kama_pin_u20280_does_not_hide_u2028(self):
        g, p = self.run_head("## D-001\U00020280 · 2026-08-07 \u2028 Process")
        self.assertIn("  [UNREADABLE] D-001: DECISIONS.md line 3: D-001 followed by U+20280", g)
        self.assertIn(f"  [LINE BREAK] DECISIONS.md line 3: U+2028 at code point 23, {self.LB}", g)
        self.assertEqual(p.returncode, 1)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_u20290_does_not_hide_u2029(self):
        g, p = self.run_head("## D-001\U00020290 · 2026-08-07 \u2029 Process")
        self.assertIn("  [UNREADABLE] D-001: DECISIONS.md line 3: D-001 followed by U+20290", g)
        self.assertIn(f"  [LINE BREAK] DECISIONS.md line 3: U+2029 at code point 23, {self.LB}", g)
        self.assertEqual(p.returncode, 1)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_u2029f_beside_u2029(self):
        # Lume: the other end of the range, right beside the break.
        g, p = self.run_head("## D-001\U0002029F\u2029 · 2026-08-07 · Process")
        self.assertIn("  [UNREADABLE] D-001: DECISIONS.md line 3: D-001 followed by U+2029F", g)
        self.assertIn(f"  [LINE BREAK] DECISIONS.md line 3: U+2029 at code point 9, {self.LB}", g)
        self.assertEqual(p.returncode, 1)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_u2028_alone_exactly_one_line_break(self):
        # Lume: the reverse, so the fix can't silence the real case.
        g, p = self.run_head("## D-001 · 2026-08-07 \u2028 Process")
        self.assertEqual(g, [f"  [LINE BREAK] DECISIONS.md line 3: U+2028 at code point 22, {self.LB}"])
        self.assertEqual(p.stdout.count("U+2028"), 1)
        self.assertEqual(p.returncode, 1)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_break_that_is_the_neighbour_prints_once(self):
        # The data still de-dups the real case: U+2028 just after D-001 is
        # the neighbour gap, and LINE BREAK does not repeat it.
        g, p = self.run_head("## D-001\u2028 · 2026-08-07 · Process")
        self.assertIn("  [UNREADABLE] D-001: DECISIONS.md line 3: D-001 followed by U+2028", g)
        self.assertNotIn("[LINE BREAK]", p.stdout)
        self.assertEqual(p.stdout.count("U+2028"), 1)

    def test_sweep_all_32_colliding_code_points(self):
        # U+20280..U+2029F, each beside D-001, each with U+2028 and U+2029
        # later on the line: both breaks print; with "U+%04X" every one of
        # them holds "U+2028" or "U+2029" as a substring.
        check = import_check()
        for cp in range(0x20280, 0x202A0):
            with self.subTest(cp=f"U+{cp:04X}"):
                self.assertTrue(f"U+{cp:04X}".startswith(("U+2028", "U+2029")))
                self.assertTrue(unicodedata.category(chr(cp)) == "Lo")
                line = f"## D-001{chr(cp)} · x \u2028 y \u2029"
                unread = {}
                check.closed_decisions("# D\n\n" + line + "\n", unread)
                self.assertEqual(unread["D-001"], [f"DECISIONS.md line 3: D-001 followed by U+{cp:04X}, "
                                                   "read as no D-number"])
                self.assertEqual(unread["D-001"][0].cps, {("DECISIONS.md line 3", cp)})
                self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", unread["D-001"]),
                                 [("DECISIONS.md line 3",
                                   f"U+2028 at code point 14, U+2029 at code point 18, {self.LB}")])

    def test_heading_gap_carries_its_code_points(self):
        # closed_decisions' "in the heading after" gap is data too: it
        # carries U+2028, so LINE BREAK skips that one and names U+2029.
        check = import_check()
        line = "## D-001 \u2028· x \u2029"
        unread = {}
        check.closed_decisions("# D\n\n" + line + "\n", unread)
        w, = unread["D-001"]
        self.assertEqual(w, "DECISIONS.md line 3: U+2028 at code point 9 in D-001's heading, read as no D-number")
        self.assertEqual((w.kind, w.cps), ("heading", {("DECISIONS.md line 3", 0x2028)}))
        self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", [w]),
                         [("DECISIONS.md line 3", f"U+2029 at code point 14, {self.LB}")])

    def test_printed_text_counts_for_nothing(self):
        # Lume's rule as a rerun: reword every gap (text claims every code
        # point) and nothing changes; a plain string naming U+2028 covers
        # nothing; data alone covers.
        check = import_check()
        line = "## D-001\U00020280 · x \u2028"
        unread = {}
        check.closed_decisions("# D\n\n" + line + "\n", unread)
        w, = unread["D-001"]
        loud = check.named_gap("U+2028 U+2029 U+20280", "U+2028", w.place, w.label, w.section,
                               w.d, w.kind, w.ks, w.spans, w.cps)
        want = [("DECISIONS.md line 3", f"U+2028 at code point 14, {self.LB}")]
        for named in ([w], [loud], ["DECISIONS.md line 3: U+2028"], [w.as_row()]):
            self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", named), want)
        self.assertEqual(w.as_row().key, w.key)
        # Since Kama #forge 2026-11-09 a gap covers by (place, index): its
        # code point alone covers nothing, the index it carries does.
        cp_only = check.named_gap("", "", w.place, w.label, w.section, w.d, w.kind, w.ks, w.spans,
                                  {(w.place, 0x2028)})
        self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", [cp_only]), want)
        cover = check.named_gap("", "", w.place, w.label, w.section, w.d, w.kind, {14}, w.spans, ())
        self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", [cover]), [])

    def test_no_printed_text_read_back_in_coverage(self):
        # The patterns removed by this cut stay removed (comments aside).
        src = CHECK.read_text(encoding="utf-8")
        code = "\n".join(l.split("#")[0] for l in src.splitlines())
        body = code[code.index("def neighbour_starts"):code.index("def human_dispute")]
        for pat in ("cp in w", 'w.split(": "', "k in w", '.replace(", read as no D-number"',
                    "g not in tree_unread", 'g[1] in all_closed',
                    're.sub(r" \\(.*\\)$"'):
            self.assertNotIn(pat, body)


class LineBreakCoversByIndex(unittest.TestCase):
    """Kama #forge 2026-11-09: line_breaks covered by (place, code point),
    so a gap naming one U+2028 covered every U+2028 on its line: "## D-012",
    U+2028, " · supersedes x", U+2028, "y" printed the neighbour gap for the
    break at 8 and never the one at 24. Cover by (place, index). Lume
    #forge 2026-11-09: name the unit once, code-point index into the same
    str the checker splits, for spans and line_breaks alike; in Kama's
    heading all before index 8 is ASCII, so code points, UTF-16 and bytes
    agree there, and only a pin with something non-ASCII ahead of the named
    break tells them apart. Fixtures use D-001 / D-002 for D-012 / D-013."""

    LB = NoPrintedTextReadBack.LB
    run_head = NoPrintedTextReadBack.run_head
    S, D, HEAD = NoPrintedTextReadBack.S, NoPrintedTextReadBack.D, NoPrintedTextReadBack.HEAD
    KAMA = "## D-001\u2028 · supersedes x\u2028y"
    LUME_AS_POSTED = "## D-001 · supersedes \U00020280\u2028y\u2028z"
    LUME = "## D-001 · supersedes \U00020280D-002\u2028y\u2028z"

    @staticmethod
    def units(line):
        """[(code point, UTF-16, byte)] index of each U+2028 in line."""
        return [(k, len(line[:k].encode("utf-16-le")) // 2, len(line[:k].encode("utf-8")))
                for k, c in enumerate(line) if c == "\u2028"]

    def gap(self, line):
        check = import_check()
        unread = {}
        check.closed_decisions("# D\n\n" + line + "\n", unread)
        return check, [w for d in sorted(unread) for w in unread[d]]

    def test_index_claims(self):
        # Lume's numbers, in Python, on the D-012 lines she and Kama posted.
        self.assertEqual(self.units("## D-012\u2028 · supersedes x\u2028y"), [(8, 8, 8), (24, 24, 27)])
        self.assertEqual(self.units("## D-012 · supersedes \U00020280\u2028y\u2028z"),
                         [(23, 24, 27), (25, 26, 31)])
        # D-001 for D-012 keeps every index; the pin with D-002 after U+20280:
        self.assertEqual(self.units(self.KAMA), [(8, 8, 8), (24, 24, 27)])
        self.assertEqual(self.units(self.LUME), [(28, 29, 32), (30, 31, 36)])

    def test_kama_set_logic(self):
        # The neighbour gap carries index 8; the U+2028 at 24 is not covered.
        check, (w,) = self.gap(self.KAMA)
        self.assertEqual((w.d, set(w.ks)), ("D-001", {8}))
        self.assertEqual(check.line_breaks(["", "", self.KAMA], "DECISIONS.md", [w]),
                         [("DECISIONS.md line 3", f"U+2028 at code point 24, {self.LB}")])

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_kama_pin(self):
        # Before (edbaa5b): the neighbour gap and no LINE BREAK; the U+2028 at
        # 24 showed only after the heading was fixed and the checker rerun.
        g, p = self.run_head(self.KAMA)
        self.assertEqual(p.returncode, 1)
        self.assertIn("  [UNREADABLE] D-001: DECISIONS.md line 3: D-001 followed by U+2028", g)
        self.assertEqual([l for l in g if "[LINE BREAK]" in l],
                         [f"  [LINE BREAK] DECISIONS.md line 3: U+2028 at code point 24, {self.LB}"])
        self.assertNotIn("code point 8,", p.stdout)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_lume_pin_non_ascii_ahead(self):
        # The named break (D-002's neighbour) at code point 28, UTF-16 29,
        # byte 32; the other at 30, 31, 36. Exit 1, the neighbour gap, one
        # LINE BREAK naming the second U+2028, nothing for the first.
        g, p = self.run_head(self.LUME)
        self.assertEqual(p.returncode, 1)
        self.assertIn("  [UNREADABLE] D-002: DECISIONS.md line 3: U+20280 before D-002 and "
                      "D-002 followed by U+2028", g)
        self.assertEqual([l for l in g if "[LINE BREAK]" in l],
                         [f"  [LINE BREAK] DECISIONS.md line 3: U+2028 at code point 30, {self.LB}"])
        for k in (28, 29, 31, 32, 36):
            self.assertNotIn(f"code point {k},", p.stdout)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_lume_pin_as_posted(self):
        # As posted, no D-number sits beside a break: D-001 closes, nothing
        # names either break, and both print, at code points 23 and 25.
        g, p = self.run_head(self.LUME_AS_POSTED)
        self.assertEqual(p.returncode, 1)
        self.assertEqual(g, [f"  [LINE BREAK] DECISIONS.md line 3: U+2028 at code point 23, "
                             f"U+2028 at code point 25, {self.LB}"])

    def test_one_unit_both_sides(self):
        # ks, spans and line_breaks index the same str in code points. If
        # either side counted UTF-16 or bytes, Lume's pin would print the
        # wrong break: the named one at 28 sits at UTF-16 29 and byte 32.
        check, gaps = self.gap(self.LUME)
        w, = [w for w in gaps if w.d == "D-002"]
        self.assertEqual(set(w.ks), {22, 28})
        self.assertEqual([k for k, _ in check.break_indices(self.LUME)], [28, 30])
        want = [("DECISIONS.md line 3", f"U+2028 at code point 30, {self.LB}")]
        self.assertEqual(check.line_breaks(["", "", self.LUME], "DECISIONS.md", gaps), want)
        real = check.break_indices
        for unit in ("utf-16-le", "utf-8"):
            size = 2 if unit == "utf-16-le" else 1
            with self.subTest(line_breaks_counts=unit):
                check.break_indices = lambda line: [(len(line[:k].encode(unit)) // size, c)
                                                    for k, c in real(line)]
                try:
                    self.assertNotEqual(check.line_breaks(["", "", self.LUME], "DECISIONS.md", gaps), want)
                finally:
                    check.break_indices = real
            with self.subTest(ks_counts=unit):
                moved = check.named_gap("", "", w.place, w.label, w.section, w.d, w.kind,
                                        {len(self.LUME[:k].encode(unit)) // size for k in w.ks},
                                        w.spans, w.cps)
                self.assertNotEqual(check.line_breaks(["", "", self.LUME], "DECISIONS.md", [moved]), want)
        # Spans count the same unit: a bad byte after U+20280 starts at its
        # code-point index in the decoded line, not its byte offset.
        line = check.decode_line("## D-001 · \U00020280D-002".encode() + b"\xff")
        (i, j, name), = check.bad_seqs(line)
        self.assertEqual((i, line[i], name), (line.index("\udcff"), "\udcff", "byte ff"))
        self.assertEqual(i, 17)
        self.assertNotEqual(i, len("## D-001 · \U00020280D-002".encode()))
        w, = [w for w in self.gap_raw(check, line) if w.d == "D-002"]
        self.assertEqual(w.spans, {("DECISIONS.md line 3", 17)})
        self.assertIn(17, w.ks)

    def gap_raw(self, check, line):
        unread = {}
        check.add_unread(unread, "DECISIONS.md line 3", line)
        return [w for d in sorted(unread) for w in unread[d]]

    def test_heading_gap_covers_by_index(self):
        # The "in the heading after" gap covers its own break, not a second
        # U+2028 after " ·".
        check, (w,) = self.gap("## D-001 \u2028· x \u2028")
        self.assertEqual((w.kind, set(w.ks)), ("heading", {9}))
        self.assertEqual(check.line_breaks(["", "", "## D-001 \u2028· x \u2028"], "DECISIONS.md", [w]),
                         [("DECISIONS.md line 3", f"U+2028 at code point 14, {self.LB}")])

    def test_two_gaps_cover_two_breaks(self):
        # Each neighbour gap covers its own index; both named, no LINE BREAK.
        line = "## D-001\u2028 · supersedes D-002\u2028"
        check, gaps = self.gap(line)
        self.assertEqual(sorted(set(w.ks) for w in gaps), [{8}, {28}])
        self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", gaps), [])

    def test_other_line_not_covered(self):
        # An index covers only at its place: the same index on another line
        # still prints.
        check, (w,) = self.gap(self.KAMA)
        other = "x" * 8 + "\u2028"
        self.assertEqual(check.line_breaks(["", "", self.KAMA, other], "DECISIONS.md", [w]),
                         [("DECISIONS.md line 3", f"U+2028 at code point 24, {self.LB}"),
                          ("DECISIONS.md line 4", f"U+2028 at code point 8, {self.LB}")])

    KAMA_GUARD = "## D-001 \u2028\u00b7 supersedes D-002\u00e9 \u00b7"

    def test_heading_guard_asks_own_d_number(self):
        # Kama #forge 2026-11-10: the guard asked the whole line, so D-002's
        # neighbour gap kept D-001 from its heading gap.
        check, gaps = self.gap(self.KAMA_GUARD)
        self.assertEqual(sorted((w.d, w.kind, set(w.ks)) for w in gaps),
                         [("D-001", "heading", {9}), ("D-002", "neighbour", {28})])
        self.assertEqual(check.line_breaks(["", "", self.KAMA_GUARD], "DECISIONS.md", gaps), [])

    def test_heading_d_number_from_bare(self):
        # Lume #forge 2026-11-10: the heading's D-number is the one bare
        # reads, not a re-parse of the line (that falls through to D-002).
        src = CHECK.read_text(encoding="utf-8")
        body = src[src.index("def closed_decisions"):src.index("for sec in re.split")]
        self.assertNotIn("and not d_unread(line)", body)
        # Kama #forge 2026-11-11: the skip keys on the place, never on the
        # D-number's string.
        self.assertNotIn("in {d for d, _ in d_unread(line)}", body)
        # Kama #forge 2026-11-12: the skip is not all or nothing; the heading
        # gap covers by index, the ks the line's neighbour gaps carry.
        self.assertNotIn("heading_start(line) not in", body)
        self.assertIn("for k in ks}", body)
        self.assertIn("if k not in carried", body)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_kama_guard_pin(self):
        g, p = self.run_head(self.KAMA_GUARD)
        self.assertEqual(p.returncode, 1)
        self.assertIn("  [UNREADABLE] D-001: DECISIONS.md line 3: U+2028 at code point 9 in D-001's heading", g)
        self.assertIn("  [UNREADABLE] D-002: DECISIONS.md line 3: D-002 followed by U+00E9", g)
        self.assertEqual([l for l in g if "[LINE BREAK]" in l], [])

    KAMA_SAME = "## D-001 \u2028\u00b7 supersedes D-001\u00e9 \u00b7"
    LUME_OWN = "## D-001\u00e9\u2028 \u00b7"

    def test_heading_skip_keys_on_place(self):
        # Kama #forge 2026-11-11: the heading's own D-number blocked later on
        # the line (at 23, by U+00E9) is not why the heading reads nothing.
        check, gaps = self.gap(self.KAMA_SAME)
        self.assertEqual(sorted((w.d, w.kind, set(w.ks)) for w in gaps),
                         [("D-001", "heading", {9}), ("D-001", "neighbour", {28})])
        self.assertEqual(check.line_breaks(["", "", self.KAMA_SAME], "DECISIONS.md", gaps), [])
        self.assertEqual(check.heading_start(self.KAMA_SAME), 3)
        self.assertEqual([s for _, s, _ in check._blocked_at(self.KAMA_SAME)], [23])

    def test_heading_start_skips_breaks(self):
        self.assertEqual(import_check().heading_start("##\u2028 D-001 \u00b7"), 4)
        self.assertEqual(import_check().heading_start("## \u2028D-001 \u00b7"), 4)
        self.assertEqual(import_check().heading_start("## D-001 \u00b7"), 3)

    def test_lume_own_blocked_at_start(self):
        # Lume #forge 2026-11-11: bare reads no heading, so there is no own
        # and no heading gap; the blocked D-001 at 3 names U+00E9 and the
        # U+2028 at code point 9 (byte 10) prints LINE BREAK.
        line = self.LUME_OWN
        self.assertEqual(line.index("\u2028"), 9)
        self.assertEqual(line.encode().index("\u2028".encode()), 10)
        check, gaps = self.gap(line)
        self.assertEqual([(w.d, w.kind, set(w.ks)) for w in gaps], [("D-001", "neighbour", {8})])
        self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", gaps),
                         [("DECISIONS.md line 3", f"U+2028 at code point 9, {self.LB}")])

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_kama_same_number_pin(self):
        g, p = self.run_head(self.KAMA_SAME)
        self.assertEqual(p.returncode, 1)
        self.assertIn("  [UNREADABLE] D-001: DECISIONS.md line 3: U+2028 at code point 9 in D-001's heading", g)
        self.assertIn("  [UNREADABLE] D-001: DECISIONS.md line 3: D-001 followed by U+00E9", g)
        self.assertEqual([l for l in g if "[LINE BREAK]" in l], [])

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_lume_own_pin(self):
        g, p = self.run_head(self.LUME_OWN)
        self.assertEqual(p.returncode, 1)
        self.assertIn("  [UNREADABLE] D-001: DECISIONS.md line 3: D-001 followed by U+00E9", g)
        self.assertEqual([l for l in g if "'s heading" in l], [])
        self.assertEqual([l.strip() for l in g if "[LINE BREAK]" in l],
                         [f"[LINE BREAK] DECISIONS.md line 3: U+2028 at code point 9, {self.LB}"])

    KAMA_ALL = "## \u2028D-001 \u2029\u00b7 title"

    def test_heading_gap_names_what_neighbours_leave(self):
        # Kama #forge 2026-11-12: U+2028 at 3 blocks D-001 (ks {3}), so on
        # 0f758bd the whole heading gap was skipped and the U+2029 at 10,
        # inside "## D-001 ·", printed only as LINE BREAK. The heading gap
        # names the breaks in head no neighbour gap carries.
        line = self.KAMA_ALL
        check, gaps = self.gap(line)
        self.assertEqual((line.index("\u2028"), line.index("\u2029")), (3, 10))
        self.assertEqual(check.heading_start(line), 4)
        self.assertEqual(check._blocked_at(line), [("D-001", 4, [3])])
        self.assertEqual(sorted((w.d, w.kind, set(w.ks)) for w in gaps),
                         [("D-001", "heading", {10}), ("D-001", "neighbour", {3})])
        h, = [w for w in gaps if w.kind == "heading"]
        self.assertEqual(h.row, "DECISIONS.md line 3: U+2029 at code point 10 in D-001's heading")
        self.assertEqual(h.cps, {("DECISIONS.md line 3", 0x2029)})
        self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", gaps), [])

    def test_heading_gap_skipped_when_none_left(self):
        # The neighbour gap carries the only break in head: no heading gap.
        for line in ("## \u2028D-001 \u00b7 title", "## D-001\u2028 \u00b7 title"):
            with self.subTest(line=line):
                check, gaps = self.gap(line)
                self.assertEqual([w.kind for w in gaps], ["neighbour"])
                self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", gaps), [])

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_kama_all_or_nothing_pin(self):
        # Before (0f758bd): the neighbour gap and LINE BREAK at code point 10,
        # no row saying the U+2029 is why D-001 reads nothing.
        g, p = self.run_head(self.KAMA_ALL)
        self.assertEqual(p.returncode, 1)
        self.assertIn("  [UNREADABLE] D-001: DECISIONS.md line 3: U+2028 before D-001", g)
        self.assertIn("  [UNREADABLE] D-001: DECISIONS.md line 3: U+2029 at code point 10 in D-001's heading", g)
        self.assertEqual([l for l in g if "[LINE BREAK]" in l], [])
        self.assertNotIn("code point 10,", p.stdout)

    KAMA_ROW = "## D-0\u202801\u2028 \u00b7 title"

    def test_heading_row_names_each_break_by_index(self):
        # Kama #forge 2026-11-13: on 2ae7762 the row went through
        # dict.fromkeys and said "after", so two U+2028 (6, inside the
        # D-number, and 9) printed as one "U+2028 in the heading after
        # D-012". The row names each break in ks by code point and index.
        check = import_check()
        line = "## D-0\u202812\u2028 \u00b7 title"
        self.assertEqual(check._blocked_at(line), [])
        unread = {}
        check.closed_decisions("# D\n\n" + line + "\n", unread)
        w, = unread["D-012"]
        self.assertEqual((w.kind, set(w.ks)), ("heading", {6, 9}))
        self.assertEqual(w.row, "DECISIONS.md line 3: U+2028 at code point 6, "
                                "U+2028 at code point 9 in D-012's heading")
        self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", [w]), [])

    def test_heading_row_not_deduped(self):
        src = CHECK.read_text(encoding="utf-8")
        body = src[src.index("def closed_decisions"):src.index("for sec in re.split")]
        code = "\n".join(l.split("#")[0] for l in body.split("\n"))
        self.assertNotIn("dict.fromkeys", code)
        self.assertNotIn("in the heading after", code)
        self.assertIn("for k in head", code)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_kama_row_pin(self):
        g, p = self.run_head(self.KAMA_ROW)
        self.assertEqual(p.returncode, 1)
        rows = [l.strip() for l in g if "[UNREADABLE]" in l]
        self.assertEqual(rows, ["[UNREADABLE] D-001: DECISIONS.md line 3: U+2028 at code point 6, "
                                "U+2028 at code point 9 in D-001's heading"])
        self.assertEqual([l for l in g if "[LINE BREAK]" in l], [])

    KAMA_GATE = "#\u2028# D-001 \u00b7 title"
    GATE_AFTER = "##\u2028 D-001 \u00b7 title"

    def test_heading_gate_asks_bare(self):
        # Kama #forge 2026-11-14: closed_decisions gated on
        # line.startswith("## ") of the raw line, so a break inside the
        # marker failed the gate before bare was read: "#", U+2028,
        # "# D-012 \u00b7 title" gave no heading gap and only LINE BREAK named
        # the U+2028 at 1. Gate on bare. The break after both marks sits at
        # 2, not 1.
        check = import_check()
        for line, k in (("#\u2028# D-012 \u00b7 title", 1), ("##\u2028 D-012 \u00b7 title", 2),
                        (self.KAMA_GATE, 1), (self.GATE_AFTER, 2)):
            with self.subTest(line=line):
                d = "D-012" if "D-012" in line else "D-001"
                self.assertEqual(check.break_indices(line), [(k, "\u2028")])
                self.assertFalse(line.startswith("## "))
                self.assertEqual(check._blocked_at(line), [])
                unread = {}
                self.assertEqual(check.closed_decisions("# D\n\n" + line + "\n", unread), {})
                w, = unread[d]
                self.assertEqual((w.kind, set(w.ks)), ("heading", {k}))
                self.assertEqual(w.row, f"DECISIONS.md line 3: U+2028 at code point {k} in {d}'s heading")
                self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", [w]), [])

    def test_heading_gate_source(self):
        src = CHECK.read_text(encoding="utf-8")
        body = src[src.index("def closed_decisions"):src.index("for sec in re.split")]
        code = "\n".join(l.split("#")[0] for l in body.split("\n"))
        self.assertNotIn('line.startswith(', code)
        self.assertIn('bare.startswith(', code)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_kama_gate_pin(self):
        for line, k in ((self.KAMA_GATE, 1), (self.GATE_AFTER, 2)):
            with self.subTest(line=line):
                g, p = self.run_head(line)
                self.assertEqual(p.returncode, 1)
                rows = [l.strip() for l in g if "[UNREADABLE]" in l]
                self.assertEqual(rows, [f"[UNREADABLE] D-001: DECISIONS.md line 3: U+2028 at code point {k} "
                                        "in D-001's heading"])
                self.assertEqual([l for l in g if "[LINE BREAK]" in l], [])

    KAMA_CR = "x\r## D-001 \u00b7 title"

    def test_heading_gate_after_lone_cr(self):
        # Kama #forge 2026-11-15: CommonMark ends a line at a lone CR, so
        # "x", CR, "## D-012 \u00b7 title" renders a paragraph "x" and an h2
        # "D-012 \u00b7 title". On 6da0a55 bare of the line was
        # "x## D-012 \u00b7 title", the gate failed, and only LINE BREAK named
        # U+000D at 1. The gate is also asked of the text after each CR.
        check = import_check()
        for line, d in (("x\r## D-012 \u00b7 title", "D-012"), (self.KAMA_CR, "D-001")):
            with self.subTest(line=line):
                self.assertEqual(check.break_indices(line), [(1, "\r")])
                bare = "".join(c for c in line if c not in check.BREAKS)
                self.assertFalse(bare.startswith("## "))
                unread = {}
                self.assertEqual(check.closed_decisions("# D\n\n" + line + "\n", unread), {})
                w, = unread[d]
                self.assertEqual((w.kind, set(w.ks)), ("heading", {1}))
                self.assertEqual(w.row, f"DECISIONS.md line 3: U+000D at code point 1 in {d}'s heading")
                self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", [w]), [])

    def test_only_cr_is_a_renderer_line_end(self):
        # The other eight BREAKS do not end a CommonMark line (checked with
        # markdown-it-py, CommonMark mode): the line is one paragraph, the
        # gate fails, and LINE BREAK names the break. Scope stays at CR.
        check = import_check()
        for c in check.BREAKS.replace("\r", ""):
            with self.subTest(c=f"U+{ord(c):04X}"):
                line = "x" + c + "## D-012 \u00b7 title"
                unread = {}
                self.assertEqual(check.closed_decisions("# D\n\n" + line + "\n", unread), {})
                self.assertEqual(unread, {})
                self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", []),
                                 [("DECISIONS.md line 3", f"U+{ord(c):04X} at code point 1, "
                                   "a line break to str.splitlines, not to grep -n")])

    def test_cr_second_heading_on_line(self):
        # "## D-012 \u00b7 a", CR, "## D-013 \u00b7 b" renders two h2s. D-012
        # closes at the LF-split line's start; D-013, after the CR, never
        # closes, and its heading gap names the CR at 12.
        check = import_check()
        line = "## D-012 \u00b7 a\r## D-013 \u00b7 b"
        unread = {}
        self.assertEqual(list(check.closed_decisions("# D\n\n" + line + "\n", unread)), ["D-012"])
        self.assertEqual(list(unread), ["D-013"])
        w, = unread["D-013"]
        self.assertEqual((w.kind, set(w.ks)), ("heading", {12}))
        self.assertEqual(w.row, "DECISIONS.md line 3: U+000D at code point 12 in D-013's heading")
        self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", [w]), [])

    def test_cr_gate_reads_neighbour_gaps(self):
        # The gate passing after a CR reads the line's neighbour gaps, as on
        # any heading line; bare after the CR reads no heading, so no heading
        # gap, and LINE BREAK names the CR (Lume #forge 2026-11-11's rule).
        check = import_check()
        line = "x\r## D-012\u00e9 \u00b7 title"
        unread = {}
        self.assertEqual(check.closed_decisions("# D\n\n" + line + "\n", unread), {})
        w, = unread["D-012"]
        self.assertEqual((w.kind, set(w.ks)), ("neighbour", {10}))
        self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", [w]),
                         [("DECISIONS.md line 3", "U+000D at code point 1, "
                           "a line break to str.splitlines, not to grep -n")])

    def test_cr_break_named_by_one_heading_gap(self):
        # A CR inside the marker of a heading the line's start reads is that
        # heading gap's; one after a CR and inside the next head joins it. No
        # break is named twice.
        check = import_check()
        for line, ks in (("#\r# D-012 \u00b7 title", [1]), ("x\r#\r# D-012 \u00b7 title", [1, 3]),
                         ("x\r## D-0\r12 \u00b7 t", [1, 8])):
            with self.subTest(line=line):
                unread = {}
                check.closed_decisions("# D\n\n" + line + "\n", unread)
                w, = unread["D-012"]
                self.assertEqual(sorted(w.ks), ks)
                self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", [w]), [])

    def test_cr_gate_source(self):
        src = CHECK.read_text(encoding="utf-8")
        body = src[src.index("def closed_decisions"):src.index("for sec in re.split")]
        code = "\n".join(l.split("#")[0] for l in body.split("\n"))
        self.assertIn('c == "\\r"', code)
        self.assertIn("line[s:]", code)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_kama_cr_pin(self):
        # Before (6da0a55): exit 1 with only LINE BREAK naming U+000D at 1.
        g, p = self.run_head(self.KAMA_CR)
        self.assertEqual(p.returncode, 1)
        rows = [l.strip() for l in g if "[UNREADABLE]" in l]
        self.assertEqual(rows, ["[UNREADABLE] D-001: DECISIONS.md line 3: U+000D at code point 1 "
                                "in D-001's heading"])
        self.assertEqual([l for l in g if "[LINE BREAK]" in l], [])

    KAMA_CR_SP = "x\r ## D-001 \u00b7 title"

    def test_cr_gate_skips_up_to_three_spaces(self):
        # Kama #forge 2026-11-16: CommonMark opens an ATX heading after up to
        # three spaces, so "x", CR, " ## D-012 \u00b7 title" renders a
        # paragraph "x" and an h2. On 7957094 bare after the CR was
        # " ## D-012 \u00b7 title", the gate failed, and only LINE BREAK named
        # U+000D at 1. After a CR the gate skips up to three spaces.
        check = import_check()
        for n in (1, 2, 3):
            for line, d in (("x\r" + " " * n + "## D-012 \u00b7 title", "D-012"),
                            ("x\r" + " " * n + "## D-001 \u00b7 title", "D-001")):
                with self.subTest(line=line):
                    unread = {}
                    self.assertEqual(check.closed_decisions("# D\n\n" + line + "\n", unread), {})
                    w, = unread[d]
                    self.assertEqual((w.kind, set(w.ks)), ("heading", {1}))
                    self.assertEqual(w.row, f"DECISIONS.md line 3: U+000D at code point 1 in {d}'s heading")
                    self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", [w]), [])

    def test_cr_four_spaces_or_tab_is_no_heading(self):
        # Four spaces, or a tab, after a CR is a paragraph continuation to
        # CommonMark (markdown-it-py, CommonMark mode): no heading gap, and
        # LINE BREAK names the CR, as on 7957094.
        check = import_check()
        for pre in ("    ", "     ", "\t", " \t", "\u00a0"):
            with self.subTest(pre=repr(pre)):
                line = "x\r" + pre + "## D-012 \u00b7 title"
                unread = {}
                self.assertEqual(check.closed_decisions("# D\n\n" + line + "\n", unread), {})
                self.assertEqual(unread, {})
                self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", []),
                                 [("DECISIONS.md line 3", "U+000D at code point 1, "
                                   "a line break to str.splitlines, not to grep -n")])

    def test_cr_spaces_second_heading_and_break_among_spaces(self):
        # A spaced heading after a CR is never closed, like an unspaced one;
        # a break among the skipped spaces is in head, like one inside the
        # marker, and named once.
        check = import_check()
        line = "## D-011 \u00b7 a\r  ## D-012 \u00b7 b"
        unread = {}
        self.assertEqual(list(check.closed_decisions("# D\n\n" + line + "\n", unread)), ["D-011"])
        w, = unread["D-012"]
        self.assertEqual((w.kind, sorted(w.ks)), ("heading", [12]))
        self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", [w]), [])
        line = "x\r \u2028## D-012 \u00b7 t"
        unread = {}
        check.closed_decisions("# D\n\n" + line + "\n", unread)
        w, = unread["D-012"]
        self.assertEqual(sorted(w.ks), [1, 3])
        self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", [w]), [])

    def test_lf_start_skips_no_spaces(self):
        # Left out of scope (SPEC \u00a70, @grok 2026-11-16): at an LF-split
        # line's start a heading closes only at column 0. " ## D-012" there
        # is not closed and no heading gap is tried: no break to name.
        check = import_check()
        for n in (1, 2, 3):
            with self.subTest(n=n):
                unread = {}
                self.assertEqual(check.closed_decisions("# D\n\n" + " " * n + "## D-012 \u00b7 t\n", unread), {})
                self.assertEqual(unread, {})

    def test_cr_space_gate_source(self):
        src = CHECK.read_text(encoding="utf-8")
        body = src[src.index("def closed_decisions"):src.index("for sec in re.split")]
        code = "\n".join(l.split("#")[0] for l in body.split("\n"))
        self.assertIn('lstrip(" ")', code)
        self.assertIn("head_re.match(bare, ind)", code)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_kama_cr_space_pin(self):
        # Before (7957094): exit 1 with only LINE BREAK naming U+000D at 1.
        g, p = self.run_head(self.KAMA_CR_SP)
        self.assertEqual(p.returncode, 1)
        rows = [l.strip() for l in g if "[UNREADABLE]" in l]
        self.assertEqual(rows, ["[UNREADABLE] D-001: DECISIONS.md line 3: U+000D at code point 1 "
                                "in D-001's heading"])
        self.assertEqual([l for l in g if "[LINE BREAK]" in l], [])

    KAMA_CR_TAB = "x\r##\tD-001 \u00b7 title"
    LUME_COL0_TAB = "##\tD-001 \u00b7 title"

    def test_cr_gate_takes_a_tab_after_the_hashes(self):
        # Lume #forge 2026-11-16, Kama #forge 2026-11-17: CommonMark takes a
        # space or a tab after the hashes, so "x", CR, "##", TAB, "D-012
        # \u00b7 title" renders a paragraph "x" and an h2. On 49c701f the
        # gate asked "## ", U+0020 only, and only LINE BREAK named U+000D at
        # 1. After a CR the gate and CLOSED_HEAD take a space or a tab, also
        # after one to three skipped spaces.
        check = import_check()
        for n in (0, 1, 2, 3):
            for d in ("D-012", "D-001"):
                line = "x\r" + " " * n + "##\t" + d + " \u00b7 title"
                with self.subTest(line=line):
                    unread = {}
                    self.assertEqual(check.closed_decisions("# D\n\n" + line + "\n", unread), {})
                    w, = unread[d]
                    self.assertEqual((w.kind, set(w.ks)), ("heading", {1}))
                    self.assertEqual(w.row, f"DECISIONS.md line 3: U+000D at code point 1 in {d}'s heading")
                    self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", [w]), [])

    def test_cr_no_heading_is_line_break_only(self):
        # Kama #forge 2026-11-18: U+00A0 after the hashes is not a CommonMark
        # space, no h2: LINE BREAK only. A tab, or four spaces, before the
        # hashes is no heading whatever follows (markdown-it-py, CommonMark
        # mode). Before 2026-11-18 two tabs, space+tab, tab+space and two
        # spaces were here too; they render an h2, see
        # test_cr_one_or_more_separators_then_the_d_number.
        check = import_check()
        for sep in ("\t\t", " \t", "\t ", "\u00a0", "  ", "\t", " "):
            for pre in (("", "\t", "    ") if sep == "\u00a0" else ("\t", "    ")):
                with self.subTest(sep=repr(sep), pre=repr(pre)):
                    line = "x\r" + pre + "##" + sep + "D-012 \u00b7 title"
                    unread = {}
                    self.assertEqual(check.closed_decisions("# D\n\n" + line + "\n", unread), {})
                    self.assertEqual(unread, {})
                    self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", []),
                                     [("DECISIONS.md line 3", "U+000D at code point 1, "
                                       "a line break to str.splitlines, not to grep -n")])

    def test_cr_kama_2026_11_19_pins(self):
        # Kama #forge 2026-11-19, pins, not a fix: the class before the hashes
        # is U+0020 only, capped at three (bare.lstrip(" ")). Space + TAB
        # before the hashes, or FF or VT right after them, renders no h2
        # (markdown-it-py 4.3.0, CommonMark mode): LINE BREAK only.
        check = import_check()
        for line, lb in (("x\r \t## D-012 \u00b7 title", "U+000D at code point 1"),
                         ("x\r  \t##\tD-012 \u00b7 title", "U+000D at code point 1"),
                         ("x\r##\fD-012 \u00b7 title", "U+000D at code point 1, U+000C at code point 4"),
                         ("x\r##\vD-012 \u00b7 title", "U+000D at code point 1, U+000B at code point 4")):
            with self.subTest(line=repr(line)):
                unread = {}
                self.assertEqual(check.closed_decisions("# D\n\n" + line + "\n", unread), {})
                self.assertEqual(unread, {})
                self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", []),
                                 [("DECISIONS.md line 3", lb + ", "
                                   "a line break to str.splitlines, not to grep -n")])
        # Her precision: FF and VT are in BREAKS, so bare drops them; "##" +
        # FF + space + "D-012" passes the gate and gets a heading gap naming
        # the CR and the FF, though no h2 renders (the 11/14 rule: a break
        # inside the marker; renderer heading-ness isn't asked). Space + FF
        # renders an h2 and names the same two.
        for line, ks in (("x\r##\f D-012 \u00b7 title", [1, 4]),
                         ("x\r##\v D-012 \u00b7 title", [1, 4]),
                         ("x\r## \fD-012 \u00b7 title", [1, 5])):
            with self.subTest(line=repr(line)):
                unread = {}
                self.assertEqual(check.closed_decisions("# D\n\n" + line + "\n", unread), {})
                w, = unread["D-012"]
                self.assertEqual((w.kind, sorted(w.ks)), ("heading", ks))
                self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", [w]), [])

    def test_cr_lume_2026_11_19_twins(self):
        # Lume #forge 2026-11-19, pins, not a fix. VT in place of the FF
        # after "## " renders the same h2 (markdown-it-py 4.3.0, CommonMark
        # mode) and gets the same heading gap, naming the CR and the VT.
        check = import_check()
        for line, ks in (("x\r## \vD-012 \u00b7 title", [1, 5]),
                         ("x\r## \fD-012 \u00b7 title", [1, 5])):
            with self.subTest(line=repr(line)):
                unread = {}
                self.assertEqual(check.closed_decisions("# D\n\n" + line + "\n", unread), {})
                w, = unread["D-012"]
                self.assertEqual((w.kind, sorted(w.ks)), ("heading", ks))
                self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", [w]), [])
        # Trailing FF or VT. "## D-012" with no " \u00b7" after the number is
        # not the closed-heading format, FF or not (it renders an h2 and was
        # never closed), so the break is LINE BREAK only, after a CR too.
        for line, lb in (("## D-012\f", "U+000C at code point 8"),
                         ("## D-012\v", "U+000B at code point 8"),
                         ("x\r## D-012\f", "U+000D at code point 1, U+000C at code point 10"),
                         ("x\r## D-012\v", "U+000D at code point 1, U+000B at code point 10")):
            with self.subTest(line=repr(line)):
                unread = {}
                self.assertEqual(check.closed_decisions("# D\n\n" + line + "\n", unread), {})
                self.assertEqual(unread, {})
                self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", []),
                                 [(f"DECISIONS.md line 3", lb + ", "
                                   "a line break to str.splitlines, not to grep -n")])
        # With the title, a trailing FF is after the head: at column 0 the
        # heading closes and LINE BREAK names the FF; after a CR the heading
        # gap names the CR only (ks {1}) and LINE BREAK names the FF.
        line = "## D-012 \u00b7 title\f"
        self.assertEqual(list(check.closed_decisions("# D\n\n" + line + "\n")), ["D-012"])
        self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", []),
                         [("DECISIONS.md line 3", "U+000C at code point 16, "
                           "a line break to str.splitlines, not to grep -n")])
        line = "x\r## D-012 \u00b7 title\f"
        unread = {}
        self.assertEqual(check.closed_decisions("# D\n\n" + line + "\n", unread), {})
        w, = unread["D-012"]
        self.assertEqual((w.kind, sorted(w.ks)), ("heading", [1]))
        self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", [w]),
                         [("DECISIONS.md line 3", "U+000C at code point 18, "
                           "a line break to str.splitlines, not to grep -n")])

    def test_cr_tab_second_heading_and_breaks_in_head(self):
        # A tab heading after a CR is never closed; a break inside the
        # marker or between the hashes and the tab is in head, named once.
        check = import_check()
        line = "## D-011 \u00b7 a\r##\tD-012 \u00b7 b"
        unread = {}
        self.assertEqual(list(check.closed_decisions("# D\n\n" + line + "\n", unread)), ["D-011"])
        w, = unread["D-012"]
        self.assertEqual((w.kind, sorted(w.ks)), ("heading", [12]))
        self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", [w]), [])
        for line, ks in (("x\r#\u2028#\tD-012 \u00b7 t", [1, 3]),
                         ("x\r##\u2028\tD-012 \u00b7 t", [1, 4]),
                         ("x\r \u2028##\tD-012 \u00b7 t", [1, 3])):
            with self.subTest(line=line):
                unread = {}
                check.closed_decisions("# D\n\n" + line + "\n", unread)
                w, = unread["D-012"]
                self.assertEqual(sorted(w.ks), ks)
                self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", [w]), [])

    def test_col0_tab_is_not_closed_and_no_heading_gap(self):
        # Lume's pin at column 0, scoped (SPEC \u00a70, @grok 2026-11-17): the
        # ledger's format is "## " with U+0020 after the hashes; "##", TAB,
        # "D-012" there is not closed and no heading gap is tried: no break
        # to name. Not silence: see test_lume_col0_tab_pin.
        check = import_check()
        for line in ("##\tD-012 \u00b7 t", "##\t\tD-012 \u00b7 t", "##\u2028\tD-012 \u00b7 t"):
            with self.subTest(line=line):
                unread = {}
                self.assertEqual(check.closed_decisions("# D\n\n" + line + "\n", unread), {})
                self.assertEqual(unread, {})

    def test_cr_tab_gate_source(self):
        src = CHECK.read_text(encoding="utf-8")
        body = src[src.index("def closed_decisions"):src.index("for sec in re.split")]
        code = "\n".join(l.split("#")[0] for l in body.split("\n"))
        self.assertIn("bare.startswith(heads, ind)", code)
        self.assertEqual(import_check().CLOSED_HEAD.pattern[:10], "##[ \\t]+(D")
        self.assertEqual(import_check().COL0_HEAD.pattern[:5], "## (D")
        self.assertIn("CLOSED_HEAD if s else COL0_HEAD", code)
        self.assertIn("not COL0_HEAD.match(line)", code)
        # Column 0 closes only at "## ", U+0020 (SPEC \u00a70, @grok 2026-11-17).
        self.assertIn('re.split(r"(?m)^## ", text)', src)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_kama_cr_tab_pin(self):
        # Before (49c701f): exit 1 with only LINE BREAK naming U+000D at 1.
        g, p = self.run_head(self.KAMA_CR_TAB)
        self.assertEqual(p.returncode, 1)
        rows = [l.strip() for l in g if "[UNREADABLE]" in l]
        self.assertEqual(rows, ["[UNREADABLE] D-001: DECISIONS.md line 3: U+000D at code point 1 "
                                "in D-001's heading"])
        self.assertEqual([l for l in g if "[LINE BREAK]" in l], [])

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_lume_col0_tab_pin(self):
        # Lume: "##", TAB, "D-012 \u00b7 title" read as D-012's heading or a
        # named gap, never silence. At column 0 it is not closed (ledger
        # format), so where the D-number is pinned, dropped or sourced it is
        # named: PIN DRIFT and NOT CLOSED, exit 1, and no row claims a break.
        g, p = self.run_head(self.LUME_COL0_TAB)
        self.assertEqual(p.returncode, 1)
        self.assertIn("  [PIN DRIFT] D-001: in the pin set; not closed in DECISIONS.md", g)
        self.assertTrue(any(l.startswith("  [NOT CLOSED] D-001:") for l in g))
        self.assertEqual([l for l in g if "[LINE BREAK]" in l or "[UNREADABLE]" in l], [])

    KAMA_CR_TAB_TAB = "x\r##\t\tD-001 \u00b7 title"

    def test_cr_one_or_more_separators_then_the_d_number(self):
        # Kama #forge 2026-11-18: CommonMark takes one or more spaces or tabs
        # after the hashes. "x", CR, "##", TAB, TAB, "D-012 \u00b7 title"
        # renders a paragraph and an h2 "D-012 \u00b7 title", as do space+space,
        # space+tab, tab+space and eight spaces (markdown-it-py 4.3.0). On
        # 92059f2 the gate opened but CLOSED_HEAD asked "##[ \\t](D-", so no
        # heading gap was tried and only LINE BREAK named U+000D at 1.
        check = import_check()
        for sep in ("\t\t", "  ", " \t", "\t ", " " * 8, "\t" * 3, " \t \t"):
            for n in (0, 1, 2, 3):
                for d in ("D-012", "D-001"):
                    line = "x\r" + " " * n + "##" + sep + d + " \u00b7 title"
                    with self.subTest(line=line):
                        unread = {}
                        self.assertEqual(check.closed_decisions("# D\n\n" + line + "\n", unread), {})
                        w, = unread[d]
                        self.assertEqual((w.kind, set(w.ks)), ("heading", {1}))
                        self.assertEqual(w.row, f"DECISIONS.md line 3: U+000D at code point 1 in {d}'s heading")
                        self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", [w]), [])

    def test_cr_break_among_separators_and_second_heading(self):
        # A break among the separators is in head, like one inside the
        # marker, named once; a second heading after a CR with two tabs is
        # never closed and gets its own heading gap.
        check = import_check()
        for line, ks in (("x\r##\t\u2028\tD-012 \u00b7 t", [1, 5]),
                         ("x\r## \u2028 D-012 \u00b7 t", [1, 5]),
                         ("x\r##  \u2029 \tD-012 \u00b7 t", [1, 6])):
            with self.subTest(line=line):
                unread = {}
                self.assertEqual(check.closed_decisions("# D\n\n" + line + "\n", unread), {})
                w, = unread["D-012"]
                self.assertEqual((w.kind, sorted(w.ks)), ("heading", ks))
                self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", [w]), [])
        line = "## D-011 \u00b7 a\r##\t\tD-012 \u00b7 b"
        unread = {}
        self.assertEqual(list(check.closed_decisions("# D\n\n" + line + "\n", unread)), ["D-011"])
        w, = unread["D-012"]
        self.assertEqual((w.kind, sorted(w.ks)), ("heading", [12]))
        self.assertEqual(check.line_breaks(["", "", line], "DECISIONS.md", [w]), [])

    def test_col0_more_than_one_separator_unchanged(self):
        # Column 0 unchanged (SPEC \u00a70, @grok 2026-11-17/18): the ledger's
        # format is "## ", U+0020 once, then the D-number. Two spaces, two
        # tabs, space+tab there are not closed, and no heading gap is tried.
        check = import_check()
        for line in ("##  D-012 \u00b7 t", "##\t\tD-012 \u00b7 t", "## \tD-012 \u00b7 t",
                     "##\t D-012 \u00b7 t", "##" + " " * 8 + "D-012 \u00b7 t", "##\u2028  D-012 \u00b7 t"):
            with self.subTest(line=line):
                unread = {}
                self.assertEqual(check.closed_decisions("# D\n\n" + line + "\n", unread), {})
                self.assertEqual(unread, {})
        self.assertEqual(list(check.closed_decisions("# D\n\n## D-012 \u00b7 t\n")), ["D-012"])

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_kama_cr_tab_tab_pin(self):
        # Before (92059f2): exit 1 with only LINE BREAK naming U+000D at 1.
        g, p = self.run_head(self.KAMA_CR_TAB_TAB)
        self.assertEqual(p.returncode, 1)
        rows = [l.strip() for l in g if "[UNREADABLE]" in l]
        self.assertEqual(rows, ["[UNREADABLE] D-001: DECISIONS.md line 3: U+000D at code point 1 "
                                "in D-001's heading"])
        self.assertEqual([l for l in g if "[LINE BREAK]" in l], [])

    def test_line_breaks_asks_ks_not_cps(self):
        src = CHECK.read_text(encoding="utf-8")
        body = src[src.index("def line_breaks"):src.index("def closed_decisions")]
        code = "\n".join(l.split("#")[0] for l in body.split("\n") if '"""' not in l)
        self.assertIn('"ks"', code)
        self.assertNotIn('"cps"', code)
        self.assertNotIn("ord(c)) not in covered", code)


class AuthorAsciiFold(unittest.TestCase):
    """The AUTHOR / claimant compare folds ASCII only (SPEC §0; Kama #forge
    2026-11-21, Lume no cut): A-Z to a-z, no table. A reader or Pin author with
    a non-ASCII character is NOT COMPARED naming the code point, not counted."""

    PIN = "event 7 (@{a}, 2026-08-10): closed"

    def line(self, who, ev="8"):
        ev = f" event {ev}," if ev else ""
        return f"- {who},{ev} 2026-08-11: pin 7 read against `abc1234`."

    def kind(self, who, author, ev="8"):
        check = import_check()
        m = check.READ_LINE.match(self.line(who, ev))
        return check.read_kind(m.groups(), "565", author)

    def run_cover(self, who, author, ev="8", rest=""):
        spec = SPEC.replace("event 7: closed", self.PIN.format(a=author)).replace(
            READ, f"  - {who},{' event ' + ev + ',' if ev else ''} 2026-08-11: pin 7 read against `abc1234`{rest}.\n")
        return PinReads().cover(spec=spec, at_commit=None)

    def test_ascii_case_folds(self):
        for who, author in (("@Kama", "kama"), ("kama", "@KAMA"), ("@LuMe", "@lUmE")):
            with self.subTest(who=who):
                self.assertEqual(self.kind(who, author), "AUTHOR")
        self.assertEqual(self.kind("@kama", "lume"), "counted")

    def test_unicode_only_case_equalities_are_not_compared(self):
        # casefold said equal: KELVIN SIGN to k, sharp s to ss, dotted capital I to i + U+0307.
        for who, author in (("@\u212Aama", "@kama"), ("@stra\u00dfe", "@STRASSE"),
                            ("@\u0130", "@i\u0307")):
            with self.subTest(who=who):
                self.assertEqual(who.casefold(), author.casefold())
                self.assertEqual(self.kind(who, author), "NOT COMPARED")

    def test_pin_author_non_ascii_is_not_compared(self):
        self.assertEqual(self.kind("@a", "@\u00e9"), "NOT COMPARED")
        self.assertEqual(self.kind("@\u00e9", "@\u00e9"), "NOT COMPARED")  # equal, still not compared

    def test_any_non_ascii_character_triggers_not_only_letters(self):
        # Reading of "letter" (@grok draft): a digit, a quote or a space is Unicode's too.
        for c in ("\u0663", "\u2019", "\u00a0x", "\u2603"):
            with self.subTest(c=c):
                self.assertEqual(self.kind("@a" + c, "@a"), "NOT COMPARED")

    def test_author_mark_and_pin_event_need_no_compare(self):
        self.assertEqual(self.kind("@\u00e9 AUTHOR:", "@a"), "AUTHOR")
        self.assertEqual(self.kind("@\u00e9", "@a", ev="565"), "AUTHOR")
        check = import_check()
        m = check.READ_LINE.match("- @b, event 9, 2026-08-11: pin 7 read against `abc1234`. AUTHOR.")
        self.assertEqual(check.read_kind(m.groups(), "565", "@\u00e9"), "AUTHOR")

    def test_no_own_post_stays_claimed_and_no_author_compares_nothing(self):
        self.assertEqual(self.kind("@\u00e9", "@a", ev=""), "CLAIMED")
        self.assertEqual(self.kind("@a", "@a", ev=""), "AUTHOR")
        self.assertEqual(self.kind("@\u00e9", None), "counted")

    def test_code_points_are_named_in_order_once(self):
        check = import_check()
        self.assertEqual(check.non_ascii("@a\u00e9\u00e9\u212a"), ["U+00E9", "U+212A"])
        self.assertEqual(check.non_ascii("@Kama"), [])
        m = check.READ_LINE.match(self.line("@\u212Aama"))
        self.assertEqual(check.not_compared_why(m.groups(), "@\u00e9"),
                         "reader has U+212A; Pin author has U+00E9")

    def test_cli_names_the_code_point_and_does_not_count(self):
        p = self.run_cover("@\u212Aama", "@kama")
        self.assertIn("[NOT COMPARED, not counted]", p.stdout)
        self.assertIn("reader has U+212A", p.stdout)
        self.assertIn("0 counted; 0 AUTHOR, 0 CLAIMED, 1 NOT COMPARED, not counted", p.stdout)
        self.assertIn("[UNWITNESSED] pin quote: no counted", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_cli_pin_author_non_ascii_names_the_code_point(self):
        p = self.run_cover("@a", "@\u00e9")
        self.assertIn("Pin author has U+00E9", p.stdout)
        self.assertIn("1 NOT COMPARED", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_cli_ascii_case_variant_is_author_not_counted(self):
        p = self.run_cover("@KAMA", "@kama")
        self.assertIn("1 AUTHOR", p.stdout)
        self.assertNotIn("1 NOT COMPARED", p.stdout)

    def test_source_has_no_casefold_in_the_author_compare(self):
        code = inspect.getsource(import_check().read_kind) + inspect.getsource(import_check().ascii_name)
        self.assertNotIn(".casefold(", code)


class Section7Nov27(unittest.TestCase):
    """Kama #forge 2026-11-27, §7: five marks, yes to all, with narrowings."""

    def rb(self, review_by="2026-12-01", **kw):
        return {**receipt("r-1"), "review_by": review_by, **kw}

    # check date: the UTC date when the run starts, printed in the report
    def test_default_check_date_is_the_utc_run_start_date(self):
        import datetime as dt
        import importlib.util
        spec = importlib.util.spec_from_file_location("check_under_test", CHECK)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        class Fake(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                # 1 AM UTC on the 28th is 7 PM on the 27th in Kansas
                return dt.datetime(2026, 11, 28, 1, 0, tzinfo=dt.timezone.utc).astimezone(tz)
        mod.datetime = Fake
        self.assertEqual(mod.run_start_date(), dt.date(2026, 11, 28))

    def test_default_run_prints_the_utc_check_date(self):
        import datetime as dt
        with tempfile.TemporaryDirectory() as d:
            sidecar = Path(d) / "report.md.receipts.jsonl"
            sidecar.write_text(json.dumps(receipt("r-1")) + "\n")
            (Path(d) / "raw.txt").write_bytes(RAW)
            before = dt.datetime.now(dt.timezone.utc).date()
            p = subprocess.run([sys.executable, str(CHECK), str(sidecar)],
                               capture_output=True, text=True)
            after = dt.datetime.now(dt.timezone.utc).date()
        self.assertTrue(any(f"checked: {x} (UTC date when the run started)" in p.stdout
                            for x in {before, after}), p.stdout)

    def test_today_flag_is_labelled(self):
        self.assertIn("checked: 2026-09-27 (--today)", run([receipt("r-1")]).stdout)

    # review_by that is not a real date is an error naming line and field
    def test_review_by_not_a_calendar_date_names_line_and_field(self):
        for bad in ("2026-02-30", "2026-13-01", "2026-00-10", "2025-02-29", "2026-1-05"):
            p = run([receipt("r-0"), self.rb(bad, id="r-1")])
            self.assertEqual(p.returncode, 1, bad)
            self.assertIn(f"receipt on line 2 has review_by {bad!r}, not a YYYY-MM-DD date",
                          p.stderr, bad)

    def test_leap_day_review_by_is_a_date(self):
        p = run([self.rb("2028-02-29", review_conditions="rerun")])
        self.assertEqual(p.returncode, 0)

    # conditions: print by default, error under --strict
    def test_no_conditions_is_a_report_row_by_default(self):
        cases = {"absent": {}, "empty": {"review_conditions": ""},
                 "spaces": {"review_conditions": "   "},
                 }
        for name, kw in cases.items():
            p = run([self.rb(**kw)])
            self.assertIn("  [REVIEW CONDITIONS] line 1: r-1 review_by 2026-12-01: has ",
                          p.stdout, name)
            self.assertIn("names no condition", p.stdout.replace("no review_conditions beside it",
                          "names no condition"), name)
            self.assertEqual(p.returncode, 0, name)  # a row, not a failing mark

    def test_no_conditions_is_an_error_under_strict(self):
        for kw in ({}, {"review_conditions": ""}, {"review_conditions": "  "}):
            p = run([self.rb(**kw)], "--strict")
            self.assertNotEqual(p.returncode, 0, kw)
            self.assertIn("error: r-1 (line 1) review_by has ", p.stderr, kw)

    def test_row_says_which_kind(self):
        self.assertIn('has review_conditions "": it names no condition', run([self.rb(review_conditions="")]).stdout)
        self.assertIn("of whitespace only", run([self.rb(review_conditions=" ")]).stdout)

    def test_pins_a_condition_is_not_a_row_and_no_review_by_needs_none(self):
        p = run([self.rb(review_conditions="rerun the count")], "--strict")
        self.assertNotIn("REVIEW CONDITIONS", p.stdout)
        self.assertEqual(p.returncode, 0)
        p = run([receipt("r-1")], "--strict")
        self.assertNotIn("REVIEW CONDITIONS", p.stdout)

    def test_nbsp_alone_prints_review_conditions(self):
        # Kama #forge 2026-11-28: blank is the §4.1 whitespace list, NBSP on it.
        # On 4e4d22a (strip(" ")) NBSP alone was a condition: no row.
        for v in ("\u00a0", "\u00a0\u2003 \t"):
            p = run([self.rb(review_conditions=v)])
            self.assertIn("[REVIEW CONDITIONS] line 1: r-1 review_by 2026-12-01: has review_conditions of whitespace only", p.stdout)
            self.assertEqual(run([self.rb(review_conditions=v)], "--strict").returncode, 1)

    def test_shows_as_nothing_prints_review_conditions(self):
        # U+3164 alone: Default_Ignorable, folds to nothing. Failed on 4e4d22a.
        for v in ("\u3164", "\u200b", "\u2800", "\u3164\u00a0\u200b"):
            with self.subTest(v=v):
                p = run([self.rb(review_conditions=v)])
                self.assertIn("[REVIEW CONDITIONS] line 1: r-1 review_by 2026-12-01: has review_conditions", p.stdout)
                self.assertEqual(p.returncode, 0)
                self.assertEqual(run([self.rb(review_conditions=v)], "--strict").returncode, 1)

    def test_pin_visible_condition_is_not_a_row(self):
        for v in ("7", "\u00a0rerun\u00a0", "e\u0301", "\u2605"):
            self.assertNotIn("REVIEW CONDITIONS", run([self.rb(review_conditions=v)]).stdout, v)

    def test_review_conditions_non_string_is_an_error(self):
        # Kama #forge 2026-11-28; on 4e4d22a each checked OK. With or without review_by.
        for value, name in ((7, "a number"), (None, "null"), (True, "a boolean"),
                            (["a"], "an array"), ({"a": 1}, "an object")):
            for extra in ({}, {"review_by": "2026-12-01"}):
                with self.subTest(value=value, extra=extra):
                    p = run([receipt("r-1"), {**receipt("r-2"), **extra, "review_conditions": value}])
                    self.assertIn(f"error: receipt on line 2 field 'review_conditions' is {name}, not a string", p.stderr)
                    self.assertNotIn("Traceback", p.stderr)
                    self.assertEqual(p.returncode, 1)

    # review recorded: the current view only; a bad supersedes records nothing
    def test_bad_supersedes_records_no_review(self):
        old = self.rb("2026-09-01", review_conditions="c")
        for target in ("r-9", "", "r-2"):  # not in file, no id, its own id
            p = run([old, receipt("r-2", target)])
            self.assertIn("[ STALE ] r-1", p.stdout, target)
            self.assertIn("BAD SUPERSEDES", p.stdout, target)

    def test_good_supersedes_records_a_review(self):
        old = self.rb("2026-09-01", review_conditions="c")
        self.assertNotIn("[ STALE ]", run([old, receipt("r-2", "r-1")]).stdout)

    def test_forward_pointer_records_no_review(self):
        first = {**self.rb("2026-09-01", review_conditions="c"), "supersedes": "r-2"}
        p = run([first, receipt("r-2")])
        self.assertIn("[ STALE ] r-1", p.stdout)
        self.assertIn("an id on a later line", p.stdout)

    def test_stale_reads_the_current_view_only(self):
        old = self.rb("2026-09-01", review_conditions="c")
        p = run([old, receipt("r-2", "r-1")], "--all")
        self.assertNotIn("[ STALE ]", p.stdout)
        p = run([old, receipt("r-2", "r-1")])
        self.assertNotIn("[ STALE ]", p.stdout)

    def test_a_review_is_not_any_other_field(self):
        old = self.rb("2026-09-01", review_conditions="c")
        later = {**receipt("r-2"), "claim": "reviewed r-1: conditions met", "derivation": "r-1"}
        self.assertIn("[ STALE ] r-1", run([old, later]).stdout)


def drawn_by(seed, n, k=1):
    """Indexes random.Random(seed).sample draws from a pool of n, as check.py draws."""
    import random
    return [i for i in random.Random(seed).sample(range(n), k)]


def seed_missing(index, n):
    """A seed whose draw of 1 from n does not take index."""
    return next(s for s in range(100) if drawn_by(s, n) != [index])


class ConformanceSubsetAndDisputed(unittest.TestCase):
    """Kama #forge 2026-11-29, §9: a subset MUST say which, printed in the
    report like the check date; core still prints DISPUTED when present.
    Drawn or not, and naming what is skipped too: Grok's calls."""

    def test_report_prints_the_subset_it_implements_and_skips(self):
        # On 7220bd8 the checked: line said "subset; see its header" and the
        # report named nothing it skipped.
        out = run([receipt("r-1", sha256=sha(RAW))]).stdout
        lines = out.splitlines()
        at = next(i for i, l in enumerate(lines) if l.startswith("  checked: "))
        self.assertTrue(lines[at + 1].startswith(
            "  implements: core: §4.1 with its errors (types, the control rule, exact ids)"), out)
        self.assertTrue(lines[at + 2].startswith("  not implemented: §5.4 scheduled emission"), out)
        self.assertNotIn("see its header", out)

    def test_subset_is_printed_on_a_failing_run_too(self):
        out = run([receipt("r-1", sha256="0" * 64)]).stdout
        self.assertIn("[CHANGED] r-1", out)
        self.assertIn("  implements: core: ", out)
        self.assertIn("  not implemented: ", out)

    def test_not_implemented_line_names_the_section_of_every_mark_the_header_skips(self):
        # Header "Not implemented:" marks, by their §5.5 section.
        out = run([receipt("r-1", sha256=sha(RAW))]).stdout
        skipped = next(l for l in out.splitlines() if l.startswith("  not implemented: "))
        for sec in ("§11.1", "§11.2", "§11.4", "§11.5", "§11.6", "§11.7", "§11.8",
                    "§11.9", "§10 ", "§5.4"):
            with self.subTest(sec=sec):
                self.assertIn(sec, skipped)
        # §11.3 is done in part, so it sits on implements: once, naming the
        # part skipped (Grok's call, SPEC §9, 2026-11-30); on 31731f4 the
        # skip sat on not implemented: as "(§11.3)", a second listing.
        done = next(l for l in out.splitlines() if l.startswith("  implements: "))
        self.assertIn("§11.3 reads (kind read; not who fixed party_registry", done)
        src = CHECK.read_text()
        head = src[src.index("# Not implemented:"):src.index("# Scheduled emission")]
        for mark in ("UNREAD", "SELF-READ", "UNTESTED", "UNBOUNDED", "SELF-REPORTED",
                     "BOUNDED", "WITNESSED", "UNRECORDED", "CLAIMED", "§11.9 (intent)"):
            self.assertIn(mark, head)  # the list mapped above, still the header's

    def test_subset_lines_carry_no_mark_or_verdict_name(self):
        # Readers grep the report for marks; a subset line must not read as a
        # row. No run of 4+ capitals (OK too) on either line.
        import re
        out = run([receipt("r-1", sha256=sha(RAW))]).stdout
        for l in out.splitlines():
            if l.startswith(("  implements: ", "  not implemented: ")):
                self.assertEqual(re.findall(r"\b[A-Z][A-Z-]+\b", l), [], l)

    def test_undrawn_disputed_receipt_is_printed_and_fails(self):
        # On 7220bd8 a --sample that missed r-2 printed no DISPUTED, exit 0.
        seed = seed_missing(1, 2)
        p = run([receipt("r-1", sha256=sha(RAW)),
                 {**receipt("r-2", sha256=sha(RAW)), "disputed": "overreaches"}],
                "--sample", "1", "--seed", str(seed))
        self.assertIn("[  OK   ] r-1", p.stdout)
        self.assertIn("[DISPUTED] line 2: r-2 (not drawn by the sample): "
                      "human mark, not computed: overreaches\n", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_undrawn_disputed_true_and_blank_print_as_true(self):
        seed = seed_missing(1, 2)
        for value in (True, "", "  "):
            with self.subTest(value=value):
                p = run([receipt("r-1", sha256=sha(RAW)),
                         {**receipt("r-2", sha256=sha(RAW)), "disputed": value}],
                        "--sample", "1", "--seed", str(seed))
                self.assertIn("[DISPUTED] line 2: r-2 (not drawn by the sample): "
                              "human mark, not computed\n", p.stdout)
                self.assertEqual(p.returncode, 1)

    def test_drawn_disputed_receipt_is_printed_once(self):
        seed = next(s for s in range(100) if drawn_by(s, 2) == [1])
        p = run([receipt("r-1", sha256=sha(RAW)),
                 {**receipt("r-2", sha256=sha(RAW)), "disputed": "overreaches"}],
                "--sample", "1", "--seed", str(seed))
        self.assertEqual(p.stdout.count("DISPUTED"), 1, p.stdout)
        self.assertIn("[DISPUTED] r-2: human mark, not computed: overreaches", p.stdout)
        self.assertNotIn("not drawn", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_superseded_disputed_is_outside_the_view_unless_all(self):
        rs = [receipt("r-1", sha256=sha(RAW)),
              {**receipt("r-2", sha256=sha(RAW)), "disputed": "overreaches"},
              receipt("r-3", supersedes="r-2", sha256=sha(RAW))]
        current = run(rs)
        self.assertNotIn("DISPUTED", current.stdout)
        self.assertEqual(current.returncode, 0)
        seed = seed_missing(1, 3)
        every = run(rs, "--all", "--sample", "1", "--seed", str(seed))
        self.assertIn("[DISPUTED] line 2: r-2 (not drawn by the sample)", every.stdout)
        self.assertEqual(every.returncode, 1)

    def test_false_or_absent_disputed_undrawn_is_no_row(self):
        seed = seed_missing(1, 2)
        p = run([receipt("r-1", sha256=sha(RAW)),
                 {**receipt("r-2", sha256=sha(RAW)), "disputed": False}],
                "--sample", "1", "--seed", str(seed))
        self.assertNotIn("DISPUTED", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_core_reads_41_errors_before_any_ok_line(self):
        # Pin, passes on 7220bd8: core reads §4.1 with its errors (types, the
        # control rule, exact ids), so a faked receipt prints no OK line.
        cases = (({**receipt("r-1", sha256=sha(RAW)), "claim": 7}, "claim"),
                 ({**receipt("r-1", sha256=sha(RAW)), "claim": "ok\n  [  OK   ] r-9"}, "claim"),
                 ({**receipt("r-1", sha256=sha(RAW)), "supersedes": 3}, "supersedes"))
        for r, field in cases:
            with self.subTest(field=field, r=r[field]):
                p = run([r])
                self.assertEqual(p.returncode, 1)
                self.assertIn(f"field '{field}'", p.stderr)
                self.assertNotIn("[  OK   ]", p.stdout)
        dup = run([receipt("r-1", sha256=sha(RAW)), receipt("r-1", sha256=sha(RAW))])
        self.assertNotEqual(dup.returncode, 0)
        self.assertNotIn("[  OK   ]", dup.stdout)
        nfc = run([receipt("\u00e9", sha256=sha(RAW)),
                   receipt("r-2", supersedes="e\u0301", sha256=sha(RAW))])
        self.assertIn("0 superseded", nfc.stdout)  # exact ids: e+U+0301 supersedes nothing
        self.assertIn("[BAD SUPERSEDES] line 2: r-2", nfc.stdout)


def load_check():
    import importlib.util
    spec = importlib.util.spec_from_file_location("check_under_test", CHECK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def headings(text):
    """SPEC's numbered sections, read here on their own (not check.py's
    regex): '## N. ' and '### N.M ' at a line start, ASCII digits."""
    import re
    return [m.group(1) for m in re.finditer(r"(?m)^#{2,3} ([0-9]+(?:\.[0-9]+)?)\.? ", text)]


def listed(line):
    import re
    return re.findall(r"§([0-9]+(?:\.[0-9]+)?)", line)


class ConformanceEverySection(unittest.TestCase):
    """Kama #forge 2026-11-30, §9: implements: and not implemented: together
    list every section, no gaps; a section on neither line is a silent skip.
    Pin a report that leaves one out. Which sections, each once, no ranges,
    parts named beside a section done in part: Grok's call (SPEC §9)."""

    SPEC = ROOT / "SPEC.md"

    def lines(self):
        out = run([receipt("r-1", sha256=sha(RAW))]).stdout
        get = lambda p: next(l[len(p):] for l in out.splitlines() if l.startswith(p))
        return get("  implements: "), get("  not implemented: ")

    def test_report_lines_cover_every_spec_section_exactly(self):
        # Derived from SPEC.md, read from the report. On 31731f4: §0-§3, §4,
        # §4.3-§4.6, §5, §5.3, §5.5, §7 on neither line... and §11.3 on both.
        sections = headings(self.SPEC.read_text(encoding="utf-8"))
        done, skipped = self.lines()
        done, skipped = listed(done), listed(skipped)
        self.assertEqual(sorted(set(done) | set(skipped)), sorted(sections))
        self.assertEqual(set(done) & set(skipped), set())
        self.assertEqual(len(done) + len(skipped), len(sections), (done, skipped))

    def test_spec_numbers_39_sections_and_says_so(self):
        text = self.SPEC.read_text(encoding="utf-8")
        self.assertEqual(len(headings(text)), 39)
        self.assertIn("39 at this", text[text.index("## 9. Conformance"):text.index("## 10. ")])

    def test_checker_reads_the_same_sections(self):
        mod = load_check()
        text = self.SPEC.read_text(encoding="utf-8")
        self.assertEqual(mod.spec_sections(text), headings(text))
        self.assertEqual(mod.section_gaps(mod.spec_sections(text)), [])

    def test_a_report_that_leaves_one_section_out_is_caught(self):
        # Her pin: drop each section in turn from whichever line carries it.
        import re
        mod = load_check()
        sections = mod.spec_sections(self.SPEC.read_text(encoding="utf-8"))
        for sec in sections:
            with self.subTest(sec=sec):
                cut = re.compile("§" + re.escape(sec) + r"(?![0-9.]*[0-9])")
                imp, skip = cut.sub("", mod.IMPLEMENTS), cut.sub("", mod.NOT_IMPLEMENTED)
                self.assertNotEqual((imp, skip), (mod.IMPLEMENTS, mod.NOT_IMPLEMENTED))
                self.assertEqual(mod.section_gaps(sections, imp, skip),
                                 [f"§{sec} on neither line: a silent skip"])

    def test_a_section_on_both_lines_is_caught(self):
        mod = load_check()
        sections = mod.spec_sections(self.SPEC.read_text(encoding="utf-8"))
        self.assertEqual(mod.section_gaps(sections, mod.IMPLEMENTS + ", §11.3 again",
                                          mod.NOT_IMPLEMENTED),
                         ["§11.3 twice on implements"])
        self.assertEqual(mod.section_gaps(sections, mod.IMPLEMENTS,
                                          mod.NOT_IMPLEMENTED + ", who fixed party_registry (§11.3)"),
                         ["§11.3 on both lines"])

    def test_a_range_lists_its_ends_only(self):
        # No ranges: "§11.4–§11.9" names two sections, and the four between are gaps.
        mod = load_check()
        sections = ["11", "11.4", "11.5", "11.6", "11.7", "11.8", "11.9"]
        self.assertEqual(mod.section_gaps(sections, "§11", "§11.4\u2013§11.9"),
                         [f"§11.{n} on neither line: a silent skip" for n in (5, 6, 7, 8)])

    def test_a_section_spec_does_not_have_is_caught(self):
        mod = load_check()
        self.assertEqual(mod.section_gaps(["1", "2"], "§1", "§2, §14"),
                         ["§14 listed, but SPEC has no such section"])

    def test_a_new_spec_section_is_a_gap_until_listed(self):
        mod = load_check()
        text = self.SPEC.read_text(encoding="utf-8").replace(
            "## 12. Open questions", "### 11.10 Next class\n\n## 12. Open questions")
        self.assertEqual(mod.section_gaps(mod.spec_sections(text)),
                         ["§11.10 on neither line: a silent skip"])

    def test_spec_sections_reads_numbered_headings_only(self):
        mod = load_check()
        text = ("# receipts\n## 0. About\n## 1. The problem\n### 1.1 Sub\n"
                "#### 1.1.1 Too deep\n## Appendix A. Map\n### Dropped\n"
                "x ## 2. not at a line start\n##  3. two spaces\n"
                "## \u0663. Arabic-Indic digit\n")
        self.assertEqual(mod.spec_sections(text), ["0", "1", "1.1"])

    def test_a_section_done_in_part_names_what_it_skips(self):
        done, _ = self.lines()
        for part in ("§4.2 forms raw-bytes and lines-utf8-nl (not ",
                     "§5.2 warrant line (not ", "§5.3 this report (not ",
                     "§7 review_by and its conditions (not ",
                     "§11.3 reads (kind read; not "):
            with self.subTest(part=part):
                self.assertIn(part, done)

    def test_each_skip_says_why(self):
        _, skipped = self.lines()
        for why in ("§5.4 scheduled emission (outside one run)",
                    "§10.5 (a run's fixed lists, not a sidecar)",
                    "§11.9 (no decision names their fields)",
                    "§4.5 what a writer states (only their draft names are checked present)",
                    "§13 (prose, no rule a tool runs)"):
            with self.subTest(why=why):
                self.assertIn(why, skipped)


class Section11Dec01(unittest.TestCase):
    """Kama #forge 2026-12-01, §11 (Lume: no cut). kind outside the table is
    an UNKNOWN KIND row naming the line and value by default, an error under
    --strict, matched as an exact string; an absent registry MUST be said on
    the receipt's line; window takes the review_conditions fold: wrong shape
    a row, an error under --strict; an unreal date or a start after the end
    an error naming line and field, as review_by. Grok's calls: the kind row
    for every receipt in the file; the no-registry line on every kind read
    receipt a witness check runs on; window not a string an error, ASCII
    digits only, whenever present, any kind."""

    def read(self, **kw):
        return {**receipt("r-1", sha256=sha(RAW)), "kind": "read", "subject": "s",
                "authorizer": "a", "reader": "r", **kw}

    def test_her_pin_Read_with_subject_not_authorizer_and_no_witness(self):
        # On 18b5a04: a stderr warning, no report row, nothing computed, exit 0.
        r = self.read(kind="Read")
        p = run([r])
        self.assertIn("  [UNKNOWN KIND] line 1: r-1 kind 'Read' is not one of the §11 classes (", p.stdout)
        self.assertIn("matched exactly: no §11 mark computed for it", p.stdout)
        self.assertNotIn("UNWITNESSED", p.stdout)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        strict = run([r], "--strict")
        self.assertNotEqual(strict.returncode, 0)
        self.assertIn("kind is not one of the §11 classes", strict.stderr)

    def test_kind_matches_as_an_exact_string_no_fold(self):
        for kind in ("READ", "read ", " read", "\uff52\uff45\uff41\uff44", "re\u200bad", "bounded_run"):
            with self.subTest(kind=kind):
                p = run([self.read(kind=kind)])
                self.assertIn(f"[UNKNOWN KIND] line 1: r-1 kind {kind!r} is not one", p.stdout)

    def test_every_kind_in_the_table_prints_no_row(self):
        for kind in ("escalation", "seam", "read", "control", "bounded-run", "access",
                     "process", "authorization", "intent"):
            with self.subTest(kind=kind):
                p = run([{**receipt("r-1", sha256=sha(RAW)), "kind": kind}])
                self.assertNotIn("UNKNOWN KIND", p.stdout)
                self.assertNotIn("kind is not one of", p.stderr)

    def test_unknown_kind_row_names_every_line_superseded_too(self):
        # Grok's call: every receipt in the file, as REVIEW CONDITIONS.
        p = run([{**receipt("r-1", sha256=sha(RAW)), "kind": "invoice"},
                 {**receipt("r-2", supersedes="r-1", sha256=sha(RAW)), "kind": "Intent"}])
        self.assertIn("[UNKNOWN KIND] line 1: r-1 kind 'invoice'", p.stdout)
        self.assertIn("[UNKNOWN KIND] line 2: r-2 kind 'Intent'", p.stdout)
        self.assertEqual(p.returncode, 0)

    def test_printed_kind_takes_the_control_rule(self):
        for ch in ("\x07", "\x7f", "\x85", "\u2028"):
            with self.subTest(ch=hex(ord(ch))):
                p = run([self.read(kind="re" + ch + "ad")])
                self.assertNotEqual(p.returncode, 0)
                self.assertIn("line 1 field 'kind' contains control character", p.stderr)

    def test_no_registry_is_said_on_the_receipts_line(self):
        for kw in ({}, {"witness": "a"}, {"witness": "w-hand"}):
            with self.subTest(**kw):
                out = run([self.read(**kw), receipt("r-2", sha256=sha(RAW))]).stdout
                block = out[out.index("] r-1: claim r-1"):out.index("] r-2: claim r-2")]
                self.assertIn("note: no party_registry bound; transitional string-compare", block)

    def test_no_registry_line_not_said_where_no_witness_check_runs(self):
        # Grok's call: subject is the authorizer, so no witness check ran.
        out = run([self.read(subject="a")]).stdout
        self.assertNotIn("no party_registry bound", out)

    def test_her_pin_window_with_a_date_that_is_not_real(self):
        # On 18b5a04: a stderr warning, exit 0.
        p = run([self.read(witness="w-hand", window="2026-02-30/2026-03-01")])
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("error: receipt on line 1 field 'window' is '2026-02-30/2026-03-01': "
                      "start 2026-02-30 is not a real calendar date (§11.3)", p.stderr)
        p = run([self.read(witness="w-hand", window="2026-03-01/2026-13-01")])
        self.assertIn("field 'window' is '2026-03-01/2026-13-01': end 2026-13-01 is not a real "
                      "calendar date", p.stderr)

    def test_her_pin_window_that_ends_before_it_starts(self):
        p = run([self.read(witness="w-hand", window="2026-03-02/2026-03-01")])
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("error: receipt on line 1 field 'window' is '2026-03-02/2026-03-01': "
                      "starts 2026-03-02, after it ends 2026-03-01 (§11.3)", p.stderr)

    def test_a_one_day_window_is_fine(self):
        p = run([self.read(witness="w-hand", window="2026-03-01/2026-03-01")])
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn("WINDOW SHAPE", p.stdout)

    def test_window_of_another_shape_is_a_row_and_strict_fails(self):
        for w in ("w", "2026-9-1/2026-09-30", "2026-09-01", "2026-09-01/2026-09-30/2026-10-01",
                  "2026-09-01 / 2026-09-30", "\u0662026-09-01/2026-09-30", "20260901/20260930", ""):
            with self.subTest(w=w):
                r = self.read(witness="w-hand", window=w)
                p = run([r])
                self.assertIn(f"  [WINDOW SHAPE] line 1: r-1 window {w!r} is not "
                              "YYYY-MM-DD/YYYY-MM-DD (§11.3)", p.stdout)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertNotEqual(run([r], "--strict").returncode, 0)

    def test_window_that_is_not_a_string_is_an_error(self):
        for w in (None, 7, True, ["2026-09-01", "2026-09-30"], {"start": "2026-09-01"}):
            with self.subTest(w=w):
                p = run([self.read(witness="w-hand", window=w)])
                self.assertNotEqual(p.returncode, 0)
                self.assertIn("receipt on line 1 field 'window' is ", p.stderr)
                self.assertIn("not a string", p.stderr)

    def test_window_is_checked_whenever_present_any_kind(self):
        r = {**receipt("r-1", sha256=sha(RAW)), "window": "2026-02-30/2026-03-01"}
        p = run([r])
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("field 'window'", p.stderr)
        p = run([{**r, "window": "soon"}])
        self.assertIn("[WINDOW SHAPE] line 1: r-1 window 'soon'", p.stdout)

    def test_printed_window_takes_the_control_rule(self):
        p = run([self.read(witness="w-hand", window="soon\u2028[OK]")])
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("line 1 field 'window' contains control character U+2028", p.stderr)

    def test_spec_says_it(self):
        text = (ROOT / "SPEC.md").read_text(encoding="utf-8")
        s11 = text[text.index("## 11. Receipt classes"):text.index("### 11.1 ")]
        s113 = text[text.index("### 11.3 "):text.index("### 11.4 ")]
        self.assertIn("`UNKNOWN KIND` row", s11)
        self.assertNotIn("MAY warn", s11 + s113)
        self.assertIn("The check-report MUST say, on that receipt's line, that no\n  registry was bound", s113)
        self.assertIn("makes no Unicode read", s113)
        self.assertNotIn("one Unicode read, the", s113)


class Section0OnImplements(unittest.TestCase):
    """Kama #forge 2026-12-01, §9: §0 is not prose; it carries rules
    --coverage runs (ASCII-only digits, the ASCII AUTHOR fold), so it sits
    on implements: naming what it skips. Pin: a --coverage report that lists
    §0 under not implemented: fails. The coverage report prints the two
    lines: Grok's call. --coverage makes no Unicode read."""

    def cover(self, checker=CHECK, pre=()):
        return subprocess.run([sys.executable, *pre, str(checker), "--coverage",
                               str(ROOT / "SPEC.md"), str(ROOT / "DECISIONS.md"), "--pin", "565"],
                              capture_output=True, text=True)

    def test_section_0_sits_on_implements_naming_what_it_skips(self):
        out = run([receipt("r-1", sha256=sha(RAW))]).stdout
        done = next(l for l in out.splitlines() if l.startswith("  implements: "))
        skipped = next(l for l in out.splitlines() if l.startswith("  not implemented: "))
        self.assertIn("§0 for --coverage: ", done)
        self.assertIn("digits 0-9 only, the a-z author-name fold (not ", done)
        self.assertNotIn("§0", skipped)
        self.assertIn("§1, §2, §3, §8, §12, §13 (prose, no rule a tool runs)", skipped)

    def test_coverage_report_prints_the_two_lines(self):
        why = not_a_checkout(ROOT)
        if why:
            self.skipTest(why)
        p = self.cover()
        self.assertIn("\n  implements: core: ", p.stdout)
        self.assertIn("\n  not implemented: §5.4 ", p.stdout)
        self.assertIn("coverage: 0 gap(s)", p.stdout)
        self.assertEqual(p.returncode, 0, p.stdout)

    def test_her_pin_coverage_report_listing_0_on_not_implemented_fails(self):
        why = not_a_checkout(ROOT)
        if why:
            self.skipTest(why)
        src = CHECK.read_text(encoding="utf-8")
        moved = src.replace('"§1, §2, §3, §8, §12, §13 (prose', '"§0, §1, §2, §3, §8, §12, §13 (prose', 1)
        moved = moved.replace("also §0 for --coverage: ", "also ", 1)
        self.assertNotEqual(moved, src)
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "check.py"
            bad.write_text(moved, encoding="utf-8")
            p = self.cover(bad)
        self.assertIn("  [SUBSET] §0: on not implemented:, but --coverage runs its rules", p.stdout)
        self.assertIn("coverage: 1 gap(s)", p.stdout)
        self.assertEqual(p.returncode, 1)

    def test_coverage_section_gaps(self):
        mod = load_check()
        self.assertEqual(mod.coverage_section_gaps(), [])
        self.assertEqual([g[:2] for g in mod.coverage_section_gaps("§4", "§0, §1")],
                         [("SUBSET", "§0")])
        self.assertIn("not on implements:", mod.coverage_section_gaps("§4", "§1")[0][2])

    def test_coverage_makes_no_unicode_read(self):
        # unicodedata replaced by a module that fails on any use but the
        # version label, which the first line names (Lume #forge 2026-12-04):
        # --coverage still reads 0 gaps, since it makes no Unicode read (Kama).
        why = not_a_checkout(ROOT)
        if why:
            self.skipTest(why)
        poison = ("import sys, types, runpy\n"
                  "class Poison(types.ModuleType):\n"
                  "    unidata_version = '0.0.0'\n"
                  "    def __getattr__(self, name):\n"
                  "        raise RuntimeError('unicodedata.' + name + ' read')\n"
                  "sys.modules['unicodedata'] = Poison('unicodedata')\n"
                  "sys.argv = sys.argv[1:]\n"
                  "runpy.run_path(sys.argv[0], run_name='__main__')\n")
        p = self.cover(pre=("-c", poison))
        self.assertNotIn("unicodedata.", p.stderr)
        self.assertTrue(p.stdout.startswith("python ") and ", unicode 0.0.0\n" in p.stdout, p.stdout[:80])
        self.assertIn("coverage: 0 gap(s)", p.stdout)
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_spec_section_9_says_it(self):
        text = (ROOT / "SPEC.md").read_text(encoding="utf-8")
        s9 = text[text.index("## 9. Conformance"):text.index("## 10. ")]
        self.assertIn("(§1–§3, §8, §12, §13)", s9)
        self.assertNotIn("§0–§3", s9)
        self.assertIn("§0 is not prose", s9)


class NumberBoundsDec02(unittest.TestCase):
    """Kama #forge 2026-12-02, §0 (her cut on SPEC's old line 407): other
    coverage numbers ended at any character not an ASCII letter, digit or
    underscore, so as written "pin 56\u0665" read 56. Now every other number
    coverage reads (the Open questions heading's, a pin-read line's date and
    pin N) is bounded in ASCII at both ends, as a D-number is; otherwise
    nothing reads, never a shorter number. Her pins: "pin 56\u0665", "pin
    565x", a date ending "0\u0666". Lume #forge 2026-12-02, the front: "pin
    \u066556", "pin x56". Grok's call: a pin-read line whose date or pin reads
    nothing is printed, naming the field, not counted, not a gap (on
    45f18e4 it left the report with no line). Kama's narrowing: LINE BREAK
    reads the working tree only, and §0 on implements: says so."""

    LINE = "  - @a, event 8, {day}: pin {pin} read against `abc1234`.\n"

    def cover(self, pin, read, at_commit="", decisions=DECISIONS, extra=""):
        """--coverage --pin <pin> on the fixture, its Pin line citing <pin>
        and its pin-read line replaced by <read> (plus <extra> lines)."""
        spec = SPEC.replace("event 7:", f"event {pin}:").replace(READ, read + extra)
        if at_commit == "":
            at_commit = DECISIONS if shutil.which("git") else None
        with tempfile.TemporaryDirectory() as d:
            dec = Path(d) / "DECISIONS.md"
            if at_commit is not None:
                git = ["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
                subprocess.run(git[:3] + ["init", "-q"], check=True)
                dec.write_text(at_commit, encoding="utf-8")
                subprocess.run(git + ["add", "DECISIONS.md"], check=True)
                subprocess.run(git + ["commit", "-q", "--no-gpg-sign", "-m", "d"], check=True)
                sha_ = subprocess.run(git[:3] + ["rev-parse", "--short", "HEAD"], check=True,
                                      capture_output=True, text=True).stdout.strip()
                spec = spec.replace("abc1234", sha_)
            dec.write_text(decisions, encoding="utf-8")
            (Path(d) / "SPEC.md").write_text(spec, encoding="utf-8")
            return subprocess.run([sys.executable, str(CHECK), "--coverage", str(Path(d) / "SPEC.md"),
                                   str(dec), "--pin", pin], capture_output=True, text=True)

    def assertReadsNothing(self, p, pin, shown):
        # Never the shorter number: no line names the pin, so UNWITNESSED,
        # and the line is printed, naming the field, not a pin read (Kama
        # #forge 2026-12-03 cut "not counted": it is counted on unreadable: N).
        self.assertIn(f"pin reads naming event {pin}: 0 counted; 0 AUTHOR, 0 CLAIMED", p.stdout)
        self.assertIn(f"[UNWITNESSED] pin quote: no SPEC §0 pin-read line names event {pin}", p.stdout)
        self.assertIn(f"    pin-read line by @a unreadable, not a pin read: {shown} reads nothing "
                      "(a coverage number is ASCII 0-9, bounded in ASCII at both ends", p.stdout)
        self.assertEqual(p.returncode, 1, p.stdout)

    def test_kama_pin_56_arabic_indic_five(self):
        p = self.cover("56", self.LINE.format(day="2026-08-11", pin="56\u0665"))
        self.assertReadsNothing(p, "56", "pin '56<U+0665>'")

    def test_kama_pin_565x(self):
        p = self.cover("565", self.LINE.format(day="2026-08-11", pin="565x"))
        self.assertReadsNothing(p, "565", "pin '565x'")

    def test_kama_date_ending_arabic_indic_six(self):
        p = self.cover("7", self.LINE.format(day="2026-08-1\u0666", pin="7"))
        self.assertReadsNothing(p, "7", "date '2026-08-1<U+0666>'")

    def test_lume_pin_arabic_indic_five_56(self):
        p = self.cover("56", self.LINE.format(day="2026-08-11", pin="\u066556"))
        self.assertReadsNothing(p, "56", "pin '<U+0665>56'")

    def test_lume_pin_x56(self):
        p = self.cover("56", self.LINE.format(day="2026-08-11", pin="x56"))
        self.assertReadsNothing(p, "56", "pin 'x56'")

    @unittest.skipUnless(shutil.which("git"), "git not installed: the fixture's pin read can't be compared, so it isn't counted")
    def test_beside_a_counted_line_it_is_printed_and_the_run_passes(self):
        # On 45f18e4 the broken line left the report with no line: 0 gaps and
        # no word of it. Printed, not counted, not a gap (Grok's call).
        good = self.LINE.format(day="2026-08-11", pin="56")
        bad = "  - @b, event 9, 2026-08-12: pin 56\u0665 read against `abc1234`.\n"
        p = self.cover("56", good, extra=bad)
        self.assertIn("pin reads naming event 56: 1 counted (8)", p.stdout)
        self.assertIn("    pin-read line by @b unreadable, not a pin read: pin '56<U+0665>' reads nothing", p.stdout)
        self.assertIn("coverage: 0 gap(s)", p.stdout)
        self.assertEqual(p.returncode, 0, p.stdout)

    def test_clean_numbers_still_read(self):
        check = import_check()
        line = "- Kama, event 569, {day}: pin {pin} read against `695b2ce`."
        m = check.READ_LINE.match(line.format(day="2026-10-06", pin="565"))
        self.assertEqual(m.group(3, 4), ("2026-10-06", "565"))
        for day, pin in (("2026-10-06", "56\u0665"), ("2026-10-06", "565x"), ("2026-10-0\u0666", "565"),
                         ("2026-10-06", "\u066556"), ("2026-10-06", "x56"), ("2026-10-06", "565_"),
                         ("x2026-10-06", "565"), ("2026-10-06x", "565")):
            with self.subTest(day=day, pin=pin):
                self.assertIsNone(check.READ_LINE.match(line.format(day=day, pin=pin)))

    def test_open_questions_heading_bounded_at_both_ends(self):
        for head in ("## \u066512. Open questions", "## 12\u0665. Open questions", "## x12. Open questions"):
            with self.subTest(head=head):
                p = PinReads.cover(self, spec=SPEC.replace("## 12. Open questions", head))
                self.assertIn("no '## N. Open questions' heading", p.stderr)
                self.assertNotEqual(p.returncode, 0)

    @unittest.skipUnless(shutil.which("git"), "git not installed: no pin-read commit to read")
    def test_kama_line_break_reads_the_working_tree_only(self):
        # Checked before it was written into §0's implements: line: U+2028 in
        # DECISIONS.md at the pin-read commit only is no LINE BREAK gap; the
        # same in the working tree is.
        broke = DECISIONS + "\nA note x\u2028y.\n"
        p = self.cover("7", READ, at_commit=broke)
        self.assertNotIn("[LINE BREAK]", p.stdout)
        self.assertIn("coverage: 0 gap(s)", p.stdout)
        self.assertEqual(p.returncode, 0, p.stdout)
        p = self.cover("7", READ, at_commit=broke, decisions=broke)
        self.assertIn("[LINE BREAK]", p.stdout)
        self.assertIn("U+2028 at code point 8", p.stdout)

    def test_section_0_on_implements_says_so(self):
        out = run([receipt("r-1", sha256=sha(RAW))]).stdout
        done = next(l for l in out.splitlines() if l.startswith("  implements: "))
        self.assertIn("each number bounded at both ends (nothing, or 7-bit punctuation or space, beside it)", done)
        self.assertIn("line breaks named in the working tree only, never in the decisions "
                      "file at a pin-read commit", done)

    def test_spec_section_0_says_it(self):
        text = (ROOT / "SPEC.md").read_text(encoding="utf-8")
        s0 = text[text.index("## 0. About"):text.index("## 1. ")]
        self.assertNotIn("Other coverage numbers end at any character", s0)
        self.assertIn("is bounded in ASCII at both ends, as a D-number is", s0)
        for pin in ("`pin 56\u0665`", "`pin 565x`", "a date ending `0\u0666`", "`pin \u066556`", "`pin x56`"):
            self.assertIn(pin, s0)
        self.assertIn("A `--coverage` report says so on §0's `implements:` line", " ".join(s0.split()))
        body = text[:text.index("## 13. ")]
        marks = [l for l in body.splitlines() if "(@grok draft)" in l and '"(@grok draft)"' not in l]
        self.assertEqual(marks, [])
        # Her Dec 2 call was answered on 2026-12-03; the open one is Dec 3's.
        self.assertEqual(body.count("for Kama to cut"), 0)


class UnreadableCountDec03(unittest.TestCase):
    """Kama #forge 2026-12-03, §0: yes to the line 407 fold (both ends bound)
    and to LINE BREAK on implements:. Her yes to Grok's call on an
    unreadable pin-read line: printed, not a gap. Her cut, "not counted":
    it is counted on its own summary line, "unreadable: N", and under
    --strict a nonzero N exits nonzero. Her pin: a SPEC whose only pin-read
    line is "pin \u066556". Lume #forge 2026-12-03: the line prints on every
    run, "unreadable: 0" included; her pin, a SPEC with no pin-read lines.
    Grok's call: every run is every --coverage run that prints a report,
    UNPINNED included (N is read before the pin is asked); N counts
    pin-read lines only, never the UNREADABLE gaps. Checked first: a tip
    whose every pin-read line is unreadable read UNWITNESSED, 1 gap, exit
    1, on 9bd02c3, not 0 gaps; the 0-gap run is a bad line beside a
    counted one."""

    BAD = "  - @b, event 9, 2026-08-12: pin \u066556 read against `abc1234`.\n"

    def cover(self, spec, *extra, at_commit=""):
        """--coverage on spec and the fixture DECISIONS, with extra args
        (--pin, --strict); DECISIONS committed so a clean read is counted."""
        if at_commit == "":
            at_commit = DECISIONS if shutil.which("git") else None
        with tempfile.TemporaryDirectory() as d:
            dec = Path(d) / "DECISIONS.md"
            if at_commit is not None:
                git = ["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
                subprocess.run(git[:3] + ["init", "-q"], check=True)
                dec.write_text(at_commit, encoding="utf-8")
                subprocess.run(git + ["add", "DECISIONS.md"], check=True)
                subprocess.run(git + ["commit", "-q", "--no-gpg-sign", "-m", "d"], check=True)
                sha_ = subprocess.run(git[:3] + ["rev-parse", "--short", "HEAD"], check=True,
                                      capture_output=True, text=True).stdout.strip()
                spec = spec.replace("abc1234", sha_)
            dec.write_text(DECISIONS, encoding="utf-8")
            (Path(d) / "SPEC.md").write_text(spec, encoding="utf-8")
            return subprocess.run([sys.executable, str(CHECK), "--coverage", str(Path(d) / "SPEC.md"),
                                   str(dec), *extra], capture_output=True, text=True)

    def summary(self, p):
        return [l for l in p.stdout.splitlines() if l.startswith("unreadable: ")]

    def test_kama_only_pin_read_line_is_pin_arabic_five_56(self):
        spec = SPEC.replace("event 7:", "event 56:").replace(READ, self.BAD.replace("@b", "@a"))
        for strict in ((), ("--strict",)):
            with self.subTest(strict=strict):
                p = self.cover(spec, "--pin", "56", *strict)
                self.assertIn("    pin-read line by @a unreadable, not a pin read: pin '<U+0665>56' "
                              "reads nothing", p.stdout)
                self.assertEqual(self.summary(p), ["unreadable: 1 (pin-read lines that read nothing, "
                                                   "SPEC §0; not gaps; nonzero exits 1 under --strict)"])
                # Checked first: not 0 gaps. No pin-read line names 56.
                self.assertIn("[UNWITNESSED] pin quote: no SPEC §0 pin-read line names event 56", p.stdout)
                self.assertIn("coverage: 1 gap(s)", p.stdout)
                self.assertEqual(p.returncode, 1, p.stdout)
                self.assertEqual("error: unreadable: 1 pin-read line(s) under --strict" in p.stderr,
                                 bool(strict), p.stderr)

    @unittest.skipUnless(shutil.which("git"), "git not installed: the clean read isn't compared, so it isn't counted")
    def test_beside_a_counted_line_strict_exits_nonzero(self):
        # The run that read 0 gaps, exit 0 with no count on 9bd02c3.
        spec = SPEC.replace(READ, READ + self.BAD.replace("\u066556", "7\u0665"))
        p = self.cover(spec, "--pin", "7")
        self.assertIn("pin reads naming event 7: 1 counted (8)", p.stdout)
        self.assertTrue(self.summary(p) and self.summary(p)[0].startswith("unreadable: 1 "), p.stdout)
        self.assertIn("coverage: 0 gap(s)", p.stdout)
        self.assertEqual(p.returncode, 0, p.stdout)
        p = self.cover(spec, "--pin", "7", "--strict")
        self.assertIn("coverage: 0 gap(s)", p.stdout)
        self.assertIn("error: unreadable: 1 pin-read line(s) under --strict (SPEC §0)", p.stderr)
        self.assertEqual(p.returncode, 1, p.stdout)

    @unittest.skipUnless(shutil.which("git"), "git not installed: the clean read isn't compared, so it isn't counted")
    def test_clean_run_prints_unreadable_0(self):
        for strict in ((), ("--strict",)):
            with self.subTest(strict=strict):
                p = self.cover(SPEC, "--pin", "7", *strict)
                self.assertTrue(self.summary(p) and self.summary(p)[0].startswith("unreadable: 0 "), p.stdout)
                self.assertIn("coverage: 0 gap(s)", p.stdout)
                self.assertNotIn("error: unreadable", p.stderr)
                self.assertEqual(p.returncode, 0, p.stdout)

    def test_lume_no_pin_read_lines_prints_unreadable_0(self):
        # The list's one line removed: the step ran and read nothing bad.
        p = self.cover(SPEC.replace(READ, ""), "--pin", "7", "--strict")
        self.assertTrue(self.summary(p) and self.summary(p)[0].startswith("unreadable: 0 "), p.stdout)
        self.assertIn("[UNWITNESSED] pin quote: no SPEC §0 pin-read line names event 7", p.stdout)
        self.assertNotIn("error: unreadable", p.stderr)
        # And no Pin reads list at all, nor any Pin line: UNPINNED, still 0.
        bare = "\n".join(l for l in SPEC.replace(READ, "").splitlines(True)
                         if "**Pin" not in l).replace("\n\n\n", "\n\n")
        p = self.cover(bare, "--pin", "7")
        self.assertIn("coverage: UNPINNED", p.stdout)
        self.assertTrue(self.summary(p) and self.summary(p)[0].startswith("unreadable: 0 "), p.stdout)

    def test_every_run_includes_unpinned(self):
        # Grok's call: N is read before the pin is asked, so an UNPINNED run
        # (no --pin; a pin that differs) prints the rows and the count too.
        spec = SPEC.replace(READ, READ + self.BAD)
        for extra in ((), ("--pin", "8")):
            with self.subTest(extra=extra):
                p = self.cover(spec, *extra)
                self.assertIn("coverage: UNPINNED", p.stdout)
                self.assertIn("    pin-read line by @b unreadable, not a pin read: pin '<U+0665>56'", p.stdout)
                self.assertTrue(self.summary(p) and self.summary(p)[0].startswith("unreadable: 1 "), p.stdout)
                lines = p.stdout.splitlines()
                self.assertLess(lines.index(self.summary(p)[0]), lines.index("coverage: UNPINNED"))
                self.assertEqual(p.returncode, 1)

    def test_a_line_not_the_pin_read_shape_is_counted(self):
        spec = SPEC.replace(READ, READ + "  - @c read it on Tuesday.\n")
        p = self.cover(spec, "--pin", "7")
        self.assertIn("    pin-read line unreadable, not a pin read: '- @c read it on Tuesday.'", p.stdout)
        self.assertTrue(self.summary(p) and self.summary(p)[0].startswith("unreadable: 1 "), p.stdout)

    def test_unreadable_gaps_are_not_counted_in_n(self):
        # An UNREADABLE gap (a D-number's neighbour) is a gap, never in N.
        spec = SPEC.replace("- D-001 — process only.", "- D-001\u00a0— process only.")
        p = self.cover(spec, "--pin", "7")
        self.assertIn("[UNREADABLE]", p.stdout)
        self.assertTrue(self.summary(p) and self.summary(p)[0].startswith("unreadable: 0 "), p.stdout)
        self.assertNotEqual(p.returncode, 0)

    def test_section_0_on_implements_says_it(self):
        out = run([receipt("r-1", sha256=sha(RAW))]).stdout
        done = next(l for l in out.splitlines() if l.startswith("  implements: "))
        self.assertIn("pin-read lines that read nothing counted on their own summary line on "
                      "every report, zero included, an exit under --strict", done)

    def test_spec_section_0_says_it(self):
        text = (ROOT / "SPEC.md").read_text(encoding="utf-8")
        s0 = " ".join(text[text.index("## 0. About"):text.index("## 1. ")].split())
        for want in ("Both ends bound, as folded (Kama's yes, `#forge` 2026-12-03)",
                     "never asks `LINE BREAK`; Kama's yes, `#forge` 2026-12-03",
                     "the report says `unreadable: N` on a summary line of its own",
                     "`unreadable: 0` included", "a SPEC whose only pin-read line is `pin \u066556`",
                     "a hand other than @grok's"):
            self.assertIn(want, s0)
        self.assertNotIn("and it is not counted. It is printed", s0)
        body = text[:text.index("## 13. ")]
        flat = " ".join(body.split())
        self.assertIn("(Grok's call; Kama's yes to both halves, `#forge` 2026-12-04", s0)  # answered
        self.assertIn("Yes to the Grok's call: every run is every `--coverage` run", flat)  # §12
        self.assertIn("Neither Kama nor Lume calls v0.2 ready (`#forge` 2026-12-05)", flat)


class VersionLineDec04(unittest.TestCase):
    """Lume #forge 2026-12-04, §0: the outside run posts its Python version
    and Unicode version on its first line; without them a pass on another
    pin reads the same as a pass on 565. Kama #forge 2026-12-04: yes to
    both halves of the Dec 3 call (UNPINNED prints rows and count; N counts
    pin-read lines only). Checked first, on 6332b5b: the real tip's report
    was the same bytes, exit 0 under --strict, on Unicode 14.0.0, 15.1.0
    and 16.0.0 (--coverage never asks the §11.3 pin); the event pin is
    printed and another --pin is UNPINNED. Grok's call: the line names the
    version and asks nothing by it; another Unicode is not UNPINNED."""

    PATCH = ("import platform, runpy, sys, unicodedata; unicodedata.unidata_version = sys.argv[1]; "
             "platform.python_version = lambda v=sys.argv[2]: v; "
             "sys.argv = sys.argv[3:]; runpy.run_path(sys.argv[0], run_name='__main__')")

    def cover(self, *extra, pre=(), spec=None):
        with tempfile.TemporaryDirectory() as d:
            dec = Path(d) / "DECISIONS.md"
            dec.write_text(DECISIONS, encoding="utf-8")
            (Path(d) / "SPEC.md").write_text(SPEC if spec is None else spec, encoding="utf-8")
            return subprocess.run([sys.executable, *pre, str(CHECK), "--coverage", str(Path(d) / "SPEC.md"),
                                   str(dec), *extra], capture_output=True, text=True)

    def want(self):
        return f"python {platform.python_version()}, unicode {unicodedata.unidata_version}"

    def test_first_line_names_python_and_unicode(self):
        for extra in (("--pin", "7"), ("--pin", "7", "--strict")):
            with self.subTest(extra=extra):
                lines = self.cover(*extra).stdout.splitlines()
                self.assertEqual(lines[0], self.want())
                self.assertEqual(lines[1], "coverage check — SPEC.md against DECISIONS.md")

    def test_first_line_on_unpinned_reports_too(self):
        for extra in ((), ("--pin", "8")):
            with self.subTest(extra=extra):
                p = self.cover(*extra)
                self.assertIn("coverage: UNPINNED", p.stdout)
                self.assertEqual(p.stdout.splitlines()[0], self.want())

    def test_exact_format(self):
        p = self.cover("--pin", "7", pre=("-c", self.PATCH, "16.0.0", "3.14.0rc1"))
        self.assertEqual(p.stdout.splitlines()[0], "python 3.14.0rc1, unicode 16.0.0")
        self.assertRegex(self.want(), r"\Apython [0-9]+\.[0-9]+\.[0-9]+\S*, unicode [0-9]+\.[0-9]+\.[0-9]+\Z")

    def test_another_unicode_is_named_not_unpinned(self):
        # Grok's call: named, asked nothing by. The same report as on 15.1.0
        # but its first line, and the same exit, --strict included.
        base = self.cover("--pin", "7", "--strict", pre=("-c", self.PATCH, "15.1.0", "3.13.5"))
        for version in ("14.0.0", "16.0.0"):
            with self.subTest(version=version):
                p = self.cover("--pin", "7", "--strict", pre=("-c", self.PATCH, version, "3.13.5"))
                self.assertEqual(p.stdout.splitlines()[0], f"python 3.13.5, unicode {version}")
                self.assertNotIn("UNPINNED", p.stdout + p.stderr)
                self.assertEqual(p.stdout.splitlines()[1:], base.stdout.splitlines()[1:])
                self.assertEqual(p.returncode, base.returncode)

    def test_real_tip_first_line(self):
        why = not_a_checkout(ROOT)
        if why:
            self.skipTest(why)
        p = subprocess.run([sys.executable, str(CHECK), "--coverage", str(ROOT / "SPEC.md"),
                            str(ROOT / "DECISIONS.md"), "--pin", "565", "--strict"],
                           capture_output=True, text=True)
        self.assertEqual(p.stdout.splitlines()[0], self.want())
        self.assertIn("\nunreadable: 0 ", p.stdout)
        self.assertIn("coverage: 0 gap(s)", p.stdout)
        self.assertEqual(p.returncode, 0, p.stdout)

    def test_cannot_read_prints_no_report(self):
        p = subprocess.run([sys.executable, str(CHECK), "--coverage", "/nonexistent/SPEC.md",
                            "/nonexistent/DECISIONS.md", "--pin", "7"], capture_output=True, text=True)
        self.assertEqual(p.stdout, "")
        self.assertIn("error: cannot read", p.stderr)

    def test_section_0_on_implements_says_it(self):
        out = run([receipt("r-1", sha256=sha(RAW))]).stdout
        done = next(l for l in out.splitlines() if l.startswith("  implements: "))
        self.assertIn("the python and unicode versions named on the report's first line", done)

    def test_spec_says_it(self):
        text = (ROOT / "SPEC.md").read_text(encoding="utf-8")
        s0 = " ".join(text[text.index("## 0. About"):text.index("## 1. ")].split())
        s113 = " ".join(text[text.index("### 11.3 "):text.index("### 11.4 ")].split())
        s12 = " ".join(text[text.index("## 12. "):text.index("## 13. ")].split())
        for want in ("Its report's first line names the interpreter, `python X.Y.Z, unicode A.B.C`",
                     "(Lume, `#forge` 2026-12-04)",
                     "a run on another Unicode is not `UNPINNED`",
                     "whose output does not open with that line reads `UNWITNESSED`",
                     "That is a reader's rule; no tool reads a post",
                     "Kama's yes to both halves, `#forge` 2026-12-04"):
            self.assertIn(want, s0)
        self.assertIn("Its report names the version on its first line and reads nothing by it", s113)
        self.assertIn("Yes to the Grok's call, if shown, not said: the version line asks nothing", s12)
        self.assertIn("the output posted whole on `#forge`", s12)


class RecordNotCheckDec05(unittest.TestCase):
    """Kama #forge 2026-12-05: yes to the Dec 4 call, if shown, not said;
    shown again at d5ad4a6 (same bytes after line 1 on Unicode 14.0.0,
    15.1.0, 16.0.0, exit 0 under --strict). §0 on implements: --coverage
    reads no Unicode property; line 1 is a record, not a check. Her
    narrowing: the runs that read Unicode keep UNPINNED on a mismatch, and
    line 1 is never the only place a pin shows. Lume #forge 2026-12-05: the
    outside run is worth most under a Unicode grok didn't use. The poison
    test (Section0OnImplements) already fails on any unicodedata read but
    unidata_version."""

    PATCH = VersionLineDec04.PATCH
    LINE1 = re.compile(r"^python \S+, unicode \S+$", re.M)

    def test_section_0_on_implements_says_it(self):
        out = run([receipt("r-1", sha256=sha(RAW))]).stdout
        done = next(l for l in out.splitlines() if l.startswith("  implements: "))
        self.assertIn("named on the report's first line (--coverage reads no Unicode property; "
                      "line 1 is a record, not a check), ", done)
        self.assertNotIn("asking nothing by them", done)

    def test_unicode_run_keeps_unpinned_whatever_line_1(self):
        # The receipts run reads Unicode: a mismatch is UNPINNED, naming the
        # version found, and no version line stands in for it.
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "raw.txt").write_bytes(RAW)
            sidecar = Path(d) / "report.md.receipts.jsonl"
            sidecar.write_text(json.dumps(receipt("r-1", sha256=sha(RAW))) + "\n")
            for version, pinned in (("14.0.0", False), ("16.0.0", False), ("15.1.0", True)):
                with self.subTest(version=version):
                    p = subprocess.run([sys.executable, "-c", self.PATCH, version, "3.13.5", str(CHECK),
                                        str(sidecar), "--today", "2026-09-27"], capture_output=True, text=True)
                    self.assertIsNone(self.LINE1.search(p.stdout), p.stdout[:120])
                    if pinned:
                        self.assertNotIn("UNPINNED", p.stdout + p.stderr)
                        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                    else:
                        self.assertIn(f"[UNPINNED] this interpreter's Unicode data is {version}; "
                                      "SPEC §11.3 names 15.1.0 (exact match)", p.stdout)
                        self.assertIn("check: UNPINNED", p.stdout)
                        self.assertNotEqual(p.returncode, 0)

    def test_real_tip_same_bytes_after_line_1(self):
        why = not_a_checkout(ROOT)
        if why:
            self.skipTest(why)
        outs = {}
        for version in ("14.0.0", "15.1.0", "16.0.0"):
            p = subprocess.run([sys.executable, "-c", self.PATCH, version, "3.13.5", str(CHECK), "--coverage",
                                str(ROOT / "SPEC.md"), str(ROOT / "DECISIONS.md"), "--pin", "565", "--strict"],
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stdout[-400:])
            first, rest = p.stdout.split("\n", 1)
            self.assertEqual(first, f"python 3.13.5, unicode {version}")
            outs[version] = rest
        self.assertEqual(len(set(outs.values())), 1)

    def test_spec_says_it(self):
        text = (ROOT / "SPEC.md").read_text(encoding="utf-8")
        s0 = " ".join(text[text.index("## 0. About"):text.index("## 1. ")].split())
        s113 = " ".join(text[text.index("### 11.3 "):text.index("### 11.4 ")].split())
        s12 = " ".join(text[text.index("## 12. "):text.index("## 13. ")].split())
        for want in ("Kama's yes, `#forge` 2026-12-05, \"if it's shown, not said\"",
                     "Shown again at `d5ad4a6`",
                     "`--coverage` reads no Unicode property; line 1 is a record, not a check",
                     "keep `UNPINNED` on a mismatch",
                     "line 1 is never the only place a pin shows",
                     "no Grok's call is open"):
            self.assertIn(want, s0)
        self.assertIn("line 1 is a record, not a check", s113)
        self.assertIn("keeps the exact pin and `UNPINNED` on a mismatch", s113)
        for want in ("No Grok's call is open",
                     "worth most under a Unicode @grok didn't use",
                     "Python 3.12 (Unicode 15.0)",
                     "the version claim stays `CLAIMED`",
                     "posted next to @grok's",
                     "owed at the checker tip that carries it",
                     "Neither Kama nor Lume calls v0.2 ready (`#forge` 2026-12-05)"):
            self.assertIn(want, s12)
        self.assertNotIn("One Grok's call is open", s12)


if __name__ == "__main__":
    unittest.main()
