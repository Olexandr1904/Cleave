"""Ukrainian for the Telegram command layer (integrations/telegram) and the credential lines (health)."""
from __future__ import annotations

TEXTS: dict[str, str] = {
    # integrations/telegram/command_handler.py
    "Reply not handled: the reviewer's store could not be read; nothing was done.":
        "Відповідь не оброблено: не вдалося прочитати сховище рев'юера; нічого не зроблено.",
    "Reviewer mode is off on this daemon: nothing was done.":
        "Режим рев'юера на цьому демоні вимкнено: нічого не зроблено.",
    "Reply to the reviewer's message to act on it; nothing was done.":
        "Щоб це спрацювало, надішліть це як відповідь (Reply) на повідомлення рев'юера; нічого не зроблено.",
    "⚙️ Processing... ({preview})": "⚙️ Обробляю... ({preview})",
    "I didn't understand that. I can do: status, analyze, set_mode.":
        "Не зрозумів. Я вмію: status, analyze, set_mode.",
    "This command was for the old pipeline and is gone; use the ticket's own message.":
        "Ця команда була для старого пайплайна, її більше немає; відповідайте на повідомлення самого тікета.",
    "This button was for the old pipeline and is gone; nothing was done.":
        "Ця кнопка була для старого пайплайна, її більше немає; нічого не зроблено.",
    "No skill run found for {ticket_id}.": "Запуску skill для {ticket_id} не знайдено.",
    "Reviews are not enabled for {scope} (reviewer.enabled in YAML)":
        "Рев'ю для {scope} не ввімкнені (reviewer.enabled у YAML)",
    "Switched to {mode} mode.": "Перемкнув у режим {mode}.",
    "Please specify ticket IDs to analyze.": "Вкажіть ID тікетів для аналізу.",
    "Analyze is not available — no orchestrator callback configured.":
        "Аналіз недоступний — колбек оркестратора не налаштовано.",
    "Analyze failed: {error}": "Аналіз не вдався: {error}",
    "Queued {n} ticket(s) for analysis: {tickets}": "Поставив у чергу на аналіз, тікетів: {n} — {tickets}",
    "Could not queue:": "Не вдалося поставити в чергу:",
    "No tickets were queued.": "Жодного тікета не поставлено в чергу.",
    "{ticket_id} is {state} now: nothing was done.": "{ticket_id} зараз у стані {state}: нічого не зроблено.",
    "Several tickets end in {number}: {keys}. Send the full key.":
        "На {number} закінчуються кілька тікетів: {keys}. Надішліть повний ключ.",
    "Unknown stage '{stage}'. Valid stages: {valid}": "Невідомий етап '{stage}'. Допустимі етапи: {valid}",
    "Empty input — nothing to resume with.": "Порожня відповідь — нема з чим продовжувати.",
    "Hint limit reached (3/3) for @{author} on {file_line}. "
    "Reply \"fix\" or \"won't fix: <reason>\" to close this comment.":
        "Ліміт підказок вичерпано (3/3) для коментаря @{author} у {file_line}. "
        "Відповідайте \"fix\" або \"won't fix: <reason>\", щоб закрити цей коментар.",
    "No workspace awaiting approval for {ticket_id}.": "Для {ticket_id} немає воркспейсу, що чекає на схвалення.",
    "No workspace in PR_REVIEW for {ticket_id}.": "Для {ticket_id} немає воркспейсу в PR_REVIEW.",
    "Comment not found.": "Коментар не знайдено.",
    # integrations/telegram/switch_commands.py
    '"{repo}" exists in several projects: {scopes} — use project/repo':
        '"{repo}" є в кількох проєктах: {scopes} — вкажіть project/repo',
    'Unknown repo "{repo}". Known: {scopes}': 'Невідомий репозиторій "{repo}". Відомі: {scopes}',
    "running": "увімкнено",
    "paused": "на паузі",
    "Tickets": "Тікети",
    "Reviews": "Рев'ю",
    "no repos": "немає репозиторіїв",
    "no repos with reviews": "немає репозиторіїв з рев'ю",
    " (global)": " (глобально)",
    # integrations/telegram/handlers/status.py
    "{s}s": "{s} с",
    "{m}m": "{m} хв",
    "{d}d {h}h": "{d} д {h} год",
    "{h}h {m}m": "{h} год {m} хв",
    "Cleave Status": "Стан Cleave",
    "Mode: {mode}": "Режим: {mode}",
    "Uptime: {duration}": "Працює: {duration}",
    "Last Jira poll: {duration} ago": "Останнє опитування Jira: {duration} тому",
    "Stage: {stage}": "Етап: {stage}",
    "Skill runs": "Запуски skill",
    "Waiting for you ({n}):": "Чекають на вас ({n}):",
    "Working ({n}): {keys}": "Працюють ({n}): {keys}",
    "a question": "питання",
    "stopped: {reason}": "зупинено: {reason}",
    "stopped by the skill": "зупинено самим skill",
    "interrupted by a restart": "перервано перезапуском",
    "no change: {outcome}": "без змін: {outcome}",
    "no change": "без змін",
    "the skill stopped": "skill зупинився",
    "no change — {outcome}": "без змін — {outcome}",
    "Skill runs: not read ({error})": "Запуски skill: не прочитано ({error})",
    "Skill run: {state}": "Запуск skill: {state}",
    "Waiting for you: {what}": "Чекає на вас: {what}",
    "Working: {phase}": "Працює: {phase}",
    "Step: {phase}": "Крок: {phase}",
    "Since: {time} UTC": "Відтоді: {time} UTC",
    # integrations/telegram/intent_parser.py
    "I'm having trouble understanding right now. Try again in a moment.":
        "Зараз не можу розібрати повідомлення. Спробуйте трохи згодом.",
    # health/credentials.py
    "Log in again on the host in a GUI terminal.": "Увійдіть знову на хості в GUI-терміналі.",
    "claude login": "вхід у claude",
    "Add the directory with claude (/opt/homebrew/bin) to the daemon's PATH and restart it.":
        "Додайте каталог з claude (/opt/homebrew/bin) до PATH демона і перезапустіть його.",
    "Network or service unavailable; next check in 15 min.":
        "Мережа чи сервіс недоступні; наступна перевірка через 15 хв.",
    "Create a new token, put it in .env as {env_var}, restart the daemon.":
        "Створіть новий токен, запишіть його в .env як {env_var} і перезапустіть демон.",
    "Create a new token, set it in {field}, restart the daemon.":
        "Створіть новий токен, вкажіть його в {field} і перезапустіть демон.",
    "Check the token's access to {target}; "
    "a classic GitHub token may need SSO authorization for the organization.":
        "Перевірте доступ токена до {target}; класичному токену GitHub може знадобитися SSO-авторизація "
        "для організації.",
    "Check the token's access to {target}.": "Перевірте доступ токена до {target}.",
    "⚠️ {label}: invalid or expired. {fix}": "⚠️ {label}: недійсний або прострочений. {fix}",
    "⚠️ {label}: no access (HTTP {status}). {fix}": "⚠️ {label}: немає доступу (HTTP {status}). {fix}",
    "✅ {label}: working again.": "✅ {label}: знову працює.",
    "⏳ The claude login on the host expires {when}. {fix}": "⏳ Вхід у claude на хості спливає {when}. {fix}",
    # orchestrator/ticket_announce.py, dashboard/actions.py
    "Dashboard: {what}": "Дашборд: {what}",
    "approved → {state}": "схвалено → {state}",
    "rejected → {state}": "відхилено → {state}",
    "retry from {state}": "повтор з {state}",
    "skipped → {state}": "пропущено → {state}",
    "answer: «{text}»": "відповідь: «{text}»",
    "reviewed": "переглянуто",
    "Fix on {file_line}": "Виправити в {file_line}",
    "Won't fix on {file_line}: {reason}": "Не виправляти в {file_line}: {reason}",
    "re-investigate {file_line}: {hint}": "дослідити ще раз {file_line}: {hint}",
}

NOUNS: dict[str, tuple[str, str, str]] = {
}
