# Changelog

## [Unreleased]

- 75 YAML conformance cases for projection to RFC 8785 canonical JSON. The optional `canonical` layer records 28 byte-exact outputs and 47 typed refusals. These cases have no `events` or `value` layer (DDR-0017).
- 40 JSON cases for I-JSON value and structure refusals: unpaired surrogates, noncharacters, integers outside binary64, numbers that round to infinity, and duplicate names. Each has its `syntax` layer and `canonical` refusals under `canonprims-jcs` and, where the RFCs alone fix the outcome, `ijson-jcs`. Integer precision cases and cases with more than one defect are bound to `canonprims-jcs` only.
- 56 JSON cases for malformed UTF-8 input and for grammar errors in whitespace, literals, numbers, strings, arrays and objects, each with its `syntax` layer and `canonical` refusals under `canonprims-jcs` and, where the RFCs alone fix the outcome, `ijson-jcs`. Cases with more than one defect cite the scheme's order of detection and are bound to `canonprims-jcs` profiles only.
- `make release-prepare-tag-message` drafts a new tag message from the release's dated `CHANGELOG.md` section, copied as written after the changelog passes its release guard. The draft carries a review-marker line that tagging refuses until it is deleted.
- The tag-ruleset inspection script used by the tag targets refuses a generic `RELEASE_TAG` and requires its tag argument to equal `STRUCTCORPUS_RELEASE_TAG`, like the other release scripts.
- Profiles for specification 1.6: `yamlprims-core` r6 and the stream, merge-apply, and merge-as-key variants under `manifests/yaml/profiles/` cite `spec-v1.6` and keep the revision 5 policy fields (DDR-0015).
- `scripts/release-guard-tag-version.sh` checks the release tag input before it runs any git command, so a generic `RELEASE_TAG` is refused even outside a repository.
- `scripts/release-ci-verify-tag.sh`, which takes the tag from the push event, refuses a generic `RELEASE_TAG` before it loads any other release code.
- JSON format (DDR-0016): `manifests/formats.json` registers `json` with dialect `json-rfc8259`. JSON cases carry a format-level `syntax` layer and profile-bound `canonical` expectations, each an RFC 8785 output (digest, length, and inline text up to 4096 bytes) or a refusal with a phase, kind, and limit. New record kinds `json-case/v1`, `json-profile/v1`, and `json-recipe/v1` have their own schemas. Profiles `ijson-jcs` r1 (RFCs only) and `canonprims-jcs` r1 with seven small-limit variants, 9 example cases, and a nesting-depth recipe ship with the format. `manifests/cases.jsonl` now holds JSON records ahead of YAML ones, so readers select records by `format`.

## [0.1.0] - 2026-11-23

First signed release.

- YAML 1.2.2 corpus: 103 static cases in `manifests/yaml/cases.jsonl` with byte-exact inputs under `fixtures/yaml/`, and 33 pinned recipes under `recipes/yaml/` that generate the rest. `tools/corpus.py list` counts 61,366 cases through the conformance tier and 61,399 through the stress tier.
- Profiles under `manifests/yaml/profiles/` through specification 1.5, with format-level event expectations kept apart from profile-level value, budget, and limit expectations.
- `tools/corpus.py` validates the repository, aggregates the per-format case shards, hydrates tiers outside the checkout with digest verification, verifies hydrated output, lists tier contents, and prints canonical JSON. It needs only the Python 3.9+ standard library.
- Per-format layout: `manifests/formats.json` declares each format's registries; YAML registries live under `manifests/yaml/`.
- Releases are signed annotated tags verified against the public key committed in the tagged commit. See `docs/security/README.md`.

[Unreleased]: https://github.com/3leaps/structcorpus/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/3leaps/structcorpus/releases/tag/v0.1.0
