"""No-cloud provider for local demos and tests. Every output is labelled source='fixture'.

- Known synthetic CVs (seed/fixtures/cv/*.json, keyed by normalised-text hash) get a hand-checked extraction.
- Unknown CVs return None: the pipeline falls back to deterministic keyword matching, never fabricated analysis.
- Written answers return None: a human grades them.
- Embeddings are a deterministic lexical hash in their own model namespace (never mixed with Titan vectors)."""
import hashlib
import json
import math
import re
from pathlib import Path

from app.integrations.ai.base import ExtractionResult, GradeResult
from app.integrations.ai.schemas import CvExtractionOutput

FIXTURE_DIR = Path(__file__).resolve().parents[3] / "seed" / "fixtures" / "cv"
DIM = 1024
_TOKEN = re.compile(r"[a-z][a-z0-9+#.\-]{1,}")
_STOP = set("the and for with from that this have has are was were you your our their into over under using used use of to in on at by an as or a is be it".split())


def text_key(text: str) -> str:
    return hashlib.sha256(" ".join(text.lower().split()).encode()).hexdigest()


class FixtureLLM:
    name = "fixture"

    def extract_cv(self, text: str) -> ExtractionResult | None:
        path = FIXTURE_DIR / f"{text_key(text)}.json"
        if not path.exists():
            return None
        data = json.loads(path.read_text())
        return ExtractionResult(
            output=CvExtractionOutput.model_validate(data),
            source="fixture",
            model_id="fixture",
            prompt_version="fixture",
        )

    def grade_answer(self, question: str, rubric: list[dict], answer: str) -> GradeResult | None:
        return None

    def structured(self, capability: str, system: str, user: str, tool_name: str, schema) -> None:
        return None  # no model: each feature uses its own labelled deterministic path


class FixtureEmbedder:
    name = "fixture"
    space_id = "fixture-lexical-v1"  # its own space: never compared with Titan or any other model's vectors

    def embed(self, text: str) -> list[float]:
        vec = [0.0] * DIM
        for tok in _TOKEN.findall(text.lower()):
            if tok in _STOP:
                continue
            h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
            vec[h % DIM] += 1.0 if (h >> 12) % 2 else -1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]
