# Используемые компоненты

Исходники приложения написаны для ProjectSmartStudent. Код Glass/Omi не копировался.

- Gradle wrapper — Gradle, Apache License 2.0; стандартные wrapper-файлы.
- [Markwon 4.6.2](https://github.com/noties/Markwon) и расширения Markdown, таблиц
  и LaTeX — Apache License 2.0. Математические формулы рисует
  [JLaTeXMath Android 0.2.0](https://github.com/noties/jlatexmath-android), GPL v2.
- WhisperLive — Collabora и участники, MIT; загружается отдельным checkout в runtime,
  исходная LICENSE сохраняется там. Commit зафиксирован в runtime-assets.lock.json.
- faster-whisper — SYSTRAN и участники, MIT.
- llama.cpp — ggml-org и участники, MIT; отдельный загружаемый runtime.
- Qwen3-4B-Instruct-2507 — Qwen, Apache 2.0; GGUF-конверсия unsloth.
- PaddleOCR / PaddlePaddle — Apache 2.0.
- SearXNG — AGPL-3.0; запускается отдельным неизменённым контейнером,
  исходники: https://github.com/searxng/searxng.

Дистрибутив не содержит весов моделей или образа SearXNG. Полные лицензии Python
и Android-зависимостей поставляются их правообладателями в соответствующих пакетах.
Точные версии и происхождение фиксируются lock-файлами.
