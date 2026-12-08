"""Amazon Bedrock provider for AWS production: Claude (Converse API + tool schema) and Titan Text Embeddings V2.

Uses the AWS default credential chain (developer profile locally, ECS task role in AWS); no keys are stored in the app.
botocore applies the bounded timeout and retries. Failures raise typed errors; the worker records and retries them.
Not smoke-tested from the build environment (no AWS credentials there)."""
import json
import time

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel, ValidationError

from app.core.config import get_settings
from app.integrations.ai.base import (AIConfigError, AIOutputError, AIOutputTruncated, AITransientError, ExtractionResult, StructuredResult, GradeResult,
                                      embedding_space)
from app.integrations.ai.prompts import CV_PROMPT_VERSION, CV_SYSTEM, GRADE_SYSTEM, cv_user_message, grade_user_message
from app.integrations.ai.schemas import CvExtractionOutput, GradeOutput

CONFIG_ERRORS = {"AccessDeniedException", "ValidationException", "ResourceNotFoundException", "UnrecognizedClientException"}


def _client():
    s = get_settings()
    return boto3.client(
        "bedrock-runtime",
        region_name=s.aws_region,
        config=Config(connect_timeout=10, read_timeout=s.ai_timeout_seconds,
                      retries={"total_max_attempts": s.ai_max_retries + 1, "mode": "standard"}),
    )


def _call(fn, **kw):
    try:
        return fn(**kw)
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        cls = AIConfigError if code in CONFIG_ERRORS else AITransientError
        raise cls(f"Bedrock {code}") from None  # no provider message text: it can echo submitted content
    except BotoCoreError as exc:
        raise AITransientError(f"Bedrock call failed: {type(exc).__name__}") from None


class BedrockLLM:
    name = "bedrock"

    def __init__(self) -> None:
        self.s = get_settings()
        self.client = _client()

    def _tool_call(self, model_id: str, system: str, user_text: str, tool_name: str, schema_model: type[BaseModel]) -> tuple[BaseModel, dict]:
        started = time.monotonic()
        resp = _call(
            self.client.converse,
            modelId=model_id,
            system=[{"text": system}],
            messages=[{"role": "user", "content": [{"text": user_text}]}],
            toolConfig={
                "tools": [{"toolSpec": {"name": tool_name, "description": f"Record the {tool_name} result",
                                        "inputSchema": {"json": schema_model.model_json_schema()}}}],
                "toolChoice": {"auto": {}},
            },
            inferenceConfig={"maxTokens": self.s.ai_max_output_tokens,
                             **({"temperature": self.s.ai_temperature} if self.s.ai_temperature is not None else {})},
        )
        u = resp.get("usage", {})
        usage = {"provider": "bedrock", "model": model_id, "prompt_tokens": u.get("inputTokens"),
                 "completion_tokens": u.get("outputTokens"), "total_tokens": u.get("totalTokens"), "cost_usd": None,
                 "latency_ms": round(1000 * (time.monotonic() - started))}
        if resp.get("stopReason") == "max_tokens":
            raise AIOutputTruncated(f"Output truncated at {self.s.ai_max_output_tokens} tokens", usage)
        for block in resp["output"]["message"]["content"]:
            if "toolUse" in block and block["toolUse"]["name"] == tool_name:
                try:
                    return schema_model.model_validate(block["toolUse"]["input"]), usage
                except ValidationError as exc:
                    raise AIOutputError(f"Structured output failed validation ({exc.error_count()} error(s))", usage) from None
        raise AIOutputError(f"Model did not call {tool_name} (stopReason={resp.get('stopReason')})", usage)

    def structured(self, capability: str, system: str, user: str, tool_name: str, schema: type[BaseModel]) -> StructuredResult:
        model = self.s.resolved_model(capability)
        out, usage = self._tool_call(model, system, user, tool_name, schema)
        return StructuredResult(output=out, source="ai", model_id=model, usage=usage)

    def extract_cv(self, text: str) -> ExtractionResult | None:
        model = self.s.resolved_cv_parser_model
        out, usage = self._tool_call(model, CV_SYSTEM, cv_user_message(text), "record_cv", CvExtractionOutput)
        return ExtractionResult(output=out, source="ai", model_id=model, prompt_version=CV_PROMPT_VERSION, usage=usage)

    def grade_answer(self, question: str, rubric: list[dict], answer: str) -> GradeResult | None:
        model = self.s.resolved_grading_model
        out, usage = self._tool_call(model, GRADE_SYSTEM, grade_user_message(question, rubric, answer), "record_grade", GradeOutput)
        return GradeResult(output=out, source="ai", model_id=model, usage=usage)


class BedrockEmbedder:
    name = "bedrock"

    def __init__(self) -> None:
        s = get_settings()
        self.model = s.resolved_embedding_model
        self.dims = s.embedding_dimensions
        self.space_id = embedding_space("bedrock", self.model, self.dims)
        self.client = _client()

    def embed(self, text: str) -> list[float]:
        resp = _call(self.client.invoke_model, modelId=self.model,
                     body=json.dumps({"inputText": text[:30_000], "dimensions": self.dims, "normalize": True}))
        vec = json.loads(resp["body"].read()).get("embedding")
        if not isinstance(vec, list) or len(vec) != self.dims:
            raise AIOutputError(f"Embedding model {self.model} returned an unexpected vector")
        return vec
