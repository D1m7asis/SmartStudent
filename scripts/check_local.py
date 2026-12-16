"""Measure a local structured answer and search; never uses OpenRouter."""

import asyncio
import json
import time
from pathlib import Path

from smartstudent.config import Settings
from smartstudent.llm import Models
from smartstudent.schemas import Analysis, Answer


async def main():
    models = Models(Settings())
    results = {}
    try:
        start = time.perf_counter()
        analysis = await models.local(
            "Определи, требуется ли содержательный ответ на последнюю реплику.",
            {"new": "Чем первичный ключ отличается от внешнего?"},
            Analysis,
            200,
        )
        results["analysis_seconds"] = round(time.perf_counter() - start, 3)
        results["question_detected"] = analysis.kind == "question"
        start = time.perf_counter()
        answer = await models.local(
            "Дай краткий ответ с source_ids только из переданного контекста.",
            {
                "question": "Чем первичный ключ отличается от внешнего?",
                "sources": [
                    {
                        "id": "test-material",
                        "text": "Первичный ключ однозначно идентифицирует запись таблицы. Внешний ключ ссылается на ключ другой или той же таблицы и обеспечивает ссылочную целостность.",
                    }
                ],
            },
            Answer,
            500,
        )
        results["answer_seconds"] = round(time.perf_counter() - start, 3)
        results["valid_source"] = answer.source_ids == ["test-material"]
        results["answer"] = answer.model_dump()
    finally:
        await models.close()
    await asyncio.to_thread(
        Path("runtime/local-report.json").write_text,
        json.dumps(results, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps({k: v for k, v in results.items() if k != "answer"}, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
