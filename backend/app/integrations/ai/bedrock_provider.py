"""Amazon Bedrock provider: Claude Haiku (Converse API + tool schema) and Titan Text Embeddings V2.

Uses the AWS default credential chain (developer profile locally, ECS task role in AWS).
No keys are stored in the app. Failures raise; the worker records them as retryable failures."""
import json

import boto3
from botocore.config import Config

from app.core.config import get_settings
from app.integrations.ai.base import ExtractionResult, GradeResult
from app.integrations.ai.prompts import CV_PROMPT_VERSION, CV_SYSTEM, GRADE_SYSTEM
from app.integrations.ai.schemas import CvExtractionOutput, GradeOutput

MAX_CV_CHARS = 60_000


class AIOutputError(RuntimeError):
    pass


class BedrockProvider:
    name = "bedrock"

    def __init__(self) -> None:
        s = get_settings()
        self.s = s
        self.embedding_model_id = s.embedding_model
        self.client = boto3.client(
            "bedrock-runtime",
            region_name=s.aws_region,
            config=Config(read_timeout=s.ai_timeout_seconds, retries={"max_attempts": s.ai_max_retries, "mode": "standard"}),
        )

    def _tool_call(self, model_id: str, system: str, user_text: str, tool_name: str, schema: dict) -> tuple[dict, dict]:
        resp = self.client.converse(
            modelId=model_id,
            system=[{"text": system}],
            messages=[{"role": "user", "content": [{"text": user_text}]}],
            toolConfig={
                "tools": [{"toolSpec": {"name": tool_name, "description": f"Record the {tool_name} result", "inputSchema": {"json": schema}}}],
                "toolChoice": {"auto": {}},
            },
            inferenceConfig={"maxTokens": 4096},
        )
        for block in resp["output"]["message"]["content"]:
            if "toolUse" in block and block["toolUse"]["name"] == tool_name:
                return block["toolUse"]["input"], resp.get("usage", {})
        raise AIOutputError(f"Model did not call {tool_name} (stopReason={resp.get('stopReason')})")

    def extract_cv(self, text: str) -> ExtractionResult | None:
        user = f"<cv_document>\n{text[:MAX_CV_CHARS]}\n</cv_document>\nExtract the profile and analysis."
        data, usage = self._tool_call(
            self.s.cv_parser_model, CV_SYSTEM, user, "record_cv", CvExtractionOutput.model_json_schema()
        )
        return ExtractionResult(
            output=CvExtractionOutput.model_validate(data),
            source="ai",
            model_id=self.s.cv_parser_model,
            prompt_version=CV_PROMPT_VERSION,
            usage=usage,
        )

    def grade_answer(self, question: str, rubric: list[dict], answer: str) -> GradeResult | None:
        rubric_text = "\n".join(f"- {r['criterion']}: {r.get('guidance', '')}" for r in rubric)
        user = f"Question:\n{question}\n\nRubric criteria:\n{rubric_text}\n\n<answer>\n{answer[:20_000]}\n</answer>"
        data, usage = self._tool_call(
            self.s.grading_model, GRADE_SYSTEM, user, "record_grade", GradeOutput.model_json_schema()
        )
        return GradeResult(output=GradeOutput.model_validate(data), source="ai", model_id=self.s.grading_model, usage=usage)

    def embed(self, text: str) -> list[float]:
        resp = self.client.invoke_model(
            modelId=self.s.embedding_model,
            body=json.dumps({"inputText": text[:30_000], "dimensions": self.s.embedding_dimensions, "normalize": True}),
        )
        return json.loads(resp["body"].read())["embedding"]
