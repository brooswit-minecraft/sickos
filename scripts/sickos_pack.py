#!/usr/bin/env python3
"""Generate and check the Sickos pack in the repository root.

pack/roster.toml is the only hand-edited list of mods. The pack, Minecraft and
NeoForge versions come from pack.toml.

    generate       rewrite mods/, the two manifests and the packwiz index
    check          fail if anything committed differs from the roster (offline)
    verify         compare every pin with GitHub, Modrinth, CurseForge and the files,
                   then check the ids and dependencies inside the jars
    check-mrpack   fail if the exported .mrpack holds anything but references
                   to the exact files the roster names, plus the pack's config

Stdlib only. Shares its download and record checks with active_suite.py.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import http.cookiejar
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import active_suite as suite_tool  # noqa: E402
import find_pack_references  # noqa: E402
import github_release_identity  # noqa: E402
from active_suite import SuiteError, file_url, is_ours, pinned_hash, require  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ROSTER = "pack/roster.toml"
SIDES = ("client", "server")

# John's list. Everything else in the pack is a library one of these requires.
ALLOWED = frozenset("""
    layered-blocks layered-block-slopes layered-block-generation
    layered-block-vanilla-immersion layered-blocks-flowing-fluids-immersion
    dynamic-atmosphere flowing-fluids dynamic-immersive-vehicles
    immersive-vehicles mts-official-content-pack sable nether-depths freeterraforged
    create create-diesel-generators power-grid
    dynamic-backpacks dynamic-despawn dynamic-contracts
    pams-harvestcraft-2-food-core pams-harvestcraft-2-crops
    pams-harvestcraft-2-trees pams-harvestcraft-2-food-extended
    dynamic-foliage eminus sodium xaeros-minimap xaeros-world-map
    default-options
    unu-civilian-pack unu-parts-pack trin-civil-pack trin-part-pack belroft-transport-empire
""".split())
# The staging trial's vehicle packs. Once they are gone, a world loses their cars and items for
# good, so none may leave before a clean look at the staging world is committed.
TRIAL_PACKS = frozenset("unu-civilian-pack unu-parts-pack trin-civil-pack trin-part-pack "
                        "belroft-transport-empire".split())
WORLD_INVENTORY = "pack/world-inventory.json"
# Optional first-party split release. This does not add a pin: only the reviewed
# pair of published, independently hashed artifacts can be listed.
SPLIT_ID = "sickos-observability"
SPLIT_REPOSITORY = "brooswit-minecraft/sickos-observability"
# One specifically approved first-party client-only mod. Optional until the
# canonical public release is verified and pinned; never a generic side exception.
OPTIMIZER_ID = "sickos-optimize-client"
OPTIMIZER_REPOSITORY = "brooswit-minecraft/sickos-optimize-client"
OPTIMIZER_MOD_ID = "sickosoptimizeclient"
OPTIMIZER_REPOSITORY_ID = 1515848453
CLIENT_ONLY = frozenset({"eminus", "sodium", "xaeros-minimap", "xaeros-world-map", "default-options"})

# The pack's own settings. Anything else in these folders is a leftover.
CONFIG_FOLDERS = ("config", "defaultconfigs", "resourcepacks", "shaderpacks")
CONFIG_FILES = ("config/netherdepths-overlay-server.toml",
                # Default Options seeds these on the client only, if the destination is absent.
                # They are inert on the dedicated server (Default Options is client-only).
                "config/defaultoptions/options.txt",
                "config/defaultoptions/extra/config/eminus.json")

COMMON = {"id", "name", "side", "filename", "mods", "bundled"}
GITHUB_FIELDS = COMMON | {"repository", "tag", "commit", "prerelease", "sha256"}
# Public release snapshots retain the original build identity without requiring
# access to the private source repository during a pack verification.
SNAPSHOT_FIELD = "release-snapshot"
SNAPSHOT_FIELDS = {"source-repository-id", "source-commit", "source-tree",
                   "source-release-id", "source-asset-id", "provenance-sha256"}
MODRINTH_FIELDS = COMMON | {"project", "version", "release", "url", "sha512"}
CURSEFORGE_FIELDS = COMMON | {"project", "slug", "file", "release", "url", "sha512"}
FIELDS = {"github": GITHUB_FIELDS, "modrinth": MODRINTH_FIELDS, "curseforge": CURSEFORGE_FIELDS,
          "library": MODRINTH_FIELDS | {"needed-by"}}


# -------------------------------------------------------------------- roster

def load_roster(root=ROOT):
    with open(root / ROSTER, "rb") as handle:
        roster = tomllib.load(handle)
    with open(root / "pack.toml", "rb") as handle:
        roster["pack"] = tomllib.load(handle)
    validate(roster)
    return roster


def entries(roster, side=None):
    found = [entry for kind in FIELDS for entry in roster.get(kind, [])]
    return [entry for entry in found if side is None or entry["side"] in ("both", side)]


def artifact_key(entry):
    """Unambiguous physical pin key; each side manifest still uses the logical mod id."""
    return f"{entry['id']}-{entry['side']}" if entry['id'] == SPLIT_ID else entry["id"]


def entry_sides(entry):
    return set(SIDES) if entry["side"] == "both" else {entry["side"]}


def is_curseforge(entry):
    return "file" in entry


def curseforge_url(entry):
    """CurseForge's own address for a file; its folders are the file's number."""
    return (f"https://mediafilez.forgecdn.net/files/{entry['file'] // 1000}/{entry['file'] % 1000}/"
            f"{urllib.parse.quote(entry['filename'])}")


def version_of(entry):
    return entry["tag"].removeprefix("v") if is_ours(entry) else entry["release"]


def validate(roster):
    require(roster.get("format") == 1, "roster.toml: unsupported format")
    require(set(roster) <= {"format", "pack", *FIELDS}, f"roster.toml: unknown sections in {sorted(roster)}")
    for kind, fields in FIELDS.items():
        for entry in roster.get(kind, []):
            label = f"{kind} entry {entry.get('id', '?')!r}"
            allowed = fields | ({SNAPSHOT_FIELD} if kind == "github" else set())
            require(fields <= set(entry) <= allowed, f"{label}: missing {sorted(fields - set(entry))}, "
                    f"unknown {sorted(set(entry) - allowed)}")
            require(re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", entry["id"]), f"{label}: bad id")
            require(re.fullmatch(r"[A-Za-z0-9 ']+", entry["name"]), f"{label}: bad name")
            require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._+\[\]-]*\.jar", entry["filename"]),
                    f"{label}: filename must be a plain .jar name")
            require(entry["side"] in ("both", *SIDES), f"{label}: side must be both, client or server")
            require(entry["mods"] == sorted(set(entry["mods"])), f"{label}: mods must be sorted, without repeats")
            require(entry["bundled"] == sorted(set(entry["bundled"])),
                    f"{label}: bundled must be sorted, without repeats")
            if kind == "github":
                require((entry["id"] == SPLIT_ID and entry["repository"] == SPLIT_REPOSITORY) or
                        (entry["id"] != SPLIT_ID and entry["repository"] != SPLIT_REPOSITORY and re.fullmatch(re.escape(suite_tool.ORGANIZATION) + r"/[a-z0-9-]+", entry["repository"])),
                        f"{label}: repository is not permitted for this mod")
                require(re.fullmatch(r"v\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?", entry["tag"]), f"{label}: bad tag")
                require(re.fullmatch(r"[0-9a-f]{40}", entry["commit"]), f"{label}: commit must be a full SHA")
                require(re.fullmatch(r"[0-9a-f]{64}", entry["sha256"]), f"{label}: bad sha256")
                if SNAPSHOT_FIELD in entry:
                    validate_snapshot(entry[SNAPSHOT_FIELD], label)
                # The explicitly experimental split v0.1.0 has a plain tag but GitHub
                # labels its release a prerelease. Keep the original convention elsewhere;
                # check_github_record verifies the actual flag and immutable tag on download.
                experimental_split = entry["id"] == SPLIT_ID and entry["tag"] == "v0.1.0"
                require(entry["prerelease"] is (experimental_split or "-" in entry["tag"]),
                        f"{label}: prerelease must say whether {entry['tag']} is one")
            elif kind == "curseforge":
                require(re.fullmatch(r"[0-9a-f]{128}", entry["sha512"]), f"{label}: bad sha512")
                require(all(type(entry[name]) is int and entry[name] > 0 for name in ("project", "file")),
                        f"{label}: project and file must be CurseForge numbers")
                require(entry["url"] == curseforge_url(entry),
                        f"{label}: url must be that file's own address on mediafilez.forgecdn.net")
            else:
                require(re.fullmatch(r"[0-9a-f]{128}", entry["sha512"]), f"{label}: bad sha512")
                require(entry["url"] == suite_tool.modrinth_url(entry),
                        f"{label}: url must be the project's own file on cdn.modrinth.com")

    listed = {entry["id"] for kind in ("github", "modrinth", "curseforge")
              for entry in roster.get(kind, [])}
    require(ALLOWED <= listed <= (ALLOWED | {SPLIT_ID, OPTIMIZER_ID}),
            f"roster.toml: differs from John's list: {sorted(listed ^ ALLOWED)}")
    every = entries(roster)
    optimizer = [entry for entry in every if entry["id"] == OPTIMIZER_ID
                 or entry.get("repository") == OPTIMIZER_REPOSITORY
                 or OPTIMIZER_MOD_ID in entry["mods"] or OPTIMIZER_MOD_ID in entry["bundled"]]
    if optimizer:
        require(len(optimizer) == 1, f"{OPTIMIZER_ID}: exactly one canonical client artifact; not bundled elsewhere")
        opt = optimizer[0]
        require(opt in roster.get("github", []) and opt["id"] == OPTIMIZER_ID and
                opt["repository"] == OPTIMIZER_REPOSITORY and opt["side"] == "client" and
                opt["mods"] == [OPTIMIZER_MOD_ID] and opt["bundled"] == [] and SNAPSHOT_FIELD not in opt and
                opt["filename"] == f"{OPTIMIZER_MOD_ID}-{opt['tag'][1:]}.jar",
                f"{OPTIMIZER_ID}: requires exact canonical client-only GitHub artifact and mod id")
    split = [entry for entry in every if entry["id"] == SPLIT_ID]
    if split:
        require(len(split) == 2 and {entry["side"] for entry in split} == set(SIDES) and
                all(entry in roster.get("github", []) and entry["repository"] == SPLIT_REPOSITORY for entry in split),
                f"{SPLIT_ID}: requires exactly one client and one server GitHub artifact")
        require(all(split[0][key] == split[1][key] for key in ("repository", "tag", "commit", "prerelease", "name", "mods"))
                and len(split[0]["mods"]) == 1,
                f"{SPLIT_ID}: artifacts must share the same project, release and single mod id")
        require(split[0]["sha256"] != split[1]["sha256"], f"{SPLIT_ID}: artifacts must have distinct bytes")
        mod_id = split[0]["mods"][0]
        require(all(mod_id not in entry["bundled"] for entry in every),
                f"{SPLIT_ID}: the split mod id must not be bundled inside another artifact")
    for field, values in (("artifact id", [artifact_key(e).lower() for e in every]),
                          ("filename", [e["filename"].lower() for e in every])):
        repeated = sorted({value for value in values if values.count(value) > 1})
        require(not repeated, f"roster.toml: repeated {field} {repeated}")
    for side in SIDES:
        group = entries(roster, side)
        for field, values in (("id", [e["id"] for e in group]), ("mod id", [m for e in group for m in e["mods"]])):
            repeated = sorted({value for value in values if values.count(value) > 1})
            require(not repeated, f"roster.toml: repeated {field} on {side}: {repeated}")
    require({entry["id"] for entry in roster["modrinth"] if entry["side"] == "client"} == CLIENT_ONLY
            and all(entry["side"] == "both" for entry in roster["github"] + roster["curseforge"] if entry["id"] not in {SPLIT_ID, OPTIMIZER_ID})
            and all(entry["side"] in ("client", "both") for entry in roster["modrinth"]),
            f"roster.toml: exactly {sorted(CLIENT_ONLY)} are client-only, apart from the optional split release and {OPTIMIZER_ID}")
    sides = {entry["id"]: set() for entry in every}
    for entry in every:
        sides[entry["id"]].update(entry_sides(entry))
    for entry in roster.get("library", []):
        needed = entry["needed-by"]
        require(needed and set(needed) <= set(sides) - {entry["id"]},
                f"library {entry['id']!r}: needed-by must name mods in this pack")
        want_sides = set().union(*(sides[name] for name in needed))
        want = "both" if want_sides == set(SIDES) else next(iter(want_sides))
        require(entry["side"] == want, f"library {entry['id']!r}: side must be {want}, like the mods that need it")


def validate_snapshot(snapshot, label):
    require(isinstance(snapshot, dict) and set(snapshot) == SNAPSHOT_FIELDS,
            f"{label}: release-snapshot must contain exactly {sorted(SNAPSHOT_FIELDS)}")
    for key in ("source-repository-id", "source-release-id", "source-asset-id"):
        require(type(snapshot[key]) is int and snapshot[key] > 0,
                f"{label}: release-snapshot {key} must be a positive id")
    for key, length in (("source-commit", 40), ("source-tree", 40), ("provenance-sha256", 64)):
        require(isinstance(snapshot[key], str) and re.fullmatch(rf"[0-9a-f]{{{length}}}", snapshot[key]),
                f"{label}: release-snapshot {key} must be a full SHA")


# ---------------------------------------------------------------- generation

def render_pin(entry):
    # No [update] table on purpose: the automatic mod updaters only follow pins
    # that have one, so they can't move these.
    hash_format, digest = pinned_hash(entry)
    return (f'name = "{entry["name"]}"\n'
            f'filename = "{entry["filename"]}"\n'
            f'side = "{entry["side"]}"\n\n'
            '[download]\n'
            f'url = "{file_url(entry)}"\n'
            f'hash-format = "{hash_format}"\n'
            f'hash = "{digest}"\n')


def source_page(entry):
    if is_ours(entry):
        return f"https://github.com/{entry['repository']}/releases/tag/{entry['tag']}"
    if is_curseforge(entry):
        return f"https://www.curseforge.com/minecraft/mc-mods/{entry['slug']}/files/{entry['file']}"
    return f"https://modrinth.com/mod/{entry['project']}/version/{entry['version']}"


def render_manifest(roster, side, root):
    pack = roster["pack"]
    mods = []
    library_ids = {entry["id"] for entry in roster.get("library", [])}
    for entry in sorted(entries(roster, side), key=lambda item: item["id"]):
        hash_format, digest = pinned_hash(entry)
        row = {"id": entry["id"], "name": entry["name"], "version": version_of(entry), "side": entry["side"],
               "prerelease": entry.get("prerelease", False), "file": f"mods/{entry['filename']}",
               "url": file_url(entry), hash_format: digest, "source": source_page(entry)}
        if entry["id"] in library_ids:
            row["neededBy"] = entry["needed-by"]
        mods.append(row)
    manifest = {
        "name": pack["name"], "version": pack["version"], "side": side,
        "minecraft": pack["versions"]["minecraft"], "neoforge": pack["versions"]["neoforge"], "java": 21,
        "mods": mods,
        "config": [{"file": name, "sha256": hashlib.sha256((root / name).read_bytes()).hexdigest()}
                   for name in CONFIG_FILES],
    }
    return json.dumps(manifest, indent=2) + "\n"


def expected_files(roster, root):
    files = {f"mods/{artifact_key(entry)}.pw.toml": render_pin(entry) for entry in entries(roster)}
    files |= {f"pack/{side}-manifest.json": render_manifest(roster, side, root) for side in SIDES}
    return files


def generate(root, packwiz):
    files = expected_files(load_roster(root), root)
    shutil.rmtree(root / "mods", ignore_errors=True)
    (root / "mods").mkdir()
    for name, text in files.items():
        (root / name).write_text(text, encoding="utf-8")
    # packwiz keeps this flag for files the index already lists.
    (root / "index.toml").write_text('hash-format = "sha256"\n' + "".join(
        f'\n[[files]]\nfile = "{name}"\nhash = ""\npreserve = true\n' for name in CONFIG_FILES), encoding="utf-8")
    result = subprocess.run([str(packwiz), "refresh"], cwd=root, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    require(result.returncode == 0, f"packwiz refresh failed:\n{result.stdout}")


# --------------------------------------------------------------------- check

def check_world_inventory(roster, root):
    """Every release and deployment runs this too. It only refuses; it never removes anything."""
    gone = sorted(TRIAL_PACKS - {entry["id"] for entry in entries(roster)})
    if not gone:
        return
    path = root / WORLD_INVENTORY
    require(path.is_file(), f"{gone} can't leave the pack yet: {WORLD_INVENTORY} is missing; "
            "see docs/two-pack-release-plan.md")
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise SuiteError(f"{WORLD_INVENTORY}: {error}") from error
    reason = find_pack_references.refusal(result)
    require(reason is None, f"{gone} can't leave the pack yet: {WORLD_INVENTORY}: {reason}")


def check(root=ROOT):
    """Everything that can be proven from the committed files alone."""
    roster = load_roster(root)
    check_world_inventory(roster, root)
    expected = expected_files(roster, root)
    problems = [f"{name} is missing or differs from the roster" for name, text in expected.items()
                if not (root / name).is_file() or (root / name).read_text(encoding="utf-8") != text]
    present = {path.relative_to(root).as_posix() for path in (root / "mods").rglob("*") if path.is_file()}
    problems += [f"{name} is not in the roster" for name in
                 sorted(present - {name for name in expected if name.startswith("mods/")})]
    settings = {path.relative_to(root).as_posix() for folder in CONFIG_FOLDERS
                for path in (root / folder).rglob("*") if path.is_file()}
    problems += [f"{name} is not one of the pack's settings" for name in sorted(settings ^ set(CONFIG_FILES))]

    index_data = (root / "index.toml").read_bytes()
    index = tomllib.loads(index_data.decode("utf-8"))
    require(index.get("hash-format") == "sha256", "index.toml: unexpected hash format")
    indexed = {item["file"]: item for item in index["files"]}
    want = {name for name in expected if name.startswith("mods/")} | set(CONFIG_FILES)
    problems += [f"index.toml and the pack disagree about {name}" for name in sorted(set(indexed) ^ want)]
    for name in sorted(want & set(indexed)):
        if (root / name).is_file() and hashlib.sha256((root / name).read_bytes()).hexdigest() != indexed[name]["hash"]:
            problems.append(f"index.toml has an old hash for {name}")
    for name in CONFIG_FILES:
        if not indexed.get(name, {}).get("preserve"):
            problems.append(f"index.toml: {name} needs preserve = true, so an update keeps the player's settings")
    if roster["pack"]["index"]["hash"] != hashlib.sha256(index_data).hexdigest():
        problems.append("pack.toml has an old hash for index.toml")
    require(not problems, "the pack does not match pack/roster.toml; run `make pack` and commit:\n  "
            + "\n  ".join(problems))


# -------------------------------------------------------------------- verify

def check_curseforge_record(entry, found):
    require(found == file_url(entry), f"{entry['id']}: CurseForge gives {found} for project "
            f"{entry['project']}, file {entry['file']}, the roster says {file_url(entry)}")


def curseforge_file(entry):
    """Where CurseForge's public download button for this project and file leads."""
    request = urllib.request.Request(
        f"https://www.curseforge.com/api/v1/mods/{entry['project']}/files/{entry['file']}/download",
        headers={"User-Agent": "sickos-pack-check"})
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    for attempt in range(3):
        try:
            with opener.open(request, timeout=60) as response:
                return response.geturl().split("?")[0]
        except OSError as error:
            if attempt == 2:
                raise SuiteError(f"{request.full_url}: {error}") from error
        time.sleep(2 * (attempt + 1))



def check_release_snapshot(entry, release, commit):
    """Verify the public release snapshot and pinned original-build receipt.

    The public tag remains independently checked by check_github_record. The
    sidecar is read only from the canonical release URL; its digest, source tree
    and identity are pinned, never resolved from private history or a mirror.
    Ordinary releases without a sidecar keep their existing verification path.
    """
    label = f"{entry['id']} {entry['tag']}"
    name = entry["filename"] + ".provenance.json"
    assets = release.get("assets", [])
    records = [asset for asset in assets if asset.get("name") == name]
    snapshot = entry.get(SNAPSHOT_FIELD)
    if snapshot is None:
        require(not records, f"{label}: public provenance exists but release-snapshot is not pinned")
        return
    validate_snapshot(snapshot, label)
    require(len(records) == 1, f"{label}: expected one provenance sidecar {name}, found {len(records)}")
    require((commit.get("commit") or {}).get("tree", {}).get("sha") == snapshot["source-tree"],
            f"{label}: public snapshot tree differs from the original pinned source tree")
    record = records[0]
    url = file_url(entry) + ".provenance.json"
    require(record.get("browser_download_url") == url,
            f"{label}: provenance download is not on the canonical release")
    digest = snapshot["provenance-sha256"]
    require(record.get("digest") == "sha256:" + digest,
            f"{label}: provenance metadata digest differs from the pin")
    raw = suite_tool.fetch(url)
    require(hashlib.sha256(raw).hexdigest() == digest,
            f"{label}: downloaded provenance digest differs from the pin")
    try:
        receipt = json.loads(raw)
    except (ValueError, UnicodeError) as error:
        raise SuiteError(f"{label}: malformed provenance JSON") from error
    require(isinstance(receipt, dict), f"{label}: provenance must be a JSON object")
    jar = next(asset for asset in assets if asset.get("name") == entry["filename"])
    expected = {
        "schema": 1, "filename": entry["filename"], "prerelease": entry["prerelease"],
        "public_release_tag": entry["tag"], "public_snapshot_commit": entry["commit"],
        "sha256": entry["sha256"], "size": jar.get("size"),
        "original_source_repository_id": snapshot["source-repository-id"],
        "source_commit": snapshot["source-commit"], "source_tree": snapshot["source-tree"],
        "source_release_id": snapshot["source-release-id"], "source_asset_id": snapshot["source-asset-id"],
        "source_tag": entry["tag"],
    }
    require(type(expected["size"]) is int and expected["size"] > 0,
            f"{label}: GitHub did not report a valid jar size")
    for key, value in expected.items():
        found = receipt.get(key)
        require(type(found) is type(value) and found == value,
                f"{label}: provenance {key} differs from the pinned release identity")

def check_optimizer_release(entry, release, commit):
    """This new-template release proves the public source tree and the exact jar.
    Unlike the older source-release-id format, release.json is its canonical receipt.
    """
    if entry["id"] != OPTIMIZER_ID:
        return
    label = f"{OPTIMIZER_ID} {entry['tag']}"
    repository = suite_tool.github_api(f"repos/{OPTIMIZER_REPOSITORY}")
    require(repository.get("id") == OPTIMIZER_REPOSITORY_ID and
            repository.get("full_name") == OPTIMIZER_REPOSITORY and
            repository.get("private") is False, f"{label}: wrong public repository identity")
    require(release.get("immutable") is True, f"{label}: release is not immutable")
    assets = release.get("assets", [])
    names = {entry["filename"], entry["filename"] + ".sha256", "release.json"}
    require(len(assets) == len(names) and {a.get("name") for a in assets} == names,
            f"{label}: expected the jar, checksum and canonical release receipt")
    prefix = f"https://github.com/{OPTIMIZER_REPOSITORY}/releases/download/{entry['tag']}/"
    def sidecar(name):
        asset = next(a for a in assets if a["name"] == name)
        require(asset.get("browser_download_url") == prefix + name, f"{label}: wrong {name} URL")
        data = suite_tool.fetch(prefix + name)
        require(len(data) <= 4096 and asset.get("digest") == "sha256:" + hashlib.sha256(data).hexdigest(),
                f"{label}: {name} digest mismatch")
        return data
    checksum = sidecar(entry["filename"] + ".sha256")
    require(checksum == f"{entry['sha256']}  {entry['filename']}\n".encode(),
            f"{label}: checksum does not name the pinned jar")
    record = json.loads(sidecar("release.json"))
    expected = {"schema": 1, "mod_id": OPTIMIZER_MOD_ID, "version": entry["tag"][1:],
                "repository": OPTIMIZER_REPOSITORY, "tag": entry["tag"],
                "source_tree": commit["commit"]["tree"]["sha"],
                "jar": {"name": entry["filename"], "sha256": entry["sha256"]}}
    require(type(record) is dict and type(record.get("schema")) is int and record == expected,
            f"{label}: release receipt does not match the public source tree and jar")


def fetch_entry(entry, minecraft):
    if is_ours(entry):
        repository, tag = entry["repository"], entry["tag"]
        release = suite_tool.github_api(f"repos/{repository}/releases/tags/{tag}")
        commit_ref = tag
        if SNAPSHOT_FIELD in entry or entry["id"] == OPTIMIZER_ID:
            # Resolve the explicit tag ref (including annotated tags), not a
            # similarly named branch or the release's mutable target_commitish.
            try:
                commit_ref = github_release_identity.resolve_tag_source_sha(
                    repository, tag, token=os.environ.get("GITHUB_TOKEN"))
            except github_release_identity.GithubIdentityError as error:
                raise SuiteError(str(error)) from error
            require(commit_ref == entry["commit"],
                    f"{entry['id']} {tag}: public snapshot tag points at {commit_ref}, not {entry['commit']}")
        commit = suite_tool.github_api(f"repos/{repository}/commits/{commit_ref}")
        suite_tool.check_github_record(entry, release, commit["sha"])
        check_release_snapshot(entry, release, commit)
        check_optimizer_release(entry, release, commit)
    elif is_curseforge(entry):
        check_curseforge_record(entry, curseforge_file(entry))
    else:
        version = suite_tool.modrinth_api(f"version/{entry['version']}")
        # One exact native Eminus beta is permitted for the staging trial, not arbitrary beta pins.
        eminus = (entry["id"] == "eminus" and entry["project"] == "3vsL7kut"
                  and entry["version"] == "TWqtkr70" and entry["side"] == "client"
                  and entry["sha512"] == "40621f0b6445a052d7e96bdbde43bad862d7a90def45bf16852f38629798d81eab8a9ab4289daca3a907d0d08d8c406f26aed4c614594bdf6c14834aadbd646c")
        if entry["id"] == "eminus":
            require(eminus and version.get("version_type") == "beta", "Eminus: not the reviewed native beta")
        suite_tool.check_modrinth_record({**entry, "channels": ["preview"] if eminus else ["stable"]}, version, minecraft)
        require(entry["release"] in version["version_number"],
                f"{entry['id']}: Modrinth calls it {version['version_number']}, not {entry['release']}")
    data = suite_tool.fetch(file_url(entry))
    suite_tool.check_file(entry, data)
    return data


def jar_ids(checker, jar):
    """The mod ids of the jar itself, and of every jar packed inside it."""
    every = list(checker.flatten(jar))
    own = sorted({mod["id"] for mod in every[0]["mods"]})
    return own, sorted({mod["id"] for nested in every[1:] for mod in nested["mods"]})


def check_split_artifact(entry, data):
    """Fail closed on opposite-side code and SDK packaging, independently of filenames.

    A hash/structure check cannot prove absence of every possible embedded credential;
    release source and artifact security review remain required before pinning.
    """
    if entry["id"] != SPLIT_ID:
        return
    prefix = "io/github/brooswitminecraft/observability/"
    with zipfile.ZipFile(io.BytesIO(data)) as jar:
        names = set(jar.namelist())
    client_code = any(n.startswith(prefix + "client/") and n.endswith(".class") for n in names)
    server_code = all(prefix + n + ".class" in names for n in ("DedicatedServerObservability", "TelemetryRuntime"))
    any_server_code = any(prefix + n + ".class" in names for n in ("DedicatedServerObservability", "TelemetryRuntime", "ObservabilityConfig"))
    sdk = any(re.search(r"(?:^|/)launchdarkly-java-server-sdk-\d[^/]*\.jar$", n.lower()) for n in names)
    sdk_classes = any("launchdarkly/" in n.lower() and n.endswith(".class") for n in names)
    nested = any(n.endswith(".jar") for n in names)
    if entry["side"] == "client":
        require(client_code and not any_server_code and not sdk and not sdk_classes and not nested,
                f"{artifact_key(entry)}: client artifact contains opposite-side code or nested SDK, or lacks client implementation")
    else:
        require(server_code and sdk and not client_code,
                f"{artifact_key(entry)}: server artifact lacks server implementation/SDK or contains client code")


def check_dependencies(roster, side, jars, checker):
    versions = dict(roster["pack"]["versions"])
    rows, notes = checker.analyze([jars[artifact_key(entry)] for entry in entries(roster, side)], versions)
    other = "CLIENT" if side == "server" else "SERVER"
    problems = [f"{row['owner']} needs {row['dep']} {row['range']}: {row['status']}, {row['detail']}"
                for row in rows if row["status"] not in ("satisfied", "platform")
                and str(row["side"]).upper() != other]
    require(not problems + notes, f"{side}: dependency problems:\n  " + "\n  ".join(problems + notes))
    return [row for row in rows if row["status"] == "satisfied"]


def verify(roster, download_dir=None):
    minecraft, neoforge = (roster["pack"]["versions"][name] for name in ("minecraft", "neoforge"))
    every = entries(roster)
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        files = dict(zip([artifact_key(entry) for entry in every],
                         pool.map(lambda entry: fetch_entry(entry, minecraft), every)))
    if download_dir:
        # For the later steps of the same job. Never commit or upload this folder.
        for entry in every:
            folder = download_dir / entry["side"]
            folder.mkdir(parents=True, exist_ok=True)
            (folder / entry["filename"]).write_bytes(files[artifact_key(entry)])

    checker = suite_tool.dependency_checker()
    jars, problems = {}, []
    for entry in every:
        check_split_artifact(entry, files[artifact_key(entry)])
        jars[artifact_key(entry)] = checker.load_jar(entry["filename"], files[artifact_key(entry)])
        own, bundled = jar_ids(checker, jars[artifact_key(entry)])
        print(f"OK    {artifact_key(entry)} {version_of(entry)}: official file, {pinned_hash(entry)[0]} "
              f"{pinned_hash(entry)[1][:16]}..., mods = {json.dumps(own)}, bundled = {json.dumps(bundled)}")
        if own != entry["mods"] or bundled != entry["bundled"]:
            problems.append(f"{artifact_key(entry)}: jar holds {own} and bundles {bundled}, "
                            f"the roster says {entry['mods']} and {entry['bundled']}")

    suite_tool.fetch(f"{suite_tool.NEOFORGE_MAVEN}/{neoforge}/neoforge-{neoforge}-installer.jar", method="HEAD")
    rows_by_side = {}
    for side in SIDES:
        rows = rows_by_side[side] = check_dependencies(roster, side, jars, checker)
        print(f"OK    {side}: {len(entries(roster, side))} mods on NeoForge {neoforge}, "
              f"{len(rows)} required dependencies satisfied")
    for entry in roster.get("library", []):
        provided = set(entry["mods"]) | set(entry["bundled"])
        # Attribute required dependencies on the side where the actual jar was installed.
        users = {other["id"] for side, rows in rows_by_side.items() for other in entries(roster, side)
                 if other["id"] != entry["id"]
                 and set(other["mods"]) & {row["owner"] for row in rows if row["dep"] in provided}}
        if users != set(entry["needed-by"]):
            problems.append(f"library {entry['id']}: really needed by {sorted(users)}, "
                            f"the roster says {entry['needed-by']}")
    require(not problems, "the files are not what the roster says:\n  " + "\n  ".join(problems))


# -------------------------------------------------------------- check-mrpack

def check_mrpack(roster, mrpack, jars, root=ROOT):
    pack = roster["pack"]
    with zipfile.ZipFile(mrpack) as archive:
        names = {name for name in archive.namelist() if not name.endswith("/")}
        want = {"modrinth.index.json"} | {f"overrides/{name}" for name in CONFIG_FILES}
        require(names == want, f"{mrpack.name}: unexpected contents: {sorted(names ^ want)}")
        for name in CONFIG_FILES:
            require(archive.read(f"overrides/{name}") == (root / name).read_bytes(),
                    f"{mrpack.name}: {name} differs")
        index = json.loads(archive.read("modrinth.index.json"))
    require(index.get("formatVersion") == 1 and index.get("game") == "minecraft",
            f"{mrpack.name}: not a Minecraft modpack index")
    require((index.get("name"), index.get("versionId")) == (pack["name"], pack["version"]),
            f"{mrpack.name}: is {index.get('name')!r} {index.get('versionId')!r}")
    require(index.get("dependencies") == dict(pack["versions"]),
            f"{mrpack.name}: game versions are {index.get('dependencies')}")
    expected = {}
    for entry in entries(roster):
        data = (jars / entry["side"] / entry["filename"]).read_bytes()
        suite_tool.check_file(entry, data)
        expected[f"mods/{entry['filename']}"] = (
            [file_url(entry)], hashlib.sha512(data).hexdigest(),
            {side: "required" if side in entry_sides(entry) else "unsupported" for side in SIDES})
    actual = {item["path"]: ([urllib.parse.quote(urllib.parse.unquote(url), safe=":/")
                              for url in item["downloads"]], item["hashes"]["sha512"], item.get("env"))
              for item in index["files"]}
    require(len(index["files"]) == len(actual), f"{mrpack.name}: repeated paths")
    wrong = sorted(name for name in set(actual) | set(expected) if actual.get(name) != expected.get(name))
    require(not wrong, f"{mrpack.name}: files differ from the roster: "
            + "; ".join(f"{name}: {actual.get(name)}" for name in wrong))


# ----------------------------------------------------------------------- CLI

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("generate").add_argument("--packwiz", required=True, type=Path)
    commands.add_parser("check")
    commands.add_parser("verify").add_argument("--download-dir", type=Path)
    mrpack_command = commands.add_parser("check-mrpack")
    mrpack_command.add_argument("--mrpack", required=True, type=Path)
    mrpack_command.add_argument("--jars", required=True, type=Path, help="folder from verify --download-dir")
    args = parser.parse_args(argv)
    try:
        if args.command == "generate":
            generate(ROOT, args.packwiz.resolve())
        elif args.command == "check":
            check()
        elif args.command == "verify":
            verify(load_roster(), args.download_dir)
        else:
            check_mrpack(load_roster(), args.mrpack, args.jars)
    except (SuiteError, OSError, KeyError, ValueError, zipfile.BadZipFile) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(f"OK: {args.command}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
