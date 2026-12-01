"""JSON format records, checks, and recipes (DDR-0016; Python 3.9+ stdlib)."""

import copy
import hashlib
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

SHARD = "manifests/json/cases.jsonl"
RECIPE = "recipes/json/json-depth-boundaries.r1.json"


def _schema(name):
    with open(os.path.join(REPO, "schemas", name)) as fh:
        return json.load(fh)


class JsonRepo(unittest.TestCase):
    """A disposable copy of every registered corpus tree, JSON included, plus an output parent."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self._tmp.name, "repo")
        self.outdir = os.path.join(self._tmp.name, "out")
        os.makedirs(self.outdir)
        os.makedirs(self.root)
        for sub in ("manifests", "fixtures", "recipes", "generators"):
            shutil.copytree(
                os.path.join(REPO, sub), os.path.join(self.root, sub), ignore=shutil.ignore_patterns("__pycache__")
            )
        shutil.copy(os.path.join(REPO, ".gitattributes"), self.root)

    def tearDown(self):
        self._tmp.cleanup()

    def full(self, rel):
        return os.path.join(self.root, *rel.split("/"))

    def read(self, rel):
        with open(self.full(rel), "rb") as fh:
            return fh.read()

    def write(self, rel, data):
        os.makedirs(os.path.dirname(self.full(rel)), exist_ok=True)
        with open(self.full(rel), "wb") as fh:
            fh.write(data if isinstance(data, bytes) else data.encode("utf-8"))

    def cases(self):
        return [json.loads(line) for line in self.read(SHARD).splitlines() if line.strip()]

    def case(self, cid):
        return next(c for c in self.cases() if c["id"] == cid)

    def save_case(self, rec):
        cases = [rec if c["id"] == rec["id"] else c for c in self.cases()]
        self.write(SHARD, "".join(corpus.canonical_json(c) + "\n" for c in cases))
        self.assertEqual(corpus.write_aggregate(self.root)[0], [])

    def profile(self, pid):
        return json.loads(self.read("manifests/json/profiles/%s.r1.json" % pid))

    def save_profile(self, doc):
        self.write("manifests/json/profiles/%s.r%d.json" % (doc["id"], doc["revision"]), json.dumps(doc, indent=2))

    def errors(self):
        return corpus.check_all(self.root)

    def assertRejected(self, needle, errors=None):
        errs = self.errors() if errors is None else errors
        self.assertTrue(any(needle in e for e in errs), "expected %r in %r" % (needle, errs))


class TestShippedJson(JsonRepo):
    def test_full_tree_is_valid(self):
        self.assertEqual(self.errors(), [])

    def test_registry_entry(self):
        formats = corpus.load_formats(REPO, [])
        entry = formats["json"]
        self.assertEqual(entry["dialects"], ["json-rfc8259"])
        self.assertEqual(entry["generated_input_extension"], ".json")
        self.assertNotIn("span_conventions", entry)
        self.assertNotIn("upstreams", entry)

    def test_profiles_shipped(self):
        profiles = corpus.load_profiles(REPO, corpus.load_formats(REPO, [])["json"], [])
        small = {"bytes2", "bytes4", "depth0", "depth1", "members0", "members2", "string3"}
        expected = {("ijson-jcs", 1), ("canonprims-jcs", 1)} | {("canonprims-jcs-" + s, 1) for s in small}
        self.assertEqual(set(profiles), expected)
        self.assertNotIn("limits", profiles[("ijson-jcs", 1)])
        base = profiles[("canonprims-jcs", 1)]["limits"]
        for s in small:
            lim = profiles[("canonprims-jcs-" + s, 1)]["limits"]
            changed = {k for k in lim if lim[k] != base[k]}
            self.assertEqual(len(changed), 1, s)  # each small-limit profile changes exactly one limit

    def test_vocabulary_matches_schemas(self):
        case = _schema("json-case.v1.schema.json")["definitions"]
        self.assertEqual(set(case["error"]["properties"]["kind"]["enum"]), set(corpus.JSON_KINDS))
        self.assertEqual(set(case["error"]["properties"]["phase"]["enum"]), corpus.JSON_ERROR_PHASES)
        self.assertEqual(set(case["error"]["properties"]["limit"]["enum"]), set(corpus.JSON_LIMIT_FIELDS))
        for rule in case["error"]["allOf"]:
            kind = rule["if"]["properties"].get("kind", {}).get("const")
            phase = rule["then"].get("properties", {}).get("phase", {}).get("const")
            if kind and phase:
                self.assertEqual(corpus.JSON_KINDS[kind], phase)
        self.assertEqual(case["output"]["properties"]["text"]["maxLength"], corpus.JSON_MAX_INLINE_TEXT)
        policy = _schema("json-profile.v1.schema.json")["properties"]["policy"]
        self.assertEqual(set(policy["required"]), set(corpus.JSON_POLICY_CHOICES) | {"detection_order"})
        limits = _schema("json-profile.v1.schema.json")["properties"]["limits"]
        self.assertEqual(set(limits["required"]), set(corpus.JSON_LIMIT_FIELDS))

    def test_aggregate_holds_json_then_yaml(self):
        with open(os.path.join(REPO, *corpus.AGGREGATE_REL.split("/")), "rb") as fh:
            lines = fh.read().splitlines()
        formats = [json.loads(line)["format"] for line in lines]
        self.assertEqual(formats, sorted(formats))
        self.assertIn("json", formats)


class TestJsonCaseChecks(JsonRepo):
    def test_output_and_error_together(self):
        rec = self.case("json.limit.members-over-two")
        rec["expectations"]["canonical"][0]["error"] = {"phase": "limit", "kind": "too_large", "limit": "max_bytes"}
        self.save_case(rec)
        self.assertRejected("needs exactly one of output or error")

    def test_kind_in_wrong_phase(self):
        rec = self.case("json.structure.duplicate-member")
        rec["expectations"]["canonical"][0]["error"]["phase"] = "value"
        self.save_case(rec)
        self.assertRejected("kind duplicate_member belongs to phase structure, not 'value'")

    def test_unknown_kind(self):
        rec = self.case("json.structure.duplicate-member")
        rec["expectations"]["canonical"][0]["error"]["kind"] = "duplicate_key"
        self.save_case(rec)
        self.assertRejected("unknown error kind 'duplicate_key'")

    def test_limit_error_needs_matching_limit_name(self):
        rec = self.case("json.limit.members-over-two")
        entry = next(e for e in rec["expectations"]["canonical"] if "error" in e)
        entry["error"]["limit"] = "max_depth"
        self.save_case(rec)
        self.assertRejected("too_large must name one of max_bytes, max_object_members, max_string_bytes")
        del entry["error"]["limit"]
        self.save_case(rec)
        self.assertRejected("too_large must name one of")

    def test_limit_error_needs_a_profile_with_limits(self):
        rec = self.case("json.limit.members-over-two")
        entry = next(e for e in rec["expectations"]["canonical"] if "error" in e)
        entry["profile"] = "ijson-jcs"
        rec["expectations"]["canonical"] = [
            e for e in rec["expectations"]["canonical"] if e is entry or e["profile"] != "ijson-jcs"
        ]
        self.save_case(rec)
        self.assertRejected("too_large needs a profile that declares limits")

    def test_non_limit_error_names_no_limit(self):
        rec = self.case("json.structure.duplicate-member")
        rec["expectations"]["canonical"][0]["error"]["limit"] = "max_bytes"
        self.save_case(rec)
        self.assertRejected("only limit errors name a limit")

    def test_unspecified_policy_kind_is_refused(self):
        # The RFC-only profile leaves integer precision unspecified (RFC 7493 section 2.2 only advises).
        rec = self.case("json.value.integer-2p53-plus-1")
        rec["expectations"]["canonical"].append(
            {
                "profile": "ijson-jcs",
                "profile_revision": 1,
                "error": {"phase": "value", "kind": "integer_outside_binary64"},
            }
        )
        self.save_case(rec)
        self.assertRejected(
            "integer_outside_binary64 is not expected under ijson-jcs r1, whose integer_precision policy"
        )

    def test_inline_text_must_be_the_recorded_bytes(self):
        rec = self.case("json.canonical.member-order")
        rec["expectations"]["canonical"][0]["output"]["text"] = '{"a":[true,null,"x"],"b":1}\n'
        self.save_case(rec)
        self.assertRejected("output text does not encode to the recorded sha256/bytes")

    def test_inline_text_rejects_unpaired_surrogate(self):
        rec = self.case("json.canonical.member-order")
        out = rec["expectations"]["canonical"][0]["output"]
        out["text"] = "\ud800"
        errors = []
        corpus.check_json_canonical(rec["expectations"]["canonical"][0], self.profile("canonprims-jcs"), errors, "x")
        self.assertTrue(any("string of Unicode scalar values" in e for e in errors), errors)

    def test_inline_text_size_cap(self):
        text = '"' + "x" * corpus.JSON_MAX_INLINE_TEXT + '"'
        data = text.encode("utf-8")
        entry = {
            "profile": "canonprims-jcs",
            "profile_revision": 1,
            "output": {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data), "text": text},
        }
        errors = []
        corpus.check_json_canonical(entry, self.profile("canonprims-jcs"), errors, "x")
        self.assertTrue(any("only for outputs of at most 4096 bytes" in e for e in errors), errors)
        del entry["output"]["text"]
        errors = []
        corpus.check_json_canonical(entry, self.profile("canonprims-jcs"), errors, "x")
        self.assertEqual(errors, [])  # digest and length alone are enough

    def test_syntax_invalid_input_has_no_output(self):
        rec = self.case("json.syntax.trailing-comma")
        data = b"[1]"
        rec["expectations"]["canonical"][0] = {
            "profile": "canonprims-jcs",
            "profile_revision": 1,
            "output": {"sha256": hashlib.sha256(data).hexdigest(), "bytes": 3, "text": "[1]"},
        }
        self.save_case(rec)
        self.assertRejected("a syntax-invalid input has no canonical output")

    def test_syntax_layer_shape(self):
        rec = self.case("json.structure.duplicate-member")
        rec["expectations"]["syntax"] = {"status": "valid", "phase": "syntax"}
        self.save_case(rec)
        self.assertRejected("valid syntax carries no phase")
        rec["expectations"]["syntax"] = {"status": "invalid", "phase": "value"}
        self.save_case(rec)
        self.assertRejected("invalid syntax needs phase input or syntax")
        rec["expectations"]["syntax"] = {"status": "maybe"}
        self.save_case(rec)
        self.assertRejected("syntax.status must be valid or invalid")

    def test_unknown_layer_and_profile(self):
        rec = self.case("json.structure.duplicate-member")
        rec["expectations"]["events"] = {"status": "valid"}
        rec["expectations"]["canonical"][0]["profile"] = "nonesuch"
        self.save_case(rec)
        errs = self.errors()
        self.assertRejected("unknown expectation layer(s) events", errs)
        self.assertRejected("unknown profile nonesuch r1", errs)

    def test_profile_listed_twice(self):
        rec = self.case("json.structure.duplicate-member")
        rec["expectations"]["canonical"].append(copy.deepcopy(rec["expectations"]["canonical"][0]))
        self.save_case(rec)
        self.assertRejected("is listed twice")

    def test_yaml_record_kind_in_json_shard(self):
        rec = self.case("json.structure.duplicate-member")
        rec["schema_version"] = "case/v1"
        self.save_case(rec)
        self.assertRejected("unsupported schema_version 'case/v1'")

    def test_null_layers_are_rejected(self):
        for layers, needles in (
            ({"syntax": None}, ["syntax must be an object"]),
            ({"canonical": None}, ["canonical must be a non-empty list"]),
            ({"syntax": None, "canonical": None}, ["syntax must be an object", "canonical must be a non-empty list"]),
        ):
            rec = self.case("json.structure.duplicate-member")
            rec["expectations"] = layers
            self.save_case(rec)
            errs = self.errors()
            for needle in needles:
                self.assertRejected(needle, errs)

    def test_malformed_canonical_metadata_is_reported_not_raised(self):
        variants = (
            ([None, None], "a canonical entry must be an object"),
            ([{"profile": ["canonprims-jcs"], "profile_revision": 1, "error": {}}], "profile must be a string"),
            ([{"profile": "canonprims-jcs", "profile_revision": True, "error": {}}], "profile_revision an integer"),
            (
                [
                    {
                        "profile": "canonprims-jcs",
                        "profile_revision": 1,
                        "error": {"phase": "structure", "kind": ["duplicate_member"]},
                    }
                ],
                "error phase, kind, and limit must be strings",
            ),
            (
                [{"profile": "canonprims-jcs", "profile_revision": 1, "error": ["duplicate_member"]}],
                "error must be an object",
            ),
        )
        for canonical, needle in variants:
            rec = self.case("json.structure.duplicate-member")
            rec["expectations"]["canonical"] = canonical
            self.save_case(rec)
            self.assertRejected(needle)

    def test_digest_must_be_exactly_64_hex_digits(self):
        rec = self.case("json.limit.members-over-two")
        out = rec["expectations"]["canonical"][0]["output"]
        del out["text"]
        out["sha256"] += "\n"
        self.save_case(rec)
        self.assertRejected("output sha256 must be 64 lowercase hex digits")

    def test_list_reports_canonical_profiles(self):
        rows = {r["name"]: r for r in corpus.list_entries(self.root, "smoke")}
        self.assertEqual(
            rows["json.limit.members-over-two"]["profile"], "canonprims-jcs r1,canonprims-jcs-members2 r1,ijson-jcs r1"
        )

    def test_rfc_only_profile_refuses_infinity(self):
        # RFC 8785 sections 3.1 and 3.2.2.3: number data must be binary64 and Infinity must cause an error.
        self.assertEqual(self.profile("ijson-jcs")["policy"]["number_magnitude"], "refuse")
        rec = self.case("json.value.exponent-overflow")
        kinds = {e["profile"]: e["error"]["kind"] for e in rec["expectations"]["canonical"]}
        self.assertEqual(kinds, {"canonprims-jcs": "non_finite_number", "ijson-jcs": "non_finite_number"})
        doc = self.profile("ijson-jcs")
        doc["policy"]["number_magnitude"] = "unspecified"
        self.save_profile(doc)
        self.assertRejected("non_finite_number is not expected under ijson-jcs r1, whose number_magnitude policy")


class TestJsonProfileChecks(JsonRepo):
    def test_policy_must_be_complete_and_closed(self):
        original = self.profile("ijson-jcs")
        doc = copy.deepcopy(original)
        del doc["policy"]["byte_order_mark"]
        self.save_profile(doc)
        self.assertRejected("policy must state exactly")
        doc = copy.deepcopy(original)
        doc["policy"]["byte_order_mark"] = "ignore"
        self.save_profile(doc)
        self.assertRejected("policy choices are refuse or unspecified")

    def test_limits_names_and_range(self):
        original = self.profile("canonprims-jcs")
        doc = copy.deepcopy(original)
        del doc["limits"]["max_bytes"]
        self.save_profile(doc)
        self.assertRejected("limits must name exactly max_bytes, max_depth, max_object_members, max_string_bytes")
        for bad in (-1, True, "8"):
            doc = copy.deepcopy(original)
            doc["limits"]["max_depth"] = bad
            self.save_profile(doc)
            self.assertRejected("every limit is an integer from 0 to 2^53 - 1")
        # Above 2^53 - 1 the strict metadata reader refuses the file before any profile check (ADR-0002).
        doc = copy.deepcopy(original)
        doc["limits"]["max_depth"] = 2**53
        self.save_profile(doc)
        self.assertRejected("canonprims-jcs.r1.json: integer outside the interoperable range")

    def test_null_limits_are_rejected(self):
        doc = self.profile("ijson-jcs")
        doc["limits"] = None
        self.save_profile(doc)
        self.assertRejected("limits must name exactly max_bytes, max_depth, max_object_members, max_string_bytes")

    def test_zero_limit_is_admissible(self):
        doc = self.profile("canonprims-jcs-depth0")
        self.assertEqual(doc["limits"]["max_depth"], 0)
        self.assertEqual(self.errors(), [])

    def test_citations_need_https_and_revision(self):
        doc = self.profile("ijson-jcs")
        doc["cites"][0]["revision"] = ""
        self.save_profile(doc)
        self.assertRejected("cites must list specifications by https URL and immutable revision")

    def test_unknown_member(self):
        doc = self.profile("ijson-jcs")
        doc["scalar_schema"] = "core"
        self.save_profile(doc)
        self.assertRejected("unknown member(s) scalar_schema")


class TestJsonRecipe(JsonRepo):
    def test_hydrate_and_verify_include_json(self):
        out = os.path.join(self.outdir, "h")
        corpus.hydrate(self.root, out, "smoke", {"json-depth-boundaries"})
        self.assertEqual(corpus.verify(self.root, out), [])
        names = sorted(os.listdir(os.path.join(out, "inputs", "json", "json-depth-boundaries")))
        self.assertEqual(
            names,
            [
                "array-127.json",
                "array-128.json",
                "array-129.json",
                "object-127.json",
                "object-128.json",
                "object-129.json",
            ],
        )
        with open(os.path.join(out, "cases.jsonl"), "rb") as fh:
            recs = [json.loads(line) for line in fh.read().splitlines()]
        self.assertTrue(all(r["schema_version"] == "json-case/v1" for r in recs))
        refused = [r["id"] for r in recs if "error" in r["expectations"]["canonical"][0]]
        self.assertEqual(refused, ["json-depth-boundaries.array-129", "json-depth-boundaries.object-129"])
        for r in recs:
            out_entry = r["expectations"]["canonical"][0].get("output")
            if out_entry:
                self.assertNotIn("text", out_entry)  # generated outputs record no inline text
                self.assertEqual(out_entry["sha256"], r["input"]["sha256"])  # already canonical

    def test_depth_is_counted_from_one(self):
        gen = corpus._load_generator(REPO, "generators/json/depth_boundaries.py")
        self.assertEqual(gen.nested("array", 2), "[[]]")
        self.assertEqual(gen.nested("object", 1), "{}")
        self.assertEqual(gen.nested("object", 2), '{"a":{}}')

    def test_limit_parameter_must_match_profile(self):
        doc = json.loads(self.read(RECIPE))
        doc["parameters"]["limit_max_depth"] = 64
        with self.assertRaises(corpus.HydrateError) as ctx:
            list(corpus._recipe_cases(self.root, RECIPE, doc))
        self.assertIn("does not match the profile's max_depth", str(ctx.exception))

    def test_generated_expectations_are_checked(self):
        gen_rel = "generators/json/depth_boundaries.py"
        src = self.read(gen_rel).decode("utf-8")
        self.write(
            gen_rel, src.replace('"kind": "too_deep", "limit": "max_depth"', '"kind": "too_deep", "limit": "max_bytes"')
        )
        doc = json.loads(self.read(RECIPE))
        with self.assertRaises(corpus.HydrateError) as ctx:
            list(corpus._recipe_cases(self.root, RECIPE, doc))
        self.assertIn("too_deep must name one of max_depth", str(ctx.exception))

    def test_generated_output_with_text_is_refused(self):
        gen_rel = "generators/json/depth_boundaries.py"
        src = self.read(gen_rel).decode("utf-8")
        self.write(gen_rel, src.replace('"bytes": len(data)}', '"bytes": len(data), "text": data.decode()}'))
        doc = json.loads(self.read(RECIPE))
        with self.assertRaises(corpus.HydrateError) as ctx:
            list(corpus._recipe_cases(self.root, RECIPE, doc))
        self.assertIn("generated outputs record no inline text", str(ctx.exception))

    def test_json_recipe_schema_version(self):
        doc = json.loads(self.read(RECIPE))
        doc["schema_version"] = "recipe/v1"
        self.write(RECIPE, json.dumps(doc, indent=2))
        self.assertRejected("%s: unsupported schema_version 'recipe/v1'" % RECIPE)


if __name__ == "__main__":
    unittest.main()
