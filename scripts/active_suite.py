#!/usr/bin/env python3
"""Generate and check the Active Mod Suite's packwiz packs.

active-suite/suite.toml is the only hand-edited file. This script turns it
into two separate packwiz packs, active-suite/stable and active-suite/preview.

    generate       rewrite both packs (needs packwiz)
    check          fail if the committed packs differ from the manifest
    verify         compare every pin with GitHub, Modrinth and the real files,
                   then check the mods' own declared dependencies
    check-mrpack   fail if an exported .mrpack holds anything but references
                   to the exact files the manifest names

Stdlib only.
"""

from __future__ import annotations

import argparse
import filecmp
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUITE_DIR = ROOT / "active-suite"
MANIFEST = SUITE_DIR / "suite.toml"
CHANNELS = ("stable", "preview")
ORGANIZATION = "brooswit-minecraft"
PACK_FORMAT = "packwiz:1.1.0"
ASSET_REGEX = r"^.+(?<!-api|-dev|-dev-preshadow|-sources)\\.jar$"
NEOFORGE_MAVEN = "https://maven.neoforged.net/releases/net/neoforged/neoforge"
USER_AGENT = "active-suite-check"

GITHUB_FIELDS = {"id", "name", "channels", "repository", "tag", "commit",
                 "prerelease", "filename", "sha256"}
MODRINTH_FIELDS = {"id", "name", "channels", "project", "version", "filename",
                   "url", "sha512"}


class SuiteError(Exception):
    """The manifest, a pack or an upstream record is not what it must be."""


def require(condition, message):
    if not condition:
        raise SuiteError(message)


# ------------------------------------------------------------------ manifest

def load_manifest(path=MANIFEST):
    with open(path, "rb") as handle:
        suite = tomllib.load(handle)
    validate_manifest(suite)
    return suite


def github_url(entry):
    return (f"https://github.com/{entry['repository']}/releases/download/"
            f"{entry['tag']}/{urllib.parse.quote(entry['filename'])}")


def modrinth_url(entry):
    return (f"https://cdn.modrinth.com/data/{entry['project']}/versions/"
            f"{entry['version']}/{urllib.parse.quote(entry['filename'])}")


def _validate_common(entry, fields, kind):
    label = f"{kind} entry {entry.get('id', '?')!r}"
    require(set(entry) == fields,
            f"{label}: missing {sorted(fields - set(entry))}, unknown {sorted(set(entry) - fields)}")
    require(re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", entry["id"]), f"{label}: bad id")
    require(re.fullmatch(r"[A-Za-z0-9 ]+", entry["name"]), f"{label}: bad name")
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._+-]*\.jar", entry["filename"]),
            f"{label}: filename must be a plain .jar name")
    channels = entry["channels"]
    require(channels and len(set(channels)) == len(channels) and set(channels) <= set(CHANNELS),
            f"{label}: channels must be some of {CHANNELS}")
    return label


def validate_manifest(suite):
    require(suite.get("format") == 1, "suite.toml: unsupported format")
    require(set(suite.get("channels", {})) == set(CHANNELS),
            f"suite.toml: needs exactly the channels {CHANNELS}")
    require(re.fullmatch(r"\d+\.\d+\.\d+", suite.get("version", "")),
            "suite.toml: version must be MAJOR.MINOR.PATCH")
    for channel in CHANNELS:
        require(re.fullmatch(r"\d+(\.\d+)+", suite["channels"][channel].get("neoforge", "")),
                f"suite.toml: channel {channel} needs an exact neoforge version")

    for entry in suite.get("github", []):
        label = _validate_common(entry, GITHUB_FIELDS, "github")
        require(re.fullmatch(re.escape(ORGANIZATION) + r"/[a-z0-9-]+", entry["repository"]),
                f"{label}: repository must be in {ORGANIZATION}")
        require(re.fullmatch(r"v\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?", entry["tag"]), f"{label}: bad tag")
        require(re.fullmatch(r"[0-9a-f]{40}", entry["commit"]), f"{label}: commit must be a full SHA")
        require(re.fullmatch(r"[0-9a-f]{64}", entry["sha256"]), f"{label}: bad sha256")
        require(isinstance(entry["prerelease"], bool), f"{label}: prerelease must be true or false")
        require("-" not in entry["tag"] or entry["prerelease"],
                f"{label}: tag {entry['tag']} is a prerelease version, so prerelease must be true")
        require(not (entry["prerelease"] and "stable" in entry["channels"]),
                f"{label}: {entry['tag']} is a prerelease, which stable never includes")

    for entry in suite.get("modrinth", []):
        label = _validate_common(entry, MODRINTH_FIELDS, "modrinth")
        require(re.fullmatch(r"[0-9a-f]{128}", entry["sha512"]), f"{label}: bad sha512")
        require(entry["url"] == modrinth_url(entry),
                f"{label}: url must be the project's own file on cdn.modrinth.com")

    for channel in CHANNELS:
        entries = entries_for(suite, channel)
        require(entries, f"channel {channel} has no mods")
        for field in ("id", "filename"):
            values = [entry[field] for entry in entries]
            repeated = sorted({value for value in values if values.count(value) > 1})
            require(not repeated, f"channel {channel}: repeated {field} {repeated}")


def entries_for(suite, channel):
    return [entry for kind in ("github", "modrinth") for entry in suite.get(kind, [])
            if channel in entry["channels"]]


def is_ours(entry):
    return "repository" in entry


def file_url(entry):
    return github_url(entry) if is_ours(entry) else entry["url"]


def pinned_hash(entry):
    return ("sha256", entry["sha256"]) if is_ours(entry) else ("sha512", entry["sha512"])


def pack_name(suite, channel):
    return f"{suite['name']} ({channel})"


def pack_version(suite, channel):
    return suite["version"] + ("" if channel == "stable" else f"-{channel}")


# ---------------------------------------------------------------- generation

def render_pin(entry):
    hash_format, digest = pinned_hash(entry)
    head = (f'name = "{entry["name"]}"\n'
            f'filename = "{entry["filename"]}"\n'
            'side = "both"\n\n'
            '[download]\n'
            f'url = "{file_url(entry)}"\n'
            f'hash-format = "{hash_format}"\n'
            f'hash = "{digest}"\n\n'
            '[update]\n')
    if is_ours(entry):
        return head + ('[update.github]\n'
                       f'branch = "{entry["commit"]}"\n'
                       f'regex = "{ASSET_REGEX}"\n'
                       f'slug = "{entry["repository"]}"\n'
                       f'tag = "{entry["tag"]}"\n')
    return head + ('[update.modrinth]\n'
                   f'mod-id = "{entry["project"]}"\n'
                   f'version = "{entry["version"]}"\n')


def render_pack(suite, channel):
    # packwiz fills in the index hash on refresh.
    return (f'name = "{pack_name(suite, channel)}"\n'
            f'author = "{suite["author"]}"\n'
            f'version = "{pack_version(suite, channel)}"\n'
            f'pack-format = "{PACK_FORMAT}"\n\n'
            '[index]\nfile = "index.toml"\nhash-format = "sha256"\nhash = ""\n\n'
            '[versions]\n'
            f'minecraft = "{suite["minecraft"]}"\n'
            f'neoforge = "{suite["channels"][channel]["neoforge"]}"\n')


def write_pack(suite, channel, directory, packwiz):
    mods = directory / "mods"
    mods.mkdir(parents=True)
    for entry in entries_for(suite, channel):
        (mods / f"{entry['id']}.pw.toml").write_text(render_pin(entry), encoding="utf-8")
    (directory / "pack.toml").write_text(render_pack(suite, channel), encoding="utf-8")
    (directory / "index.toml").write_text('hash-format = "sha256"\n', encoding="utf-8")
    result = subprocess.run([str(packwiz), "refresh"], cwd=directory, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    require(result.returncode == 0, f"packwiz refresh failed for {channel}:\n{result.stdout}")


def generate(suite, output, packwiz):
    for channel in CHANNELS:
        with tempfile.TemporaryDirectory(prefix="active-suite-") as temporary:
            fresh = Path(temporary) / channel
            write_pack(suite, channel, fresh, packwiz)
            target = output / channel
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(fresh, target)


def relative_files(directory):
    return {path.relative_to(directory).as_posix() for path in directory.rglob("*") if path.is_file()}


def differences(expected, actual):
    want, have = relative_files(expected), relative_files(actual) if actual.is_dir() else set()
    problems = [f"missing {name}" for name in sorted(want - have)]
    problems += [f"unexpected {name}" for name in sorted(have - want)]
    problems += [f"changed {name}" for name in sorted(want & have)
                 if not filecmp.cmp(expected / name, actual / name, shallow=False)]
    return problems


def check(suite, committed, packwiz):
    problems = []
    with tempfile.TemporaryDirectory(prefix="active-suite-") as temporary:
        for channel in CHANNELS:
            fresh = Path(temporary) / channel
            write_pack(suite, channel, fresh, packwiz)
            problems += [f"{channel}: {problem}" for problem in differences(fresh, committed / channel)]
    require(not problems, "committed packs do not match suite.toml; run `make active-suite` and commit:\n  "
            + "\n  ".join(problems))


# -------------------------------------------------------------------- verify

def fetch(url, headers=None, method="GET"):
    request = urllib.request.Request(url, method=method,
                                     headers={"User-Agent": USER_AGENT, **(headers or {})})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code < 500 or attempt == 2:
                raise SuiteError(f"{url}: HTTP {error.code}") from error
        except OSError as error:
            if attempt == 2:
                raise SuiteError(f"{url}: {error}") from error
        time.sleep(2 * (attempt + 1))


def github_api(path):
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return json.loads(fetch(f"https://api.github.com/{path}", headers))


def modrinth_api(path):
    return json.loads(fetch(f"https://api.modrinth.com/v2/{path}"))


def check_github_record(entry, release, commit_sha):
    label = f"{entry['id']} {entry['tag']}"
    require(release.get("tag_name") == entry["tag"], f"{label}: GitHub returned another tag")
    require(release.get("draft") is False, f"{label}: the GitHub release is a draft")
    require(release.get("prerelease") is entry["prerelease"],
            f"{label}: GitHub says prerelease={release.get('prerelease')}, "
            f"the manifest says {entry['prerelease']}")
    require(commit_sha == entry["commit"], f"{label}: tag points at {commit_sha}, not {entry['commit']}")
    assets = [asset for asset in release.get("assets", []) if asset["name"] == entry["filename"]]
    require(len(assets) == 1, f"{label}: expected one asset {entry['filename']}, found {len(assets)}")
    require(assets[0].get("digest") == f"sha256:{entry['sha256']}",
            f"{label}: GitHub's digest is {assets[0].get('digest')}")
    require(assets[0].get("browser_download_url") == github_url(entry),
            f"{label}: GitHub's download address is {assets[0].get('browser_download_url')}")


def check_modrinth_record(entry, version, minecraft):
    label = f"{entry['id']} {entry['version']}"
    require(version.get("id") == entry["version"] and version.get("project_id") == entry["project"],
            f"{label}: Modrinth returned another project or version")
    require(version.get("status") == "listed", f"{label}: status is {version.get('status')}")
    require("neoforge" in version.get("loaders", []), f"{label}: not a NeoForge build")
    require(minecraft in version.get("game_versions", []), f"{label}: not for Minecraft {minecraft}")
    require("stable" not in entry["channels"] or version.get("version_type") == "release",
            f"{label}: Modrinth marks it {version.get('version_type')}, which stable never includes")
    files = [item for item in version.get("files", []) if item["filename"] == entry["filename"]]
    require(len(files) == 1, f"{label}: expected one file {entry['filename']}, found {len(files)}")
    require(files[0]["url"] == entry["url"], f"{label}: Modrinth's address is {files[0]['url']}")
    require(files[0]["hashes"].get("sha512") == entry["sha512"],
            f"{label}: Modrinth's sha512 is {files[0]['hashes'].get('sha512')}")


def check_file(entry, data):
    hash_format, expected = pinned_hash(entry)
    actual = hashlib.new(hash_format, data).hexdigest()
    require(actual == expected, f"{entry['id']}: downloaded file has {hash_format} {actual}, pinned {expected}")


def dependency_checker():
    """The repository's existing dependency checker, used as a library."""
    path = ROOT / "scripts" / "dependency_closure_check.py"
    spec = importlib.util.spec_from_file_location("dependency_closure_check", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_dependencies(suite, channel, files, checker=None):
    """Every required dependency must be in this channel, in range. Unlike the
    whole-pack check, a NeoForge or Minecraft range that excludes this
    channel's version is an error here: we choose both versions ourselves."""
    checker = checker or dependency_checker()
    jars = [checker.load_jar(entry["filename"], files[entry["id"]]) for entry in entries_for(suite, channel)]
    versions = {"minecraft": suite["minecraft"], "neoforge": suite["channels"][channel]["neoforge"]}
    rows, notes = checker.analyze(jars, versions)
    problems = [f"{row['owner']} needs {row['dep']} {row['range']}: {row['status']}, {row['detail']}"
                for row in rows if row["status"] not in ("satisfied", "platform")]
    require(not problems + notes, f"{channel}: dependency problems:\n  " + "\n  ".join(problems + notes))
    return [row for row in rows if row["status"] == "satisfied"]


def verify(suite, download_dir=None):
    files = {}
    for entry in suite.get("github", []):
        repository, tag = entry["repository"], entry["tag"]
        release = github_api(f"repos/{repository}/releases/tags/{tag}")
        commit = github_api(f"repos/{repository}/commits/{tag}")["sha"]
        check_github_record(entry, release, commit)
        files[entry["id"]] = fetch(github_url(entry))
        check_file(entry, files[entry["id"]])
        print(f"OK    {entry['id']} {tag}: official release file, sha256 {entry['sha256']}")
    for entry in suite.get("modrinth", []):
        check_modrinth_record(entry, modrinth_api(f"version/{entry['version']}"), suite["minecraft"])
        files[entry["id"]] = fetch(entry["url"])
        check_file(entry, files[entry["id"]])
        print(f"OK    {entry['id']}: author's Modrinth file, sha512 {entry['sha512'][:16]}...")
    for channel in CHANNELS:
        neoforge = suite["channels"][channel]["neoforge"]
        fetch(f"{NEOFORGE_MAVEN}/{neoforge}/neoforge-{neoforge}-installer.jar", method="HEAD")
        satisfied = check_dependencies(suite, channel, files)
        print(f"OK    {channel}: {len(entries_for(suite, channel))} mods on NeoForge {neoforge}, "
              f"{len(satisfied)} required dependencies satisfied")
    if download_dir:
        # For check-mrpack in the same job. Never commit or upload this folder.
        download_dir.mkdir(parents=True, exist_ok=True)
        for kind in ("github", "modrinth"):
            for entry in suite.get(kind, []):
                (download_dir / entry["filename"]).write_bytes(files[entry["id"]])


# -------------------------------------------------------------- check-mrpack

def check_mrpack(suite, channel, mrpack, jars):
    with zipfile.ZipFile(mrpack) as archive:
        names = [name for name in archive.namelist() if not name.endswith("/")]
        require(names == ["modrinth.index.json"],
                f"{mrpack.name}: must hold only modrinth.index.json, found {names}")
        index = json.loads(archive.read("modrinth.index.json"))
    require(index.get("formatVersion") == 1 and index.get("game") == "minecraft",
            f"{mrpack.name}: not a Minecraft modpack index")
    require(index.get("name") == pack_name(suite, channel), f"{mrpack.name}: name is {index.get('name')!r}")
    require(index.get("versionId") == pack_version(suite, channel),
            f"{mrpack.name}: version is {index.get('versionId')!r}")
    require(index.get("dependencies") == {"minecraft": suite["minecraft"],
                                          "neoforge": suite["channels"][channel]["neoforge"]},
            f"{mrpack.name}: game versions are {index.get('dependencies')}")
    expected = {}
    for entry in entries_for(suite, channel):
        data = (jars / entry["filename"]).read_bytes()
        check_file(entry, data)
        expected[f"mods/{entry['filename']}"] = ([file_url(entry)], hashlib.sha512(data).hexdigest())
    actual = {item["path"]: ([urllib.parse.quote(urllib.parse.unquote(url), safe=":/")
                              for url in item["downloads"]], item["hashes"]["sha512"])
              for item in index["files"]}
    require(len(index["files"]) == len(actual), f"{mrpack.name}: repeated paths")
    require(actual == expected, f"{mrpack.name}: files differ from suite.toml: "
            f"{sorted(name for name in set(actual) | set(expected) if actual.get(name) != expected.get(name))}")


# ----------------------------------------------------------------------- CLI

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("generate", "check"):
        command = commands.add_parser(name)
        command.add_argument("--packwiz", required=True, type=Path)
    verify_command = commands.add_parser("verify")
    verify_command.add_argument("--download-dir", type=Path)
    mrpack_command = commands.add_parser("check-mrpack")
    mrpack_command.add_argument("--channel", required=True, choices=CHANNELS)
    mrpack_command.add_argument("--mrpack", required=True, type=Path)
    mrpack_command.add_argument("--jars", required=True, type=Path, help="folder from verify --download-dir")
    args = parser.parse_args(argv)

    try:
        suite = load_manifest()
        if args.command == "generate":
            generate(suite, SUITE_DIR, args.packwiz.resolve())
        elif args.command == "check":
            check(suite, SUITE_DIR, args.packwiz.resolve())
        elif args.command == "verify":
            verify(suite, args.download_dir)
        else:
            check_mrpack(suite, args.channel, args.mrpack, args.jars)
    except (SuiteError, OSError, KeyError, ValueError, zipfile.BadZipFile) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(f"OK: {args.command}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
