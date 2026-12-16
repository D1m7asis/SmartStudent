import json
import time

import httpx
import pytest
from pydantic import SecretStr, ValidationError
from smartstudent.config import Settings
from smartstudent.llm import Models, parse_result, response_schema, zero_priced
from smartstudent.schemas import Answer


@pytest.mark.parametrize(
    "pricing,expected",
    [
        ({"prompt": "0", "completion": "0", "image": "0"}, True),
        ({"prompt": "0", "completion": "0.1"}, False),
        ({"prompt": "0", "completion": "0", "request": "0.1"}, False),
        ({"prompt": "0", "completion": "NaN"}, False),
        ({"prompt": "0", "completion": "-1"}, False),
        ({}, False),
    ],
)
def test_fail_closed_pricing(pricing, expected):
    assert zero_priced({"id": "test/model:free", "pricing": pricing}) == expected


@pytest.mark.parametrize("model", ["google/paid", "test:free:online", "openrouter/auto"])
def test_configuration_rejects_paid_or_automatic_routes(model):
    with pytest.raises(ValidationError):
        Settings(app_token=SecretStr("x" * 40), openrouter_models=[model], _env_file=None)


async def test_cloud_only_zero_cost_payload(settings):
    captured = []

    def handler(request):
        captured.append(json.loads(request.content))
        return httpx.Response(
            200, json={"choices": [{"message": {"content": '{"short":"Ответ"}'}}]}
        )

    settings.openrouter_api_key = SecretStr("not-a-real-key")
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    models = Models(settings, client)
    models.catalog = {
        settings.openrouter_models[0]: {
            "id": settings.openrouter_models[0],
            "pricing": {"prompt": "0", "completion": "0"},
        }
    }
    models.remaining, models.checked_at = 2, time.monotonic()
    assert (await models.cloud("answer", {}, Answer)).short == "Ответ"
    assert captured[0]["plugins"] == []
    assert captured[0]["model"].endswith(":free")
    assert captured[0]["provider"]["max_price"] == {"prompt": 0, "completion": 0}
    assert "models" not in captured[0]
    assert models.remaining == 1
    await models.close()


@pytest.mark.parametrize(
    "status,body",
    [
        (429, {}),
        (402, {}),
        (200, {"choices": [{"message": {"content": "not json"}}]}),
        (200, {"choices": []}),
    ],
)
async def test_cloud_failure_does_not_escape_or_use_paid(settings, status, body):
    settings.openrouter_api_key = SecretStr("not-a-real-key")
    models = Models(
        settings,
        httpx.AsyncClient(
            transport=httpx.MockTransport(lambda r: httpx.Response(status, json=body))
        ),
    )
    mid = settings.openrouter_models[0]
    models.catalog = {mid: {"id": mid, "pricing": {"prompt": "0", "completion": "0"}}}
    models.remaining, models.checked_at = 1, time.monotonic()
    assert await models.cloud("answer", {}, Answer) is None
    assert models.remaining == 0
    await models.close()


async def test_no_requests_when_quota_is_zero(settings):
    def handler(request):
        pytest.fail("No request permitted")

    models = Models(settings, httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    models.checked_at = time.monotonic()
    assert await models.cloud("answer", {}, Answer) is None
    await models.close()


def test_parse_fenced_json_and_reject_incomplete_stream():
    assert parse_result('```json\n{"short":"Ответ"}\n```', Answer).short == "Ответ"
    with pytest.raises(ValidationError):
        parse_result('{"short":"незавершённый', Answer)


def test_answer_grammar_only_allows_supplied_source_ids():
    field = response_schema(Answer, {"sources": [{"id": "actual-page"}]})["properties"][
        "source_ids"
    ]
    assert field["items"]["enum"] == ["actual-page"]
    assert response_schema(Answer, {})["properties"]["source_ids"]["maxItems"] == 0
    assert Answer.model_json_schema()["properties"]["source_ids"]["maxItems"] == 10
