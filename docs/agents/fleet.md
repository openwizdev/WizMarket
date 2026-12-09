# Fleet settings

Every fleet that works in this repository starts from these settings. The fleet skills read this file instead of naming any project's agents, commands or rules. Keep the machine-read table headings, columns and rows unchanged.

WizMarket's tickets and approved plans live in [OpenWiz](https://github.com/openwizdev/OpenWiz/issues), so its agents follow OpenWiz's settings.

## Models

Each role's model follows [OpenWiz's Models](https://github.com/openwizdev/OpenWiz/blob/main/docs/agents/fleet.md#models). A pull request is reviewed by the Reviewer, or by the Builder when the Reviewer is of the pull request's builder's family; otherwise the review waits.

| Role | Harness | Model | Effort | `room-cli thread spawn` flags |
| --- | --- | --- | --- | --- |
| Orchestrator | Claude Code | Opus 5.5 | Medium | `--provider claude-code --model claude-opus-5-5 --reasoning-level medium` |
| Builder | Claude Code | Opus 5.5 | Medium | `--provider claude-code --model claude-opus-5-5 --reasoning-level medium` |
| Reviewer | Codex | Sol 6.2 | Medium | `--provider codex --model gpt-6.2-sol --reasoning-level medium` |
| Small builder | follows Builder | | | |
| Fixer | follows Builder | | | |

Source: [OpenWiz fleet settings](https://github.com/openwizdev/OpenWiz/blob/main/docs/agents/fleet.md#models).

## Builder

One per ticket, on its own branch. It builds its ticket and never reviews or merges.

| Setting | Value | `room-cli thread spawn` flag |
| --- | --- | --- |
| Harness | Claude Code | `--provider claude-code` |
| Model | Opus 5.5 | `--model claude-opus-5-5` |
| Effort | Medium | `--reasoning-level medium` |

Source: [OpenWiz's Builder](https://github.com/openwizdev/OpenWiz/blob/main/docs/agents/fleet.md#builder).

## Builder for small tickets

Tickets with an exact `polish`, `huntr` or `proposal` label use this table; every other ticket uses `## Builder`.

| Setting | Value | `room-cli thread spawn` flag |
| --- | --- | --- |
| Harness | Claude Code | `--provider claude-code` |
| Model | Opus 5.5 | `--model claude-opus-5-5` |
| Effort | Medium | `--reasoning-level medium` |

Source: [OpenWiz's Builder for small tickets](https://github.com/openwizdev/OpenWiz/blob/main/docs/agents/fleet.md#builder-for-small-tickets).

## Reviewer for Claude-built

One per pull request, from a different model family than the builder. It reviews the exact head and never edits.

| Setting | Value | `room-cli thread spawn` flag |
| --- | --- | --- |
| Harness | Codex | `--provider codex` |
| Model | Sol 6.2 | `--model gpt-6.2-sol` |
| Effort | Medium | `--reasoning-level medium` |

Source: [OpenWiz's Reviewer for Claude-built](https://github.com/openwizdev/OpenWiz/blob/main/docs/agents/fleet.md#reviewer-for-claude-built).

## Reviewer for GPT-built

Use the verified builder's provider. Unknown or conflicting family waits; existing reviewers retain their thread.

| Setting | Value | `room-cli thread spawn` flag |
| --- | --- | --- |
| Harness | Claude Code | `--provider claude-code` |
| Model | Opus 5.5 | `--model claude-opus-5-5` |
| Effort | Medium | `--reasoning-level medium` |

Source: [OpenWiz's Reviewer for GPT-built](https://github.com/openwizdev/OpenWiz/blob/main/docs/agents/fleet.md#reviewer-for-gpt-built).

## Fixer

The fresh builder for the review-loops contract's one fresh round, of the original builder's family. An unknown or conflicting family waits.

| Builder family | Harness | Model | Effort | `room-cli thread spawn` flags |
| --- | --- | --- | --- | --- |
| Claude | Claude Code | Opus 5.5 | Medium | `--provider claude-code --model claude-opus-5-5 --reasoning-level medium` |
| GPT | Codex | Sol 6.2 | Medium | `--provider codex --model gpt-6.2-sol --reasoning-level medium` |

Source: [OpenWiz's Fixer](https://github.com/openwizdev/OpenWiz/blob/main/docs/agents/fleet.md#fixer).

## Test commands

Run locally with Python 3.11+ from the repository root:

| # | Folder | Command | CI check |
| --- | --- | --- | --- |
| 1 | root | `python3 -I check/test_check.py -v` | `check`, `candidate-check` |
| 2 | root | `python3 -I check/check.py check --base origin/main --rev HEAD` | `check`, `candidate-check` |
| 3 | root | `python3 -I check/check.py skill -- <id>` | `skill-check` (for each added or changed `verified` skill listing) |

Source: [check workflow](../../.github/workflows/check.yml).

## CI checks

| Check | Runs | Required on |
| --- | --- | --- |
| `check` | Workflow `check`, job `check`: base-revision `check/test_check.py -v`, changed-skill discovery and base-revision `check/check.py check` | `main`, on pull requests and pushes to `main` |
| `candidate-check` | Workflow `check`, job `candidate-check`: candidate `check/test_check.py -v` and `check/check.py check` whenever `check/`, `schema/`, `contracts/`, `fixtures/` or `.github/workflows/check.yml` changed | `main`, on pull requests and pushes to `main` |
| `skill-check` | Workflow `check`, job `skill-check`: confirms `check` passed and every added or changed `verified` skill passed its isolated `skill (<id>)` job | `main`, on pull requests and pushes to `main` |

The [docs-commands workflow](../../.github/workflows/docs-commands.yml) also runs `docs-commands` on pull requests against `README.md`. Source: [check workflow](../../.github/workflows/check.yml).

## Standing merge rules

The fleet verifies the selected other-family reviewer's `VERDICT: APPROVE at <commit>` and passing `check`, `candidate-check` and `skill-check` at that exact head.

`openwizdev/WizMarket` does not use GitHub's merge queue today (`merge.py` prints `base rule: no merge queue`). The fleet applies the base rule without a merge queue: confirm the pull request has no conflict with `main` and `fleet.sh every` still prints its `merge` line (a `re-test` line instead means a re-test on the latest `main`), then run `merge.py merge` with `--base-rule-checked` (which merges with `gh pr merge --merge --match-head-commit <approved head>`) and read back `merged`. A pull request is never retargeted and nothing is ever force-pushed.

Source: [OpenWiz Standing merge rules](https://github.com/openwizdev/OpenWiz/blob/main/docs/agents/fleet.md#standing-merge-rules).

## GitHub identity

| Setting | Value |
| --- | --- |
| Record authors | `openwiz[bot]`, `jparker2006` |

Source: [OpenWiz GitHub identity settings](https://github.com/openwizdev/OpenWiz/blob/main/docs/agents/fleet.md#github-identity) and the verified fallback account.

## Evidence

Evidence (red and green runs, logs, screenshots, review captures) goes in the pull request's description or comments, never in the tree.
