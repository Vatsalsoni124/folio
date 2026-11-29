"""Run native document parsing with a separate process and a strict time budget."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path


def queue_cipher():
    from cryptography.fernet import Fernet

    key = os.environ.get("FOLIO_QUEUE_KEY", "")
    if not key:
        raise ValueError("The private parsing queue is not configured.")
    return Fernet(key.encode("ascii"))


def queued_document(payload: str, filename: str) -> str:
    cipher = queue_cipher()
    data = cipher.decrypt(payload.encode("ascii"), ttl=120)
    try:
        result = parse_isolated(data, filename)
    except ValueError as exc:
        result = {"error": str(exc)}
    return cipher.encrypt(json.dumps(result).encode("utf-8")).decode("ascii")


def parse_document(data: bytes, filename: str) -> dict:
    if os.environ.get("FOLIO_PARSE_QUEUE") != "1":
        return parse_isolated(data, filename)
    if len(data) > 8 * 1024 * 1024:
        raise ValueError("Choose a document under 8 MB.")
    from cryptography.fernet import InvalidToken
    from redis import Redis
    from redis.exceptions import RedisError
    from rq import Queue, Retry
    from rq.results import Result
    from rq.serializers import JSONSerializer

    url = os.environ.get("REDIS_URL")
    if not url:
        raise ValueError("The private parsing queue is not configured.")
    cipher = queue_cipher()
    suffix = filename.rsplit(".", 1)[-1].lower()
    try:
        with Redis.from_url(url, socket_connect_timeout=3) as redis:
            queue = Queue("folio-documents", connection=redis, serializer=JSONSerializer)
            job = queue.enqueue(
                queued_document, cipher.encrypt(data).decode("ascii"), f"document.{suffix}",
                retry=Retry(max=1), job_timeout=58, ttl=65, result_ttl=30, failure_ttl=60,
                description="Folio encrypted document parse",
            )
            deadline = time.monotonic() + 60
            result = job.latest_result()
            while (not result or result.type == Result.Type.RETRIED) and time.monotonic() < deadline:
                time.sleep(.2)
                result = job.latest_result()
            if not result or result.type != Result.Type.SUCCESSFUL:
                raise ValueError("The parsing worker is busy or unavailable. Try again shortly.")
            response = json.loads(cipher.decrypt(result.return_value.encode("ascii"), ttl=45))
            try:
                job.delete()
            except RedisError:
                pass  # The encrypted job already has a short result TTL.
    except (RedisError, InvalidToken) as exc:
        raise ValueError("The parsing worker is temporarily unavailable.") from exc
    if "error" in response:
        raise ValueError(response["error"])
    return response


def parse_isolated(data: bytes, filename: str) -> dict:
    if len(data) > 8 * 1024 * 1024:
        raise ValueError("Choose a document under 8 MB.")
    tool = Path(__file__).resolve()
    env = {key: os.environ[key] for key in (
        "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "TESSDATA_PREFIX",
        "TESSERACT_CMD", "FOLIO_TESSERACT_CMD", "FOLIO_OCR_LANG",
    ) if key in os.environ}
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        result = subprocess.run([sys.executable, "-m", "folio.parser", filename], input=data, capture_output=True,
                                cwd=tool.parent.parent, timeout=55, env=env, check=False)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Document extraction timed out. Try a smaller or text-based file.") from exc
    if result.returncode or not result.stdout:
        raise ValueError("The document could not be extracted safely.")
    parsed = json.loads(result.stdout.decode("utf-8"))
    if "error" in parsed:
        raise ValueError(parsed["error"])
    return parsed


if __name__ == "__main__":
    if sys.platform == "linux":
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (42, 45))
        resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
        resource.setrlimit(resource.RLIMIT_FSIZE, (32 * 1024**2, 32 * 1024**2))
    from .engine import parse_document

    try:
        print(json.dumps(parse_document(sys.stdin.buffer.read(8 * 1024 * 1024 + 1), sys.argv[1])))
    except ValueError as exc:
        print(json.dumps({"error": str(exc)}))
