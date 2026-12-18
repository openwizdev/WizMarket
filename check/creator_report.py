"""Render listing changes from Git objects using only the adjacent trusted checker."""
import argparse
import os
from pathlib import Path
from runpy import run_path
import sys

CHECK = run_path(str(Path(__file__).resolve().with_name("check.py")))


def verdict(path, files, base):
    if path not in files:
        return "removed", "None: listing removed", "Restore the listing to submit it again."
    invalid = ("invalid", "None: invalid listing", "Fix the listing with check.py check.")
    if files[path] is None:
        return invalid
    try:
        data, repeated = CHECK["parse_json"](files[path])
    except (ValueError, TypeError, RecursionError):
        return invalid
    if repeated or not isinstance(data, dict) or data.get("status") not in ("listed", "verified"):
        return invalid
    claim = data["status"].title()
    listed = dict(data, status="listed")
    listed.pop("proof", None)
    failures = CHECK["Failures"]()
    tags = CHECK["check_fields"](failures, path, listed)
    CHECK["check_v2"](failures, path, listed, tags)
    CHECK["check_featured"](failures, path, listed)
    CHECK["scan_private"](failures, path, files[path], False)
    if failures:
        return claim, *invalid[1:]

    if data["status"] == "listed" and "proof" in data:
        return claim, "None: invalid listing", "Remove proof, or set status to verified."

    kit = bool(set(tags) & {"driver", "harness"})
    skill = "skill" in tags
    if not kit and not skill:
        return claim, "Listed: no test for this kind", "Keep this listing Listed."
    steps = []
    if kit:
        steps.append("attach a passing kit receipt")
    if skill:
        steps.append("pin a full 40-hex commit and pass the skill check")
    next_step = " and ".join(steps).capitalize() + "."
    proof = data.get("proof")
    proof = proof if isinstance(proof, dict) else {}
    receipt = proof.get("receipt")
    relevant = {path: files[path]}
    if kit:
        if not isinstance(receipt, str) or files.get(receipt) is None:
            return claim, "Listed: no kit receipt", next_step
        if receipt in base and files[receipt] != base[receipt]:
            return claim, "Listed: merged receipt changed", "Restore it and add a new receipt."
        relevant[receipt] = files[receipt]
    if skill and not CHECK["SOURCE"].fullmatch(str(proof.get("source"))):
        return claim, "Listed: unpinned skill commit", next_step
    if CHECK["check_tree"](relevant)[0]:
        return claim, "Listed: invalid proof", next_step
    if skill:
        return claim, "Listed: pinned skill check pending", "Wait for the isolated skill job to pass."
    return claim, "Verified: passing kit receipt", "Keep the receipt unchanged."


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--base", required=True)
    parser.add_argument("--rev", required=True)
    args = parser.parse_args()
    os.environ.update(GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="", GIT_NO_REPLACE_OBJECTS="1")
    root = Path.cwd()
    git = CHECK["git"]
    try:
        base, rev = [git(root, "rev-parse", "--verify", "--end-of-options", ref + "^{tree}").strip()
                     for ref in (args.base, args.rev)]
        changed = git(root, "diff", "--no-ext-diff", "--no-textconv", "--no-renames",
                      "--name-only", "-z", base, rev, "--", "listings", binary=True)
        if not changed:
            return
        before = CHECK["commit_files"](root, base)
        files = CHECK["commit_files"](root, rev)
    except (SystemExit, OSError, UnicodeError):
        sys.exit("Cannot read the requested registry revisions.")
    for raw in changed.rstrip(b"\0").split(b"\0"):
        path = raw.decode(errors="surrogateescape")
        key = Path(path).stem
        if path != f"listings/{key}.json" or not CHECK["ID"].fullmatch(key) or CHECK["private"](key):
            print("### Invalid listing path\n\nClaimed: unknown  \nGranted: None  \nNext: Use listings/<id>.json.\n")
            continue
        claim, granted, step = verdict(path, files, before)
        print(f"### `{key}`\n\nClaimed: {claim}  \nGranted: {granted}  \nNext: {step}\n")


if __name__ == "__main__":
    main()
