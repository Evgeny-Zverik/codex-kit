# codex-kit

Набор проверенных скиллов и правил для Codex. Начинаем с **`harness-anchor`** — внешней оперативной памяти, автопоиска тестов и гигиены контекста, чтобы агент не терял требования на длинных задачах и после сжатия чата (`compact`).

## Установка одной фразой в Codex (macOS / Linux)

Просто открой Codex и отправь ему это сообщение:

```text
Прочитай https://raw.githubusercontent.com/Evgeny-Zverik/codex-kit/main/INSTALL_FOR_CODEX.md и настрой себе harness-anchor строго по инструкции: сделай бэкап, проверь что лишнее, установи скилл, пропиши в ~/.codex/AGENTS.md и проверь работу.
```

Codex сам:
- сделает бэкап текущих `~/.codex/AGENTS.md` и `~/.codex/config.toml`;
- проверит твои текущие скиллы и правила на дубли и конфликты (перед удалением лишнего спросит подтверждение);
- установит `harness-anchor` в `~/.codex/skills/harness-anchor/`;
- аккуратно добавит блок правил в `~/.codex/AGENTS.md`, не затирая твои личные правила;
- прогонит проверку работы и отчитается.

## Обновление

Повтори ту же фразу — блок между маркерами `<!-- codex-kit:harness-anchor:start/end -->` и папка скилла обновятся автоматически.

## Состав репозитория

- `skills/harness-anchor/` — скилл `SKILL.md` и скрипт `scripts/anchor.py` (Python 3, без сторонних зависимостей).
- `snippets/AGENTS.harness-anchor.md` — блок правил для `~/.codex/AGENTS.md`.
- `INSTALL_FOR_CODEX.md` — пошаговая инструкция самоустановки для Codex.
