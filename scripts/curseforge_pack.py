#!/usr/bin/env python3
"""Export the Sickos pack in CurseForge's own modpack format.

The pack is pack/roster.toml; pack/curseforge.toml only says where the same files are on
CurseForge. The zip names files by CurseForge's project and file numbers and never holds
a mod.

    report    list which files CurseForge has and which it doesn't (offline)
    verify    download every listed file from CurseForge and compare it with the
              hash in the roster
    export    verify, then write the zip. Refuses, and names what is missing, unless
              CurseForge has every file

Nothing here uploads or submits anything. Stdlib only.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import html
import io
import json
import sys
import tomllib
import urllib.parse
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sickos_pack  # noqa: E402
from active_suite import SuiteError, check_file, fetch, require  # noqa: E402

LISTING = "pack/curseforge.toml"
FIELDS = {"file": {"id", "project", "file", "filename"}, "missing": {"id", "reason"}}


def load_listing(roster, root=sickos_pack.ROOT):
    """The files CurseForge has, by id, and the reason for each one it doesn't."""
    with open(root / LISTING, "rb") as handle:
        listing = tomllib.load(handle)
    require(set(listing) <= set(FIELDS), f"curseforge.toml: unknown sections in {sorted(listing)}")
    ids = []
    for kind, fields in FIELDS.items():
        for item in listing.get(kind, []):
            optional = {"download-filename"} if kind == "file" else set()
            require(fields <= set(item) <= fields | optional, f"curseforge.toml: {kind} entry {item.get('id', '?')!r} "
                    f"must contain {sorted(fields)} and only recognized optional fields")
            ids.append(item["id"])
    pack = {sickos_pack.artifact_key(entry): entry for entry in sickos_pack.entries(roster)}
    require(len(ids) == len(set(ids)), "curseforge.toml: a mod is listed twice")
    require(set(ids) == set(pack), f"curseforge.toml and roster.toml differ: {sorted(set(ids) ^ set(pack))}")

    found, missing = {}, {item["id"]: item["reason"] for item in listing.get("missing", [])}
    for item in listing.get("file", []):
        entry = pack[item["id"]]
        for field in ("project", "file"):
            require(type(item[field]) is int and item[field] > 0, f"{item['id']}: bad CurseForge {field}")
            if sickos_pack.is_curseforge(entry):
                require(item[field] == entry[field], f"{item['id']}: roster.toml has another {field}")
        if "download-filename" in item:
            require(not sickos_pack.is_curseforge(entry)
                    and "+" in item["filename"]
                    and item["download-filename"] == item["filename"].replace("+", "-"),
                    f"{item['id']}: invalid CurseForge-only download basename")
        if item["filename"] == entry["filename"]:
            found[item["id"]] = item
        else:
            missing[item["id"]] = f"CurseForge's file was looked up for {item['filename']}, not this one"
    numbers = [item["file"] for item in found.values()]
    require(len(numbers) == len(set(numbers)), "curseforge.toml: two mods share a file")
    projects = {}
    for key, item in found.items():
        for other in projects.setdefault(item["project"], []):
            left, right = pack[key], pack[other]
            require(left["id"] == right["id"] == sickos_pack.SPLIT_ID and
                    not (sickos_pack.entry_sides(left) & sickos_pack.entry_sides(right)),
                    "curseforge.toml: two mods share a project on the same side or are unrelated")
        projects[item["project"]].append(key)
    split = [item for key, item in found.items() if pack[key]["id"] == sickos_pack.SPLIT_ID]
    require(len(split) < 2 or split[0]["project"] == split[1]["project"],
            f"curseforge.toml: {sickos_pack.SPLIT_ID} artifacts must share one project")
    return found, missing


def report(roster, found, missing):
    every = sickos_pack.entries(roster)
    print(f"On CurseForge: {len(found)} of {len(every)} files")
    for entry in every:
        if sickos_pack.artifact_key(entry) in found:
            item = found[sickos_pack.artifact_key(entry)]
            print(f"  {entry['name']}: {entry['filename']} = project {item['project']}, file {item['file']}")
    print(f"Not on CurseForge: {len(missing)}")
    print(missing_lines(roster, missing))


def missing_lines(roster, missing, side=None):
    return "\n".join(f"  {entry['name']}: {entry['filename']}: {missing[sickos_pack.artifact_key(entry)]}"
                     for entry in sickos_pack.entries(roster, side) if sickos_pack.artifact_key(entry) in missing)


def verify_file(entry, item):
    """The public CurseForge download of this project and file is the pinned file."""
    require(item["filename"] == entry["filename"], "CurseForge canonical pin changed")
    address = sickos_pack.curseforge_url({**item, "filename": item.get("download-filename", item["filename"])})
    served = sickos_pack.curseforge_file(item)
    require(urllib.parse.unquote(served) == urllib.parse.unquote(address),
            f"{entry['id']}: CurseForge gives {served} for project {item['project']}, "
            f"file {item['file']}, not {address}")
    check_file(entry, fetch(address))


def verify(roster, found):
    checked = [entry for entry in sickos_pack.entries(roster) if sickos_pack.artifact_key(entry) in found]
    problems = []
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        runs = [(entry, pool.submit(verify_file, entry, found[sickos_pack.artifact_key(entry)])) for entry in checked]
    for entry, run in runs:
        try:
            run.result()
            print(f"OK    {entry['id']}: CurseForge serves the exact pinned file")
        except SuiteError as error:
            problems.append(str(error))
    require(not problems, "CurseForge doesn't have what curseforge.toml says:\n  " + "\n  ".join(problems))


def manifest(roster, found):
    pack = roster["pack"]
    return {
        "minecraft": {
            "version": pack["versions"]["minecraft"],
            "modLoaders": [{"id": f"neoforge-{pack['versions']['neoforge']}", "primary": True}],
        },
        "manifestType": "minecraftModpack",
        "manifestVersion": 1,
        "name": pack["name"],
        "version": pack["version"],
        "author": pack["author"],
        "files": [{"projectID": found[sickos_pack.artifact_key(entry)]["project"], "fileID": found[sickos_pack.artifact_key(entry)]["file"],
                   "required": True} for entry in sickos_pack.entries(roster, "client")],
        "overrides": "overrides",
    }


def export(roster, found, missing, output, root=sickos_pack.ROOT):
    output.unlink(missing_ok=True)  # an older zip must not pass for this one
    client_keys = {sickos_pack.artifact_key(entry) for entry in sickos_pack.entries(roster, "client")}
    client_missing = {key: reason for key, reason in missing.items() if key in client_keys}
    require(not client_missing, f"no CurseForge pack was written, because {len(client_missing)} of its files "
            f"aren't on CurseForge:\n{missing_lines(roster, client_missing, 'client')}")
    verify(roster, {key: item for key, item in found.items() if key in client_keys})
    links = "".join(f'<li><a href="https://www.curseforge.com/projects/{found[sickos_pack.artifact_key(entry)]["project"]}">'
                    f"{html.escape(entry['name'])}</a></li>\n" for entry in sickos_pack.entries(roster, "client"))
    contents = {"manifest.json": json.dumps(manifest(roster, found), indent=2).encode() + b"\n",
                "modlist.html": f"<ul>\n{links}</ul>\n".encode()}
    for name in sickos_pack.CONFIG_FILES:
        contents[f"overrides/{name}"] = (root / name).read_bytes()
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in contents.items():
            # A fixed date, so the same pack always gives the same zip.
            archive.writestr(zipfile.ZipInfo(name, (2000, 1, 1, 0, 0, 0)), content, zipfile.ZIP_DEFLATED)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(data.getvalue())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("report")
    commands.add_parser("verify")
    commands.add_parser("export").add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        roster = sickos_pack.load_roster()
        found, missing = load_listing(roster)
        if args.command == "export":
            export(roster, found, missing, args.output)
        else:
            report(roster, found, missing)
            if args.command == "verify":
                verify(roster, found)
    except (SuiteError, OSError, KeyError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(f"OK: {args.command}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
