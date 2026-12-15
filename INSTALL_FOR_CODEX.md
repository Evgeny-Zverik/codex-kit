# Полная установка `harness-anchor` v4 + `harness-guard` для Codex (инструкция для самого агента)

Ты — Codex. Пользователь попросил установить и настроить полный комплект харнеса из репозитория `https://github.com/Evgeny-Zverik/codex-kit` на его компьютер (macOS / Linux):
1. Скилл **`harness-anchor`** (`~/.codex/skills/harness-anchor/`) — внешняя оперативная память задачи, AST-скелет файлов (`outline`), автопоиск тестов (`impact`), бриф холодного ревью (`review-brief`), статический гейт диффа (`check-diff` внутри `verify`), защита от граблей проекта и самообновление (`anchor.py update`).
2. Локальный плагин **`harness-guard`** (`~/.local/share/codex-harness-guard/marketplace/`) — три системных хука Codex (0 MCP-инструментов):
   - `PreToolUse` (`hook_pre_tool_use.py`) — Worktree Boundary Guard: защищает от случайной правки файлов в соседнем/главном `git worktree` при параллельной работе;
   - `PreCompact` (`hook_pre_compact.py`) — автоматически сохраняет активный якорь задачи и грабли проекта через сжатие контекста (`compact`);
   - `Stop` (`hook_stop.py`) — один раз мягко напоминает перед завершением ответа, если в активном якоре остались незакрытые `[ ]` (при этом не блокирует вопросы пользователю).
3. Глобальные правила в **`~/.codex/AGENTS.md`** в маркерах `<!-- codex-kit:harness-anchor:start/end -->`.
4. **Аудит и чистка лишнего** в `~/.codex/config.toml`, `~/.codex/skills/` и `~/.codex/AGENTS.md`, чтобы неиспользуемые MCP-серверы, плагины и дублирующие скиллы не раздували контекст.

---

## Инварианты безопасности (соблюдать строго)

- **Никогда не трогай** `~/.codex/auth.json`, сессии, API-ключи, токены MCP-серверов, базы `.sqlite` и файлы в проектах пользователя.
- **Никогда не удаляй и не отключай** чужие правила, MCP-серверы, плагины или скиллы без явного подтверждения пользователя (кроме замены старой копии самого `harness-anchor` / `codex-harness-guard` при обновлении).
- **Сначала бэкап**, потом любые изменения.
- **После любой правки `~/.codex/config.toml`** обязательно проверь его валидность парсером TOML (`tomllib`). Если файл невалиден — немедленно восстанови из бэкапа.

---

## Шаг 1. Бэкап текущих настроек

Создай резервную копию всего, что может быть затронуто:

```sh
BACKUP_DIR="$HOME/.codex/backups/codex-kit-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$BACKUP_DIR"
[ -f "$HOME/.codex/AGENTS.md" ] && cp "$HOME/.codex/AGENTS.md" "$BACKUP_DIR/AGENTS.md"
[ -f "$HOME/.codex/config.toml" ] && cp "$HOME/.codex/config.toml" "$BACKUP_DIR/config.toml"
[ -d "$HOME/.codex/skills/harness-anchor" ] && cp -R "$HOME/.codex/skills/harness-anchor" "$BACKUP_DIR/harness-anchor.prev"
[ -d "$HOME/.local/share/codex-harness-guard" ] && cp -R "$HOME/.local/share/codex-harness-guard" "$BACKUP_DIR/codex-harness-guard.prev"
echo "Backup saved to: $BACKUP_DIR"
```

Запомни `$BACKUP_DIR` — укажешь его в финальном отчёте.

---

## Шаг 2. Аудит среды («что лишнее или конфликтует»)

Проведи быстрый read-only аудит текущих настроек пользователя (без вывода секретов и токенов в чат!):

1. **`~/.codex/config.toml`** (если есть):
   - Список всех `[mcp_servers.<name>]`, у которых нет `enabled = false`. Какие из них выглядят неиспользуемыми, локально сломанными (битый путь к файлу/скрипту) или дублирующими встроенные возможности?
   - Список включённых `[plugins."..."]` (`enabled = true`): обрати внимание на тяжёлые офисные/вспомогательные плагины (`spreadsheets`, `presentations`, `template-creator`, `agentmemory` и т.п.), если пользователь ими не пользуется постоянно — каждый включённый плагин с инструментами тратит контекст.
   - Секции `[[skills.config]]`: не отключён ли `harness-anchor` (`enabled = false`) и нет ли дублирующихся скиллов.
2. **`~/.codex/skills/`** (если есть):
   - Есть ли старая копия `harness-anchor` или другие скиллы-дубли внешней памяти / чеклистов / контекст-менеджмента, которые будут конфликтовать.
3. **`~/.codex/AGENTS.md`** (если есть):
   - Есть ли дублирующие или противоречивые правила про якоря, память, чеклисты или `harness-anchor` **вне** маркеров `<!-- codex-kit:harness-anchor:start --> ... <!-- codex-kit:harness-anchor:end -->`.

### Как согласовать чистку
- Если нашлись кандидаты на отключение (`enabled = false`) или удаление дублей — **выведи короткую таблицу**:
  `Элемент | Где находится | Почему мешает / тратит контекст | Предлагаемое действие`
  и **спроси пользователя**: *«Что из этого отключаем/убираем? (можно ответить "всё", "ничего" или перечислить номера)»*. **Дождись ответа** перед чисткой и переходом к установке, либо уточни, можно ли сразу ставить харнес, а чистку сделать по подтверждению.
- Если лишнего и конфликтов нет — сообщи об этом одной строкой и переходи сразу к Шагу 3.

---

## Шаг 3. Проверка Python и скачивание `codex-kit`

1. Проверь `python3 --version` (нужен Python 3.9+, для проверки TOML через `tomllib` — Python 3.11+, на 3.9–3.10 используй `tomli` или аккуратную ручную проверку синтаксиса).
2. Клонируй свежий репозиторий во временную папку:

```sh
TMP_REPO="$(mktemp -d /tmp/codex-kit-XXXXXX)"
git clone --depth 1 https://github.com/Evgeny-Zverik/codex-kit.git "$TMP_REPO"
```

---

## Шаг 4. Установка скилла `harness-anchor`

```sh
mkdir -p "$HOME/.codex/skills"
rm -rf "$HOME/.codex/skills/harness-anchor"
cp -R "$TMP_REPO/skills/harness-anchor" "$HOME/.codex/skills/harness-anchor"
chmod +x "$HOME/.codex/skills/harness-anchor/scripts/anchor.py"
```

---

## Шаг 5. Установка плагина `harness-guard` (хуки `PreToolUse`, `PreCompact` и `Stop`)

1. Скопируй локальный маркетплейс плагина в `~/.local/share/codex-harness-guard/marketplace`:

```sh
mkdir -p "$HOME/.local/share/codex-harness-guard"
rm -rf "$HOME/.local/share/codex-harness-guard/marketplace"
cp -R "$TMP_REPO/plugins/codex-harness-guard/marketplace" "$HOME/.local/share/codex-harness-guard/marketplace"
chmod +x "$HOME/.local/share/codex-harness-guard/marketplace/plugin/scripts/"*.py
```

2. Зарегистрируй маркетплейс и включи плагин в `~/.codex/config.toml` (подставь **реальный абсолютный путь** из `$HOME`, без `~`):

```toml
[marketplaces.local-harness-guard]
source_type = "local"
source = "/Users/<имя>/.local/share/codex-harness-guard/marketplace"

[plugins."harness-guard@local-harness-guard"]
enabled = true
```

Правила правки `~/.codex/config.toml`:
- Если `~/.codex/config.toml` не существует — создай его с этими двумя секциями.
- Если секция `[marketplaces.local-harness-guard]` или `[plugins."harness-guard@local-harness-guard"]` уже есть — обнови значения на месте, **не создавай дубликаты TOML-таблиц** (дубликат таблицы сломает `config.toml`!).
- Если ранее `[[skills.config]]` отключал `~/.codex/skills/harness-anchor/SKILL.md` (`enabled = false`) — убери это отключение или переключи в `enabled = true`.
- Если на Шаге 2 пользователь подтвердил отключение лишних MCP-серверров, плагинов или скиллов — добавь им `enabled = false` (не удаляя их ключи/конфиги, чтобы можно было легко включить обратно).

3. **Обязательно проверь синтаксис `~/.codex/config.toml`:**

```sh
python3 -c '
import pathlib, sys
text = pathlib.Path.home().joinpath(".codex/config.toml").read_text(encoding="utf-8")
try:
    import tomllib
except ImportError:
    print("tomllib unavailable (Python < 3.11); manual check required")
    sys.exit(0)
data = tomllib.loads(text)
mp = data.get("marketplaces", {}).get("local-harness-guard", {})
pl = data.get("plugins", {}).get("harness-guard@local-harness-guard", {})
assert mp.get("source_type") == "local" and pathlib.Path(mp.get("source", "")).is_dir(), f"Bad marketplace: {mp}"
assert pl.get("enabled") is True, f"Plugin not enabled: {pl}"
print("config.toml OK:", mp["source"])
'
```

Если проверка упала — восстанови `$BACKUP_DIR/config.toml`, исправь ошибку и проверь заново.

---

## Шаг 6. Обновление `~/.codex/AGENTS.md`

Возьми содержимое `"$TMP_REPO/snippets/AGENTS.harness-anchor.md"`:
- Если `~/.codex/AGENTS.md` не существует — создай его с этим содержимым.
- Если в `~/.codex/AGENTS.md` уже есть маркеры `<!-- codex-kit:harness-anchor:start -->` и `<!-- codex-kit:harness-anchor:end -->` — замени только содержимое между ними (включительно).
- Если маркеров нет — добавь блок в конец файла через пустую строку, сохранив все личные правила пользователя.
- Если на Шаге 2 пользователь подтвердил удаление старых дублирующих правил вне маркеров — убери их аккуратно.

---

## Шаг 7. Полная самопроверка (скилл + все 3 хука) и уборка

Прогони реальные проверки в изолированной временной папке (не трогая проекты пользователя):

```sh
SMOKE_DIR="$(mktemp -d /tmp/harness-smoke-XXXXXX)"
ANCHOR="$HOME/.codex/skills/harness-anchor/scripts/anchor.py"
PRE_TOOL_HOOK="$HOME/.local/share/codex-harness-guard/marketplace/plugin/scripts/hook_pre_tool_use.py"
PRE_HOOK="$HOME/.local/share/codex-harness-guard/marketplace/plugin/scripts/hook_pre_compact.py"
STOP_HOOK="$HOME/.local/share/codex-harness-guard/marketplace/plugin/scripts/hook_stop.py"

(
  cd "$SMOKE_DIR"
  # 1. Проверка anchor.py (init + status)
  python3 "$ANCHOR" init --goal "Smoke test" --req "Check install"
  python3 "$ANCHOR" status >/dev/null

  # 2. Проверка PreToolUse hook: локальная запись разрешается без вывода
  PT_OUT="$(printf '{"cwd":"%s","workspace_cwd":"%s","hook_event_name":"PreToolUse","tool_name":"Write","tool_input":{"file_path":"%s/ok.txt"}}' "$SMOKE_DIR" "$SMOKE_DIR" "$SMOKE_DIR" | python3 "$PRE_TOOL_HOOK")"
  [ -z "$PT_OUT" ] || { echo "PreToolUse hook unexpectedly blocked local path"; exit 1; }

  # 3. Проверка PreCompact hook: должен вернуть текст активного якоря
  PRE_OUT="$(printf '{"cwd":"%s"}' "$SMOKE_DIR" | python3 "$PRE_HOOK")"
  echo "$PRE_OUT" | grep -q "HARNESS-ANCHOR" || { echo "PreCompact hook failed"; exit 1; }

  # 4. Проверка Stop hook:
  # 4a) на обычном ответе при незакрытом R1 должен вернуть decision=block
  STOP_BLOCK="$(printf '{"cwd":"%s","last_assistant_message":"Готово."}' "$SMOKE_DIR" | python3 "$STOP_HOOK")"
  echo "$STOP_BLOCK" | grep -q '"decision": "block"' || { echo "Stop hook block check failed"; exit 1; }
  # 4b) на вопросе пользователю НЕ должен блокировать
  STOP_ASK="$(printf '{"cwd":"%s","last_assistant_message":"Делаем так?"}' "$SMOKE_DIR" | python3 "$STOP_HOOK")"
  [ -z "$STOP_ASK" ] || { echo "Stop hook unexpectedly blocked a question"; exit 1; }

  # 5. Проверка outline, review-brief, check-diff, dead-end, пакетного done и verify
  python3 "$ANCHOR" outline "$ANCHOR" >/dev/null
  python3 "$ANCHOR" review-brief >/dev/null
  python3 "$ANCHOR" check-diff >/dev/null
  python3 "$ANCHOR" dead-end "Тестовый тупик" >/dev/null
  python3 "$ANCHOR" done R1 E1..E3 V1..V2 --proof "smoke ok"
  python3 "$ANCHOR" verify >/dev/null
  python3 "$ANCHOR" clean
)

rm -rf "$SMOKE_DIR" "$TMP_REPO"
echo "ALL HARNESS V4 CHECKS PASSED"
```

---

## Шаг 8. Финальный отчёт пользователю

Коротко и ясно отчитайся:
1. **Что установлено:**
   - скилл `~/.codex/skills/harness-anchor/` (v4 с `review-brief`, `check-diff` и `anchor.py update`);
   - плагин с хуками `PreToolUse`, `PreCompact` и `Stop` в `~/.local/share/codex-harness-guard/marketplace/`;
   - правила в `~/.codex/AGENTS.md` и регистрация плагина в `~/.codex/config.toml`.
2. **Результаты проверок:** валидация `config.toml`, smoke-тест `anchor.py` и всех трёх хуков.
3. **Что было отключено/убрано** по итогам аудита (или «лишнего не найдено / ничего не отключали»).
4. **Путь к бэкапу** (`$BACKUP_DIR`) для быстрого отката и команда для будущих обновлений за 2 сек: `python3 ~/.codex/skills/harness-anchor/scripts/anchor.py update`.
5. **Обязательное действие от пользователя:** попроси **перезапустить приложение Codex**, чтобы подхватился локальный плагин `harness-guard` с хуками (и при первом запросе доверия к локальным хукам нажать «Разрешить / Trust»).
