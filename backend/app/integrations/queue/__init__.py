"""Queue adapter. 'db' mode: the worker claims outbox rows directly (simplest local/dev).
'sqs' mode: the outbox dispatcher publishes to SQS (ElasticMQ locally) and the worker consumes."""
import json
from dataclasses import dataclass
from functools import lru_cache

from app.core.config import get_settings


@dataclass
class QueueMessage:
    event_id: str
    topic: str
    payload: dict
    receipt: str


class SqsQueue:
    def __init__(self, queue_url: str, endpoint_url: str | None, region: str, access_key: str | None = None, secret_key: str | None = None):
        import boto3

        self.url = queue_url
        creds = {"aws_access_key_id": access_key, "aws_secret_access_key": secret_key} if access_key else {}
        self.client = boto3.client("sqs", endpoint_url=endpoint_url, region_name=region, **creds)

    def publish(self, event_id: str, topic: str, payload: dict) -> None:
        self.client.send_message(
            QueueUrl=self.url, MessageBody=json.dumps({"event_id": event_id, "topic": topic, "payload": payload})
        )

    def receive(self, max_messages: int = 10, wait_seconds: int = 5) -> list[QueueMessage]:
        resp = self.client.receive_message(
            QueueUrl=self.url, MaxNumberOfMessages=max_messages, WaitTimeSeconds=wait_seconds, VisibilityTimeout=120
        )
        out = []
        for m in resp.get("Messages", []):
            body = json.loads(m["Body"])
            out.append(QueueMessage(body["event_id"], body["topic"], body["payload"], m["ReceiptHandle"]))
        return out

    def ack(self, message: QueueMessage) -> None:
        self.client.delete_message(QueueUrl=self.url, ReceiptHandle=message.receipt)


@lru_cache
def get_queue() -> SqsQueue:
    s = get_settings()
    if not s.sqs_queue_url:
        raise RuntimeError("SQS_QUEUE_URL is required when QUEUE_BACKEND=sqs")
    return SqsQueue(s.sqs_queue_url, s.sqs_endpoint_url, s.aws_region, s.sqs_access_key_id, s.sqs_secret_access_key)
