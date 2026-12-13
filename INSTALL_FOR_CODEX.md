# Установка `harness-anchor` для Codex (инструкция для самого агента)

Ты — Codex. Пользователь попросил установить и настроить `harness-anchor` из репозитория `https://github.com/Evgeny-Zverik/codex-kit` на его компьютер (macOS / Linux).

Выполни шаги строго по порядку. **Никогда не трогай** `auth.json`, ключи API, токены MCP-серверов и личные правила пользователя без его согласия.

---

## Шаг 1. Бэкап текущих настроек

Создай папку резервной копии и сохрани существующие файлы (если они есть):

```sh
BACKUP_DIR="$HOME/.codex/backups/codex-kit-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$BACKUP_DIR"
[ -f "$HOME/.codex/AGENTS.md" ] && cp "$HOME/.codex/AGENTS.md" "$BACKUP_DIR/AGENTS.md"
[ -f "$HOME/.codex/config.toml" ] && cp "$HOME/.codex/config.toml" "$BACKUP_DIR/config.toml"
```

Запомни путь `$BACKUP_DIR`, чтобы указать его в финальном отчёте.

---

## Шаг 2. Аудит текущих настроек (что лишнее или конфликтует)

Осмотри:
1. Папку `~/.codex/skills/` (если существует) — есть ли старая копия `harness-anchor` или дублирующие скиллы с той же ролью (внешняя память / чеклисты / контекст-менеджеры).
2. Файл `~/.codex/AGENTS.md` (если существует) — есть ли там:
   - устаревшие/дублирующие правила про `harness-anchor` или внешние якоря вне маркеров `<!-- codex-kit:harness-anchor:start --> ... <!-- codex-kit:harness-anchor:end -->`;
   - противоречивые или устаревшие инструкции, которые мешают `harness-anchor`.
3. Секции `[[skills.config]]` в `~/.codex/config.toml` (если существует) — не отключён ли там `harness-anchor` (`enabled = false`).

**Важно:**
- Если найдены лишние/дублирующие скиллы или старые правила в `AGENTS.md`, **не удаляй их молча**. Выведи пользователю короткий список «Что предлагаю убрать/отключить и почему» и спроси подтверждение.
- Если конфликтов и лишнего нет — переходи сразу к Шагу 3.

---

## Шаг 3. Скачивание и установка скилла

1. Проверь наличие `python3` (`python3 --version`, нужен Python 3.9+).
2. Клонируй свежую версию репозитория во временную папку:

```sh
TMP_REPO="$(mktemp -d /tmp/codex-kit-XXXXXX)"
git clone --depth 1 https://github.com/Evgeny-Zverik/codex-kit.git "$TMP_REPO"
```

3. Установи `harness-anchor` в `~/.codex/skills/harness-anchor/`:

```sh
mkdir -p "$HOME/.codex/skills"
rm -rf "$HOME/.codex/skills/harness-anchor"
cp -R "$TMP_REPO/skills/harness-anchor" "$HOME/.codex/skills/harness-anchor"
chmod +x "$HOME/.codex/skills/harness-anchor/scripts/anchor.py"
```

---

## Шаг 4. Прописка правил в `~/.codex/AGENTS.md`

Возьми содержимое файла `"$TMP_REPO/snippets/AGENTS.harness-anchor.md"`:
- Если `~/.codex/AGENTS.md` **не существует** — создай его с этим содержимым.
- Если в `~/.codex/AGENTS.md` **уже есть** маркеры `<!-- codex-kit:harness-anchor:start -->` и `<!-- codex-kit:harness-anchor:end -->` — замени только блок между ними (включительно), не трогая остальной файл.
- Если маркеров нет — добавь блок в конец `~/.codex/AGENTS.md` через пустую строку, сохранив все существующие правила пользователя.
- Если в `~/.codex/config.toml` ранее был отключён `~/.codex/skills/harness-anchor/SKILL.md` (`enabled = false`) — удали это отключение или переключи в `enabled = true`.
- Если на Шаге 2 пользователь подтвердил удаление/очистку лишних правил или дублей — аккуратно убери их сейчас.

---

## Шаг 5. Самопроверка и уборка временных файлов

Прогони короткий smoke-тест во временной папке (не трогая проекты пользователя):

```sh
SMOKE_DIR="$(mktemp -d /tmp/harness-smoke-XXXXXX)"
(
  cd "$SMOKE_DIR"
  python3 "$HOME/.codex/skills/harness-anchor/scripts/anchor.py" init --goal "Smoke test" --req "Install check"
  python3 "$HOME/.codex/skills/harness-anchor/scripts/anchor.py" status
  python3 "$HOME/.codex/skills/harness-anchor/scripts/anchor.py" done R1 "ok"
  python3 "$HOME/.codex/skills/harness-anchor/scripts/anchor.py" clean
)
rm -rf "$SMOKE_DIR" "$TMP_REPO"
```

Убедись, что все команды завершились с кодом `0`.

---

## Шаг 6. Итоговый отчёт пользователю

Коротко сообщи:
1. Где установлен скилл (`~/.codex/skills/harness-anchor/`) и что smoke-тест прошёл.
2. Что добавлено/обновлено в `~/.codex/AGENTS.md`.
3. Что было убрано или отключено (либо «лишнего не найдено»).
4. Путь к резервной копии (`$BACKUP_DIR`), чтобы пользователь знал, как при желании откатиться.
