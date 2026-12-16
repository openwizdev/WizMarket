# MCP server records

This folder holds optional, public, per-listing sidecar records that say how to run a listing's MCP server, so `openwiz market install` can wire it later. Keeping them beside `listings/` leaves `schema/listing.v3.json` and every listing file unchanged.

## Which files count

An `mcp/<id>.json` counts only for a `verified` listing with a pinned package: the listing's valid `package` block ([listing v2](../contracts/listing.v2.md)) pins the release an installer would run. The check refuses a file whose `id` names no listing, names a listing whose `status` is not `verified`, or names a verified listing with no valid `package` block, such as a driver proven only by its receipt or a skill. A receipt or a skill source pins the commit that was checked, not the release that is installed.

## Format

One file per listing at `mcp/<id>.json`, validated against [`schema/mcp.v1.json`](../schema/mcp.v1.json) by `check/check.py`:

- `id`: the listing id (`[a-z0-9-]{2,40}`), matching both the file name and a verified `listings/<id>.json`
- `transport`: `"stdio"` or `"http"`
- `command` and `args`, for `stdio` only: the program to start (one word, no space) and its arguments, one list item each (`args` may be `[]`)
- `url`, for `http` only: the server's `https://` endpoint
- `env_names`: the names of the environment variables the server reads, such as `EXAMPLE_API_KEY`. **Names only, never values**: the value stays on the user's machine.
- `scope_hint`: `"project"` or `"user"`, where an installer should wire the server by default
- `touches`: what the server can reach, for the install card: any of `"repos"`, `"network"`, `"secrets"` and `"money"`, each at most once (`[]` when it touches none of them)

Example:

```json
{
  "id": "example-driver",
  "transport": "stdio",
  "command": "npx",
  "args": ["-y", "@example/mcp-server@1.2.3"],
  "env_names": ["EXAMPLE_API_KEY"],
  "scope_hint": "project",
  "touches": ["network", "secrets"]
}
```

## No secret values

Everything here is public. The check refuses any field that looks like it holds a secret value: a token or key, a password in a URL, a word such as token, secret, password, api key or credentials followed by `=` or `:` and a value (in an argument, the command or the URL, which is also read after URL decoding, so `api%5Fkey=...` counts), or a value right after a flag such as `--api-key` or `--password`. A negated boolean option such as `--no-token` takes no value, so the argument after it is not treated as one. Pass secrets through `env_names` instead. Diagnostics never print the refused value.

## Check locally

```sh
python3 -I check/check.py check
```
