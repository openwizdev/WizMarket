# WizMarket

Part of [OpenWiz](https://openwiz.dev), the open source agent factory.

The registry behind [openwiz.dev/market](https://openwiz.dev/market): drivers, harnesses and skills for [OpenWiz](https://github.com/openwizdev/OpenWiz), the open source kernel for agent factories that runs fleets of coding agents on your own machines. One JSON file per listing in [`listings/`](listings/), added by pull request.

## Publish your own

1. Fork WizMarket and create a branch in your local fork.
2. From the repository root, replace the example details and run this command. Choose an unused id of 2 to 40 lowercase letters, digits or hyphens. Use your GitHub login for the publisher.

   ```sh no-run: creates a listing in a local fork
   python3 -I tools/scaffold/new.py --id my-tool --kind mcp-server \
     --name "My tool" --summary "Find open tasks for a fleet." \
     --url https://example.com/my-tool --publisher example-publisher \
     --plugs-into "The agent's MCP servers"
   ```

3. Review `listings/my-tool.json`. The command checks the registry locally and creates one **Listed** file. It never replaces an existing listing or contacts GitHub. The optional `--plugs-into` defaults to `OpenWiz`.
4. Run the three printed commands to stage the file, commit it and open one pull request. To preview the report for your committed changes locally, run `python3 -I check/creator_report.py --base origin/main --rev HEAD`. A pinned skill still needs a passing CI check to earn **Verified**.

Optional: link your OpenWiz listing page (`https://openwiz.dev/market/<id>/`) from your listing's README so readers can find its status and receipts.

### Drivers and harnesses

Publish a driver or a harness as listing v2, [`contracts/listing.v2.md`](contracts/listing.v2.md). Listing v1 does not change, and every other kind of listing stays on it. Start from the template repository [openwizdev/driver-template](https://github.com/openwizdev/driver-template); the recommended repository name is `<owner>/openwiz-driver-<name>`. The listing's `package` block pins that repository's release, and a `verified` receipt's `# driver:` line is that package's repository and commit.

Field rules, URL rules, what stays private and what makes a listing `verified` (a kit receipt for a driver or harness, a pinned-commit check for a skill) are in the contract, [`contracts/listing.v1.md`](contracts/listing.v1.md). Where this page and the contract differ, the contract wins.

## Check it locally

Use Python 3.11 to match CI. On Windows, use WSL. To also catch edits or deletions of merged receipts, compare against `main` with Git:

```sh no-run: needs network access and a WizMarket checkout
git fetch https://github.com/openwizdev/WizMarket.git main &&
  python3 -I check/check.py check --base FETCH_HEAD
```

For a `verified` skill, `python3 -I check/check.py skill -- <id>` runs its pinned check on your machine. CI checks the registry on every pull request and runs the pinned checks in isolation only for verified skill listings the pull request adds or changes.

## Review a listing with Jev

`python3 -I check/check.py review` reads the same tree as `check` and does not change what `check` accepts. Proof kind stays the tag rule in the contract: `driver` or `harness` is a receipt, `skill` is a pinned check, both tags need both, and any other tag needs neither.

With `TYPESAFE_API_KEY` set, Jev (`POST https://api.typesafe.ai/v1/systemone`, model `jev-1.14.0`) answers three Nouls in that one request: is it a driver, a harness, and a skill. Code combines the confident yeses with `KIND_WEIGHT_DRIVER`, `KIND_WEIGHT_HARNESS`, and `KIND_WEIGHT_SKILL`. Pass `--public-work-links` to confirm `being-built` first links are public; when set, the same request also asks whether `first_link` (scheme, host, and path only, skipping private hosts and credential-bearing URLs) is a work item and whether it is about this listing, then combines those with `WORK_WEIGHT_ITEM` and `WORK_WEIGHT_ABOUT`. The check still accepts that link as a URL only. The same request scores how specifically `summary` says what the listing does and what it plugs into, combined with `SUMMARY_WEIGHT_DOES` and `SUMMARY_WEIGHT_PLUG`. The length rule still accepts the line. Each Noul is compared directly against the inclusive `0.7` (yes) and `0.3` (no) thresholds (`abs(2p - 1) >= 0.4` in exact arithmetic). Strictly between `0.3` and `0.7` on any Noul, or a Score confidence below `0.7`, or no key or a failed call, that reading stays the deterministic fallback. The key is read only from the environment.

**Data scope and timeouts:** when `TYPESAFE_API_KEY` is set, `review` sends only `name`, `summary`, and `plugs_into` (plus `first_link` scheme, host, and path for public URLs when `--public-work-links` is passed; never `tags`, `url`, receipts, or prose caught by the privacy scan). By default, it sends only listings whose content matches `refs/remotes/origin/main`; untracked drafts, local edits, unmerged branch commits, and checkouts without `origin/main` stay local and fall back to the tag rule. Select specific listings (`python3 -I check/check.py review <id> ...`), pass `--rev <rev>` to read a commit's tree, or pass `--include-unpublished` to opt in to sending unpublished working-tree listings. `review` enforces an overall `--deadline` (default 60 seconds) and stops calling TypeSafe after a service-wide failure, falling back to the tag rule for the remaining listings.

```sh no-run: runs from a WizMarket checkout; --live needs network access and TYPESAFE_API_KEY
python3 -I check/jev_bench.py
python3 -I check/jev_bench.py --live   # asks Jev; needs TYPESAFE_API_KEY
```

The first command compares the tag rule and a keyword baseline with hand-labeled prose in `check/jev_fixtures.json`. `--live` adds Jev's agreement on that same set.

## Licence

Apache License 2.0: see [LICENSE](LICENSE).
