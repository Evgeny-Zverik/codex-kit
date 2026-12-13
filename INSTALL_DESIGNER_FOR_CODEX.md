# Полная установка `$designer` + специалистов для Codex (инструкция для самого агента)

Ты — Codex. Пользователь попросил установить и настроить дизайн-систему скиллов из репозитория `https://github.com/Evgeny-Zverik/codex-kit` на его компьютер (macOS / Linux):
1. Главный скилл-координатор **`designer`** (`~/.codex/skills/designer/`) — арт-дирекция, 11 справочников (`composition`, `typography`, `color`, `ux-thinking`, `anti-ai-slop`, `design-review`, `profile`, `art-direction`, `visual-taste`, `icons`, `motion`) и скрипт локального автоаудита `scripts/audit.mjs`.
2. **10 профильных специалистов** в `~/.codex/skills/`, которых `$designer` подключает точечно (по одному на задачу, не раздувая контекст):
   - `frontend-design` — авторский дизайн интерфейсов;
   - `design-taste-frontend` — продуктовые и корпоративные сайты без AI-шаблонности;
   - `build-awwwards-quality-sites` — постановочные лендинги;
   - `ui-ux-pro-max` — UX-паттерны, палитры, шрифтовые пары, доступность;
   - `ui-styling` — Tailwind CSS и shadcn/ui;
   - `ui-animation` — интерфейс-движение, пружины, жесты;
   - `icon-design` — пиктограммы и SVG;
   - `extract-taste` и `refine-taste` — разбор визуальных референсов и итерации по доске стиля;
   - `web-design-guidelines` — аудит веб-кода по гайдлайнам.
3. Глобальный блок правил в **`~/.codex/AGENTS.md`** в маркерах `<!-- codex-kit:designer:start/end -->`.
4. **Аудит старых дизайн-правил и дублей** в `~/.codex/AGENTS.md`, `~/.codex/config.toml` и `~/.codex/skills/`.

---

## Инварианты безопасности (соблюдать строго)

- **Никогда не трогай** `~/.codex/auth.json`, API-ключи, токены MCP-серверов, базы `.sqlite` и файлы в проектах пользователя.
- **Никогда не удаляй и не отключай** чужие скиллы или правила без явного подтверждения пользователя (кроме обновления самих скиллов из списка `codex-kit` выше).
- **Сначала бэкап**, потом любые правки.
- Если меняешь `~/.codex/config.toml`, обязательно проверь его валидность через Python `tomllib`.

---

## Шаг 1. Бэкап текущих настроек

```sh
BACKUP_DIR="$HOME/.codex/backups/codex-kit-designer-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$BACKUP_DIR"
[ -f "$HOME/.codex/AGENTS.md" ] && cp "$HOME/.codex/AGENTS.md" "$BACKUP_DIR/AGENTS.md"
[ -f "$HOME/.codex/config.toml" ] && cp "$HOME/.codex/config.toml" "$BACKUP_DIR/config.toml"
[ -d "$HOME/.codex/skills/designer" ] && cp -R "$HOME/.codex/skills/designer" "$BACKUP_DIR/designer.prev"
echo "Backup saved to: $BACKUP_DIR"
```

Запомни `$BACKUP_DIR` для итогового отчёта.

---

## Шаг 2. Аудит текущих дизайн-настроек («что лишнее или конфликтует»)

Проверь (без вывода секретов и токенов в чат):
1. **`~/.codex/AGENTS.md`** (если есть) — есть ли старые разделы про «Веб-интерфейсы / дизайн» **вне** маркеров `<!-- codex-kit:designer:start/end -->` (например, старый список скиллов без `$designer`), которые будут дублировать или противоречить новому блоку.
2. **`~/.codex/config.toml`** (если есть) — нет ли в `[[skills.config]]` записей `enabled = false` для `designer` или нужных специалистов, и нет ли лишних дублирующих дизайн-скиллов.
3. **`~/.codex/skills/`** (если есть) — какие дизайн-скиллы уже стоят и есть ли явные дубли/устаревшие копии.

### Как согласовать чистку
- Если найдены старые дублирующие правила в `AGENTS.md` или лишние скиллы — выведи пользователю короткую таблицу:
  `Элемент | Где находится | Почему мешает / дублирует | Предлагаемое действие`
  и спроси подтверждение: *«Убираем/обновляем это? (можно ответить "всё", "ничего" или выбрать пункты)»*.
- Если конфликтов нет — переходи сразу к Шагу 3.

---

## Шаг 3. Скачивание `codex-kit` и установка скиллов

```sh
TMP_REPO="$(mktemp -d /tmp/codex-kit-XXXXXX)"
git clone --depth 1 https://github.com/Evgeny-Zverik/codex-kit.git "$TMP_REPO"

mkdir -p "$HOME/.codex/skills"
for s in designer frontend-design design-taste-frontend build-awwwards-quality-sites web-design-guidelines extract-taste refine-taste icon-design ui-animation ui-ux-pro-max ui-styling; do
  rm -rf "$HOME/.codex/skills/$s"
  cp -R "$TMP_REPO/skills/$s" "$HOME/.codex/skills/$s"
done
```

---

## Шаг 4. Прописка правил в `~/.codex/AGENTS.md` и проверка `config.toml`

1. Возьми содержимое `"$TMP_REPO/snippets/AGENTS.designer.md"`:
   - Если `~/.codex/AGENTS.md` не существует — создай его с этим содержимым.
   - Если в `~/.codex/AGENTS.md` уже есть маркеры `<!-- codex-kit:designer:start -->` и `<!-- codex-kit:designer:end -->` — замени только содержимое между ними (включительно).
   - Если маркеров нет — добавь блок в конец `~/.codex/AGENTS.md` через пустую строку, сохранив все остальные правила (включая блок `harness-anchor`, если он уже установлен).
   - Если на Шаге 2 пользователь подтвердил удаление старого дублирующего раздела про веб-интерфейсы вне маркеров — аккуратно убери его.
2. Если в `~/.codex/config.toml` ранее был отключён `~/.codex/skills/designer/SKILL.md` (`enabled = false`) — удали это отключение или переключи в `enabled = true`, затем проверь валидность `config.toml` через `python3 -c 'import tomllib, pathlib; tomllib.loads(pathlib.Path.home().joinpath(".codex/config.toml").read_text())'`.

---

## Шаг 5. Самопроверка и уборка временных файлов

```sh
DESIGNER="$HOME/.codex/skills/designer"
# 1. Проверка структуры designer (SKILL.md + 11 справочников + audit.mjs)
test -f "$DESIGNER/SKILL.md" || { echo "Missing SKILL.md"; exit 1; }
REF_COUNT="$(find "$DESIGNER/references" -maxdepth 1 -name '*.md' | wc -l | tr -d ' ')"
[ "$REF_COUNT" -ge 11 ] || { echo "Expected 11 reference files, got $REF_COUNT"; exit 1; }
test -f "$DESIGNER/scripts/audit.mjs" || { echo "Missing audit.mjs"; exit 1; }

# 2. Проверка наличия всех 10 специалистов
for s in frontend-design design-taste-frontend build-awwwards-quality-sites web-design-guidelines extract-taste refine-taste icon-design ui-animation ui-ux-pro-max ui-styling; do
  test -f "$HOME/.codex/skills/$s/SKILL.md" || { echo "Missing specialist: $s"; exit 1; }
done

# 3. Проверка синтаксиса audit.mjs (если установлен Node.js 18+)
if command -v node >/dev/null 2>&1; then
  node --check "$DESIGNER/scripts/audit.mjs"
  echo "audit.mjs syntax OK ($(node -v))"
else
  echo "NOTE: Node.js not found — designer works without it, but audit.mjs needs Node 18+ and Playwright"
fi

rm -rf "$TMP_REPO"
echo "ALL DESIGNER CHECKS PASSED"
```

---

## Шаг 6. Финальный отчёт пользователю

Коротко сообщи:
1. **Что установлено:** главный скилл `~/.codex/skills/designer/` (11 справочников + `audit.mjs`) и 10 специалистов.
2. **Результаты проверок:** структура файлов, синтаксис `audit.mjs` (и наличие Node.js), валидация `config.toml` (если правился).
3. **Что обновлено/убрано** в `~/.codex/AGENTS.md` и `config.toml`.
4. **Путь к бэкапу** (`$BACKUP_DIR`).
5. **Как начать пользоваться:** при любой визуальной задаче Codex сам подхватит `$designer`; для каждого нового проекта можно завести `docs/design-profile.md` (шаблон есть в `codex-kit/templates/design-profile.template.md`).
