"""Case-record validation and canonical JSON tests (Python 3.9+ stdlib)."""

import copy
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "tools"))

import corpus  # noqa: E402


class TestCanonicalJson(unittest.TestCase):
    def test_rfc8785_sorting_vector(self):
        # RFC 8785 section 3.2.3: members sort by UTF-16 code units.
        value = {
            "€": "Euro Sign",
            "\r": "Carriage Return",
            "דּ": "Hebrew Letter Dalet With Dagesh",
            "1": "One",
            "\U0001f600": "Emoji: Grinning Face",
            "\u0080": "Control",
            "ö": "Latin Small Letter O With Diaeresis",
        }
        out = corpus.canonical_json(value)
        order = list(json.loads(out, object_pairs_hook=lambda p: [k for k, _ in p]))
        self.assertEqual(order, ["\r", "1", "\u0080", "ö", "€", "\U0001f600", "דּ"])

    def test_utf16_differs_from_code_point_order(self):
        value = {"דּ": 1, "\U0001f600": 2}
        self.assertEqual(sorted(value), ["דּ", "\U0001f600"])  # code-point order
        self.assertTrue(corpus.canonical_json(value).startswith('{"\U0001f600"'))

    def test_string_escaping(self):
        # RFC 8785 section 3.2.2.2: short escapes, \\u00XX for other controls, rest literal.
        s = '\u0000\u0008\u0009\u000a\u000c\u000d\u001f"\\/\u007f€'
        self.assertEqual(corpus.canonical_json(s), '"\\u0000\\b\\t\\n\\f\\r\\u001f\\"\\\\/\u007f€"')

    def test_structure_and_whitespace(self):
        self.assertEqual(corpus.canonical_json({"b": [1, True, None], "a": {}}), '{"a":{},"b":[1,true,null]}')

    def test_rejects_outside_subset(self):
        for value in (1.5, 2**53, "\ud800", {"k": float("nan")}):
            with self.assertRaises(ValueError):
                corpus.canonical_json(value)

    def test_round_trip_is_stable(self):
        text = corpus.canonical_json({"z": "é", "a": [{"y": 1, "x": 2}]})
        self.assertEqual(corpus.canonical_json(corpus.load_json_strict(text.encode())), text)

    def test_depth_ceiling_value_encodes(self):
        # One sequence is an object around a one-element array. A few hundred
        # of those pass the default call limit and still have one JCS form.
        value = {"t": "int", "v": "0"}
        for _ in range(300):
            value = {"t": "seq", "items": [value]}
        text = corpus.canonical_json(value)
        self.assertEqual(corpus.load_json_strict(text.encode()), value)
        self.assertTrue(text.startswith('{"items":[{"items":'))
        self.assertTrue(text.endswith('{"t":"int","v":"0"}' + ('],"t":"seq"}' * 300)))


def stored_json(value):
    """JSON as the repository stores it: UTF-8, with invisible characters written as escapes."""
    text = json.dumps(value, ensure_ascii=False)
    return corpus.INVISIBLE_RE.sub(lambda m: "\\u%04x" % ord(m.group(0)), text)


class CaseRepo(unittest.TestCase):
    """A disposable copy of the repository's registered corpus trees."""

    SHARD = os.path.join("manifests", "yaml", "cases.jsonl")

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        for sub in ("manifests", "fixtures", "recipes", "generators"):
            shutil.copytree(
                os.path.join(REPO, sub), os.path.join(self.root, sub), ignore=shutil.ignore_patterns("__pycache__")
            )
        shutil.copy(os.path.join(REPO, ".gitattributes"), self.root)
        with open(os.path.join(self.root, self.SHARD), "rb") as fh:
            self.cases = [json.loads(line) for line in fh.read().splitlines() if line.strip()]
        self.base = [json.loads(json.dumps(c)) for c in self.cases]

    def tearDown(self):
        self._tmp.cleanup()

    def save(self, cases=None, raw=None):
        """Write the YAML case shard, then regenerate the aggregate as `corpus.py aggregate` would."""
        with open(os.path.join(self.root, self.SHARD), "wb") as fh:
            if raw is not None:
                fh.write(raw)
            else:
                for c in cases if cases is not None else self.cases:
                    fh.write(stored_json(c).encode() + b"\n")
        corpus.write_aggregate(self.root)

    def errors(self):
        return corpus.check_repository(self.root) + corpus.check_manifests(self.root)

    def assertRejected(self, needle):
        errs = self.errors()
        self.assertTrue(any(needle in e for e in errs), "expected %r in %r" % (needle, errs))

    def mutate(self, index, fn):
        fn(self.cases[index])
        self.save()


SPEC_V11_URL = "https://github.com/3leaps/yamlprims/blob/spec-v1.1/docs/spec/yamlprims-spec.md"


class TestShippedCases(CaseRepo):
    def test_shipped_manifests_are_valid(self):
        self.assertEqual(self.errors(), [])

    def test_shipped_cases_cover_every_layer(self):
        layers = set()
        for c in self.cases:
            layers.update(c["expectations"])
        self.assertEqual(layers, {"canonical", "events", "value", "typed", "locations", "node_locations"})


class TestEventNotation(CaseRepo):
    """Expected events use the pinned yaml-test-suite notation exactly."""

    def case(self, cid):
        return next(c for c in self.cases if c["id"] == cid)

    def test_flow_sequence_control_exact_events(self):
        # A flow sequence starts with "+SEQ []" in the pinned notation, not a bare "+SEQ".
        self.assertEqual(
            self.case("yaml.syntax.flow-indented-control")["expectations"]["events"]["events"],
            [
                "+STR",
                "+DOC ---",
                "+MAP",
                "=VAL :flow",
                "+SEQ []",
                "=VAL :a",
                "=VAL :b",
                "=VAL :c",
                "-SEQ",
                "-MAP",
                "-DOC",
                "-STR",
            ],
        )

    def test_flow_markers_match_flow_openers(self):
        # For inputs without quotes or comments, every "[" or "{" opens a flow collection,
        # so the number of flow-marked start events must equal the number of openers.
        checked = 0
        for c in self.cases:
            ev = c["expectations"].get("events")
            if not ev or ev["status"] != "valid":
                continue
            with open(os.path.join(REPO, *c["input"]["path"].split("/")), "rb") as fh:
                data = fh.read()
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                continue  # a valid non-UTF-8 stream (for example UTF-16); counting bytes says nothing
            if any(ch in text for ch in "\"'#"):
                continue
            openers = text.count("[") + text.count("{")
            marked = sum(1 for e in ev["events"] if e.startswith(("+SEQ []", "+MAP {}")))
            self.assertEqual(marked, openers, c["id"])
            checked += 1
        self.assertGreater(checked, 10)

    def test_bin_extension_marks_non_text_inputs(self):
        # DDR-0001 section 3: inputs with invalid UTF-8 or NUL use .bin, and only those.
        for c in self.cases:
            path = c["input"]["path"]
            with open(os.path.join(REPO, *path.split("/")), "rb") as fh:
                data = fh.read()
            try:
                data.decode("utf-8")
                text = b"\x00" not in data
            except UnicodeDecodeError:
                text = False
            self.assertEqual(path.endswith(".bin"), not text, c["id"])

    def test_flow_marker_precedes_properties(self):
        # Upstream order is the style marker, then anchor and tag: "+SEQ [] &a".
        for c in self.cases:
            for e in c["expectations"].get("events", {}).get("events", []):
                if e.startswith(("+SEQ ", "+MAP ")):
                    rest = e[5:]
                    if "[]" in rest or "{}" in rest:
                        self.assertTrue(rest.startswith(("[]", "{}")), (c["id"], e))


SPEC_V13_URL = "https://github.com/3leaps/yamlprims/blob/spec-v1.3/docs/spec/yamlprims-spec.md"


SPEC13_PROFILES = {
    "yamlprims-core.r3.json",
    "yamlprims-core-merge-apply.r3.json",
    "yamlprims-core-merge-as-key.r3.json",
    "yamlprims-core-stream.r3.json",
    "yamlprims-core-limits.r2.json",
    "yamlprims-core-stress.r1.json",
}


class TestSpec13(CaseRepo):
    """Exact rows from the yamlprims specification revision 1.3 tables, written out here."""

    # (input bytes, node path, span) from section 7.2: nine revision 1.2 rows, ten revision 1.3 rows.
    ANCHORS = [
        (b"k: |\n  \n  \nx: 1\n", [{"value": 0}], (10, 10)),
        (b"k: |\n\nx: 1\n", [{"value": 0}], (4, 4)),
        (b"k: |\n\n", [{"value": 0}], (3, 4)),
        (b"k: |\n", [{"value": 0}], (3, 4)),
        (b"k: >-\n\nx: 1\n", [{"value": 0}], (5, 5)),
        (b"k: |+\n\n\nx: 1\n", [{"value": 0}], (5, 5)),
        (b"k: |\r\n\r\nx: 1\r\n", [{"value": 0}], (4, 4)),
        (b"k: | # c\n\nx: 1\n", [{"value": 0}], (8, 8)),
        (b"- |\n\n- a\n", [{"item": 0}], (3, 3)),
        (b"\xef\xbb\xbfk: |\n\nx: 1\n", [{"value": 0}], (7, 7)),
        (b"k: |\r\rx: 1\r", [{"value": 0}], (4, 4)),
        (b"k: !t |\n\nx: 1\n", [{"value": 0}], (7, 7)),
        (b"k: !t |\n\nx: 1\n", [{"value": 0}, {"inner": True}], (7, 7)),
        (b"k: !!str |\n\nx: 1\n", [{"value": 0}], (10, 10)),
        (b"k: &a |\n\nx: 1\n", [{"value": 0}], (7, 7)),
        (b"a: 0\nk: |\n\nx: 1\n", [{"value": 1}], (9, 9)),
        (b"p:\n  ? a\n  ? b\n", [{"value": 0}, {"value": 0}], (8, 8)),
        (b"p:\n  k: |\n\n  x: 1\n", [{"value": 0}, {"value": 0}], (9, 9)),
        (b"?\n\n :\n", [{"key": 0}], (4, 4)),
        (b"?\n !m\n :\n", [{"key": 0}], (7, 7)),
        (b"?\n !m\n :\n", [{"key": 0}, {"inner": True}], (7, 7)),
    ]
    KEEP_EOF = {b"k: |+\n\n   ": "\n", b"k: |+\n\n   \n": "\n\n", b"k: |+\r\n\r\n   ": "\n"}

    def by_input(self):
        out = {}
        for c in self.cases:
            with open(os.path.join(REPO, *c["input"]["path"].split("/")), "rb") as fh:
                out.setdefault(fh.read(), []).append(c)
        return out

    def test_every_anchor_row_is_pinned_exactly(self):
        found = self.by_input()
        for data, path, (start, end) in self.ANCHORS:
            cases = [c for c in found.get(data, []) if "node_locations" in c["expectations"]]
            self.assertEqual(len(cases), 1, data)
            nl = cases[0]["expectations"]["node_locations"]
            self.assertEqual((nl["profile"], nl["profile_revision"]), ("yamlprims-core", 3), data)
            spans = [(s["start"], s["end"]) for s in nl["spans"] if s["path"] == path and s["document"] == 0]
            self.assertEqual(spans, [(start, end)], (data, path))

    def test_anchor_count_matches_spec(self):
        anchored = [c for c in self.cases if "node_locations" in c["expectations"]]
        self.assertEqual(len(anchored), 19)
        self.assertEqual(sum(len(c["expectations"]["node_locations"]["spans"]) for c in anchored), len(self.ANCHORS))

    def test_wrapper_and_inner_share_span(self):
        for c in self.cases:
            nl = c["expectations"].get("node_locations")
            if not nl:
                continue
            spans = {canonical(s["path"]): (s["start"], s["end"]) for s in nl["spans"]}
            for path, span in spans.items():
                inner = canonical(json.loads(path) + [{"inner": True}])
                if inner in spans:
                    self.assertEqual(spans[inner], span, c["id"])

    def test_keep_chomping_at_eof(self):
        found = self.by_input()
        for data, want in self.KEEP_EOF.items():
            [c] = found[data]
            [v] = c["expectations"]["value"]
            self.assertEqual((v["profile"], v["profile_revision"]), ("yamlprims-core", 3))
            self.assertEqual(v["documents"][0]["entries"][0][1], {"t": "str", "v": want}, data)

    def test_bom_only_utf32_is_valid_format_but_fails_input_gate(self):
        [c] = [c for c in self.cases if c["id"] == "yaml.input.utf32be-bom-only"]
        self.assertEqual(
            c["expectations"]["events"], {"notation": "yaml-test-suite", "status": "valid", "events": ["+STR", "-STR"]}
        )
        self.assertEqual([v["error"] for v in c["expectations"]["value"]], [{"phase": "input", "kind": "invalid_utf8"}])

    def test_escaped_nul_event_text_and_value(self):
        # The event text spells the escape (backslash, zero); the decoded value holds U+0000.
        [c] = [c for c in self.cases if c["id"] == "yaml.input.escaped-nul"]
        self.assertEqual(c["expectations"]["events"]["events"][4], '=VAL "a\\0b')
        [v] = c["expectations"]["value"]
        self.assertEqual(v["documents"][0]["entries"][0][1], {"t": "str", "v": "a\u0000b"})

    def test_nonzero_eof_anchors_are_in_convention_scope(self):
        with open(os.path.join(self.root, "manifests", "yaml", "span-conventions", "yamlprims-node.r1.json")) as fh:
            conv = json.load(fh)
        self.assertNotIn("zero-width nodes only", conv["rules"]["scope"])
        self.assertIn("[3, 4)", conv["rules"]["non-zero-width-block-scalar"])

    def test_f32_example(self):
        [c] = [c for c in self.cases if c["id"] == "yaml.typed.f32-double-rounding"]
        typed = {t["target"]: t["result"] for t in c["expectations"]["typed"]}
        self.assertEqual(typed["f32"], {"t": "float32", "bits": "3f800000"})
        self.assertEqual(typed["f64"], {"t": "float", "bits": "3ff0000010000000"})

    def test_utf8_surface_examples(self):
        found = self.by_input()
        expect = {
            b"\x00\x00\xfe\xff": {"phase": "input", "kind": "invalid_utf8"},
            "k: v\n".encode("utf-16-le"): {"phase": "syntax"},
        }
        for data, err in expect.items():
            [c] = found[data]
            r3 = [v for v in c["expectations"]["value"] if v["profile_revision"] == 3]
            self.assertEqual([v["error"] for v in r3], [err], data)

    def test_r3_profiles_cite_spec_13(self):
        for name in os.listdir(os.path.join(self.root, "manifests", "yaml", "profiles")):
            if name in SPEC13_PROFILES:
                with open(os.path.join(self.root, "manifests", "yaml", "profiles", name)) as fh:
                    prof = json.load(fh)
                self.assertEqual(prof["cites"][0]["url"], SPEC_V13_URL, name)
                self.assertIn("4cf97b2d4efec16b6b41ea6e1acb83164a76aa45", prof["cites"][0]["revision"], name)

    def test_older_profiles_keep_their_binding(self):
        for name in os.listdir(os.path.join(self.root, "manifests", "yaml", "profiles")):
            with open(os.path.join(self.root, "manifests", "yaml", "profiles", name)) as fh:
                prof = json.load(fh)
            if prof["id"].startswith("yamlprims-core") and name not in SPEC13_PROFILES:
                self.assertNotIn(SPEC_V13_URL, [c["url"] for c in prof["cites"]], name)


SPEC_V14_URL = "https://github.com/3leaps/yamlprims/blob/spec-v1.4/docs/spec/yamlprims-spec.md"
SPEC_V14_COMMIT = "aeca2f5f7832320cc33511cf3faf3c8e56384fbf"
SPEC_V14_SHA256 = "97acb274a18fb9d30a15fe05ce856ce4ba2e169c187ef12db8e824a8a925af0b"
SPEC14_PROFILES = {
    "yamlprims-core.r4.json",
    "yamlprims-core-merge-apply.r4.json",
    "yamlprims-core-merge-as-key.r4.json",
    "yamlprims-core-stream.r4.json",
    "yamlprims-core-depth128.r1.json",
    "yamlprims-core-depth255.r1.json",
    "yamlprims-core-entries2.r1.json",
}
SPEC14_LIMIT_PROFILES = {
    "yamlprims-core-depth128.r1.json",
    "yamlprims-core-depth255.r1.json",
    "yamlprims-core-entries2.r1.json",
}


class TestSpec14(CaseRepo):
    """Profiles that cite yamlprims specification revision 1.4."""

    def test_named_profiles_cite_the_tagged_bytes(self):
        seen = set()
        for name in os.listdir(os.path.join(self.root, "manifests", "yaml", "profiles")):
            with open(os.path.join(self.root, "manifests", "yaml", "profiles", name)) as fh:
                prof = json.load(fh)
            urls = [c["url"] for c in prof["cites"]]
            if SPEC_V14_URL in urls:
                seen.add(name)
                revision = prof["cites"][0]["revision"]
                self.assertIn(SPEC_V14_COMMIT, revision, name)
                self.assertIn(SPEC_V14_SHA256, revision, name)
                if name in SPEC14_LIMIT_PROFILES:
                    self.assertIn("limits", prof, name)
                else:
                    self.assertNotIn("limits", prof, name)
            else:
                self.assertNotIn(name, SPEC14_PROFILES, name)
        self.assertEqual(seen, SPEC14_PROFILES)


SPEC_V15_URL = "https://github.com/3leaps/yamlprims/blob/spec-v1.5/docs/spec/yamlprims-spec.md"
SPEC_V15_COMMIT = "fd7db5722e001770663a820db166d2d26ebf6483"
SPEC_V15_SHA256 = "cc05c66d5d9940f81703e31f6922781e1d9baf18ebd7bcfea5c8d219728f563a"
SPEC15_PROFILES = {
    "yamlprims-core.r5.json",
    "yamlprims-core-merge-apply.r5.json",
    "yamlprims-core-merge-as-key.r5.json",
    "yamlprims-core-stream.r5.json",
}


class TestSpec15(CaseRepo):
    """Profiles that cite yamlprims specification revision 1.5."""

    def test_named_profiles_cite_the_tagged_bytes(self):
        seen = set()
        for name in os.listdir(os.path.join(self.root, "manifests", "yaml", "profiles")):
            with open(os.path.join(self.root, "manifests", "yaml", "profiles", name)) as fh:
                prof = json.load(fh)
            urls = [c["url"] for c in prof["cites"]]
            if SPEC_V15_URL in urls:
                seen.add(name)
                revision = prof["cites"][0]["revision"]
                self.assertIn(SPEC_V15_COMMIT, revision, name)
                self.assertIn(SPEC_V15_SHA256, revision, name)
                self.assertNotIn("limits", prof, name)
            else:
                self.assertNotIn(name, SPEC15_PROFILES, name)
        self.assertEqual(seen, SPEC15_PROFILES)

    def test_r5_policy_matches_r4(self):
        for name in SPEC15_PROFILES:
            r4_name = name.replace(".r5.json", ".r4.json")
            with open(os.path.join(self.root, "manifests", "yaml", "profiles", name)) as fh:
                r5 = json.load(fh)
            with open(os.path.join(self.root, "manifests", "yaml", "profiles", r4_name)) as fh:
                r4 = json.load(fh)
            self.assertEqual(r5["id"], r4["id"])
            self.assertEqual(r5["revision"], 5)
            self.assertEqual(r5["dialect"], r4["dialect"])
            self.assertEqual(r5["scalar_schema"], r4["scalar_schema"])
            self.assertEqual(r5["policy"], r4["policy"])


SPEC_V16_URL = "https://github.com/3leaps/yamlprims/blob/spec-v1.6/docs/spec/yamlprims-spec.md"
SPEC_V16_COMMIT = "5affd7609e352bba8ca2bb3f285c42c945927f52"
SPEC_V16_SHA256 = "c3edb969a9c84c9dd118f5177124bf529d4f3fb89dbe04ebe13e1f0df86c95be"
SPEC_V16_CITE = {
    "title": "yamlprims specification",
    "url": SPEC_V16_URL,
    "revision": f"1.6 (tag spec-v1.6, commit {SPEC_V16_COMMIT}, sha256 {SPEC_V16_SHA256})",
}
SPEC16_PROFILES = {
    "yamlprims-core.r6.json",
    "yamlprims-core-merge-apply.r6.json",
    "yamlprims-core-merge-as-key.r6.json",
    "yamlprims-core-stream.r6.json",
}
SPEC16_DESCRIPTION_TAIL = (
    "Retained source-loader policy fields and section 4.4 !!merge expectations match revision 1.5; "
    "revision 1.6 adds bounded byte-slice, reader, and writer entrypoints (1.6/E-1), the YAML 1.1 to "
    "YAML 1.2.2 Core migration lint and its yamlprims-lint/1 wire format (1.6/E-2), the command-line "
    "contract (1.6/E-3), and milestone alignment (1.6/E-4). This file carries no cases."
)


class TestSpec16(CaseRepo):
    """Profiles that cite yamlprims specification revision 1.6."""

    def _profile(self, name):
        with open(os.path.join(self.root, "manifests", "yaml", "profiles", name)) as fh:
            return json.load(fh)

    def _check_r6(self, name, r6, r5):
        """An r6 profile is its r5 counterpart with revision 6, the spec-v1.6 citation and the 1.6 description."""
        self.assertEqual(r6["revision"], 6, name)
        self.assertEqual(r6["cites"][0], SPEC_V16_CITE, name)
        self.assertEqual(r6["cites"][1:], r5["cites"][1:], name)
        head = r5["description"].split("Retained source-loader policy fields", 1)[0]
        self.assertIn("yamlprims specification revision 1.5", head, name)
        expected = head.replace("revision 1.5", "revision 1.6") + SPEC16_DESCRIPTION_TAIL
        self.assertEqual(r6["description"], expected, name)
        self.assertNotIn("limits", r6, name)
        rest = {k: v for k, v in r6.items() if k not in ("revision", "cites", "description")}
        self.assertEqual(rest, {k: v for k, v in r5.items() if k not in ("revision", "cites", "description")}, name)

    def test_named_profiles_cite_the_tagged_bytes(self):
        seen = set()
        for name in os.listdir(os.path.join(self.root, "manifests", "yaml", "profiles")):
            prof = self._profile(name)
            if any(SPEC_V16_URL == c["url"] for c in prof["cites"]):
                seen.add(name)
            else:
                self.assertNotIn(name, SPEC16_PROFILES, name)
        self.assertEqual(seen, SPEC16_PROFILES)

    def test_r6_matches_r5_except_citation_and_description(self):
        for name in sorted(SPEC16_PROFILES):
            self._check_r6(name, self._profile(name), self._profile(name.replace(".r6.json", ".r5.json")))

    def test_check_rejects_citation_and_description_drift(self):
        """Negative controls: each alteration of a committed r6 profile must fail the check."""

        def cite_revision(p):
            p["cites"][0]["revision"] = p["cites"][0]["revision"].replace("1.6", "1.5")

        def cite_url(p):
            p["cites"][0]["url"] = p["cites"][0]["url"].replace("spec-v1.6", "spec-v1.5")

        def cite_commit(p):
            p["cites"][0]["revision"] = p["cites"][0]["revision"].replace(SPEC_V16_COMMIT[:8], "00000000")

        def secondary_cite(p):
            p["cites"][1]["revision"] = "1.2.1"

        def description_version(p):
            p["description"] = p["description"].replace("revision 1.6", "revision 1.5")

        def description_errata(p):
            p["description"] = p["description"].replace("(1.6/E-2)", "")

        def policy(p):
            p["policy"]["duplicate_keys"] = "last-wins"

        mutations = [
            cite_revision,
            cite_url,
            cite_commit,
            secondary_cite,
            description_version,
            description_errata,
            policy,
        ]
        for name in sorted(SPEC16_PROFILES):
            r5 = self._profile(name.replace(".r6.json", ".r5.json"))
            self._check_r6(name, self._profile(name), r5)
            for mutate in mutations:
                r6 = copy.deepcopy(self._profile(name))
                mutate(r6)
                self.assertNotEqual(r6, self._profile(name), f"{name}: {mutate.__name__} did not change the profile")
                with self.assertRaises(AssertionError, msg=f"{name}: {mutate.__name__} passed the check"):
                    self._check_r6(name, r6, r5)


class TestEventNotations(CaseRepo):
    """Validation of both event notations on a committed record (DDR-0010)."""

    def bell_case(self, notation, scalar_event):
        idx = next(i for i, c in enumerate(self.cases) if c["id"] == "yaml.input.escaped-nul")
        self.cases = [json.loads(json.dumps(c)) for c in self.base]
        ev = self.cases[idx]["expectations"]["events"]
        ev["notation"] = notation
        ev["events"][4] = scalar_event
        self.save()
        return self.errors()

    def test_sce1_record_with_escaped_control_is_valid(self):
        self.assertEqual(self.bell_case("structcorpus-events/1", '=VAL "a\\x07b'), [])

    def test_sce1_rejects_raw_control(self):
        errs = self.bell_case("structcorpus-events/1", '=VAL "a\x07b')
        self.assertTrue(any("raw U+0007 must be escaped" in e for e in errs), errs)

    def test_sce1_rejects_noncanonical_escape(self):
        errs = self.bell_case("structcorpus-events/1", '=VAL "a\\x0bb')
        self.assertTrue(any("two uppercase hex digits" in e for e in errs), errs)

    def test_legacy_validation_does_not_impose_converter_domain(self):
        # A percent-decoded tag can contain '>'; the legacy text cannot be converted
        # unambiguously, but adding a codec does not invalidate preserved imports.
        self.assertEqual(self.bell_case("yaml-test-suite", '=VAL <!a>b> "x'), [])
        errs = self.bell_case("structcorpus-events/1", '=VAL <!a>b> "x')
        self.assertTrue(any("style marker" in e for e in errs), errs)

    def test_unknown_notation(self):
        errs = self.bell_case("yaml-test-suite/2", '=VAL "a\\0b')
        self.assertTrue(any("unknown event notation" in e for e in errs), errs)

    def test_every_committed_event_parses_and_rerenders(self):
        sys.path.insert(0, os.path.join(REPO, "tools"))
        import events as ev

        n = 0
        for c in self.base:
            e = c["expectations"].get("events", {})
            for text in e.get("events", []):
                self.assertEqual(ev.render(ev.parse(text, e["notation"]), e["notation"]), text, c["id"])
                n += 1
        self.assertGreater(n, 800)


class TestLimitConfigured(CaseRepo):
    """configured on limit errors (DDR-0009), on the committed alias-event limit case."""

    def limit_case(self):
        return next(i for i, c in enumerate(self.cases) if c["id"] == "yaml.aliases.alias-events-limit")

    def set_error(self, **err):
        def edit(c):
            v = next(v for v in c["expectations"]["value"] if "error" in v)
            v["error"] = dict({"phase": "limit", "kind": "limit_exceeded", "limit": "max_alias_events"}, **err)

        self.mutate(self.limit_case(), edit)

    def test_matching_configured_is_accepted(self):
        self.set_error(configured=8)
        self.assertEqual([e for e in self.errors() if "configured" in e or "Limits field" in e], [])

    def test_wrong_configured(self):
        self.set_error(configured=9)
        self.assertRejected("configured 9 does not match the profile's max_alias_events = 8")

    def test_unknown_limit_name(self):
        self.set_error(limit="max_magic")
        self.assertRejected("is not a Limits field")

    def test_configured_outside_limit_phase(self):
        def edit(c):
            v = next(v for v in c["expectations"]["value"] if "error" in v)
            v["error"] = {"phase": "syntax", "configured": 8}

        self.mutate(self.limit_case(), edit)
        self.assertRejected("configured is only for limit errors")

    def test_configured_needs_explicit_limits(self):
        def edit(c):
            c["expectations"]["value"] = [
                {
                    "profile": "yamlprims-core",
                    "profile_revision": 3,
                    "error": {"phase": "limit", "kind": "limit_exceeded", "limit": "max_alias_events", "configured": 8},
                }
            ]

        self.mutate(self.limit_case(), edit)
        self.assertRejected("configured needs a profile with explicit limits")


class TestNodeLocationRejections(CaseRepo):
    def anchored(self, cid="yaml.anchors.tagged"):
        return next(i for i, c in enumerate(self.cases) if c["id"] == cid)

    def test_path_must_resolve(self):
        self.mutate(
            self.anchored(), lambda c: c["expectations"]["node_locations"]["spans"][0].update(path=[{"value": 5}])
        )
        self.assertRejected("does not resolve")

    def test_inner_needs_tagged(self):
        self.mutate(
            self.anchored("yaml.anchors.r12-blank-then-sibling"),
            lambda c: c["expectations"]["node_locations"]["spans"][0].update(path=[{"value": 0}, {"inner": True}]),
        )
        self.assertRejected("does not resolve")

    def test_inner_step_must_be_true(self):
        path = [{"value": 0}, {"inner": False}]
        self.mutate(self.anchored(), lambda c: c["expectations"]["node_locations"]["spans"][1].update(path=path))
        self.assertRejected("does not resolve")

    def test_key_step_needs_mapping(self):
        self.mutate(
            self.anchored("yaml.anchors.r12-seq-item"),
            lambda c: c["expectations"]["node_locations"]["spans"][0].update(path=[{"key": 0}]),
        )
        self.assertRejected("does not resolve")

    def with_event_char(self, ch):
        """A fresh copy of the cases where the escaped-NUL case's scalar event holds ch raw."""
        self.cases = [json.loads(json.dumps(c)) for c in self.base]
        idx = next(i for i, c in enumerate(self.cases) if c["id"] == "yaml.input.escaped-nul")
        self.cases[idx]["expectations"]["events"]["events"][4] = '=VAL "a' + ch + "b"
        self.save()
        return self.errors()

    def test_raw_escaped_characters_in_event_text(self):
        # The notation escapes NUL, BS, TAB, LF, and CR; a raw one is a notation error.
        for ch in "\x00\x08\x09\x0a\x0d":
            with self.subTest(ch=hex(ord(ch))):
                errs = self.with_event_char(ch)
                # A raw LF already fails the event pattern; the others reach the escape check.
                self.assertTrue(
                    [e for e in errs if "raw NUL, BS, TAB, LF, or CR" in e or "notation" in e], hex(ord(ch))
                )

    def test_other_control_characters_stay_raw(self):
        # BEL, VT, FF, ESC, and DEL are printed as themselves in the pinned notation.
        for ch in "\x07\x0b\x0c\x1b\x7f":
            with self.subTest(ch=hex(ord(ch))):
                self.assertFalse([e for e in self.with_event_char(ch) if "event text" in e], hex(ord(ch)))

    def test_item_index_out_of_range(self):
        self.mutate(
            self.anchored("yaml.anchors.r12-seq-item"),
            lambda c: c["expectations"]["node_locations"]["spans"][0].update(path=[{"item": 2}]),
        )
        self.assertRejected("does not resolve")

    def test_profile_bound_twice_is_ambiguous(self):
        def twice(c):
            c["expectations"]["value"].append(copy.deepcopy(c["expectations"]["value"][0]))

        self.mutate(self.anchored(), twice)
        self.assertRejected("need a value expectation with documents")

    def test_profile_bound_to_error(self):
        def error(c):
            c["expectations"]["value"][0] = {
                "profile": "yamlprims-core",
                "profile_revision": 3,
                "error": {"phase": "syntax"},
            }

        self.mutate(self.anchored(), error)
        self.assertRejected("need a value expectation with documents")

    def test_malformed_value_tree_does_not_crash(self):
        def broken(c):
            c["expectations"]["value"][0]["documents"][0]["entries"][0] = ["not-a-node"]

        self.mutate(self.anchored(), broken)
        self.assertRejected("does not resolve")

    def test_leaf_that_is_not_a_node(self):
        def leaf(c):
            c["expectations"]["value"][0]["documents"][0]["entries"][0][1] = "not-a-node"

        self.mutate(self.anchored(), leaf)
        self.assertRejected("does not resolve")

    def test_undefined_node_kind(self):
        # The int value of x is not a kind the node convention defines.
        self.mutate(
            self.anchored(), lambda c: c["expectations"]["node_locations"]["spans"][0].update(path=[{"value": 1}])
        )
        self.assertRejected("int node spans are undefined in yamlprims-node r1")

    def test_profile_must_have_documents(self):
        self.mutate(self.anchored(), lambda c: c["expectations"]["node_locations"].update(profile_revision=2))
        self.assertRejected("need a value expectation with documents")

    def test_event_convention_is_not_a_node_convention(self):
        self.mutate(
            self.anchored(),
            lambda c: c["expectations"]["node_locations"].update(convention="scalar-alias", convention_revision=2),
        )
        self.assertRejected("unknown node convention")

    def test_span_outside_input(self):
        self.mutate(self.anchored(), lambda c: c["expectations"]["node_locations"]["spans"][0].update(end=10**6))
        self.assertRejected("node span [7, 1000000) outside input")

    def test_document_out_of_range(self):
        self.mutate(self.anchored(), lambda c: c["expectations"]["node_locations"]["spans"][0].update(document=1))
        self.assertRejected("document 1 out of range")


def canonical(value):
    return corpus.canonical_json(value)


class TestCaseRejections(CaseRepo):
    def test_classifier_unknown(self):
        self.mutate(0, lambda c: c["classifiers"].update({"sensitivity": "unknown"}))
        self.assertRejected("classifiers must be exactly")

    def test_classifier_synonym(self):
        self.mutate(0, lambda c: c["classifiers"].update({"sensitivity": "public"}))
        self.assertRejected("classifiers must be exactly")

    def test_classifier_blinded(self):
        self.mutate(0, lambda c: c["classifiers"].update({"sensitivity": "2-blinded"}))
        self.assertRejected("classifiers must be exactly")

    def test_access_tier(self):
        self.mutate(0, lambda c: c["classifiers"].update({"access-tier": "internal"}))
        self.assertRejected("classifiers must be exactly")

    def test_missing_classifiers(self):
        self.mutate(0, lambda c: c.pop("classifiers"))
        self.assertRejected("missing classifiers")

    def test_provenance_origin(self):
        self.mutate(0, lambda c: c["provenance"].update({"origin": "redacted"}))
        self.assertRejected("provenance needs origin")

    def test_public_source_needs_upstream(self):
        self.mutate(0, lambda c: c["provenance"].update({"origin": "public-source"}))
        self.assertRejected("needs an upstream")

    def test_hash_mismatch(self):
        self.mutate(0, lambda c: c["input"].update({"sha256": "0" * 64}))
        self.assertRejected("does not match recorded")

    def test_length_mismatch(self):
        self.mutate(0, lambda c: c["input"].update({"bytes": c["input"]["bytes"] + 1}))
        self.assertRejected("does not match recorded")

    def test_fixture_byte_change(self):
        path = os.path.join(self.root, *self.cases[0]["input"]["path"].split("/"))
        with open(path, "ab") as fh:
            fh.write(b"\r")
        self.assertRejected("does not match recorded")

    def test_path_traversal(self):
        self.mutate(0, lambda c: c["input"].update({"path": "fixtures/yaml/../../etc/passwd"}))
        self.assertRejected("unsafe or misplaced")

    def test_path_outside_format_tree(self):
        self.mutate(0, lambda c: c["input"].update({"path": "manifests/cases.jsonl"}))
        self.assertRejected("unsafe or misplaced")

    def test_path_and_recipe(self):
        self.mutate(0, lambda c: c["input"].update({"recipe": "recipes/yaml/x.json"}))
        self.assertRejected("exactly one of path or recipe")

    def test_unreferenced_fixture(self):
        with open(os.path.join(self.root, "fixtures", "yaml", "orphan.yaml"), "wb") as fh:
            fh.write(b"a: 1\n")
        self.assertRejected("not referenced by any case")

    def test_duplicate_id(self):
        self.cases.append(copy.deepcopy(self.cases[0]))
        self.save()
        self.assertRejected("duplicate case id")

    def test_duplicate_json_key(self):
        line = json.dumps(self.cases[0]).encode()
        self.save(raw=line[:-1] + b',"id":"again"}\n')
        self.assertRejected("duplicate JSON key")

    def test_unsupported_schema_version(self):
        self.mutate(0, lambda c: c.update({"schema_version": "case/v2"}))
        self.assertRejected("unsupported schema_version")

    def test_unknown_profile(self):
        self.mutate(0, lambda c: c["expectations"]["value"][0].update({"profile_revision": 9}))
        self.assertRejected("unknown profile")

    def test_unknown_error_phase(self):
        idx = next(i for i, c in enumerate(self.cases) if "error" in c["expectations"]["value"][0])
        self.mutate(idx, lambda c: c["expectations"]["value"][0]["error"].update({"phase": "runtime"}))
        self.assertRejected("unknown error phase")

    def test_valid_without_events(self):
        self.mutate(0, lambda c: c["expectations"]["events"].pop("events"))
        self.assertRejected("valid events need an event list")

    def test_bad_event_notation(self):
        self.mutate(0, lambda c: c["expectations"]["events"]["events"].append("scalar foo"))
        self.assertRejected("valid events need an event list")

    def test_invalid_with_events(self):
        idx = next(i for i, c in enumerate(self.cases) if c["expectations"]["events"]["status"] == "invalid")
        self.mutate(idx, lambda c: c["expectations"]["events"].update({"events": ["+STR", "-STR"]}))
        self.assertRejected("must not list events")

    def add_typed(self, **entry):
        base = {"profile": "yaml-core", "profile_revision": 1, "path": ["enabled"], "target": "bool"}
        base.update(entry)
        self.mutate(
            0,
            lambda c: (
                c["expectations"].setdefault("typed", []).append({k: v for k, v in base.items() if v is not None})
            ),
        )

    def test_typed_valid(self):
        self.add_typed(result={"t": "bool", "v": True})
        self.assertEqual(self.errors(), [])

    def test_typed_unknown_profile(self):
        self.add_typed(profile_revision=9, result={"t": "bool", "v": True})
        self.assertRejected("unknown profile")

    def test_typed_unknown_target(self):
        self.add_typed(target="u7", result={"t": "bool", "v": True})
        self.assertRejected("unknown typed target")

    def test_typed_both_result_and_error(self):
        self.add_typed(result={"t": "bool", "v": True}, error={"phase": "typed"})
        self.assertRejected("exactly one of result or error")

    def test_typed_neither(self):
        self.add_typed()
        self.assertRejected("exactly one of result or error")

    def test_typed_error_phase(self):
        self.add_typed(error={"phase": "runtime"})
        self.assertRejected("unknown error phase")

    def test_typed_bad_path(self):
        self.add_typed(path=["k", -1], result={"t": "bool", "v": True})
        self.assertRejected("typed path")

    def test_typed_bool_in_path(self):
        self.add_typed(path=[True], result={"t": "bool", "v": True})
        self.assertRejected("typed path")

    def located(self):
        return next(i for i, c in enumerate(self.cases) if "locations" in c["expectations"])

    def test_span_on_undefined_event_kind(self):
        self.mutate(
            self.located(),
            lambda c: c["expectations"]["locations"]["spans"].append({"event_index": 2, "start": 0, "end": 1}),
        )
        self.assertRejected("undefined in scalar-alias r1")

    def test_span_outside_input(self):
        self.mutate(self.located(), lambda c: c["expectations"]["locations"]["spans"][0].update({"end": 10**6}))
        self.assertRejected("outside input")

    def test_inverted_span(self):
        self.mutate(self.located(), lambda c: c["expectations"]["locations"]["spans"][0].update({"start": 5, "end": 4}))
        self.assertRejected("outside input")

    def test_span_index_out_of_range(self):
        self.mutate(self.located(), lambda c: c["expectations"]["locations"]["spans"][0].update({"event_index": 999}))
        self.assertRejected("out of range")

    def test_r2_convention_rejects_undefined_kind(self):
        idx = next(
            i
            for i, c in enumerate(self.cases)
            if c["expectations"].get("locations", {}).get("convention_revision") == 2
        )
        undefined = {"event_index": 2, "start": 0, "end": 0}
        self.mutate(idx, lambda c: c["expectations"]["locations"]["spans"].append(undefined))
        self.assertRejected("undefined in scalar-alias r2")

    def test_r2_profiles_cite_tagged_spec(self):
        for name in os.listdir(os.path.join(self.root, "manifests", "yaml", "profiles")):
            if name.endswith(".r2.json") and name.startswith("yamlprims-core") and "-limits." not in name:
                with open(os.path.join(self.root, "manifests", "yaml", "profiles", name)) as fh:
                    prof = json.load(fh)
                urls = [c["url"] for c in prof["cites"]]
                self.assertIn(SPEC_V11_URL, urls, name)
                self.assertEqual(prof["policy"]["flow_indentation"], "strict", name)

    def test_unknown_span_convention(self):
        self.mutate(self.located(), lambda c: c["expectations"]["locations"].update({"convention_revision": 999}))
        self.assertRejected("unknown span convention")

    def test_reviewer_must_differ(self):
        self.mutate(0, lambda c: c["review"].update({"status": "reviewed", "reviewer": c["review"]["author"]}))
        self.assertRejected("reviewer distinct")

    def test_profile_schema_version(self):
        path = os.path.join(self.root, "manifests", "yaml", "profiles", "yaml-core.r1.json")
        with open(path, "rb") as fh:
            doc = json.loads(fh.read())
        doc["schema_version"] = "profile/v9"
        with open(path, "w") as fh:
            json.dump(doc, fh)
        self.assertRejected("unsupported schema_version 'profile/v9'")

    def test_profile_file_name_must_match(self):
        src = os.path.join(self.root, "manifests", "yaml", "profiles", "yaml-core.r1.json")
        os.rename(src, os.path.join(self.root, "manifests", "yaml", "profiles", "yaml-core.json"))
        self.assertRejected("file name must be yaml-core.r1.json")


if __name__ == "__main__":
    unittest.main()
