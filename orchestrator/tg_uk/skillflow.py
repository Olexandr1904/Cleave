"""Ukrainian for the skill flow: a run's messages and buttons (orchestrator/skillflow/messages.py), the comparison's
(orchestrator/skillflow/compare_messages.py), the answers to replies and taps on them
(orchestrator/skillflow/replies.py) and the command handler's two skill-flow answers. The sides keep their names in
Latin, as in the config: "staged", "skill"."""
from __future__ import annotations

TEXTS: dict[str, str] = {
    # A run's messages
    "{ticket} · skill run ({skill})": "{ticket} · запуск skill ({skill})",
    "… (cut: see the notes directory for the session's files)": "… (обрізано: файли сесії — у теці нотаток)",
    "Approve": "Схвалити",
    "Drop": "Скасувати",
    "{header} — waiting for your answer: reply or tap below":
        "{header} — чекає на вашу відповідь: відповідайте або натисніть кнопку нижче",
    "Reply to answer, or tap Approve to say ok; Drop ends the run.":
        "Дайте відповідь на це повідомлення або натисніть «Схвалити», щоб погодитися; «Скасувати» завершує запуск.",
    "Approve tries this step again; a reply goes to the session; Drop ends the run.":
        "«Схвалити» повторює цей крок; відповідь іде в сесію; «Скасувати» завершує запуск.",
    "{header} — stopped, waiting for you": "{header} — зупинено, чекає на вас",
    "{header} — stopped, waiting for you: {why}": "{header} — зупинено, чекає на вас: {why}",
    "{header} — {outcome}: Cleave publishes it now (commit, gates, draft PR); nothing to do now":
        "{header} — {outcome}: Cleave уже публікує зміну (коміт, перевірки, чернетка PR); від вас зараз нічого не"
        " потрібно",
    "What the skill needs from a person is in its report (above, and REPORT.md in the notes). Next: the draft PR"
    " message, then the comparison message with the verdict buttons.":
        "Що потрібно від людини, skill описує у своєму звіті (вище та в REPORT.md у теці нотаток). Далі —"
        " повідомлення про чернетку PR, потім повідомлення-порівняння з кнопками вердикту.",
    "{header} — {outcome}: Cleave publishes it now (commit, gates, PR); nothing to do now":
        "{header} — {outcome}: Cleave уже публікує зміну (коміт, перевірки, PR); від вас зараз нічого не потрібно",
    "What the skill needs from a person is in its report (above, and REPORT.md in the notes). Next: the PR message.":
        "Що потрібно від людини, skill описує у своєму звіті (вище та в REPORT.md у теці нотаток). Далі —"
        " повідомлення про PR.",
    "{header} — {outcome} (no change): nothing to publish, nothing to do now":
        "{header} — {outcome} (без змін): публікувати нічого, від вас зараз нічого не потрібно",
    "No worktree at {path}.": "Немає worktree у {path}.",
    "A reply resumes the session; otherwise the comparison message comes once the staged side is at rest.":
        "Відповідь продовжить сесію; інакше повідомлення-порівняння прийде, коли бік «staged» зупиниться.",
    "A reply resumes the session with what you add.": "Відповідь продовжить сесію з тим, що ви додасте.",
    "{header} — draft PR opened, nothing to do now: {url}":
        "{header} — чернетку PR відкрито, від вас зараз нічого не потрібно: {url}",
    "{header} — PR opened, nothing to do now: {url}": "{header} — PR відкрито, від вас зараз нічого не потрібно: {url}",
    "{header} — PR opened, tracker writes left to you: {url}":
        "{header} — PR відкрито, записи в трекер — за вами: {url}",
    "the writes were cut by a restart; check the ticket": "записи перервав перезапуск; перевірте тікет",
    "Check the ticket and make only the write that is missing: Cleave does not try them again.":
        "Перевірте тікет і зробіть лише той запис, якого бракує: Cleave їх не повторює.",
    "Gates: {results}": "Перевірки: {results}",
    "none configured": "не налаштовано",
    "Next: the comparison message, once the staged side is at rest; its buttons pick the PR that goes to review.":
        "Далі — повідомлення-порівняння, коли бік «staged» зупиниться; його кнопками обирають PR, що піде на рев'ю.",
    "Next: reviewer mode takes the PR from here; its turns come to the reviewer chat.":
        "Далі цим PR займається режим рев'юера; його черги приходять у чат рев'юера.",
    "Cleave answers no review comments on this PR.": "Cleave не відповідає на коментарі рев'ю до цього PR.",
    "{header} — deferred until {when} UTC ({reason}); nothing to do now":
        "{header} — відкладено до {when} UTC ({reason}); від вас зараз нічого не потрібно",
    "Cleave starts it again then, by itself.": "Тоді Cleave сам запустить його знову.",
    "{header} — interrupted by a restart at the {phase} step; waiting for you":
        "{header} — перервано перезапуском на кроці {phase}; чекає на вас",
    "Approve continues it; Drop ends it.": "«Схвалити» продовжує його; «Скасувати» завершує.",
    "{header} — failed: {reason}; nothing to do now": "{header} — збій: {reason}; від вас зараз нічого не потрібно",
    "The run has ended. Next: the comparison message, once the staged side is at rest.":
        "Запуск завершено. Далі — повідомлення-порівняння, коли бік «staged» зупиниться.",
    'The run has ended. Send "analyze {ticket}" to run the ticket again.':
        'Запуск завершено. Надішліть "analyze {ticket}", щоб запустити тікет знову.',
    'The run has ended; its PR stands: {url}. Send "analyze {ticket}" to run the ticket again: that opens another PR.':
        'Запуск завершено; його PR лишається відкритим: {url}. Надішліть "analyze {ticket}", щоб запустити тікет'
        " знову: це відкриє ще один PR.",
    "{header} — worktree left at {path} (nothing urgent): {why}":
        "{header} — worktree залишено в {path} (не терміново): {why}",
    "Cleave does not try again: remove it by hand once you no longer need its changes.":
        "Cleave більше не пробуватиме: видаліть його вручну, коли його зміни стануть непотрібні.",
    "Notes: {path}": "Нотатки: {path}",

    # The plan review: its block in a run's message, and the closing lines of the review step
    "Plan review: {findings} (full text: {path})": "Рев'ю плану: {findings} (повний текст: {path})",
    "{n}. {title} → fixed: {answer}": "{n}. {title} → виправлено: {answer}",
    "{n}. {title} → fixed": "{n}. {title} → виправлено",
    "{n}. {title} → rejected: {answer}": "{n}. {title} → відхилено: {answer}",
    "{n}. {title} → rejected": "{n}. {title} → відхилено",
    "{n}. {title} → no answer from the session": "{n}. {title} → сесія не відповіла",
    "The session's answer below does not end as its stop before code; the stop it sent before the review follows it.":
        "Відповідь сесії нижче не закінчується зупинкою перед кодом; після неї наведено зупинку, яку сесія надіслала до"
        " рев'ю.",
    "Plan review: no findings.": "Рев'ю плану: зауважень немає.",
    "Plan review: not made — {reason}. This plan was not checked by a reader.":
        "Рев'ю плану: не відбулося — {reason}. Цей план не перевіряв читач.",
    "Plan review: not made — {reason} (the answer: {path}). This plan was not checked by a reader.":
        "Рев'ю плану: не відбулося — {reason} (відповідь: {path}). Цей план не перевіряв читач.",
    "Plan review: this plan was already reviewed.": "Рев'ю плану: цей план уже перевірено.",
    "Plan review: none — this message is not the skill's stop before code.":
        "Рев'ю плану: не було — це не зупинка skill перед кодом.",
    "the reader's session failed": "сесія читача завершилася помилкою",
    "the reader's answer could not be read": "відповідь читача не вдалося прочитати",
    "the reader's answer could not be saved": "відповідь читача не вдалося зберегти",
    "Approve publishes the change as it is; a reply goes to the session; Drop ends the run.":
        "«Схвалити» публікує зміну як є; відповідь іде в сесію; «Скасувати» завершує запуск.",
    "Approve or a reply continues the plan review (a reply is not passed to the session); Drop ends the run.":
        "«Схвалити» або відповідь продовжує рев'ю плану (відповідь у сесію не передається); «Скасувати» завершує"
        " запуск.",

    # Answers to a reply or a tap on a run's message
    "This skill run is not known; nothing was done.": "Цей запуск skill невідомий; нічого не зроблено.",
    "This skill run cannot be read; nothing was done.":
        "Цей запуск skill не вдається прочитати; нічого не зроблено.",
    "That is not this run's latest message; nothing was done. Use the newest one.":
        "Це не останнє повідомлення цього запуску; нічого не зроблено. Скористайтеся найновішим.",
    "This run's newest message has not gone out yet; nothing was done. Wait for it.":
        "Найновіше повідомлення цього запуску ще не надіслано; нічого не зроблено. Зачекайте на нього.",
    "Reply to a skill run's own message to act on it; nothing was done.":
        "Щоб це спрацювало, надішліть це як відповідь (Reply) на повідомлення запуску skill; нічого не зроблено.",
    "Unknown action; nothing was done.": "Невідома дія; нічого не зроблено.",
    "The skill flow is off on this daemon; nothing was done.":
        "Skill flow на цьому демоні вимкнено; нічого не зроблено.",
    "Internal error ({name}); nothing was done.": "Внутрішня помилка ({name}); нічого не зроблено.",
    "Dropped. The branch {branch} is on the forge; Cleave pushes nothing more.":
        "Скасовано. Гілка {branch} є на GitHub; Cleave більше нічого не пушить.",
    "Dropped. A push of {branch} was started and may have reached the forge; Cleave pushes nothing more.":
        "Скасовано. Пуш {branch} було розпочато, і він міг дійти до GitHub; Cleave більше нічого не пушить.",
    "Dropped. Nothing was pushed.": "Скасовано. Нічого не запушено.",
    # The layer of a run's actions (orchestrator/skillflow/actions.py): a dashboard press and its line here
    "Reply": "Відповісти",
    "Close": "Закрити",
    "The run has moved on since this card was drawn; nothing was done.":
        "Запуск змінився відтоді, як цю картку було показано; нічого не зроблено.",
    "This run is compared with the staged flow: its comparison's verdict ends it; nothing was done.":
        "Цей запуск порівнюється зі staged flow: його завершить вердикт порівняння; нічого не зроблено.",
    "Closed. The branch {branch} is on the forge; Cleave pushes nothing more.":
        "Закрито. Гілка {branch} є на GitHub; Cleave більше нічого не пушить.",
    "Closed. A push of {branch} was started and may have reached the forge; Cleave pushes nothing more.":
        "Закрито. Пуш {branch} було розпочато, і він міг дійти до GitHub; Cleave більше нічого не пушить.",
    "Closed. Nothing was pushed.": "Закрито. Нічого не запушено.",
    "Got it — the session continues with your reply.": "Прийнято — сесія продовжується з вашою відповіддю.",
    "The plan review continues; the stop before code comes next.":
        "Рев'ю плану триває; далі прийде повідомлення про зупинку перед кодом.",
    "The plan review continues; your reply was not passed to the session. Reply to the stop before code when it"
    " comes.":
        "Рев'ю плану триває; вашу відповідь у сесію не передано. Дайте відповідь на повідомлення про зупинку перед"
        " кодом, коли воно прийде.",
    "Approved — the session goes on.": "Схвалено — сесія продовжується.",
    "Continuing from the {phase} step.": "Продовжую з кроку {phase}.",
    "The run is finished ({state}); nothing was done.": "Запуск завершено ({state}); нічого не зроблено.",
    "The run is working ({state}); nothing was done. Reply again when it stops.":
        "Запуск працює ({state}); нічого не зроблено. Відповідайте знову, коли він зупиниться.",
    "Your reply from {when} UTC is more than 15 minutes old; nothing was done. Reply again if it still holds.":
        "Вашій відповіді від {when} UTC більше 15 хвилин; нічого не зроблено. Відповідайте знову, якщо вона ще"
        " актуальна.",

    # integrations/telegram/command_handler.py
    "Reply not handled: the skill-run store could not be read; nothing was done.":
        "Відповідь не оброблено: не вдалося прочитати сховище запусків skill; нічого не зроблено.",

    # The comparison message
    "{ticket} · comparison: {summary} — tap the better side below":
        "{ticket} · порівняння: {summary} — оберіть кращий бік кнопкою нижче",
    "Staged: {side}": "Staged: {side}",
    "Skill ({skill}): {side}": "Skill ({skill}): {side}",
    "PR #{number} {url} · {state} · {time} · {tokens_in} in / {tokens_out} out tokens":
        "PR #{number} {url} · {state} · {time} · токенів: {tokens_in} на вході / {tokens_out} на виході",
    "no PR · {state}{outcome} · {time} · {tokens_in} in / {tokens_out} out tokens":
        "без PR · {state}{outcome} · {time} · токенів: {tokens_in} на вході / {tokens_out} на виході",
    "Staged or Skill marks that side's PR ready for review and closes the other; Neither leaves both as drafts. A"
    " reply to this message is kept as the verdict's note.":
        "«Staged» чи «Skill» позначає PR цього боку готовим до рев'ю й закриває інший; «Жоден» лишає обидва"
        " чернетками. Відповідь на це повідомлення збережеться як примітка до вердикту.",
    "{minutes} min": "{minutes} хв",
    "{hours} h {minutes:02d} min": "{hours} год {minutes:02d} хв",

    # Buttons
    "Staged": "Staged",
    "Skill": "Skill",
    "Neither": "Жоден",
    "Retry": "Повторити",

    # Side and verdict names
    "staged": "staged",
    "skill": "skill",
    "neither": "жоден",

    # A side moved on, a stuck verdict and its steps
    "{ticket} · comparison: the {side} side moved on after your verdict; nothing was done. A new message comes when"
    " both sides are at rest.":
        "{ticket} · порівняння: бік «{side}» пішов далі після вашого вердикту; нічого не зроблено. Нове повідомлення"
        " прийде, коли обидва боки зупиняться.",
    "{ticket} · verdict {verdict} not finished, waiting for you: {step} failed: {reason}\nRetry continues from that"
    " step.":
        "{ticket} · вердикт «{verdict}» не завершено, чекає на вас: збій кроку «{step}»: {reason}\n«Повторити»"
        " продовжить із цього кроку.",
    "marking PR #{number} ready": "позначення PR #{number} як готового",
    "retitling PR #{number}": "перейменування PR #{number}",
    "commenting on PR #{number}": "коментування PR #{number}",
    "closing PR #{number}": "закриття PR #{number}",
    "tracker writes": "записування в трекер",
    "ending the skill run": "завершення запуску skill",
    "ending the staged workspace": "завершення робочого простору staged",

    # The verdict's closing message
    "{ticket} · verdict: {verdict}; nothing to do now":
        "{ticket} · вердикт: {verdict}; від вас зараз нічого не потрібно",
    "{ticket} · verdict: {verdict}; tracker writes left to you":
        "{ticket} · вердикт: {verdict}; записи в трекер — за вами",
    "The comparison is closed.": "Порівняння закрито.",
    "Make the failed tracker writes by hand: Cleave does not try them again.":
        "Зробіть невдалі записи в трекер вручну: Cleave їх не повторює.",
    "Ready for review: PR #{number} {url}": "Готовий до рев'ю: PR #{number} {url}",
    "Closed: PR #{number}": "Закрито: PR #{number}",
    "Both PRs stay drafts.": "Обидва PR лишаються чернетками.",
    'Tracker: the "PR opened" comment and the move to review are made.':
        'Трекер: коментар "PR opened" і перехід на рев\'ю зроблено.',
    "Tracker: {problem}": "Трекер: {problem}",
    "Tracker: none configured.": "Трекер: не налаштовано.",
    "Staged workspace: {state}": "Робочий простір staged: {state}",
    "Staged workspace: not found.": "Робочий простір staged: не знайдено.",
    "Skill run: dropped.": "Запуск skill: скасовано.",
    "Skill run: kept; its worktree is removed.": "Запуск skill: збережено; його worktree видалено.",
    "Skill run: {state}; left as it is.": "Запуск skill: {state}; залишено як є.",

    # Answers to a reply or a tap on a comparison's message, and on a decided run's
    "Kept as the comparison's note.": "Збережено як примітку до порівняння.",
    "This comparison is not known; nothing was done.": "Це порівняння невідоме; нічого не зроблено.",
    "The comparison has its verdict ({verdict}); nothing was done.":
        "Порівняння вже має вердикт ({verdict}); нічого не зроблено.",
    "The verdict is being carried out; nothing was done.": "Вердикт уже виконується; нічого не зроблено.",
    "The verdict ({verdict}) is stuck; nothing was done. The Retry button on its newest message continues it.":
        "Вердикт ({verdict}) застряг; нічого не зроблено. Кнопка «Повторити» на його найновішому повідомленні"
        " продовжить його.",
    "The comparison's newest message has not gone out yet; nothing was done. Wait for it.":
        "Найновіше повідомлення порівняння ще не надіслано; нічого не зроблено. Зачекайте на нього.",
    "That is not the comparison's newest message; nothing was done. Use the newest one.":
        "Це не найновіше повідомлення порівняння; нічого не зроблено. Скористайтеся найновішим.",
    "That side has no PR; nothing was done.": "У цього боку немає PR; нічого не зроблено.",
    "Verdict: {verdict}. Cleave marks PR #{number} ready and makes the tracker writes for it{closing}.":
        "Вердикт: {verdict}. Cleave позначає PR #{number} готовим і робить для нього записи в трекер{closing}.",
    ", and closes PR #{number}": ", а також закриває PR #{number}",
    "Verdict: neither. Both PRs stay drafts; both sides end.":
        "Вердикт: жоден. Обидва PR лишаються чернетками; обидва боки завершуються.",
    "Retrying the verdict from the step that failed.": "Повторюю вердикт із кроку, на якому стався збій.",
    "This run's comparison has its verdict; nothing was done.":
        "Порівняння цього запуску вже має вердикт; нічого не зроблено.",
}

NOUNS: dict[str, tuple[str, str, str]] = {}
