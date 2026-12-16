"""Run real local inference on the authored scenario set, with a held-out split."""

import asyncio
import json
import time
from pathlib import Path

import numpy as np
from smartstudent.config import Settings
from smartstudent.llm import Models
from smartstudent.schemas import Analysis

TASK = "Определи тип последних фраз. question — содержательный вопрос, требующий ответа. organizational — перекличка/расписание. rhetorical — риторический вопрос. answered=true, если говорящий уже сам дал ответ. Сохрани текущую тему, если она не изменилась."


async def main():
    fixture = json.loads(
        await asyncio.to_thread(Path("eval/questions.json").read_text, encoding="utf-8")
    )
    models = Models(Settings())
    results = []
    try:
        for kind in ("questions", "negatives"):
            for index, text in enumerate(fixture[kind]):
                started = time.monotonic()
                try:
                    result = await models.local(
                        TASK, {"topic": "", "summary": "", "recent": [], "new": text}, Analysis, 250
                    )
                    prediction = result.kind == "question" and not result.answered
                    error = None
                except Exception as exc:
                    prediction, error = False, type(exc).__name__
                results.append(
                    {
                        "group": kind,
                        "index": index,
                        "split": "dev" if index < 10 else "holdout",
                        "expected": kind == "questions",
                        "predicted": prediction,
                        "error": error,
                        "seconds": round(time.monotonic() - started, 3),
                    }
                )
    finally:
        await models.close()
    metrics = {}
    for split in ("dev", "holdout"):
        rows = [r for r in results if r["split"] == split]
        tp = sum(r["expected"] and r["predicted"] for r in rows)
        fp = sum(not r["expected"] and r["predicted"] for r in rows)
        fn = sum(r["expected"] and not r["predicted"] for r in rows)
        metrics[split] = {
            "count": len(rows),
            "precision": tp / max(1, tp + fp),
            "recall": tp / max(1, tp + fn),
            "errors": sum(r["error"] is not None for r in rows),
            "median_seconds": float(np.median([r["seconds"] for r in rows])),
            "p95_seconds": float(np.percentile([r["seconds"] for r in rows], 95)),
        }
    report = {"provenance": fixture["provenance"], "metrics": metrics, "results": results}
    await asyncio.to_thread(
        Path("runtime/question-evaluation.json").write_text,
        json.dumps(report, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(metrics))


if __name__ == "__main__":
    asyncio.run(main())
