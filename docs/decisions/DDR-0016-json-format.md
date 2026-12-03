---
Record: DDR-0016
Title: JSON format: syntax and canonical-output expectations
Status: Proposed
Date: 2026-12-01
Owner: devlead (drafting); acceptance by the maintainer
---

# DDR-0016: JSON format: syntax and canonical-output expectations

## Context

ADR-0001 reserved a `json` namespace for when a consumer exists. Consumers
now exist:

- RFC 8785 canonicalization libraries, which need shared acceptance, refusal
  and canonical-output cases across their language bindings;
- comparison harnesses that run those libraries in several runtimes.

DDR-0014 requires a new format to bring its own schemas, tool support and
decision record before its registry entry is accepted. YAML's records
(DDR-0002, DDR-0003) do not fit JSON. JSON has no event stream, and the
outcome these consumers check is the canonical byte string or a refusal.

## Decision

1. **Format and dialect.** The format id is `json` and its one dialect is
   `json-rfc8259`: JSON text as defined by RFC 8259 for exchange between
   systems (UTF-8, §8.1). Its registry entry declares `cases`, `profiles`,
   `fixtures`, `recipes` and `generators`, with generated input extension
   `.json`. It declares no span conventions and no upstream lock.

2. **Records.** JSON uses its own record kinds:
   - `json-case/v1` (`schemas/json-case.v1.schema.json`);
   - `json-profile/v1` (`schemas/json-profile.v1.schema.json`);
   - `json-recipe/v1` (`schemas/json-recipe.v1.schema.json`).

   The case and recipe envelopes are DDR-0003's and DDR-0004's: identity,
   revision, classifiers, provenance, input, execution and review keep their
   meaning and checks. Only the expectation layers and the profile contents
   differ. A reader that knows only YAML records refuses these by
   `schema_version`, so it cannot misread them.

3. **Two expectation layers.** A case carries at least one of them. A JSON
   value-tree layer is deferred until a consumer needs one.

   - **`syntax` (format-level, bound to no profile).** Whether the input is a
     JSON text under the `json-rfc8259` dialect: `{"status": "valid"}`, or
     `{"status": "invalid", "phase": "input" | "syntax"}`.
     - **`input`:** the bytes are not well-formed UTF-8.
     - **`syntax`:** the bytes are well-formed UTF-8 but outside the grammar.
       A leading byte-order mark is `syntax`-invalid. §8.1 lets a parser
       ignore it, so a parser that accepts one is not thereby defective.
     - **Grammar-valid:**
       - an escaped unpaired surrogate (`"\ud800"`) is grammar-valid, and is
         distinct from malformed UTF-8 bytes;
       - duplicate member names are grammar-valid;
       - number tokens of any size are grammar-valid.

       RFC 8259 leaves their interpretation open (§§4, 6, 8.2), so any
       refusal of them belongs to a profile.

   - **`canonical` (profile-bound).** A list of entries, each naming a
     profile and its revision, with exactly one of:
     - `output: {sha256, bytes, text?}`: the RFC 8785 serialization;
     - `error: {phase, kind, limit?}`: a refusal.

     Rules:
     - `sha256` and `bytes` describe the exact output bytes: UTF-8, no
       byte-order mark, no trailing newline.
     - **Inline `text`** is optional for outputs of at most 4096 bytes. When
       present, it must encode as UTF-8 to exactly those bytes, with the
       recorded length and digest, with no added newline and no
       normalization. Larger outputs, and every generated output, record the
       digest and length only.
     - **Consistency:** an entry with `output` requires the `syntax` layer to
       be `valid` when that layer is present. A `syntax`-invalid case has
       only `error` entries. (A profile that ignores a leading byte-order mark
       would break this rule. None does in this revision, so the rule
       holds.)

4. **Error vocabulary.** The phases are `input`, `syntax`, `value`,
   `structure` and `limit`:
   - `value` covers constraints on decoded scalars (string content and number
     range). It is not a value-tree oracle.
   - Duplicate decoded names are `structure`.
   - Resource refusals are `limit`.
   - Malformed byte encoding is `input`.

   Each `kind` belongs to exactly one phase. Kinds are a closed list owned
   by this corpus:

   | Kind | Phase | Meaning |
   | --- | --- | --- |
   | `invalid_utf8` | `input` | the input is not well-formed UTF-8 |
   | `invalid_json` | `syntax` | the input is not a JSON text, or the profile refuses a construct the grammar allows only by exception (a byte-order mark) |
   | `lone_surrogate` | `value` | an escaped surrogate that is not part of a high-then-low escaped pair |
   | `noncharacter` | `value` | a string contains a Unicode noncharacter, raw or escaped (RFC 7493 §2.1) |
   | `integer_outside_binary64` | `value` | an integer token whose exact value is not a binary64 value |
   | `non_finite_number` | `value` | a number token whose value rounds to infinity |
   | `duplicate_member` | `structure` | a member name repeats an earlier name in the same object, after unescaping |
   | `too_deep` | `limit` | nesting exceeds `max_depth` |
   | `too_large` | `limit` | input bytes, one object's members, or one string's decoded bytes exceed `max_bytes`, `max_object_members` or `max_string_bytes` |

   A `limit`-phase error names the exceeded limit:
   - `too_deep` always names `max_depth`;
   - `too_large` names one of the other three.

   The profile must declare that limit. Adding a kind or phase is a schema
   change.

5. **Profiles.** A `json-profile/v1` record has:
   - `id`, `revision`, `dialect`;
   - `cites`: published normative specifications only, each with an
     immutable revision;
   - `policy`;
   - optional `limits`.

   **Policy.** `policy` states, for each interoperability choice, whether
   the profile refuses it or leaves it `unspecified`:
   - `byte_order_mark`
   - `duplicate_names`
   - `unpaired_surrogates`
   - `noncharacters`
   - `integer_precision`
   - `number_magnitude`

   Separately, `detection_order` is either `cited` or `unspecified`. Under a
   profile that leaves a choice `unspecified`, no case may expect the refusal
   kind that choice governs. A case whose outcome depends on which of
   several defects is reported needs a profile with `detection_order: cited`.
   RFC-only profiles therefore carry only outcomes the RFCs determine.

   **Limits.** Limits live only in profiles. The profile revision is the
   complete settings identity for an independent runner, so there are no
   per-case overrides. The four limits are:

   | Limit | Units |
   | --- | --- |
   | `max_bytes` | input length in bytes |
   | `max_depth` | array and object nesting; the outermost container is depth 1 and a top-level scalar is depth 0 |
   | `max_object_members` | members in any one object |
   | `max_string_bytes` | decoded UTF-8 bytes of any one string, member names included |

   A profile with `limits` names all four. Each is an integer from 0 to
   2^53 − 1. Zero is admissible, and means none of that thing is allowed;
   for example, `max_object_members` 0 still admits `{}`. Which inputs a
   limit refuses, and in what order, is defined by the citation.

   **An adapter's scheme as a citation.** A profile may cite an adapter's
   own public scheme document for its limits, defaults and detection order.
   The citation must name an immutable revision: a signed release tag plus
   the document's git object id. A threshold that the scheme mandates, and
   the RFCs do not independently determine, belongs to that profile only.
   RFC 7493 §2.2's guidance on integer precision is guidance, not a refusal
   rule.

6. **Initial profiles.**

   | Profile | Cites | Policy | Limits |
   | --- | --- | --- | --- |
   | `ijson-jcs` r1 | RFC 8259, RFC 7493, RFC 8785 | refuses duplicate names, unpaired surrogates and noncharacters (RFC 7493 §§2.1, 2.3), and numbers that round to infinity (RFC 8785 §§3.1, 3.2.2.3); byte-order mark, integer precision and detection order `unspecified` | none |
   | `canonprims-jcs` r1 | the above, plus the canonprims `jcs/rfc8785` scheme at `v0.1.5` | every choice refused; detection order cited | the scheme's defaults: 16 MiB, 128, 1,048,576, 16 MiB |
   | `canonprims-jcs-bytes2`, `-bytes4`, `-depth0`, `-depth1`, `-members0`, `-members2`, `-string3` r1 | as `canonprims-jcs` | as `canonprims-jcs` | the defaults, with the one named limit set to 2, 4, 0, 1, 0, 2 or 3 |

   The seven small-limit profiles exist for boundary cases. Cases reuse
   them, and are never given limits of their own.

7. **Recipes.** A `json-recipe/v1` recipe binds one profile. Its generator
   yields `(local_id, category, input, syntax, canonical)`:
   - `syntax` is a `syntax` layer or `None`;
   - `canonical` is one output or error object, bound to the recipe's
     profile, or `None`;
   - at least one of the two is given.

   Generated outputs record no inline text. Everything else is DDR-0004:
   caps, digest, hydration and verification.

## Consequences

- **The aggregate now mixes formats.** `manifests/cases.jsonl` holds JSON
  case records ahead of YAML ones (sorted format order), and hydration
  writes JSON inputs under `inputs/json/`. A reader that assumed every
  record is YAML must select records by `format`. Readers that already do
  so are unaffected. Earlier pins are unchanged.
- **Machine-checked vs reviewed.**
  - The tool checks: structure, references, hashes, inline-text byte
    identity, kind and phase pairing, limit names, policy coverage and the
    consistency between layers.
  - Reviewers check: whether a given input is JSON, and what its canonical
    output is. Expectations are reviewed against the cited source, never
    against an engine's output (ADR-0001).
- **Future work.** Further JSON profiles, a value-tree layer, location
  expectations and imported upstream suites each need their own decision.
