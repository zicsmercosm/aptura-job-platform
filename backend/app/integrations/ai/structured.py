"""Turn a Pydantic model's JSON schema into one that strict structured-output modes accept.

Strict modes (OpenAI-style, Anthropic structured outputs) need every object closed (additionalProperties: false)
with every property listed as required, and reject some keywords. Optional fields stay nullable, so the model
returns null rather than omitting them. Numeric and length bounds are dropped from the request schema only: the
response is still validated against the original Pydantic model, which enforces them."""
from typing import Any

from pydantic import BaseModel

_DROP = {"default", "title", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "minLength", "maxLength",
         "minItems", "maxItems", "pattern", "format"}


def _strict(node: Any) -> Any:
    if isinstance(node, list):
        return [_strict(n) for n in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:  # siblings of $ref are not allowed everywhere
        return {"$ref": node["$ref"]}
    out = {}
    for k, v in node.items():
        if k in _DROP:
            continue
        if k in ("properties", "$defs"):
            out[k] = {name: _strict(sub) for name, sub in v.items()}
        else:
            out[k] = _strict(v)
    if out.get("type") == "object" or "properties" in out:
        out["type"] = "object"
        out.setdefault("properties", {})
        out["required"] = list(out["properties"])
        out["additionalProperties"] = False
    return out


def strict_schema(model: type[BaseModel]) -> dict:
    return _strict(model.model_json_schema())
