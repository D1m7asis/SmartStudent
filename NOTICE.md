# Лицензии и сторонние компоненты

Для собственного кода SmartStudent действуют две лицензии. Выбор зависит от каталога.

| Часть проекта | Лицензия |
| --- | --- |
| Android-клиент в `android/` | [GNU GPL версии 2](android/LICENSE) · `GPL-2.0-only` |
| Сервер в `backend/`, скрипты, документация и остальные файлы вне `android/` | [MIT](backend/LICENSE) |

Сторонние компоненты сохраняют свои лицензии. Это касается и файлов, которые входят в репозиторий, например Gradle Wrapper.

## Android

- [Gradle Wrapper](https://github.com/gradle/gradle) — Apache 2.0.
- [Markwon](https://github.com/noties/Markwon) отображает Markdown, таблицы и математическую разметку. Лицензия Apache 2.0.
- [JLaTeXMath Android](https://github.com/noties/jlatexmath-android) рисует формулы. Лицензия GPL‑2.0.

**Перед распространением APK** проверь совместимость зависимостей. В текущей сборке есть Markwon под Apache 2.0 и JLaTeXMath Android под GPL‑2.0. [Apache Software Foundation описывает конфликт Apache 2.0 с GPL версии 2](https://www.apache.org/licenses/GPL-compatibility.html). До выпуска нужно подобрать совместимые компоненты или получить необходимые разрешения.

## Распознавание и ответы

- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) и [WhisperLive](https://github.com/collabora/WhisperLive) — MIT. Скрипт скачивает WhisperLive отдельно и сохраняет его файл лицензии.
- [llama.cpp](https://github.com/ggml-org/llama.cpp) — MIT. Модель [Qwen3-4B-Instruct-2507](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507) распространяется по Apache 2.0. Для локального запуска используется GGUF от Unsloth.
- [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) и [PaddlePaddle](https://github.com/PaddlePaddle/Paddle) — Apache 2.0.
- [SearXNG](https://github.com/searxng/searxng) запускается отдельно в контейнере. Лицензия AGPL‑3.0.

В репозитории нет весов моделей и контейнера SearXNG. Версии зависимостей и источники загрузки указаны в [uv.lock](uv.lock), [runtime-assets.lock.json](runtime-assets.lock.json) и [конфигурации Android](android/app/build.gradle.kts).
