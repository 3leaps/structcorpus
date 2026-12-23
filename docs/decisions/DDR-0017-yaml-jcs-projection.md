---
Record: DDR-0017
Title: YAML projection to RFC 8785 canonical bytes
Status: Proposed
Date: 2026-12-22
Owner: devlead (drafting)
---

# DDR-0017 — YAML projection to RFC 8785 canonical bytes

## Context

A valid YAML mapping can have a sequence as a key. A JSON object requires
string names. A refusal to project such a mapping says nothing about its
YAML syntax. The same distinction applies to empty streams, multiple
documents, application tags and numbers outside a projection's range.

## Decision

The YAML `case/v1` envelope gains an optional `expectations.canonical`
layer. Select records by format, layer, profile and revision. Each entry
names a profile exactly once per revision and carries one of two outcomes.

- `output` records the exact RFC 8785 UTF-8 `text`, its length in `bytes`
  (1 to 4096) and lowercase `sha256`. Decode the metadata string once.
  Do not append a line ending, normalize Unicode or reserialize the text.
- `error` records the projection refusal `kind` and its corpus `phase`.
  Only `too_deep` also requires `limit: "max_depth"`. A resource kill
  never satisfies this expectation.

### Profiles

The `yaml/jcs-rfc8785-v0` collection has two revision 1 profiles.
`jcs-rfc8785-v0` requires a single YAML 1.2.2 Core document, expands
aliases, rejects duplicate keys and plain merge keys, and requires string
keys. The `jcs-rfc8785-v0-merge-apply` variant applies plain merge keys.
The two merge fixtures have identical bytes. A quoted `"<<"` key is a
string in either profile.

Both profiles restrict integers to the inclusive range −9007199254740991
through 9007199254740991, require finite binary64 floats, and exclude
Unicode noncharacters. The integer restriction is a projection policy.
An explicit empty document produces `null`. An empty stream is refused.
The projection depth limit is 64. Execution budgets are separate and
apply even to the successful depth boundary.

| Phase | Refusal kinds in this collection |
| --- | --- |
| input | `invalid_utf8` |
| syntax | `invalid_yaml` for malformed syntax or a lone surrogate escape |
| structure | `empty_stream`, `multi_document_stream`, `non_string_key`, `duplicate_key`, `merge_key_rejected`, `invalid_yaml` for an unknown alias |
| resolution | `integer_outside_ijson`, `non_finite_number`, `unsupported_tag`, `noncharacter`, `invalid_yaml` for an incompatible Core tag |
| limit | `too_deep` |

### Source and checks

The 75 static inputs and their outcomes come from the
[public vectors](https://github.com/3leaps/canondocs/tree/8c8e0d0432c3e39fea42c8475a7614f6cc0c67a6/testdata/yaml-jcs-rfc8785-v0)
at tree `9626cf337ff5d75e95812676272260823c976758`. The YAML upstream
lock records the release and license. The original [notice](../notices/canondocs.txt)
is retained. The source ID identifies the vector, including the merge option.
The invalid UTF-8 input uses a `.bin` extension here. All input bytes are
unchanged.

The 28 outputs and 47 refusal kinds are provisional. The phases are
assigned here. The tests reconstruct the source index and compare its
digest. Validation checks byte counts and digests without parsing YAML.
An independent check of canonical JSON serialization does not establish
the preceding YAML resolution step.

## Consequences

These are static conformance cases in the YAML shard. Hydration generates
recipe cases only. Readers that assume every YAML case supplies events or
a value tree must select their supported layers before adopting this revision.
A projection refusal must never be inferred from a missing value tree.
