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
from active_suite import SuiteError, file_url as canonical_file_url, is_ours, pinned_hash, require  # noqa: E402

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
    passable-foliage distant-horizons xaeros-minimap xaeros-world-map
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
CLIENT_ONLY = frozenset({"distant-horizons", "xaeros-minimap", "xaeros-world-map", "default-options"})

# The pack's own settings. Anything else in these folders is a leftover.
CONFIG_FOLDERS = ("config", "defaultconfigs", "resourcepacks", "shaderpacks")
CONFIG_FILES = ("config/netherdepths-overlay-server.toml",
                # Default Options seeds these on the client only, if the destination is absent.
                # They are inert on the dedicated server (Default Options is client-only).
                "config/defaultoptions/options.txt",
                "config/defaultoptions/extra/config/DistantHorizons.toml")

COMMON = {"id", "name", "side", "filename", "mods", "bundled"}
GITHUB_FIELDS = COMMON | {"repository", "tag", "commit", "prerelease", "sha256"}
# Public binary-only distribution is explicitly pinned, separate from source coordinates.
MIRROR_REPOSITORY = "brooswit-minecraft/sickos-artifacts"
MIRROR_FIELDS = {"mirror_release_id", "mirror_asset_id", "mirror_provenance_asset_id", "mirror_provenance_sha256"}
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
            allowed = fields | MIRROR_FIELDS if kind == "github" and set(entry) & MIRROR_FIELDS else fields
            require(set(entry) == allowed, f"{label}: missing {sorted(allowed - set(entry))}, "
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
                if mirrored(entry):
                    require(all(type(entry[k]) is int and entry[k] > 0 for k in MIRROR_FIELDS - {"mirror_provenance_sha256"}), f"{label}: bad mirror identities")
                    require(re.fullmatch(r"[0-9a-f]{64}", entry["mirror_provenance_sha256"]), f"{label}: bad mirror provenance hash")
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
    require(listed in (ALLOWED, ALLOWED | {SPLIT_ID}),
            f"roster.toml: differs from John's list: {sorted(listed ^ ALLOWED)}")
    every = entries(roster)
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
            and all(entry["side"] == "both" for entry in roster["github"] + roster["curseforge"] if entry["id"] != SPLIT_ID)
            and all(entry["side"] in ("client", "both") for entry in roster["modrinth"]),
            f"roster.toml: exactly {sorted(CLIENT_ONLY)} are client-only, apart from the optional split release")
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


# ---------------------------------------------------------------- generation

def mirrored(entry):
    return "mirror_release_id" in entry


def mirror_tag(entry):
    return entry["id"] + "-" + entry["tag"]


def mirror_url(entry, filename):
    return f"https://github.com/{MIRROR_REPOSITORY}/releases/download/{mirror_tag(entry)}/{urllib.parse.quote(filename)}"


def file_url(entry):
    return mirror_url(entry, entry["filename"]) if mirrored(entry) else canonical_file_url(entry)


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
    if mirrored(entry):
        return f"https://github.com/{MIRROR_REPOSITORY}/releases/tag/{mirror_tag(entry)}"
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


def check_mirror_record(entry, release):
    """Pin the public release and assets without requiring private source credentials.

    The publishing controller verifies canonical private source/CI first. The roster
    retains those source coordinates and pins the immutable provenance bytes.
    """
    require(release.get("tag_name") == mirror_tag(entry) and type(release.get("id")) is int and release.get("id") == entry["mirror_release_id"] and
            release.get("draft") is False and release.get("prerelease") is entry["prerelease"] and
            isinstance(release.get("published_at"), str) and bool(release["published_at"]),
            f"{entry['id']}: mirror release identity/status mismatch")
    sizes = {}
    for name, identity, digest in ((entry["filename"], entry["mirror_asset_id"], entry["sha256"]),
            (entry["filename"] + ".provenance.json", entry["mirror_provenance_asset_id"], entry["mirror_provenance_sha256"])):
        assets = [a for a in release.get("assets", []) if a.get("name") == name]
        require(len(assets) == 1 and type(assets[0].get("id")) is int and assets[0].get("id") == identity and assets[0].get("digest") == "sha256:" + digest and
                assets[0].get("state") == "uploaded" and type(assets[0].get("size")) is int and assets[0]["size"] > 0 and
                assets[0].get("browser_download_url") == mirror_url(entry, name), f"{entry['id']}: mirror asset identity/hash mismatch: {name}")
        sizes[name] = assets[0]["size"]
    require(sizes[entry["filename"] + ".provenance.json"] <= 4096, f"{entry['id']}: oversized mirror provenance")
    return sizes


def check_mirror_provenance(entry, data):
    require(hashlib.sha256(data).hexdigest() == entry["mirror_provenance_sha256"], f"{entry['id']}: mirror provenance hash mismatch")
    require(len(data) <= 4096, f"{entry['id']}: oversized mirror provenance")
    def unique_object(pairs):
        values = {}
        for key, value in pairs:
            require(key not in values, f"{entry['id']}: duplicate mirror provenance field")
            values[key] = value
        return values
    try:
        proof = json.loads(data, object_pairs_hook=unique_object)
    except (ValueError, UnicodeDecodeError) as ex:
        raise SuiteError(f"{entry['id']}: invalid mirror provenance") from ex
    wanted = {"schema": 1, "source_repository": entry["repository"], "source_tag": entry["tag"],
              "source_commit": entry["commit"], "filename": entry["filename"], "sha256": entry["sha256"],
              "prerelease": entry["prerelease"]}
    require(type(proof) is dict and set(proof) == set(wanted) | {"source_release_id", "source_asset_id", "size"} and
            all(type(proof[k]) is type(v) and proof[k] == v for k, v in wanted.items()) and
            all(type(proof[k]) is int and proof[k] > 0 for k in ("source_release_id", "source_asset_id", "size")),
            f"{entry['id']}: mirror source provenance mismatch")
    return proof


def fetch_entry(entry, minecraft):
    if mirrored(entry):
        release = suite_tool.github_api(f"repos/{MIRROR_REPOSITORY}/releases/tags/{mirror_tag(entry)}")
        sizes = check_mirror_record(entry, release)
        provenance = entry["filename"] + ".provenance.json"
        proof_bytes = suite_tool.fetch(mirror_url(entry, provenance))
        require(len(proof_bytes) == sizes[provenance], f"{entry['id']}: mirror provenance size mismatch")
        proof = check_mirror_provenance(entry, proof_bytes)
        data = suite_tool.fetch(file_url(entry))
        suite_tool.check_file(entry, data)
        require(len(data) == proof["size"] == sizes[entry["filename"]], f"{entry['id']}: mirror binary size mismatch")
        return data
    if is_ours(entry):
        repository, tag = entry["repository"], entry["tag"]
        release = suite_tool.github_api(f"repos/{repository}/releases/tags/{tag}")
        suite_tool.check_github_record(
            entry, release, suite_tool.github_api(f"repos/{repository}/commits/{tag}")["sha"])
    elif is_curseforge(entry):
        check_curseforge_record(entry, curseforge_file(entry))
    else:
        version = suite_tool.modrinth_api(f"version/{entry['version']}")
        suite_tool.check_modrinth_record({**entry, "channels": ["stable"]}, version, minecraft)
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
