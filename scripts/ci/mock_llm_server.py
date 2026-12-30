#!/usr/bin/env python3
"""Minimal OpenAI-compatible mock server used only for CI screenshots.

Runs as a sidecar sharing the API container's network namespace so the API can
reach it at http://localhost:8080/v1 (loopback HTTP is allowed by the provider
URL policy). Implements /v1/embeddings and streaming/non-streaming
/v1/chat/completions with deterministic 4-dimensional embeddings.
"""

from __future__ import annotations

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ANSWER_CHUNKS = [
    "Aspirin ",
    "irreversibly acetylates cyclooxygenase (COX) enzymes ",
    "and reduces prostaglandin synthesis [1].",
]
EMBEDDING_DIMENSION = 4


class Handler(BaseHTTPRequestHandler):
    server_version = "FoxMockLLM/1.0"

    def log_message(self, format: str, *args) -> None:  # noqa: A002 - quiet logs
        return

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path in {"/health", "/v1/health"}:
            self._send_json(200, {"status": "ok"})
        else:
            self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._send_json(400, {"error": "invalid json"})
            return

        if self.path.endswith("/embeddings"):
            raw_inputs = payload.get("input")
            inputs = [raw_inputs] if isinstance(raw_inputs, str) else list(raw_inputs or [])
            data = [
                {
                    "object": "embedding",
                    "index": index,
                    "embedding": [1.0, 0.1 * index, 0.05, 0.0][:EMBEDDING_DIMENSION],
                }
                for index, _ in enumerate(inputs)
            ]
            self._send_json(
                200,
                {
                    "object": "list",
                    "data": data,
                    "model": payload.get("model", "mock-model"),
                    "usage": {"prompt_tokens": len(inputs), "total_tokens": len(inputs)},
                },
            )
            return

        if self.path.endswith("/chat/completions"):
            model = payload.get("model", "mock-model")
            if payload.get("stream"):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                for chunk in ANSWER_CHUNKS:
                    frame = {
                        "id": "chatcmpl-mock",
                        "object": "chat.completion.chunk",
                        "created": int(time.time()),
                        "model": model,
                        "choices": [
                            {"index": 0, "delta": {"content": chunk}, "finish_reason": None}
                        ],
                    }
                    self.wfile.write(f"data: {json.dumps(frame)}\n\n".encode("utf-8"))
                    self.wfile.flush()
                    time.sleep(0.05)
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
                return
            self._send_json(
                200,
                {
                    "id": "chatcmpl-mock",
                    "object": "chat.completion",
                    "created": int(time.time()),
                    "model": model,
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "".join(ANSWER_CHUNKS)},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 12, "total_tokens": 22},
                },
            )
            return

        self._send_json(404, {"error": "not found"})


if __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", 8080), Handler)
    print("Mock OpenAI-compatible server listening on :8080", flush=True)
    server.serve_forever()
