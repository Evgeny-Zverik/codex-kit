# codex-kit

Полный комплект харнеса для Codex: внешняя оперативная память задачи, автопоиск тестов, защита от потери требований при сжатии чата (`compact`) и мягкий контроль завершения работы.

## Архитектура

```mermaid
flowchart TB
    User["Пользователь / задача в Codex"] --> Rules["~/.codex/AGENTS.md\nСогласование до кода + запуск $harness-anchor"]
    Rules --> Skill["Скилл harness-anchor\n~/.codex/skills/harness-anchor/SKILL.md"]

    Skill --> CLI["scripts/anchor.py\ninit · impact · add-req · add-fact · learn · done · verify · clean"]

    CLI --> Anchor["Активный якорь worktree\n/tmp/harness-anchor-<slug>.md + .json"]
    CLI --> Lessons["Память граблей проекта\n.agents/lessons.md (лимит 25 строк)"]
    CLI --> Tests["Автопоиск тестов\ngit ls-files + git grep"]

    subgraph Guard["Плагин harness-guard (~/.local/share/codex-harness-guard)"]
        PreCompact["Хук PreCompact\nhook_pre_compact.py"]
        StopHook["Хук Stop\nhook_stop.py"]
    end

    Anchor -->|"вшивает требования\nперед сжатием (compact)"| PreCompact
    PreCompact --> CodexCtx["Контекст Codex\n100% требований сохранено"]

    Anchor -->|"проверяет незакрытые [ ]"| StopHook
    StopHook -->|"есть [ ] и это не вопрос"| Retry["Мягкий возврат (1 раз):\nдоделай и прогони verify"]
    StopHook -->|"все [x] или задан вопрос ?"| Done["Финальный ответ пользователю"]
```

### Как слои работают вместе

| Слой | Где живёт после установки | Зачем нужен |
|---|---|---|
| **Правила запуска** | `~/.codex/AGENTS.md` (в маркерах `codex-kit`) | Заставляет Codex сначала согласовать план, завести якорь до правок и честно отчитываться по факту проверок |
| **Скилл + CLI** | `~/.codex/skills/harness-anchor/` | Хранит цели, требования (`R`), факты из кода, риски (`E`) и проверки (`V`), сам ищет связанные тесты (`impact`) и хранит грабли проекта в `.agents/lessons.md` |
| **Хук `PreCompact`** | `~/.local/share/codex-harness-guard/` | Автоматически подклеивает активный `/tmp/harness-anchor-*.md` при автосжатии чата, чтобы Codex не «забывал» детали на длинных задачах |
| **Хук `Stop`** | `~/.local/share/codex-harness-guard/` | Проверяет перед ответом, не остались ли незакрытые `[ ]`; один раз мягко останавливает агента, но никогда не блокирует вопросы пользователю |
| **Гигиена `config.toml`** | `~/.codex/config.toml` | Аудит и отключение неиспользуемых MCP-серверов, тяжёлых плагинов и дублирующих скиллов (`enabled = false`) |

---

## Установка одной фразой в Codex (macOS / Linux)

Открой Codex и отправь ему это сообщение:

```text
Прочитай https://raw.githubusercontent.com/Evgeny-Zverik/codex-kit/main/INSTALL_FOR_CODEX.md и настрой себе полный комплект harness-anchor + harness-guard строго по инструкции: сделай бэкап, проведи аудит лишних MCP/плагинов/скиллов и правил, установи скилл и хуки, пропиши config.toml и AGENTS.md и прогони все проверки.
```

После установки **перезапусти приложение Codex**, чтобы подхватился локальный плагин `harness-guard` (если появится запрос доверия к локальному хуку — нажми «Разрешить»).

## Обновление

Повтори ту же фразу — скилл, плагин с хуками и блок между маркерами `<!-- codex-kit:harness-anchor:start/end -->` в `AGENTS.md` обновятся автоматически, не затирая личные правила и ключи.

## Структура репозитория

```text
codex-kit/
├── README.md
├── INSTALL_FOR_CODEX.md                     # подробная инструкция самоустановки и аудита для Codex
├── snippets/
│   └── AGENTS.harness-anchor.md             # блок правил для ~/.codex/AGENTS.md
├── skills/
│   └── harness-anchor/
│       ├── SKILL.md                         # протокол работы
│       └── scripts/anchor.py                # CLI внешней памяти и автопоиска тестов
└── plugins/
    └── codex-harness-guard/
        └── marketplace/
            ├── .agents/plugins/marketplace.json
            └── plugin/
                ├── .codex-plugin/plugin.json
                ├── assets/icon.svg
                ├── hooks/hooks.codex.json
                └── scripts/
                    ├── hook_pre_compact.py  # хук PreCompact
                    └── hook_stop.py         # хук Stop
```
