"""RFC 8785 (JSON Canonicalization Scheme) serializer.

Two parties must agree byte-for-byte on what was signed. Ordinary json.dumps does
not guarantee that: key order and whitespace are free variables. JCS pins them.

Rules implemented here:
  - object keys sorted by UTF-16 code unit
  - no insignificant whitespace
  - minimal string escaping
  - integers serialized exactly; floats via ECMAScript-style shortest round-trip

Known limit: Python's repr() for floats matches ECMAScript's Number::toString for
ordinary magnitudes but diverges on extreme exponents (e.g. 1e+21). Sentinel's
records carry integers only, so this never fires in the demo. Flagged, not hidden.
"""

import math

_ESCAPES = {
    '"': '\\"',
    "\\": "\\\\",
    "\b": "\\b",
    "\f": "\\f",
    "\n": "\\n",
    "\r": "\\r",
    "\t": "\\t",
}

_MAX_SAFE_INT = 2**53 - 1


def _string(value: str) -> str:
    out = ['"']
    for ch in value:
        escape = _ESCAPES.get(ch)
        if escape is not None:
            out.append(escape)
        elif ord(ch) < 0x20:
            out.append("\\u%04x" % ord(ch))
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def _number(value) -> str:
    if isinstance(value, int):
        if abs(value) > _MAX_SAFE_INT:
            raise ValueError(f"integer {value} outside IEEE-754 safe range; cannot canonicalize")
        return str(value)
    if math.isnan(value) or math.isinf(value):
        raise ValueError("NaN and Infinity have no JSON representation")
    if value == int(value) and abs(value) <= _MAX_SAFE_INT:
        return str(int(value))
    return repr(value)


def _sort_key(key: str) -> bytes:
    # JCS orders keys by UTF-16 code unit, not by Unicode code point.
    return key.encode("utf-16-be")


def canonicalize(value) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, str):
        return _string(value)
    if isinstance(value, (int, float)):
        return _number(value)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(canonicalize(item) for item in value) + "]"
    if isinstance(value, dict):
        parts = []
        for key in sorted(value.keys(), key=_sort_key):
            if not isinstance(key, str):
                raise TypeError("JSON object keys must be strings")
            parts.append(_string(key) + ":" + canonicalize(value[key]))
        return "{" + ",".join(parts) + "}"
    raise TypeError(f"cannot canonicalize {type(value).__name__}")


def canonical_bytes(value) -> bytes:
    return canonicalize(value).encode("utf-8")
