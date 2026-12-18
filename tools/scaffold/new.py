"""Create one Listed entry from a WizMarket checkout."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

CHECK = Path(__file__).resolve().parents[2] / "check/check.py"


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for field in ("id", "kind", "name", "summary", "url", "publisher"):
        parser.add_argument("--" + field, required=True)
    parser.add_argument("--plugs-into", default="OpenWiz")
    args = parser.parse_args()
    if not re.fullmatch("[a-z0-9-]{2,40}", args.id):
        parser.error("Use 2 to 40 lowercase letters, digits or hyphens for the id.")
    path = Path("listings") / (args.id + ".json")
    listing = dict(name=args.name, summary=args.summary, tags=[args.kind], url=args.url,
                   plugs_into=args.plugs_into, publisher=args.publisher,
                   stage="available", status="listed")
    try:
        # DATA LOSS: Never open the destination for writing. Link only a complete, checked file.
        with tempfile.TemporaryDirectory(dir=".") as tmp:
            staged = Path(tmp) / path
            for folder in ("listings", "receipts", "relationships", "mcp"):
                src = Path(folder)
                if src.is_symlink():
                    parser.error("Expected regular registry directories.")
                if src.exists():
                    shutil.copytree(src, Path(tmp) / src, symlinks=True)
            if os.path.lexists("revenue.json"):
                shutil.copyfile("revenue.json", Path(tmp) / "revenue.json", follow_symlinks=False)
            staged.parent.mkdir(exist_ok=True)
            with staged.open("x", encoding="utf-8") as output:
                output.write(json.dumps(listing, indent=2) + "\n")
            subprocess.run([sys.executable, "-I", CHECK, "check"], cwd=tmp, check=True, timeout=60)
            path.parent.mkdir(exist_ok=True)
            os.link(staged, path)
    except FileExistsError:
        parser.error("Listing already exists. Choose another id.")
    except (OSError, subprocess.SubprocessError):
        parser.error("Cannot create listing. Check the registry and retry.")
    print(f"git add -- {path}")
    print(f'git commit -m "List {args.id}" -- {path}')
    print("gh pr create --repo openwizdev/WizMarket --fill")


if __name__ == "__main__":
    main()
