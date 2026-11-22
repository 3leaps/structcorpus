---
Record: DDR-0015
Title: Profile revisions for yamlprims specification 1.6
Status: Proposed
Date: 2026-11-22
Owner: devlead (drafting); acceptance by the maintainer
---

# DDR-0015: Profile revisions for yamlprims specification 1.6

## Context

The yamlprims specification moved from revision 1.5 (`spec-v1.5`) to revision
1.6 (`spec-v1.6`), recording four errata items in section 16:

- **1.6/E-1.** Bounded byte-slice, reader, and writer entrypoints in Rust and
  Go, TypeScript `parse`/`stringify` aliases, and Python single-pass
  `safe_load`/`safe_dump`. Reader entrypoints load the same complete input as
  the byte and string entrypoints, under the same options.
- **1.6/E-2.** The YAML 1.1 to YAML 1.2.2 Core migration lint (`lint_yaml11*`
  and host equivalents), its `LintCode` set, `Limits::max_warnings`, and the
  `yamlprims-lint/1` JSON wire format.
- **1.6/E-3.** The frozen `yamlprims-cli` command-line contract.
- **1.6/E-4.** Milestone and cross-reference alignment.

The retained source-loader policy fields (`duplicate_keys`, `merge_keys`,
`integer_range`, `documents`, `unknown_tags`, and `flow_indentation`), wire
grammar version 1 (`yamlprims-value/1`), and the section 6 subtree-weight
formula are unchanged from revision 1.5.

## Decision

1. **Earlier profiles stay byte-for-byte.** Every profile that cites
   `spec-v1.5` or an earlier tag keeps its citation, limits, and recipes.
2. **Revision 6 policy profiles cite `spec-v1.6`** by tag, commit, and the
   sha256 of `docs/spec/yamlprims-spec.md`:
   - `yamlprims-core` r6, `yamlprims-core-merge-apply` r6, and
     `yamlprims-core-merge-as-key` r6 model single-document entrypoints;
   - `yamlprims-core-stream` r6 models multi-document entrypoints.

   Their retained source-loader policy fields match the revision 5 profile of
   the same id. They carry no cases in this record.
3. **Reader and writer entrypoints, the migration lint, and the command-line
   contract stay outside the corpus** (ADR-0001). Reader entrypoints add no
   source-loader behavior beyond the profiles above. Lint diagnostics and CLI
   output are implementation output surfaces, not engine-neutral expectations.

## Consequences

- Consumers pinning specification 1.6 have revision 6 policy profiles citing the
  exact `spec-v1.6` tag, commit, and specification digest.
- Historical pins and revision 1 through 5 profiles and recipes keep their
  bytes and digests unchanged.
- `docs/coverage.md` records the revision 6 policy profiles.
