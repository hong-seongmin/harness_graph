from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]


def run(cmd: list[str]) -> None:
    print("+", " ".join(cmd))
    subprocess.run(cmd, check=True)


def download(url: str, dest: pathlib.Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 0:
        print(f"skip existing {dest}")
        return

    print(f"download {url} -> {dest}")
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            dest.write_bytes(response.read())
    except Exception as exc:
        marker = dest.with_suffix(dest.suffix + ".url")
        marker.write_text(f"{url}\nFAILED: {exc}\n", encoding="utf-8")
        print(f"failed, wrote {marker}", file=sys.stderr)


def clone_or_update(url: str, dest: pathlib.Path, full_history: bool) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)

    if dest.exists():
        if (dest / ".git").exists():
            run(["git", "-C", str(dest), "fetch", "--all", "--tags", "--prune"])
            return
        raise RuntimeError(f"Destination exists but is not a git repo: {dest}")

    if full_history:
        run(["git", "clone", url, str(dest)])
    else:
        run(["git", "clone", "--depth", "1", url, str(dest)])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default="research/sources.json")
    parser.add_argument(
        "--mode",
        choices=["all", "papers", "docs", "repos"],
        default="all",
    )
    args = parser.parse_args()

    manifest_path = ROOT / args.manifest
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    if args.mode in {"all", "papers"}:
        for paper in manifest.get("papers", []):
            download(paper["pdf_url"], ROOT / paper["local"])

    if args.mode in {"all", "docs"}:
        for doc in manifest.get("docs", []):
            download(doc["url"], ROOT / doc["local"])

    if args.mode in {"all", "repos"}:
        for repo in manifest.get("repos", []):
            clone_or_update(repo["url"], ROOT / repo["local"], bool(repo.get("full_history")))


if __name__ == "__main__":
    main()
