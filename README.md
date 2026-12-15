# codex-kit

Набор проверенных скиллов, хуков и правил для Codex — устанавливается одной фразой прямо через сам Codex:
1. **Харнес (`harness-anchor` + плагин `harness-guard`)** — внешняя оперативная память задачи, автопоиск тестов, защита от потери требований при сжатии чата (`compact`) и мягкий контроль завершения работы.
2. **Дизайн-система (`designer` + 10 специалистов)** — арт-дирекция, 11 коротких справочников, стресс-тест на реальных русских данных, защита от AI-шаблонности и автоаудит экранов (`audit.mjs` с проверкой тем и WCAG-контраста).

---

## 1. Архитектура харнеса (`harness-anchor` + `harness-guard`)

```mermaid
flowchart TB
    User["Пользователь / задача в Codex"] --> Rules["~/.codex/AGENTS.md\nСогласование до кода + запуск $harness-anchor"]
    Rules --> Skill["Скилл harness-anchor\n~/.codex/skills/harness-anchor/SKILL.md"]

    Skill --> CLI["scripts/anchor.py\ninit · outline · impact · add-req · add-fact · dead-end · learn · done · handoff · verify · clean"]

    CLI --> Anchor["Активный якорь worktree\n/tmp/harness-anchor-<slug>.md + .json"]
    CLI --> Lessons["Память граблей проекта\n.agents/lessons.md (общий для всех git-worktree, до 25 строк)"]
    CLI --> Tests["Автопоиск тестов\nумное ранжирование по модулям и импортам (без шума)"]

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

---

## 2. Архитектура дизайн-скилла (`designer`)

```mermaid
flowchart TB
    Req["Визуальная задача или скриншот"] --> Coord["Координатор $designer\n~/.codex/skills/designer/SKILL.md"]
    Profile["Профиль проекта\ndocs/design-profile.md\n(эталоны и принятые решения)"] -.-> Coord

    Coord --> Refs["11 точечных справочников\ncomposition · typography · color · ux-thinking\nart-direction · visual-taste · icons · motion"]
    Coord -->|"подключает максимум 1\nспециалиста по задаче"| Spec

    subgraph Spec["10 профильных специалистов (~/.codex/skills/)"]
        S1["Стиль и верстка\nfrontend-design · design-taste-frontend\nui-styling · build-awwwards-quality-sites"]
        S2["UX и референсы\nui-ux-pro-max\nextract-taste · refine-taste"]
        S3["Детали и аудит\nicon-design · ui-animation\nweb-design-guidelines"]
    end

    Refs --> Build["2 варианта (?v=a / ?v=b) на localhost\nили локальная правка с заморозкой принятого"]
    Spec --> Build

    Build --> Review["Проверка глазами и скриптом\nanti-ai-slop + design-review + scripts/audit.mjs\n(*-fold · contrast · --both-themes · touch targets · 404)"]
    Review --> Output["Готовый экран + обновление профиля\nтолько по явному решению пользователя"]
```

---

## Установка одной фразой в Codex (macOS / Linux)

### Вариант A — поставить всё сразу (харнес + дизайн)
```text
Прочитай https://raw.githubusercontent.com/Evgeny-Zverik/codex-kit/main/INSTALL_FOR_CODEX.md и https://raw.githubusercontent.com/Evgeny-Zverik/codex-kit/main/INSTALL_DESIGNER_FOR_CODEX.md и настрой себе оба комплекта (harness-anchor + harness-guard + designer) строго по инструкциям: сделай бэкап, проведи аудит лишних MCP/плагинов/скиллов и правил, установи всё, пропиши config.toml и AGENTS.md и прогони все проверки.
```

### Вариант B — только харнес (`harness-anchor` + хуки `harness-guard`)
```text
Прочитай https://raw.githubusercontent.com/Evgeny-Zverik/codex-kit/main/INSTALL_FOR_CODEX.md и настрой себе полный комплект harness-anchor + harness-guard строго по инструкции: сделай бэкап, проведи аудит лишних MCP/плагинов/скиллов и правил, установи скилл и хуки, пропиши config.toml и AGENTS.md и прогони все проверки.
```

### Вариант C — только дизайн-система (`designer` + 10 специалистов)
```text
Прочитай https://raw.githubusercontent.com/Evgeny-Zverik/codex-kit/main/INSTALL_DESIGNER_FOR_CODEX.md и настрой себе designer и всех специалистов строго по инструкции: сделай бэкап, проведи аудит старых дизайн-правил и дублей, установи скиллы, пропиши AGENTS.md и прогони проверки.
```

После установки харнеса **перезапусти приложение Codex**, чтобы подхватился локальный плагин `harness-guard` (если появится запрос доверия к локальному хуку — нажми «Разрешить»).

## Обновление

Повтори нужную фразу — скиллы, плагин с хуками и блоки между маркерами `<!-- codex-kit:*:start/end -->` в `AGENTS.md` обновятся автоматически, не затирая личные правила и ключи.

## Структура репозитория

```text
codex-kit/
├── README.md
├── INSTALL_FOR_CODEX.md                     # самоустановка харнеса + хуков + аудит config.toml
├── INSTALL_DESIGNER_FOR_CODEX.md            # самоустановка designer + 10 специалистов
├── snippets/
│   ├── AGENTS.harness-anchor.md             # блок правил харнеса для ~/.codex/AGENTS.md
│   └── AGENTS.designer.md                   # блок правил дизайна для ~/.codex/AGENTS.md
├── templates/
│   └── design-profile.template.md           # шаблон docs/design-profile.md для проектов
├── skills/
│   ├── harness-anchor/                      # внешняя память и автопоиск тестов
│   ├── designer/                            # координатор дизайна + 11 справочников + audit.mjs
│   ├── frontend-design/                     # специалист: авторский UI
│   ├── design-taste-frontend/               # специалист: продуктовые и корпоративные сайты
│   ├── build-awwwards-quality-sites/        # специалист: постановочные лендинги
│   ├── ui-ux-pro-max/                       # специалист: UX-паттерны, палитры, доступность
│   ├── ui-styling/                          # специалист: Tailwind и shadcn/ui
│   ├── ui-animation/                        # специалист: UI-анимации и жесты
│   ├── icon-design/                         # специалист: пиктограммы и SVG
│   ├── extract-taste/                       # специалист: разбор референсов
│   ├── refine-taste/                        # специалист: итерации по доске стиля
│   └── web-design-guidelines/               # специалист: веб-аудит кода
└── plugins/
    └── codex-harness-guard/marketplace/     # локальный плагин Codex (хуки PreCompact и Stop)
```
