# Лицензии и сторонние компоненты

Собственный код SmartStudent доступен по [лицензии MIT](LICENSE). У библиотек, моделей и инструментов свои лицензии.

## Android

- [Gradle Wrapper](https://github.com/gradle/gradle) — Apache 2.0.
- [Markwon](https://github.com/noties/Markwon) отображает Markdown, таблицы и математическую разметку. Лицензия Apache 2.0.
- [JLaTeXMath Android](https://github.com/noties/jlatexmath-android) рисует формулы. Лицензия GPL‑2.0.

**Перед распространением APK** проверь условия GPL‑2.0 для сборки с JLaTeXMath Android. Лицензия MIT проекта не заменяет лицензию этой библиотеки.

## Распознавание и ответы

- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) и [WhisperLive](https://github.com/collabora/WhisperLive) — MIT. Скрипт скачивает WhisperLive отдельно и сохраняет его файл лицензии.
- [llama.cpp](https://github.com/ggml-org/llama.cpp) — MIT. Модель [Qwen3-4B-Instruct-2507](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507) распространяется по Apache 2.0. Для локального запуска используется GGUF от Unsloth.
- [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) и [PaddlePaddle](https://github.com/PaddlePaddle/Paddle) — Apache 2.0.
- [SearXNG](https://github.com/searxng/searxng) запускается отдельно в контейнере. Лицензия AGPL‑3.0.

В репозитории нет весов моделей и контейнера SearXNG. Версии зависимостей и источники загрузки указаны в [uv.lock](uv.lock), [runtime-assets.lock.json](runtime-assets.lock.json) и [конфигурации Android](android/app/build.gradle.kts).
