"""YAML-to-JCS canonical expectation records (Python 3.9+ stdlib only)."""

import copy
import hashlib
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "tools"))

import corpus  # noqa: E402

SHARD = "manifests/yaml/cases.jsonl"
CATEGORY = "jcs-rfc8785-v0"
BASE_PROFILE = "jcs-rfc8785-v0"
MERGE_PROFILE = "jcs-rfc8785-v0-merge-apply"


class TestYamlJcsCorpus(unittest.TestCase):
    root = REPO

    def jcs_records(self):
        with open(os.path.join(REPO, SHARD), "rb") as fh:
            return [r for r in map(json.loads, fh) if r["category"] == CATEGORY]

    def errors_for(self, record):
        errors = []
        formats = corpus.load_formats(self.root, errors)
        yaml = formats["yaml"]
        profiles = corpus.load_profiles(self.root, yaml, errors)
        spans = corpus._load_registry(self.root, yaml["span_conventions"], "span", errors)
        corpus.check_case(self.root, record, profiles, spans, errors, "test case")
        return errors

    def assertRejected(self, record):
        errors = self.errors_for(record)
        self.assertTrue(errors, "expected a YAML JCS record rejection")

    def case(self, suffix):
        return next(record for record in self.jcs_records() if record["id"].endswith("." + suffix))

    def test_vector_population_and_public_source_binding(self):
        records = self.jcs_records()
        self.assertEqual(len(records), 75)
        outputs = [record for record in records if "output" in record["expectations"]["canonical"][0]]
        refusals = [record for record in records if "error" in record["expectations"]["canonical"][0]]
        self.assertEqual((len(outputs), len(refusals)), (28, 47))
        for record in records:
            self.assertEqual(record["schema_version"], "case/v1")
            self.assertEqual(record["category"], CATEGORY)
            self.assertEqual(
                record["id"],
                "yaml.%s.%s" % (CATEGORY, record["provenance"]["upstream"]["id"]),
            )
            self.assertEqual(record["provenance"]["origin"], "public-source")
            self.assertEqual(record["provenance"]["upstream"]["name"], "canondocs")

    def test_exact_outputs_and_profile_variants(self):
        variants = {}
        for record in self.jcs_records():
            [entry] = record["expectations"]["canonical"]
            variants[record["id"]] = (entry["profile"], entry["profile_revision"])
            if "output" not in entry:
                continue
            output = entry["output"]
            data = output["text"].encode("utf-8")
            self.assertEqual(output["bytes"], len(data))
            self.assertEqual(output["sha256"], hashlib.sha256(data).hexdigest())
        merged = "yaml.jcs-rfc8785-v0.merge-key-applied"
        self.assertEqual(variants[merged], (MERGE_PROFILE, 1))
        self.assertEqual(
            {variant for key, variant in variants.items() if key != merged},
            {(BASE_PROFILE, 1)},
        )

    def test_malformed_canonical_entry_is_rejected(self):
        record = copy.deepcopy(self.case("explicit-start-only"))
        record["expectations"]["canonical"] = [{"profile": BASE_PROFILE, "profile_revision": 1}]
        self.assertRejected(record)

    def test_unknown_and_duplicate_canonical_profiles_are_rejected(self):
        record = copy.deepcopy(self.case("explicit-start-only"))
        record["expectations"]["canonical"][0]["profile"] = "missing-jcs-profile"
        self.assertRejected(record)
        record = copy.deepcopy(self.case("explicit-start-only"))
        record["expectations"]["canonical"].append(copy.deepcopy(record["expectations"]["canonical"][0]))
        self.assertRejected(record)

    def test_reconstruct_pinned_oracle(self):
        # The source JSON uses sorted members and one vector per line. Reconstruct it
        # independently to detect a changed option, outcome or case identifier.
        lines = []
        inputs = []
        for r in self.jcs_records():
            name = r["provenance"]["upstream"]["id"]
            [entry] = r["expectations"]["canonical"]
            inputs.append(name + " " + r["input"]["sha256"] + "\n")
            item = {"id": name, "input": name + ".yaml"}
            if entry["profile"] == MERGE_PROFILE:
                item["options"] = {"allow_merge_keys": True}
            if "output" in entry:
                out = entry["output"]
                item["expect"] = {"canonical": out["text"], "canonical_sha256": out["sha256"]}
            else:
                item["expect"] = {"refusal": entry["error"]["kind"]}
            lines.append(json.dumps(item, sort_keys=True))
        # SHA-256 over source IDs and the corresponding input blob SHA-256s, in index order.
        self.assertEqual(
            hashlib.sha256("".join(inputs).encode()).hexdigest(),
            "0c7f36aed37600fade5ec9fb12aef4e9c0d34b98e33dfafc2c4980adf5a9a7c1",
        )
        data = "[\n" + ",\n".join(lines) + "\n]\n"
        self.assertEqual(
            hashlib.sha256(data.encode()).hexdigest(),
            "bf3a2042bebee5817aa39026769c1812a6b5b6011f13525860b849329d53bd61",
        )

    def test_wrong_profile_and_phase(self):
        for pid in ("yaml-core", MERGE_PROFILE):
            record = self.case("merge-key-rejected")
            record["expectations"]["canonical"][0]["profile"] = pid
            self.assertRejected(record)
        record = self.case("invalid-utf8")
        record["expectations"]["canonical"][0]["error"]["phase"] = "syntax"
        self.assertRejected(record)

    def test_depth_policy_and_execution_budgets(self):
        for name in ("depth-64-accepted", "depth-65-refused", "depth-65-mapping-refused"):
            ex = self.case(name)["execution"]
            self.assertIn("deep-nesting", ex["hazards"])
            for field in ("wall_ms", "memory_bytes", "output_bytes"):
                self.assertGreater(ex["budgets"][field], 0)
        for pid in (BASE_PROFILE, MERGE_PROFILE):
            with open(os.path.join(REPO, "manifests/yaml/profiles", pid + ".r1.json")) as fh:
                profile = json.load(fh)
            profile["projection"]["max_depth"] = 65
            errors = []
            corpus.check_yaml_projection(pid, profile, errors)
            self.assertTrue(errors)

    def test_output_and_refusal_shapes_are_strict(self):
        record = copy.deepcopy(self.case("explicit-start-only"))
        entry = record["expectations"]["canonical"][0]
        entry["output"]["bytes"] += 1
        self.assertRejected(record)
        record = copy.deepcopy(self.case("depth-65-refused"))
        entry = record["expectations"]["canonical"][0]
        entry["error"]["limit"] = "max_nodes"
        self.assertRejected(record)


if __name__ == "__main__":
    unittest.main()
