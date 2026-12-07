"""Turn a Pydantic model's JSON schema into one that strict structured-output modes accept.

Strict modes (OpenAI-style, Anthropic structured outputs) need every object closed (additionalProperties: false)
with every property listed as required, and reject some keywords. Optional fields stay nullable, so the model
returns null rather than omitting them. Numeric and length bounds are dropped from the request schema only: the
response is still validated against the original Pydantic model, which enforces them."""
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator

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


def _clip_value(n: int):
    def clip(v: Any) -> Any:
        if isinstance(v, str):
            return v[:n].rstrip()
        if isinstance(v, list):
            return v[:n]
        return v
    return clip


def Clip(tp: Any, n: int) -> Any:  # noqa: N802 (reads like a type)
    """For AI drafts that a person reviews anyway: the request schema can't carry length bounds (see above), so an
    over-long string or list is cut to `n` instead of failing the whole draft. Not for answers shown as-is."""
    return Annotated[tp, BeforeValidator(_clip_value(n))]
