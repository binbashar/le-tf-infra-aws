#!/usr/bin/env python3
"""Assert every active OpenTofu layer commits a dependency lock file.

`.terraform.lock.hcl` pins the exact provider versions and their hashes, so a
provider only changes through a reviewed PR and `tofu init -lockfile=readonly`
(used by the plan and apply CI) can verify what it installs. A layer without
one resolves the newest release matching its constraints on every `init`.

Two checks, active layers only (a disabled layer -- any path segment ending in
`--` -- is never initialised, so it is skipped):

* the layer has a `.terraform.lock.hcl`;
* that lock file records no `registry.terraform.io` providers. The layers use
  OpenTofu's default registry, so such entries are ignored by `tofu init` and
  the layer fails `-lockfile=readonly`.

Stdlib only, no AWS credentials, no network. Run from the repository root:

    python3 @bin/scripts/lock_files/check.py --root .
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys

LOCK_FILE = ".terraform.lock.hcl"
LEGACY_REGISTRY = 'provider "registry.terraform.io/'

# Vendored provider caches, virtualenvs and worktrees hold .tf files that are
# not layers of this repo; @bin holds test fixtures shaped like layers.
SKIP_DIRS = {
    ".git",
    ".terraform",
    ".venv",
    ".worktrees",
    ".infracost",
    "@bin",
    "node_modules",
    "__pycache__",
}


def is_disabled_layer(path: str) -> bool:
    """True when any path segment marks the layer disabled.

    Same rule as version_support.discover.is_disabled_layer (not imported: that
    module needs python-hcl2 and this check must stay stdlib-only). Both suffix
    forms occur in the tree -- `databases-mysql --` and `databases-dynamodb--` --
    and one directory carries a trailing space, hence the `.rstrip()`.
    """
    return any(
        segment.rstrip().endswith("--")
        for segment in path.replace("\\", "/").split("/")
        if segment
    )


def active_layer_dirs(root: str):
    """Yield every active layer path relative to root. A layer is a dir with config.tf."""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        if "config.tf" not in filenames:
            continue
        rel = os.path.relpath(dirpath, root).replace(os.sep, "/")
        if rel == "." or rel.startswith(".") or is_disabled_layer(rel):
            continue
        yield rel


def tracked_lock_files(root: str) -> set[str] | None:
    """Lock files in the git index, relative to root; None outside a git work tree.

    The hook runs on the working tree, so an untracked lock next to a staged
    config.tf would pass on disk and still be left out of the commit. Checking
    the index catches that at commit time instead of in CI.
    """
    try:
        out = subprocess.run(
            ["git", "-C", root, "ls-files", "-z", "--", f"*{LOCK_FILE}"],
            capture_output=True, check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    return {path.decode() for path in out.split(b"\0") if path}


def uses_legacy_registry(lock_path: str) -> bool:
    with open(lock_path, encoding="utf-8", errors="ignore") as handle:
        return any(line.lstrip().startswith(LEGACY_REGISTRY) for line in handle)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check every active layer commits a lock file.")
    parser.add_argument("--root", default=".", help="repository root (default: .)")
    args = parser.parse_args(argv)

    tracked = tracked_lock_files(args.root)
    missing, legacy = [], []
    for rel in sorted(active_layer_dirs(args.root)):
        lock = os.path.join(args.root, rel, LOCK_FILE)
        in_index = tracked is None or f"{rel}/{LOCK_FILE}" in tracked
        if not (os.path.isfile(lock) and in_index):
            missing.append(rel)
        elif uses_legacy_registry(lock):
            legacy.append(rel)

    if missing:
        print(f"{len(missing)} active layer(s) without a committed {LOCK_FILE}:\n")
        for rel in missing:
            print(f"  {rel}")
        print("\nGenerate it from the layer directory and commit it:")
        print("  tofu init -backend=false")
        print("  tofu providers lock -platform=linux_amd64 -platform=linux_arm64 \\")
        print("    -platform=darwin_amd64 -platform=darwin_arm64")
        print("  git add .terraform.lock.hcl\n")

    if legacy:
        print(f"{len(legacy)} active layer(s) whose {LOCK_FILE} records registry.terraform.io providers:\n")
        for rel in legacy:
            print(f"  {rel}")
        print("\nOpenTofu ignores those entries. Delete the lock file and regenerate it as above,")
        print("keeping the same provider versions.")

    if missing or legacy:
        return 1

    print(f"OK - every active layer commits {LOCK_FILE} against registry.opentofu.org.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
