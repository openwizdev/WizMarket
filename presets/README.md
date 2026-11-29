# Factory presets

Each preset at `presets/<id>.json` pairs with a `category: "factory"` listing at `listings/<id>.json` whose `"preset"` field is `"presets/<id>.json"`. Presets are public: nothing private belongs here.

## Fields

A preset is one JSON object with any subset of these five fields:

- `drivers`, `harnesses`, `skills`, `loops`: lists of distinct public listing ids from `listings/`. Every id must already be listed in WizMarket with the matching category (`driver`, `harness`, `skill`, or `loop`).
- `settings`: an object holding only the public fields of `openwiz.settings.v1`:
  - `roles`: `orchestrator`, `builder`, `fixer`, `reviewer`, `small_builder` — each `"not set"`, `"follows builder"` (`fixer` and `small_builder` only), `"waits"` (`reviewer` only), or `{harness, model, effort, fallback?}` with no `account` field. `reviewer` and its `fallback` entries stay cross-family from `builder`.
  - `hosts`: `home` (`orchestrator`, `builder`, `reviewer` mapped to listed driver ids), `overflow` (`null` or `{"serves": "builder", "host": "<driver-id>"}`), and `max_agents` (`null` or integer >= 1).
  - `drivers`: listed driver ids mapped to booleans.
  - `channels`: lowercase channel slugs mapped to booleans (`t3`, if set, must be `true`).
  - `telemetry`: boolean.
  - `updates`: `"ask"`.

## What `check/preset.py` refuses

- Keys or tokens, including `settings.keys`.
- Account labels, including `settings.accounts`, `settings.budgets`, and `account` on any role or fallback.
- Emails in any field name or value.
- Private repositories, including `settings.hosts.projects` and repository URLs or slugs.
- Thread, session, machine, or cloud ids and UUIDs.
- Local paths (tilde home paths, Unix root paths, Windows drive paths, backslashes, relative dot paths).
- Home-only `settings.v1` fields (`schema`, `version`, `changed_at`, `changed_by`, `history`) and unknown fields.
- Any piece or driver id that is not a listing of the required category.

## Example

```json
{
  "drivers": ["preset-driver"],
  "harnesses": ["preset-harness"],
  "skills": ["preset-skill"],
  "loops": ["preset-loop"],
  "settings": {
    "roles": {
      "orchestrator": {"harness": "claude-code", "model": "claude-opus-5-5", "effort": "high"},
      "builder": {"harness": "codex", "model": "gpt-6.2-sol", "effort": "medium"},
      "fixer": "follows builder",
      "reviewer": {"harness": "claude-code", "model": "claude-opus-5-5", "effort": "medium"},
      "small_builder": "follows builder"
    },
    "hosts": {"home": {"orchestrator": "preset-driver", "builder": "preset-driver", "reviewer": "preset-driver"}, "overflow": null, "max_agents": 4},
    "drivers": {"preset-driver": true},
    "channels": {"t3": true},
    "telemetry": false,
    "updates": "ask"
  }
}
```

## Check

```sh
python3 -I check/check.py check
python3 -I check/test_preset.py
```
