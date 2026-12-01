#!/usr/bin/env bash
# Full JSON Schema validation of corpus metadata with goneat (ADR-0002).
# Each case line is checked as its own document. Negative controls under
# tests/schema-negative must fail, so a vacuous pass is impossible.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

check() { # check <schema> <data> <expect: pass|fail>
  if goneat validate data --schema-file "$root/schemas/$1" --data "$2" >"$work/out" 2>&1; then
    got=pass
  else
    got=fail
  fi
  if [ "$got" != "$3" ]; then
    echo "schema-check: $2 against $1: expected $3, got $got" >&2
    cat "$work/out" >&2
    return 1
  fi
}

# schema_for <kind> <format>: the record schema a format uses (DDR-0016 gives JSON its own).
schema_for() {
  if [ "$2" = json ]; then echo "json-$1.v1.schema.json"; else echo "$1.v1.schema.json"; fi
}

status=0
n=0
# Registry paths are fixed per format (DDR-0014); corpus.py validate rejects any
# other layout, so these globs see every registered shard and registry file.
check formats.v1.schema.json "$root/manifests/formats.json" pass || status=1
for shard in "$root"/manifests/*/cases.jsonl; do
  case_schema="$(schema_for case "$(basename "$(dirname "$shard")")")"
  while IFS= read -r line || [ -n "$line" ]; do
    [ -z "$line" ] && continue
    n=$((n + 1))
    printf '%s\n' "$line" >"$work/case-$n.json"
    check "$case_schema" "$work/case-$n.json" pass || status=1
  done <"$shard"
done
for f in "$root"/manifests/*/profiles/*.json; do
  check "$(schema_for profile "$(basename "$(dirname "$(dirname "$f")")")")" "$f" pass || status=1
done
for f in "$root"/manifests/*/span-conventions/*.json; do
  check span-convention.v1.schema.json "$f" pass || status=1
done
for f in "$root"/manifests/*/upstreams.lock.json; do
  check upstreams-lock.v1.schema.json "$f" pass || status=1
done
for f in "$root"/recipes/*/*.json; do
  check "$(schema_for recipe "$(basename "$(dirname "$f")")")" "$f" pass || status=1
done
neg=0
for f in "$root"/tests/schema-negative/*.json; do
  neg=$((neg + 1))
  check "$(basename "$f" | cut -d. -f1).v1.schema.json" "$f" fail || status=1
done
if [ "$n" -eq 0 ] || [ "$neg" -eq 0 ]; then
  echo "schema-check: nothing checked (cases=$n, negatives=$neg)" >&2
  status=1
fi
echo "schema-check: cases=$n negatives=$neg status=$status"
exit "$status"
