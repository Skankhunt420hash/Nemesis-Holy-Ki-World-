"""Helpers for structured model output."""

from __future__ import annotations

import copy
import json
import re
from typing import Any

from pydantic import BaseModel

_THINK = re.compile(r"<think>.*?(</think>|$)", re.DOTALL | re.IGNORECASE)


def strip_private_reasoning(text: str) -> str:
    """Remove model 'thinking' blocks. Private chain-of-thought is never stored."""
    return _THINK.sub("", text).strip()


def extract_json(text: str) -> Any:
    cleaned = strip_private_reasoning(text)
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned.strip())
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start != -1 and end > start:
            return json.loads(cleaned[start : end + 1])
        raise


# Constraints that grammar-based engines (llama.cpp GBNF) expand into huge or
# unparsable grammars. They are dropped from the schema *sent to the model*
# only; responses are still validated against the full Pydantic model.
_RELAXED_KEYWORDS = {"maxLength", "pattern"}


def inline_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema with $defs inlined (many local grammar engines need this)."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                name = node["$ref"].split("/")[-1]
                return resolve(copy.deepcopy(defs[name]))
            return {k: resolve(v) for k, v in node.items()
                    # "title"/"maxLength" as *keywords* (scalar values), never properties named so
                    if not ((k == "title" and isinstance(v, str)) or (k in _RELAXED_KEYWORDS and not isinstance(v, dict)))}
        if isinstance(node, list):
            return [resolve(v) for v in node]
        return node

    return resolve(schema)
