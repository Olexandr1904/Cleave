# Jira Labels Reference

Every Jira label Cleave reads, what it does, where it's configured, and how it behaves on conflicts.

This doc is a user-facing reference. For the implementation/spec, see [docs/features/jira-integration.md](features/jira-integration.md); for how the skill flow takes a ticket, [docs/skill-flow.md](skill-flow.md#when-a-ticket-is-taken).

---

## Trigger labels

Tickets are picked up only if **all** trigger labels are set. The list is per-project.

- **Configured at:** `project.yaml` → `jira.trigger_labels` (list of strings)
- **Default:** `["ai-pipeline"]`
- **Semantics:** AND. A ticket needs every label in the list. If you set `trigger_labels: [ai-pipeline, ready]`, only tickets carrying both labels are taken.
- **Why:** lets a project use one Jira instance for both AI-driven and human-only tickets without accidentally sweeping in everything.

```yaml
# config-live/projects/<project-id>/project.yaml
jira:
  trigger_labels:
    - ai-pipeline
```

## Ignore labels

If any of these labels is set on a ticket, it's skipped — even if it has all the trigger labels.

- **Configured at:** `project.yaml` → `jira.ignore_labels` (list of strings)
- **Default:** `[]` (empty)
- **Semantics:** OR. Any single match excludes the ticket.
- **Use cases:** `wip`, `human-only`, `do-not-automate`, …

```yaml
jira:
  ignore_labels:
    - human-only
    - do-not-automate
```

---

## Model selection labels

Override the Claude model for a single ticket.

| Label | Model |
|---|---|
| `model-haiku` | Claude Haiku |
| `model-sonnet` | Claude Sonnet |
| `model-opus` | Claude Opus |
| `model-fable` | Claude Fable |

- **Where:** add the label on the Jira ticket itself, **before** Cleave takes it.
- **Snapshot timing:** the model is resolved once, when the ticket is taken, and stored with its skill run. Re-labeling later does not affect that run; drop the run and take the ticket again (`analyze ACME-1`) if you need to switch.
- **Case rules:** the prefix `model-` must be lowercase. The short name (`opus`/`sonnet`/`haiku`) is matched case-insensitively, so `model-OPUS` works.
- **Conflicts:** if a ticket has multiple model labels (e.g. `model-opus` + `model-haiku`), or an unknown short name (`model-llama`), the global default is used **and** Cleave posts a Jira comment explaining which labels were ignored.
- **Default model:** set in the dashboard's **Settings** view. Stored in the dashboard SQLite and read when a ticket is taken.

---

## Repo-routing label (multi-repo projects)

When a project has more than one repo (`config-live/projects/<id>/repos/*.yaml`), every repo can declare a unique label that routes a ticket to it.

- **Configured at:** `repos/<repo-id>.yaml` → `tracker_label` (single string; the older name `jira_repo_label` is still read)
- **Default:** `""` (no routing label)
- **Semantics:** if the ticket carries this label, it is taken into that repo; with the labels of two repos, the first of its labels that names a repo decides. A ticket that carries no repo's label is taken into no repo: the daemon log says `Ticket ACME-1 has no matching repo label (labels: …)`.
- **Use case:** a project with `frontend.yaml` and `backend.yaml` repos can label tickets `repo-frontend` or `repo-backend` to route them.

```yaml
# config-live/projects/<id>/repos/frontend.yaml
repo:
  id: frontend
  name: ...
tracker_label: repo-frontend
```

---

## Quick reference table

| Label pattern | Where set | Where read | Effect |
|---|---|---|---|
| Custom (e.g. `ai-pipeline`) | Jira ticket | `project.yaml: jira.trigger_labels` | Ticket can be taken (AND across list) |
| Custom (e.g. `human-only`) | Jira ticket | `project.yaml: jira.ignore_labels` | Skip ticket (OR across list) |
| `model-haiku` / `model-sonnet` / `model-opus` / `model-fable` | Jira ticket | Hard-coded in `orchestrator/model_resolver.py` | Override Claude model for this ticket |
| Custom (e.g. `repo-frontend`) | Jira ticket | `repos/<repo-id>.yaml: tracker_label` | Route ticket to a specific repo |

## Anti-patterns to avoid

- **Don't put `model-*` in `trigger_labels`.** Trigger labels decide which tickets are taken; model labels select a model. Mixing them means tickets without a model preference are not taken.
- **Don't expect mid-flight relabeling to switch the model.** It won't. The take is the snapshot point.
- **Don't reuse the same label as both `trigger_labels` and `tracker_label`.** It works mechanically, but the intent is muddled — keep them in different namespaces (e.g. `ai-pipeline` for trigger, `repo-frontend` for routing).
