#!/usr/bin/env python3
"""Read-only GitHub identity checks before building AND before sending a bundle."""
from __future__ import annotations
import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(os.environ.get("SICKOS_SOURCE_ROOT", Path(__file__).resolve().parents[1])).resolve()
sys.path.insert(0, str(ROOT / "scripts"))
from release_decisions import parse_hold  # noqa: E402
from server_update_policy import should_deploy  # noqa: E402

PACK_VERSION = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?")
STABLE = re.compile(r"v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")


def require(ok, text):
    if not ok:
        raise ValueError(text)


def stable_version(tag):
    if not isinstance(tag, str):
        return None
    match = STABLE.fullmatch(tag)
    return tuple(map(int, match.groups())) if match else None


def hold(message):
    return parse_hold(message)["held"] or not should_deploy(message)


def verify_candidate(environment, sha, version, message, *, current_main=None, tag=None,
                     resolved_sha=None, release=None, releases=()):
    require(re.fullmatch(r"[0-9a-f]{40}", sha), "invalid source SHA")
    require(isinstance(version, str) and PACK_VERSION.fullmatch(version), "invalid pack version")
    if hold(message):
        return "held"
    if environment == "staging":
        return "eligible" if sha == current_main else "stale"
    require(environment == "production", "unknown environment")
    if stable_version(tag) is None:
        return "prerelease"
    require(tag == "v" + version, "release tag does not match pack version")
    require(resolved_sha == sha, "tag does not resolve to candidate SHA")
    require(type(release) is dict and release.get("tag_name") == tag and
            release.get("draft") is False and release.get("prerelease") is False and
            isinstance(release.get("published_at"), str) and bool(release["published_at"]) and
            type(release.get("id")) is int and release["id"] > 0,
            "release is not a verified published stable release")
    wanted = f"Sickos-{version}.mrpack"
    assets = [a for a in release.get("assets", []) if a.get("name") == wanted]
    require(len(assets) == 1 and assets[0].get("state") == "uploaded" and
            type(assets[0].get("size")) is int and assets[0]["size"] > 0 and
            type(assets[0].get("id")) is int and assets[0]["id"] > 0 and
            isinstance(assets[0].get("digest"), str) and
            re.fullmatch(r"sha256:[0-9a-f]{64}", assets[0]["digest"]), "missing/unverified canonical release asset")
    # Old stable releases cannot deploy even onto an empty production host.
    eligible = [stable_version(r.get("tag_name")) for r in releases if r.get("draft") is False
                and r.get("prerelease") is False and r.get("published_at")]
    eligible = [v for v in eligible if v is not None]
    require(stable_version(tag) in eligible, "release missing from stable release inventory")
    if stable_version(tag) != max(eligible):
        return "stale"
    return "eligible"


def gh(repo, endpoint, *args):
    result = subprocess.run(["gh", "api", f"repos/{repo}/{endpoint}", *args],
                            capture_output=True, check=True, text=True)
    return json.loads(result.stdout)


def resolve_tag(repo, tag):
    # API object peeling handles lightweight and annotated tags and does not
    # trust release.target_commitish, which can be a mutable branch name.
    obj = gh(repo, f"git/ref/tags/{tag}")["object"]
    for _ in range(8):
        if obj["type"] == "commit":
            return obj["sha"]
        require(obj["type"] == "tag", "tag does not reference commit")
        obj = gh(repo, f"git/tags/{obj['sha']}")["object"]
    raise ValueError("too many annotated tag layers")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--environment", choices=("staging", "production"), required=True)
    p.add_argument("--sha", required=True)
    p.add_argument("--tag", default="")
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    require(os.environ.get("GITHUB_REPOSITORY") == "brooswit-minecraft/sickos", "wrong repository")
    repo = os.environ["GITHUB_REPOSITORY"]
    actual = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    require(actual == a.sha, "checkout is not exact candidate SHA")
    message = subprocess.check_output(["git", "show", "-s", "--format=%B", "HEAD"], cwd=ROOT, text=True)
    pack = tomllib.loads((ROOT / "pack.toml").read_text())
    version = pack["version"]
    kwargs = {}
    release_id = None
    asset_id = None
    asset_digest = ""
    # Short-circuit hold and prerelease before network release lookup.
    if a.environment == "staging":
        kwargs["current_main"] = gh(repo, "git/ref/heads/main")["object"]["sha"]
    elif stable_version(a.tag) and not hold(message):
        kwargs["tag"] = a.tag
        kwargs["resolved_sha"] = resolve_tag(repo, a.tag)
        kwargs["release"] = gh(repo, f"releases/tags/{a.tag}")
        pages = gh(repo, "releases?per_page=100", "--paginate", "--slurp")
        kwargs["releases"] = [r for page in pages for r in page]
        release_id = kwargs["release"]["id"]
    else:
        kwargs["tag"] = a.tag
    decision = verify_candidate(a.environment, a.sha, version, message, **kwargs)
    if decision == "eligible" and a.environment == "production":
        asset = next(a for a in kwargs["release"]["assets"] if a["name"] == f"Sickos-{version}.mrpack")
        asset_id, asset_digest = asset["id"], asset["digest"][7:]
    with a.output.open("a") as out:
        out.write(f"decision={decision}\nversion={version}\nrelease_id={release_id or ''}\n"
                  f"asset_id={asset_id or ''}\nasset_digest={asset_digest}\n")
    print(f"{a.environment}: {decision}, {version}, {a.sha}")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"deployment gate failed: {error}", file=sys.stderr)
        raise SystemExit(1)
