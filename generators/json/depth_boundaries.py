"""JSON nesting-depth boundaries (Python 3.9+ stdlib; DDR-0016).

For the recipe profile's max_depth D, this yields nested arrays and nested
objects at depths D - 1, D and D + 1. The outermost container is depth 1. Each
input is already in RFC 8785 form: no whitespace, and object members with the
one-character name "a". So when an input is accepted, its canonical output is
the input itself.

Under a profile that cites a scheme refusing a container that would exceed
max_depth, depths D - 1 and D are output, and depth D + 1 is refused with
too_deep. Every input is a JSON text, so the syntax layer is valid for all six.

Each yielded case is (local_id, category, input, syntax, canonical).
"""

import hashlib


def nested(kind, depth):
    if kind == "array":
        return "[" * depth + "]" * depth
    return '{"a":' * (depth - 1) + "{}" + "}" * (depth - 1)


def generate(parameters):
    limit = parameters["limit_max_depth"]
    if limit < 2:
        raise ValueError("depth boundaries need max_depth of at least 2")
    for kind in ("array", "object"):
        for depth in (limit - 1, limit, limit + 1):
            data = nested(kind, depth).encode("utf-8")
            if depth <= limit:
                canonical = {"output": {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}}
            else:
                canonical = {"error": {"phase": "limit", "kind": "too_deep", "limit": "max_depth"}}
            yield "%s-%d" % (kind, depth), "depth", data, {"status": "valid"}, canonical
