"""Warm up local inference before exposing the application to the phone."""

import time

import httpx
from smartstudent.config import Settings
from smartstudent.llm import Models
from smartstudent.schemas import Analysis

settings = Settings()
deadline = time.monotonic() + 120
with httpx.Client(timeout=120, trust_env=False) as client:
    while True:
        try:
            response = client.get(settings.local_llm_url.removesuffix("/v1") + "/health", timeout=3)
            response.raise_for_status()
            break
        except httpx.HTTPError:
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    "Local model failed to start; inspect runtime/llama.err.log"
                ) from None
            time.sleep(1)
    result = client.post(
        settings.local_llm_url + "/chat/completions",
        json={
            "model": settings.local_model,
            "messages": Models.messages("Определи тип фразы", {"new": "Что такое ключ?"}, Analysis),
            "max_tokens": 150,
            "response_format": {"type": "json_object", "schema": Analysis.model_json_schema()},
        },
    )
    result.raise_for_status()
print("Local inference warmed up")
