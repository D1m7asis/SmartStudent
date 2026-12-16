import pytest
from pydantic import SecretStr
from smartstudent.config import Settings
from smartstudent.schemas import Analysis, Answer, Preparation


@pytest.fixture
def settings(tmp_path):
    return Settings(
        app_token=SecretStr("t" * 40),
        data_dir=tmp_path,
        embeddings_enabled=False,
        ocr_enabled=False,
        searxng_url="",
        _env_file=None,
    )


class FakeModels:
    cloud_status = "Test double — not real inference"

    async def refresh(self):
        pass

    async def close(self):
        pass

    async def local(self, task, data, schema, max_tokens=800):
        if schema is Preparation:
            return Preparation(
                topic="Базы данных", summary="Транзакция объединяет операции.", questions=[]
            )
        if schema is Analysis:
            return Analysis(kind="question", question=data.get("new", "Что такое транзакция?"))
        return Answer(
            short="Транзакция объединяет операции в единое целое.",
            source_ids=[s["id"] for s in data.get("sources", [])][:1],
        )

    async def cloud(self, *args, **kwargs):
        return None


@pytest.fixture
def fake_models():
    return FakeModels()
