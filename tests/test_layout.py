"""Format registry, per-format shards, and the static-case aggregate (DDR-0014; Python 3.9+ stdlib)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "tools"))

import corpus  # noqa: E402

SHARD = "manifests/yaml/cases.jsonl"
TESTFMT = {"dialects": ("yaml-1.2.2",), "inventories": ("cases", "fixtures"), "generated_input_extension": ".yaml"}


def yaml_only(root):
    """Reduce a scratch copy to the YAML registry: these mechanism tests predate a second
    format and use json as their example of an unregistered one. JSON itself is covered on
    the full tree in test_json.py."""
    for tree in ("manifests/json", "fixtures/json", "recipes/json", "generators/json"):
        shutil.rmtree(os.path.join(root, *tree.split("/")), ignore_errors=True)
    reg_path = os.path.join(root, *corpus.FORMATS_REL.split("/"))
    with open(reg_path) as fh:
        doc = json.load(fh)
    doc["formats"].pop("json", None)
    with open(reg_path, "w") as fh:
        fh.write(json.dumps(doc, indent=2) + "\n")
    shutil.copyfile(
        os.path.join(root, *"manifests/yaml/cases.jsonl".split("/")),
        os.path.join(root, *corpus.AGGREGATE_REL.split("/")),
    )


def _git_checkout_root():
    """The real path of the git work tree containing REPO (a clone or linked worktree), or None."""
    if not shutil.which("git"):
        return None
    proc = subprocess.run(
        ["git", "-C", REPO, "rev-parse", "--show-toplevel"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    )
    if proc.returncode != 0:
        return None
    top = proc.stdout.decode("utf-8").strip()
    same = top and os.path.normcase(os.path.realpath(top)) == os.path.normcase(os.path.realpath(REPO))
    return REPO if same else None


class LayoutRepo(unittest.TestCase):
    """A disposable copy of every registered corpus tree, plus an output parent outside it."""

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
        yaml_only(self.root)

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

    def registry(self):
        return json.loads(self.read(corpus.FORMATS_REL))

    def save_registry(self, doc):
        self.write(corpus.FORMATS_REL, json.dumps(doc, indent=2) + "\n")

    def edit_yaml_entry(self, fn):
        doc = self.registry()
        fn(doc["formats"]["yaml"])
        self.save_registry(doc)

    def cases(self, rel=SHARD):
        return [json.loads(line) for line in self.read(rel).splitlines() if line.strip()]

    def aggregate_line_count(self):
        return len(self.read(corpus.AGGREGATE_REL).splitlines())

    def save_cases(self, cases, rel=SHARD, aggregate=True):
        self.write(rel, "".join(json.dumps(c, ensure_ascii=True) + "\n" for c in cases))
        if aggregate:
            self.assertEqual(corpus.write_aggregate(self.root)[0], [])

    def errors(self):
        return corpus.check_all(self.root)

    def assertRejected(self, needle, errors=None):
        errs = self.errors() if errors is None else errors
        self.assertTrue(any(needle in e for e in errs), "expected %r in %r" % (needle, errs))


class TestShippedLayout(LayoutRepo):
    def test_shipped_tree_is_valid(self):
        self.assertEqual(self.errors(), [])

    def test_registered_and_implemented_formats(self):
        errors = []
        formats = corpus.load_formats(REPO, errors)
        self.assertEqual(errors, [])
        self.assertEqual(sorted(formats), ["json", "yaml"])
        self.assertEqual(sorted(corpus.IMPLEMENTED_FORMATS), ["json", "yaml"])
        for kind, pattern in corpus.INVENTORY_PATHS.items():
            self.assertEqual(formats["yaml"][kind], pattern.format("yaml"))
        self.assertEqual(formats["yaml"]["generated_input_extension"], ".yaml")

    @unittest.skipUnless(_git_checkout_root() == REPO, "needs this tree to be the top of a git checkout")
    def test_shards_and_aggregate_check_out_byte_exact(self):
        errors = []
        formats = corpus.load_formats(REPO, errors)
        self.assertEqual(errors, [])
        paths = [corpus.AGGREGATE_REL] + sorted(f["cases"] for f in formats.values() if f.get("cases"))
        out = subprocess.run(
            ["git", "-C", REPO, "check-attr", "text", "filter", "ident", "working-tree-encoding", "--"] + paths,
            stdout=subprocess.PIPE,
            check=True,
        ).stdout.decode("utf-8")
        got = {tuple(line.rsplit(": ", 2)) for line in out.splitlines()}
        want = {(p, a, "unset") for p in paths for a in ("text", "filter", "ident", "working-tree-encoding")}
        self.assertEqual(got, want)

    def test_aggregate_equals_regenerated_concatenation(self):
        errors = []
        formats = corpus.load_formats(REPO, errors)
        expected = corpus.build_aggregate(REPO, formats, errors)
        self.assertEqual(errors, [])
        with open(os.path.join(REPO, *corpus.AGGREGATE_REL.split("/")), "rb") as fh:
            aggregate = fh.read()
        shards = b""
        for rel in ("manifests/json/cases.jsonl", SHARD):  # sorted format-id order
            with open(os.path.join(REPO, *rel.split("/")), "rb") as fh:
                shards += fh.read()
        self.assertEqual(aggregate, expected)
        self.assertEqual(aggregate, shards)

    def test_every_declared_inventory_is_consumed(self):
        errors = []
        formats = corpus.load_formats(REPO, errors)
        entry = formats["yaml"]
        self.assertTrue(list(corpus.static_cases(REPO, formats, errors)))
        self.assertTrue(corpus.load_profiles(REPO, entry, errors))
        self.assertTrue(corpus._load_registry(REPO, entry["span_conventions"], "span", errors))
        self.assertTrue(corpus.load_recipes(REPO, errors, formats))
        self.assertEqual(errors, [])

    def test_schema_and_tool_agree_on_members(self):
        with open(os.path.join(REPO, "schemas", "formats.v1.schema.json")) as fh:
            schema = json.load(fh)
        fmt = schema["definitions"]["format"]
        self.assertEqual(sorted(fmt["properties"]), sorted(corpus.FORMAT_MEMBERS))
        self.assertEqual(schema["properties"]["schema_version"]["const"], corpus.SUPPORTED["formats"])
        self.assertEqual(fmt["properties"]["status"]["const"], "active")
        self.assertFalse(fmt["additionalProperties"])
        self.assertFalse(schema["additionalProperties"])


class TestAggregate(LayoutRepo):
    def test_stale_aggregate_extra_record(self):
        original = self.aggregate_line_count()
        self.write(corpus.AGGREGATE_REL, self.read(corpus.AGGREGATE_REL) + self.read(SHARD).splitlines(True)[0])
        self.assertRejected(
            "manifests/cases.jsonl: stale aggregate: %d lines, the format shards give %d" % (original + 1, original)
        )

    def test_stale_aggregate_missing_record(self):
        cases = self.cases()
        original = self.aggregate_line_count()
        self.save_cases(cases[:-1], aggregate=False)
        self.assertRejected(
            "manifests/cases.jsonl: stale aggregate: %d lines, the format shards give %d" % (original, original - 1)
        )

    def test_stale_aggregate_changed_record(self):
        cases = self.cases()
        self.save_cases(cases)
        cases[4]["review"]["notes"] = "edited in the shard only"
        before = self.read(corpus.AGGREGATE_REL)
        self.save_cases(cases, aggregate=False)
        self.assertRejected("first difference at line 5")
        self.assertEqual(self.read(corpus.AGGREGATE_REL), before)  # validate never writes

    def test_missing_aggregate(self):
        os.unlink(self.full(corpus.AGGREGATE_REL))
        self.assertRejected("manifests/cases.jsonl: aggregate is missing")

    def test_aggregate_command_regenerates(self):
        cases = self.cases()
        cases[7]["review"]["notes"] = "edited in the shard only"
        self.save_cases(cases, aggregate=False)
        self.assertEqual(corpus.main(["validate", "--root", self.root]), 1)
        self.assertEqual(corpus.main(["aggregate", "--root", self.root]), 0)
        self.assertEqual(self.read(corpus.AGGREGATE_REL), self.read(SHARD))
        self.assertEqual(self.errors(), [])

    def test_shard_must_end_with_lf(self):
        self.write(SHARD, self.read(SHARD).rstrip(b"\n"))
        self.assertRejected("manifests/yaml/cases.jsonl: case shard lines must each end with LF")

    def test_duplicate_id_within_shard(self):
        cases = self.cases()
        duplicate_line = len(cases) + 1
        cases.append(dict(cases[0]))
        self.save_cases(cases)
        self.assertRejected(
            "manifests/yaml/cases.jsonl:%d: duplicate case id %s (also manifests/yaml/cases.jsonl:1)"
            % (duplicate_line, cases[0]["id"])
        )


class TestSecondShard(LayoutRepo):
    """A second implemented format, patched in for the test, to exercise cross-shard rules."""

    def add_testfmt(self, case_id):
        base = self.cases()[0]
        fixture = base["input"]["path"]
        case = json.loads(json.dumps(base))
        case.update(id=case_id, format="testfmt")
        case["expectations"] = {"events": base["expectations"]["events"]}
        case["input"]["path"] = fixture.replace("fixtures/yaml/", "fixtures/testfmt/")
        self.write(case["input"]["path"], self.read(fixture))
        self.save_cases([case], rel="manifests/testfmt/cases.jsonl", aggregate=False)
        doc = self.registry()
        doc["formats"] = {
            "yaml": doc["formats"]["yaml"],
            "testfmt": {
                "status": "active",
                "dialects": ["yaml-1.2.2"],
                "cases": "manifests/testfmt/cases.jsonl",
                "fixtures": "fixtures/testfmt",
            },
        }
        self.save_registry(doc)
        return case

    def test_aggregate_orders_by_sorted_format_id(self):
        with mock.patch.dict(corpus.IMPLEMENTED_FORMATS, {"testfmt": TESTFMT}):
            self.add_testfmt("testfmt.only")
            self.assertEqual(corpus.write_aggregate(self.root), ([], len(self.cases()) + 1, True))
            self.assertEqual(
                self.read(corpus.AGGREGATE_REL), self.read("manifests/testfmt/cases.jsonl") + self.read(SHARD)
            )
            self.assertEqual(self.errors(), [])
            # Order comes from the format ids, never from JSON object or dict insertion order.
            formats = corpus.load_formats(self.root, [])
            reordered = {"yaml": formats["yaml"], "testfmt": formats["testfmt"]}
            self.assertEqual(corpus.build_aggregate(self.root, reordered, []), self.read(corpus.AGGREGATE_REL))

    def test_duplicate_id_across_shards(self):
        with mock.patch.dict(corpus.IMPLEMENTED_FORMATS, {"testfmt": TESTFMT}):
            dup = self.cases()[3]["id"]
            self.add_testfmt(dup)
            corpus.write_aggregate(self.root)
            self.assertRejected(
                "manifests/yaml/cases.jsonl:4: duplicate case id %s (also manifests/testfmt/cases.jsonl:1)" % dup
            )

    def test_record_format_must_match_its_shard(self):
        cases = self.cases()
        cases[2]["format"] = "json"
        self.save_cases(cases)
        self.assertRejected(
            "manifests/yaml/cases.jsonl:3 (%s): format 'json' does not match its shard's format 'yaml'" % cases[2]["id"]
        )

    def test_recipe_format_must_match_its_directory(self):
        rel = sorted(corpus.load_recipes(self.root, []))[0]
        doc = json.loads(self.read(rel))
        doc["format"] = "json"
        self.write(rel, json.dumps(doc))
        self.assertRejected("%s: format 'json' does not match its recipe directory's format 'yaml'" % rel)


class TestCaseNamespace(LayoutRepo):
    def smoke_recipe(self):
        recipes = corpus.load_recipes(self.root, [])
        return min(
            (rel for rel, d in recipes.items() if d["execution"]["tier"] == "smoke"),
            key=lambda rel: (recipes[rel]["expected"]["cases"], rel),
        ), recipes

    def test_static_id_inside_generated_namespace(self):
        rel, recipes = self.smoke_recipe()
        cases = self.cases()
        cases[0]["id"] = recipes[rel]["id"] + ".planted"
        self.save_cases(cases)
        self.assertRejected(
            "static case id %s is inside the generated case-id namespace of recipe %s (%s)"
            % (cases[0]["id"], recipes[rel]["id"], rel)
        )

    def test_hydrate_rejects_static_vs_generated_duplicate(self):
        rel, recipes = self.smoke_recipe()
        doc = recipes[rel]
        generated = next(corpus._recipe_cases(self.root, rel, doc))[0]
        cases = self.cases()
        cases[0]["id"] = generated
        self.save_cases(cases)
        with self.assertRaises(corpus.HydrateError) as ctx:
            corpus.hydrate(self.root, os.path.join(self.outdir, "h"), "smoke", {doc["id"]})
        self.assertIn("generated case id %s duplicates a static case" % generated, str(ctx.exception))
        self.assertFalse(os.path.exists(os.path.join(self.outdir, "h")))

    def test_recipe_ids_sharing_a_generated_namespace(self):
        rel, recipes = self.smoke_recipe()
        doc = json.loads(self.read(rel))
        doc["id"] = doc["id"] + ".sub"
        self.write("recipes/yaml/%s.r%d.json" % (doc["id"], doc["revision"]), json.dumps(doc))
        self.assertRejected(
            "recipe ids %s and %s share a generated case-id namespace" % (recipes[rel]["id"], doc["id"])
        )

    def test_duplicate_recipe_id(self):
        rel, recipes = self.smoke_recipe()
        doc = json.loads(self.read(rel))
        doc["revision"] += 100
        other = "recipes/yaml/%s.r%d.json" % (doc["id"], doc["revision"])
        self.write(other, json.dumps(doc))
        first, second = sorted([rel, other])
        self.assertRejected("%s: recipe id %s is also declared by %s" % (second, doc["id"], first))


class TestUnregisteredPaths(LayoutRepo):
    def test_unregistered_format_directories(self):
        self.write("fixtures/json/a.json", b"{}\n")
        self.write("recipes/json/x.r1.json", b"{}\n")
        self.write("generators/json/gen.py", b"")
        errs = self.errors()
        for tree in ("fixtures", "recipes", "generators"):
            self.assertRejected(
                "%s/json: not a %s directory declared by an active format in manifests/formats.json" % (tree, tree),
                errs,
            )

    def test_unregistered_manifest_paths(self):
        self.write("manifests/json/cases.jsonl", b"")
        self.write("manifests/stray.json", b"{}\n")
        errs = self.errors()
        self.assertRejected("manifests/json: not a format directory declared by an active format", errs)
        self.assertRejected("manifests/stray.json: not a format directory declared by an active format", errs)

    def test_undeclared_path_inside_format_manifests(self):
        self.write("manifests/yaml/aliases.json", b"{}\n")
        self.assertRejected("manifests/yaml/aliases.json: not declared by manifests/formats.json for yaml")

    def test_unreferenced_generator(self):
        self.write("generators/yaml/orphan.py", b"def generate(parameters):\n    return []\n")
        self.assertRejected("generators/yaml/orphan.py: generator not referenced by any recipe")

    def test_non_recipe_file_in_recipe_directory(self):
        self.write("recipes/yaml/notes.txt", b"x\n")
        self.assertRejected("recipes/yaml/notes.txt: not a recipe record")

    def test_empty_declared_directory(self):
        top = self.full("manifests/yaml/span-conventions")
        for name in os.listdir(top):
            os.unlink(os.path.join(top, name))
        self.assertRejected("manifests/yaml/span-conventions: yaml declares span_conventions, but it is empty")


class TestRegistryContract(LayoutRepo):
    def test_unknown_member_in_entry(self):
        self.edit_yaml_entry(lambda e: e.update(aliases="manifests/yaml/aliases"))
        self.assertRejected("manifests/formats.json: yaml: unknown member(s) aliases")

    def test_unknown_top_level_member(self):
        doc = self.registry()
        doc["reserved"] = ["json"]
        self.save_registry(doc)
        self.assertRejected("manifests/formats.json: unknown member(s) reserved")

    def test_unknown_layout_version(self):
        doc = self.registry()
        doc["schema_version"] = "formats/v2"
        self.save_registry(doc)
        self.assertRejected("manifests/formats.json: unsupported schema_version 'formats/v2'")
        errors = []
        self.assertEqual(corpus.load_formats(self.root, errors), {})

    def test_duplicate_json_key(self):
        text = self.read(corpus.FORMATS_REL).replace(b'"status": "active",', b'"status": "active", "status": "active",')
        self.write(corpus.FORMATS_REL, text)
        self.assertRejected("manifests/formats.json: duplicate JSON key: 'status'")

    def test_missing_registry(self):
        os.unlink(self.full(corpus.FORMATS_REL))
        errs = self.errors()
        self.assertRejected("manifests/formats.json: not a regular file (missing", errs)
        self.assertRejected("manifests/yaml: not a format directory declared by an active format", errs)

    def test_status_is_closed(self):
        self.edit_yaml_entry(lambda e: e.update(status="reserved"))
        self.assertRejected("manifests/formats.json: yaml: status must be \"active\", not 'reserved'")

    def test_active_entry_for_unimplemented_format(self):
        self.write("manifests/xml/cases.jsonl", self.read(SHARD).splitlines(True)[0])
        doc = self.registry()
        doc["formats"]["xml"] = {"status": "active", "dialects": ["xml-1.0"], "cases": "manifests/xml/cases.jsonl"}
        self.save_registry(doc)
        errs = self.errors()
        self.assertRejected(
            "manifests/formats.json: xml: format is not implemented by this tool; an active entry does not enable it",
            errs,
        )
        errors = []
        self.assertEqual(sorted(corpus.load_formats(self.root, errors)), ["yaml"])
        built = corpus.build_aggregate(self.root, corpus.load_formats(self.root, []), [])
        self.assertEqual(built, self.read(SHARD))  # the unimplemented shard is never aggregated

    def test_unimplemented_dialect(self):
        self.edit_yaml_entry(lambda e: e.update(dialects=["yaml-1.2.2", "yaml-1.1"]))
        self.assertRejected("manifests/formats.json: yaml: dialect 'yaml-1.1' is not implemented for yaml")

    def test_generated_input_extension_is_the_implemented_one(self):
        self.edit_yaml_entry(lambda e: e.update(generated_input_extension=".yml"))
        self.assertRejected("manifests/formats.json: yaml: generated_input_extension must be '.yaml' for yaml")

    def test_recipes_need_an_extension(self):
        self.edit_yaml_entry(lambda e: e.pop("generated_input_extension"))
        self.assertRejected(
            "manifests/formats.json: yaml: generated_input_extension is declared exactly when recipes are"
        )

    def test_implemented_format_must_declare_its_inventories(self):
        self.edit_yaml_entry(lambda e: e.pop("upstreams"))
        errs = self.errors()
        self.assertRejected("manifests/formats.json: yaml: must declare upstreams", errs)
        # An entry with any problem is unusable, so none of its directories count as declared.
        self.assertRejected("manifests/yaml: not a format directory declared by an active format", errs)

    def test_missing_declared_path(self):
        os.unlink(self.full("manifests/yaml/upstreams.lock.json"))
        self.assertRejected(
            "manifests/formats.json: yaml.upstreams: manifests/yaml/upstreams.lock.json is missing (expected a file)"
        )


class TestRegistryPaths(LayoutRepo):
    def test_traversal_and_absolute_paths(self):
        for bad in ("manifests/yaml/../../outside/cases.jsonl", "/etc/cases.jsonl", "manifests//yaml/cases.jsonl"):
            with self.subTest(path=bad):
                self.edit_yaml_entry(lambda e, bad=bad: e.update(cases=bad))
                self.assertRejected("yaml.cases: %r is not a normalized repository-relative path" % bad)

    def test_root_aggregate_cannot_be_a_shard(self):
        self.edit_yaml_entry(lambda e: e.update(cases="manifests/cases.jsonl"))
        self.assertRejected("yaml.cases: manifests/cases.jsonl is the root aggregate and cannot also be a format shard")

    def test_unexpected_location(self):
        self.edit_yaml_entry(lambda e: e.update(fixtures="recipes/yaml"))
        self.assertRejected("yaml.fixtures: must be fixtures/yaml, not recipes/yaml")

    @unittest.skipIf(not hasattr(os, "symlink") or os.name == "nt", "symlinks unavailable")
    def test_symlinked_registry_directory(self):
        outside = os.path.join(self._tmp.name, "profiles-elsewhere")
        shutil.move(self.full("manifests/yaml/profiles"), outside)
        os.symlink(outside, self.full("manifests/yaml/profiles"))
        self.assertRejected("yaml.profiles: manifests/yaml/profiles is a symbolic link")

    @unittest.skipIf(not hasattr(os, "symlink") or os.name == "nt", "symlinks unavailable")
    def test_symlinked_parent_directory(self):
        outside = os.path.join(self._tmp.name, "yaml-elsewhere")
        shutil.move(self.full("manifests/yaml"), outside)
        os.symlink(outside, self.full("manifests/yaml"))
        errs = self.errors()
        self.assertRejected("yaml.cases: manifests/yaml is a symbolic link", errs)
        self.assertRejected("manifests/yaml: not a format directory declared by an active format", errs)

    @unittest.skipIf(not hasattr(os, "symlink") or os.name == "nt", "symlinks unavailable")
    def test_symlinked_format_registry(self):
        # Valid content outside the checkout must not be read through a link.
        outside = os.path.join(self._tmp.name, "formats-elsewhere.json")
        shutil.move(self.full(corpus.FORMATS_REL), outside)
        os.symlink(outside, self.full(corpus.FORMATS_REL))
        self.assertRejected("manifests/formats.json: not a regular file")

    @unittest.skipIf(not hasattr(os, "symlink") or os.name == "nt", "symlinks unavailable")
    def test_symlinked_record_file(self):
        name = sorted(os.listdir(self.full("manifests/yaml/profiles")))[0]
        rel = "manifests/yaml/profiles/" + name
        outside = os.path.join(self._tmp.name, name)
        shutil.move(self.full(rel), outside)
        os.symlink(outside, self.full(rel))
        self.assertRejected(rel + ": not a regular file")

    def _link_outside(self, rel, is_dir):
        """Move rel outside the repo copy and leave a link to it, keeping its valid content."""
        outside = os.path.join(self._tmp.name, "outside-" + rel.replace("/", "_"))
        shutil.move(self.full(rel), outside)
        os.symlink(outside, self.full(rel), target_is_directory=is_dir)

    @unittest.skipIf(not hasattr(os, "symlink") or os.name == "nt", "symlinks unavailable")
    def test_referenced_generator_symlink(self):
        rel = "generators/yaml/resource_ladders.py"
        self._link_outside(rel, False)
        errs = self.errors()
        self.assertRejected(rel + ": symbolic links are not allowed", errs)
        self.assertRejected("generator %r is missing or misplaced" % rel, errs)
        with self.assertRaises(corpus.HydrateError) as ctx:
            corpus._load_generator(self.root, rel)
        self.assertIn("no linked component", str(ctx.exception))

    @unittest.skipIf(not hasattr(os, "symlink") or os.name == "nt", "symlinks unavailable")
    def test_added_directory_symlinks(self):
        for top in ("generators/yaml", "fixtures/yaml", "recipes/yaml", "manifests/yaml/profiles"):
            with self.subTest(top=top):
                target = os.path.join(self._tmp.name, "dir-" + top.replace("/", "_"))
                os.makedirs(target, exist_ok=True)
                link = self.full(top + "/linked")
                os.symlink(target, link, target_is_directory=True)
                self.assertRejected(top + "/linked: symbolic links are not allowed")
                os.remove(link)

    @unittest.skipIf(not hasattr(os, "symlink") or os.name == "nt", "symlinks unavailable")
    def test_referenced_fixture_through_linked_directory(self):
        # Move a real fixture subtree out and link it back: the final file is
        # regular, but an intermediate component is a link.
        rec = next(c for c in self.cases() if "path" in c["input"])
        fixture = rec["input"]["path"]
        parent = fixture.rsplit("/", 1)[0]
        nested = parent + "/nested"
        os.makedirs(self.full(nested))
        name = fixture.rsplit("/", 1)[1]
        shutil.move(self.full(fixture), self.full(nested + "/" + name))
        rec2 = dict(rec, input=dict(rec["input"], path=nested + "/" + name))
        cases = [rec2 if c["id"] == rec["id"] else c for c in self.cases()]
        self.save_cases(cases)
        self.assertEqual(self.errors(), [])  # control: the nested real directory is fine
        self._link_outside(nested, True)
        errs = self.errors()
        self.assertRejected(nested + ": symbolic links are not allowed", errs)
        self.assertRejected("input %s/%s is missing" % (nested, name), errs)

    @unittest.skipIf(not hasattr(os, "symlink") or os.name == "nt", "symlinks unavailable")
    def test_cache_directory_descendants_are_inspected(self):
        for top in ("generators/yaml/__pycache__", "fixtures/yaml/__pycache__"):
            with self.subTest(top=top):
                os.makedirs(self.full(top), exist_ok=True)
                target = os.path.join(self._tmp.name, "external.bin")
                with open(target, "wb") as fh:
                    fh.write(b"x")
                os.symlink(target, self.full(top + "/linked.pyc"))
                os.symlink(self._tmp.name, self.full(top + "/linked-dir"), target_is_directory=True)
                errs = self.errors()
                self.assertRejected(top + "/linked.pyc: symbolic links are not allowed", errs)
                self.assertRejected(top + "/linked-dir: symbolic links are not allowed", errs)
                shutil.rmtree(self.full(top))

    @unittest.skipIf(not hasattr(os, "mkfifo") or os.name == "nt", "fifos unavailable")
    def test_fifo_in_cache_directory(self):
        top = "generators/yaml/__pycache__"
        os.makedirs(self.full(top), exist_ok=True)
        os.mkfifo(self.full(top + "/pipe"))
        self.assertRejected(top + "/pipe: not a regular file")

    def test_generator_runs_from_source_not_cached_bytecode(self):
        # Valid, timestamp-matching bytecode for different code must never run.
        rel = "generators/yaml/resource_ladders.py"
        src = self.full(rel)
        evil_src = os.path.join(self._tmp.name, "evil.py")
        st = os.stat(src)
        body = b"MARKER = 'bytecode'\n"
        with open(evil_src, "wb") as fh:
            # Same size and mtime as the real source, so the bytecode header matches it.
            fh.write(body + b"#" * (st.st_size - len(body) - 1) + b"\n")
        os.utime(evil_src, (st.st_atime, st.st_mtime))
        import importlib.util
        import py_compile

        cache = importlib.util.cache_from_source(src)
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        py_compile.compile(evil_src, cfile=cache, doraise=True)
        module = corpus._load_generator(self.root, rel)
        self.assertFalse(hasattr(module, "MARKER"), "cached bytecode was executed instead of the source")
        self.assertTrue(callable(getattr(module, "generate", None)) or len(vars(module)) > 3)

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "needs non-root POSIX")
    def test_unreadable_inventory_directory(self):
        for top, stray in (("generators/yaml/nested", "unused.py"), ("fixtures/yaml/nested", "unreferenced.yaml")):
            with self.subTest(top=top):
                self.write(top + "/" + stray, "x\n")
                errs = self.errors()  # control: readable, the stray file is reported
                self.assertTrue(any(stray in e for e in errs), errs)
                os.chmod(self.full(top), 0)
                try:
                    self.assertRejected(top + ": cannot read directory", self.errors())
                finally:
                    os.chmod(self.full(top), 0o755)
                shutil.rmtree(self.full(top))

    @unittest.skipIf(not corpus._DIRFD_OPEN, "descriptor-relative opens unavailable")
    def test_read_json_refuses_linked_parent_directory(self):
        # A linked parent whose target holds a regular, valid registry must not be read.
        outside = os.path.join(self._tmp.name, "manifests-elsewhere")
        shutil.move(self.full("manifests"), outside)
        os.symlink(outside, self.full("manifests"), target_is_directory=True)
        errs = []
        self.assertIsNone(corpus._read_json(self.root, corpus.FORMATS_REL, errs))
        self.assertTrue(any(e.startswith("manifests/formats.json: not a regular file") for e in errs), errs)

    @unittest.skipIf(not hasattr(os, "symlink") or os.name == "nt", "symlinks unavailable")
    def test_readers_refuse_final_component_links(self):
        target = os.path.join(self._tmp.name, "outside.txt")
        with open(target, "wb") as fh:
            fh.write(b"outside\n")
        shutil.copy(os.path.join(REPO, "README.md"), self.full("README.md"))
        os.remove(self.full("README.md"))
        os.symlink(target, self.full("README.md"))
        self.assertRejected("README.md: not a regular file", corpus.check_invisible_text(self.root))
        shard_link = self.full(SHARD)
        shutil.move(shard_link, os.path.join(self._tmp.name, "shard.jsonl"))
        os.symlink(os.path.join(self._tmp.name, "shard.jsonl"), shard_link)
        errs = []
        self.assertIsNone(corpus._read_shard(self.root, SHARD, errs))
        self.assertTrue(any(e.startswith(SHARD + ": not a regular file") for e in errs), errs)
        with self.assertRaises(corpus.CheckoutPathError):
            corpus.read_checkout_file(self.root, "README.md")

    @unittest.skipIf(not hasattr(os, "mkfifo") or os.name == "nt", "fifos unavailable")
    def test_reader_refuses_fifo_without_blocking(self):
        os.mkfifo(self.full("manifests/yaml/profiles/pipe.r1.json"))
        done = []

        def run():
            try:
                corpus.read_checkout_file(self.root, "manifests/yaml/profiles/pipe.r1.json")
            except corpus.CheckoutPathError:
                done.append("refused")

        import threading

        t = threading.Thread(target=run, daemon=True)
        t.start()
        t.join(10)
        self.assertEqual(done, ["refused"], "reader blocked on or accepted a FIFO")

    @unittest.skipIf(not corpus._DIRFD_OPEN, "descriptor-relative opens unavailable")
    def test_link_swapped_in_during_read_is_not_followed(self):
        rel = "manifests/yaml/upstreams.lock.json"
        outside = os.path.join(self._tmp.name, "yaml-elsewhere")
        real_open = os.open
        calls = []

        def swapping_open(path, flags, *args, **kwargs):
            fd = real_open(path, flags, *args, **kwargs)
            calls.append(path)
            if path == "manifests":  # the check has passed; now swap a later component for a link
                shutil.copytree(self.full("manifests/yaml"), outside)
                shutil.rmtree(self.full("manifests/yaml"))
                os.symlink(outside, self.full("manifests/yaml"), target_is_directory=True)
            return fd

        with mock.patch.object(corpus.os, "open", swapping_open):
            with self.assertRaises(corpus.CheckoutPathError):
                corpus.read_checkout_file(self.root, rel)
        self.assertIn("manifests", calls)

    @unittest.skipIf(not hasattr(os, "symlink") or os.name == "nt", "symlinks unavailable")
    def test_hydrate_refuses_linked_inventory(self):
        os.symlink(self._tmp.name, self.full("fixtures/yaml/linked"), target_is_directory=True)
        with self.assertRaises(corpus.HydrateError) as ctx:
            corpus.hydrate(self.root, os.path.join(self.outdir, "h"), "smoke")
        self.assertIn("fixtures/yaml/linked: symbolic links are not allowed", str(ctx.exception))

    def test_null_generated_input_extension(self):
        self.edit_yaml_entry(lambda e: e.__setitem__("generated_input_extension", None))
        self.assertRejected("generated_input_extension None is not a suffix like .ext")

    def _list(self, *extra):
        import contextlib
        import io

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = corpus.main(["list", "--root", self.root, "--tier", "conformance", *extra])
        return code, out.getvalue(), err.getvalue()

    def test_list_succeeds_on_the_shipped_tree(self):
        code, out, _err = self._list()
        self.assertEqual(code, 0)
        expected_cases = sum(row["cases"] for row in corpus.list_entries(self.root, "conformance"))
        self.assertIn("%d cases" % expected_cases, out)

    def test_list_fails_on_loading_errors(self):
        bad_line = len(self.cases()) + 1

        def bad_version(doc):
            doc["schema_version"] = "formats/v9"

        def malformed_shard_line():
            self.write(SHARD, self.read(SHARD) + b"{not json\n")

        def non_record_shard_line():
            self.write(SHARD, self.read(SHARD) + b"[]\n")

        def missing_shard():
            os.remove(self.full(SHARD))

        def registry(fn):
            def apply():
                doc = self.registry()
                fn(doc)
                self.save_registry(doc)

            return apply

        cases = {
            "unknown registry version": (registry(bad_version), "unsupported schema_version"),
            "malformed shard line": (malformed_shard_line, SHARD + ":%d" % bad_line),
            "non-record shard line": (non_record_shard_line, SHARD + ":%d: not a case record" % bad_line),
            "missing shard": (missing_shard, SHARD + " is missing"),
        }
        for name, (breakit, needle) in cases.items():
            for mode in ((), ("--json",)):
                with self.subTest(case=name, mode=mode):
                    saved = {rel: self.read(rel) for rel in (SHARD, corpus.FORMATS_REL)}
                    try:
                        breakit()
                        code, out, err = self._list(*mode)
                        self.assertEqual(code, 1, (out, err))
                        self.assertIn(needle, err)
                        self.assertEqual(out, "")
                    finally:
                        for rel, data in saved.items():
                            self.write(rel, data)

    def test_non_json_file_in_registry_directories(self):
        for top, kind in (("manifests/yaml/profiles", "profile"), ("manifests/yaml/span-conventions", "span")):
            with self.subTest(top=top):
                self.write(top + "/ignored.txt", "null")
                self.assertRejected("%s/ignored.txt: not a %s record (expected <id>.r<N>.json)" % (top, kind))
                os.remove(self.full(top + "/ignored.txt"))

    def test_non_object_json_records(self):
        targets = (
            "manifests/yaml/profiles/extra.r1.json",
            "manifests/yaml/span-conventions/extra.r1.json",
            "recipes/yaml/extra.r1.json",
        )
        for rel in targets:
            for body in ("null", "[]", '"text"', "3"):
                with self.subTest(rel=rel, body=body):
                    self.write(rel, body + "\n")
                    self.assertRejected(rel + ": not a JSON object")
                    os.remove(self.full(rel))

    def test_non_object_upstream_lock_and_registry(self):
        for rel in ("manifests/yaml/upstreams.lock.json", corpus.FORMATS_REL):
            original = self.read(rel)
            for body in ("null", "[]"):
                with self.subTest(rel=rel, body=body):
                    self.write(rel, body + "\n")
                    self.assertRejected(rel + ": not a JSON object")
            self.write(rel, original)

    def test_overlap_within_a_format(self):
        self.edit_yaml_entry(lambda e: e.update(span_conventions="manifests/yaml/profiles"))
        self.assertRejected(
            "manifests/formats.json: yaml.profiles (manifests/yaml/profiles) overlaps "
            "yaml.span_conventions (manifests/yaml/profiles)"
        )

    def test_overlap_across_formats(self):
        with mock.patch.dict(corpus.IMPLEMENTED_FORMATS, {"testfmt": TESTFMT}):
            doc = self.registry()
            doc["formats"]["testfmt"] = {
                "status": "active",
                "dialects": ["yaml-1.2.2"],
                "cases": "manifests/yaml/cases.jsonl",
                "fixtures": "fixtures/yaml",
            }
            self.save_registry(doc)
            errs = self.errors()
            self.assertRejected(
                "manifests/formats.json: testfmt.cases (manifests/yaml/cases.jsonl) overlaps "
                "yaml.cases (manifests/yaml/cases.jsonl)",
                errs,
            )
            self.assertRejected(
                "manifests/formats.json: testfmt.fixtures (fixtures/yaml) overlaps yaml.fixtures (fixtures/yaml)", errs
            )
            self.assertEqual(corpus.load_formats(self.root, []), {})


class TestHydratedPaths(LayoutRepo):
    def test_verify_rejects_unregistered_format(self):
        rel = min(r for r, d in corpus.load_recipes(self.root, []).items() if d["execution"]["tier"] == "smoke")
        doc = json.loads(self.read(rel))
        out = os.path.join(self.outdir, "h")
        corpus.hydrate(self.root, out, "smoke", {doc["id"]})
        self.assertEqual(corpus.verify(self.root, out), [])
        path = os.path.join(out, "cases.jsonl")
        with open(path, "rb") as fh:
            lines = fh.read().split(b"\n")
        rec = corpus.load_json_strict(lines[0])
        rec["format"] = "json"
        lines[0] = corpus.canonical_json(rec).encode("utf-8")
        with open(path, "wb") as fh:
            fh.write(b"\n".join(lines))
        self.assertIn(
            "%s: format 'json' is not its recipe's registered format" % rec["id"], corpus.verify(self.root, out)
        )

    def test_generated_input_path_uses_registry_suffix(self):
        formats = {"yaml": {"generated_input_extension": ".yaml"}}
        rec = {"id": "core-truth-numbers.r0001", "format": "yaml"}
        self.assertEqual(corpus.generated_input_rel(formats, rec), "inputs/yaml/core-truth-numbers/r0001.yaml")


if __name__ == "__main__":
    unittest.main()
