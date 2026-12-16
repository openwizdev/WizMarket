# WizMarket

WizMarket is the public OpenWiz listing registry. Fleet rules and CI checks live in [`docs/agents/fleet.md`](docs/agents/fleet.md); listing formats live in [`contracts/listing.v1.md`](contracts/listing.v1.md) and [`README.md`](README.md).

## Builder attribution

Every agent-authored pull request must state its builder model family so an independent other-family reviewer can be assigned:

- **Pull request description:** include a `Builder:` line naming both harness and model family (for example `Builder: Cursor / Claude Opus 5.5`, `Builder: OpenAI Codex (gpt-6.2-sol)`, `Builder: Google Antigravity, Gemini 4 Neon`, or `Builder: Cursor / Grok 4.7`). Never write only a multi-model harness name such as `Cursor`. Human contributors write `Builder: human`.
- **Commits:** include a `Built-by: <model>` trailer (for example `Built-by: claude-opus-5-5`, `Built-by: gpt-6.2-sol`, `Built-by: gemini-4-neon`, or `Built-by: grok-4-7`) on every non-merge commit, and use a GitHub noreply commit author and committer email.
- **Check locally before opening a pull request** (substitute the path to your saved pull request description for `pr-body.md`):

```sh
python3 -I check/check.py check
python3 -I check/check.py check-builder --body-file pr-body.md
python3 -I check/test_check.py -v
```

## Public-only rules

Everything in this repository is public. Never include secrets, private identifiers, machine paths, or personal email addresses in listings, receipts, commits, or pull requests. Never force-push, retarget a pull request, or merge without an independent other-family approval and passing required checks.
