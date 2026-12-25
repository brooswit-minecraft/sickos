#!/usr/bin/env python3
"""List what a Minecraft world still holds from content packs that are to leave.

Read-only: it opens the world's files for reading, writes nothing into the world
and changes, removes or migrates nothing. Run it on a copy of a stopped server's
world, never on a live one.

Every file of the world is looked at: blocks, containers, placed vehicles with
their parts, dropped items, players and saved data in every dimension. A file it
does not understand counts as not read, and then the world is not called clean.
Items of Immersive Vehicles packs are named "mts:<pack>.<item>", placed things
carry the bare pack name.

Two mentions are listed apart, because they are not content: the list of
installed mods in level.dat, and players' statistics.

`make pack-check` refuses a pack without the five trial files until a clean
result of this script is committed as pack/world-inventory.json.

Usage: find_pack_references.py WORLD [--pack ID ...] [--json FILE]
Exit code: 0 nothing found, 3 something found, 2 something could not be read.
"""

from __future__ import annotations

import argparse
import collections
import datetime
import gzip
import hashlib
import json
import os
import re
import struct
import sys
import zlib
from pathlib import Path

# The mod ids of the five staging-trial files (pack/roster.toml of 0.75.0-beta.17).
LEAVING = ("unucivil", "unucustom", "unudecor", "unuparts", "unupartsexpanded",
           "iv_tcp_v3", "iv_tcp_v3_civil", "iv_tcp_v3_parts", "iv_tcp_v3_service", "iv_tcp_v3_txs",
           "iv_tcp_v3_utility", "iv_tpp", "iv_tpp_v4_tests", "belroftmotors")
SIZES = {1: "b", 2: "h", 3: "i", 4: "q", 5: "f", 6: "d"}
ARRAYS = {7: 1, 11: 4, 12: 8}
FORMAT = 2  # 1 let damaged tables of region files through
BROKEN = (OSError, EOFError, ValueError, IndexError, struct.error, zlib.error, RecursionError)


def matcher(packs):
    names = "|".join(re.escape(name) for name in sorted(packs, key=len, reverse=True))
    return re.compile(rf"(?:^|(?<![A-Za-z0-9_.-]))(?:mts:)?({names})(?=$|[.:])")


def text_matcher(packs):
    names = "|".join(re.escape(name) for name in sorted(packs, key=len, reverse=True))
    return re.compile(rf"(?<![A-Za-z0-9_.-])(?:mts:)?({names})(?![A-Za-z0-9_-])(?:[.][A-Za-z0-9_.-]+)?")


def parse(data):
    """One named root tag and nothing after it; anything else raises one of BROKEN."""
    at = 0

    def take(layout):
        nonlocal at
        value, = struct.unpack_from(">" + layout, data, at)
        at += struct.calcsize(">" + layout)
        return value

    def text():
        nonlocal at
        length = take("H")
        at += length
        if at > len(data):
            raise ValueError("text runs past the end")
        return data[at - length:at].decode("utf-8", "replace")

    def value(kind):
        nonlocal at
        if kind in SIZES:
            return take(SIZES[kind])
        if kind == 8:
            return text()
        if kind in ARRAYS:
            length = take("i")
            at += length * ARRAYS[kind]
            if length < 0 or at > len(data):
                raise ValueError("array runs past the end")
            return None  # numbers only
        if kind == 9:
            inner, count = take("b"), take("i")
            return [value(inner) for _ in range(count)]
        if kind != 10:
            raise ValueError(f"unknown tag {kind}")
        found = {}
        while (inner := take("b")) != 0:
            name = text()
            found[name] = value(inner)
        return found

    if take("b") != 10:
        raise ValueError("not a compound")
    text()
    root = value(10)
    if at != len(data):
        raise ValueError(f"{len(data) - at} bytes after the end")
    return root


def unzipped(data):
    return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data


def entries(data, header, sector):
    """(slot, where it starts, its room, what is wrong with it) of every used entry of the table that
    region files and Sable's files both begin with: the first sector in three bytes, then how many.
    """
    if len(data) < header:
        raise ValueError("the file ends inside its header")
    if len(data) % sector:  # both writers fill the last sector up when they close a file
        raise ValueError("the file ends inside a sector")
    if len(data) > header and not any(data[:header]):
        raise ValueError("the file holds data, but its header is empty")
    used = [(slot, entry >> 8, entry & 255) for slot, entry in enumerate(struct.unpack(">1024I", data[:4096])) if entry]
    owners = collections.Counter(at for _, start, count in used for at in range(start, start + count))
    for slot, start, count in used:
        wrong = None
        if not start or not count:
            wrong = "its entry in the header is only half there"
        elif start * sector < header:
            wrong = "its place lies inside the header"
        elif (start + count) * sector > len(data):
            wrong = "its place reaches past the end of the file"
        elif any(owners[at] > 1 for at in range(start, start + count)):
            wrong = "another entry claims the same place"
        yield slot, start * sector, count * sector, wrong


def region_chunks(path, data, outside):
    """(x, z, NBT or the error) of every chunk; `outside` collects the .mcc files that were used."""
    _, rx, rz, _ = path.name.split(".")
    # The game empties a chunk's entry but leaves its time, so a used file's 8,192 bytes of header are never all zero.
    for slot, offset, room, wrong in entries(data, 8192, 4096):
        x, z = int(rx) * 32 + slot % 32, int(rz) * 32 + slot // 32
        try:
            if wrong:
                raise ValueError(wrong)
            length = int.from_bytes(data[offset:offset + 4], "big")
            if not 1 <= length <= room - 4:
                raise ValueError("the chunk's length does not fit its place")
            kind = data[offset + 4]
            body = data[offset + 5:offset + 4 + length]
            if kind & 128:  # an oversized chunk lives in its own file
                other = path.with_name(f"c.{x}.{z}.mcc")
                outside.add(other)
                body = other.read_bytes()
            unpack = {1: gzip.decompress, 2: zlib.decompress, 3: bytes}.get(kind & 127)
            if unpack is None:
                raise ValueError(f"compression {kind & 127} is unknown to this script")
            yield x, z, parse(unpack(body))
        except BROKEN as error:
            yield x, z, error


def sable_entries(path, data):
    """(slot, NBT or the error) of every entry in one of Sable's files, as Sable 2.0.7 writes them.

    A table of 1,024 spans, then sectors: 128 bytes each in .slvlr files (which moving
    structures are in which chunk), 4,096 in .slvls files (the structures themselves).
    """
    for slot, start, room, wrong in entries(data, 4096, 128 if path.suffix == ".slvlr" else 4096):
        try:
            if wrong:
                raise ValueError(wrong)
            length = int.from_bytes(data[start:start + 4], "big")
            if not 1 <= length <= room - 4:
                raise ValueError("the entry's length does not fit its place")
            body = data[start + 5:start + 4 + length]
            if data[start + 4] == 16:  # an oversized entry lives in its own file
                body = path.with_suffix(".r" if path.suffix == ".slvlr" else ".s").joinpath(f"{slot}.slvl").read_bytes()
            elif data[start + 4]:
                raise ValueError(f"entry type {data[start + 4]} is unknown to this script")
            yield slot, parse(gzip.decompress(body))
        except BROKEN as error:
            yield slot, error


def strings(node, holder=None, trail=()):
    """Every string with the nearest thing around it that has an id or a pack, and where that is."""
    if isinstance(node, dict):
        name = node.get("id") if isinstance(node.get("id"), str) else None
        spot = [node.get(axis) for axis in "xyz"]
        if None in spot:
            spot = node.get("Pos") if isinstance(node.get("Pos"), list) else None
        if spot and all(isinstance(number, (int, float)) for number in spot):
            holder = (name or "saved data", tuple(round(number) for number in spot))
        for key, value in node.items():
            yield from strings(key, holder, trail)
            yield from strings(value, holder, (*trail, key))
    elif isinstance(node, list):
        for value in node:
            yield from strings(value, holder, trail)
    elif isinstance(node, str):
        yield node, holder, trail


def files(world):
    """Every file of the world, and what can't be looked into: links and closed folders."""
    found, closed = [], []
    for folder, folders, names in os.walk(world, onerror=lambda error: closed.append(
            f"{error.filename}: {type(error).__name__}: {error.strerror}")):
        for name in sorted(folders + names):
            path = Path(folder) / name
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                closed.append(f"{path.relative_to(world).as_posix()}: a link or special file, not followed")
            elif path.is_file():
                found.append(path)
    return sorted(found), closed


def state(paths):
    return [(path, path.stat().st_size, path.stat().st_mtime_ns) for path in paths]


def kind_of(text, holder, trail):
    """What a player would call it: only for the report, the count doesn't depend on it."""
    last = trail[-1] if trail else ""
    if last == "packID":
        if any(step.startswith("part_") for step in trail):
            return "vehicle part"
        return "vehicle" if holder.startswith("mts:builder_existing") else "placed decoration"
    if trail[-2:] == ("palette", "Name"):
        return "block"
    if trail[-2:] == ("Entities", "id"):
        return "entity"
    return "item" if text.startswith("mts:") else "other"


def scan(world, packs=LEAVING):
    wanted, wanted_in_text = matcher(packs), text_matcher(packs)
    counts = {"found": collections.Counter(), "installed": collections.Counter(), "statistics": collections.Counter()}
    places, read, outside, digest = {}, collections.Counter(), set(), hashlib.sha256()

    def look(tag, where):
        for text, holder, trail in strings(tag):
            match = wanted.search(text)
            if not match:
                continue
            holder_name, spot = holder or ("saved data", None)
            group = "found"
            if where in ("level.dat", "level.dat_old") and trail[:2] == ("fml", "LoadingModList"):
                group = "installed"
            elif where.startswith("stats/"):
                group = "statistics"
            key = (kind_of(text, holder_name, trail), where, match.group(1), text[:120], holder_name, ".".join(trail[-3:]))
            counts[group][key] += 1
            places.setdefault(key, set()).add(spot)

    def look_at_text(text, where):
        for match in wanted_in_text.finditer(text):
            counts["found"]["other", where, match.group(1), match.group(0), "text", ""] += 1

    def look_into(path, name, data):
        if path.suffix == ".mca":
            # The game itself leaves files of no bytes where it only looked for land. A failed copy can too, so they are counted apart.
            read["region files" if data else "empty region files"] += 1
            for x, z, tag in region_chunks(path, data, outside) if data else ():
                if isinstance(tag, Exception):
                    unread.append(f"{name}, chunk {x},{z}: {type(tag).__name__}: {tag}")
                else:
                    read["chunks"] += 1
                    look(tag, path.parent.relative_to(world).as_posix())
        elif path.suffix in (".slvlr", ".slvls"):
            read["Sable files"] += 1
            for slot, tag in sable_entries(path, data) if data else ():
                if isinstance(tag, Exception):
                    unread.append(f"{name}, entry {slot}: {type(tag).__name__}: {tag}")
                else:
                    read["Sable entries"] += 1
                    look(tag, path.parent.relative_to(world).as_posix())
        elif path.suffix in (".dat", ".dat_old", ".nbt") or data[:2] == b"\x1f\x8b":
            look(parse(unzipped(data)), name)
            read["data files"] += 1
        elif path.suffix == ".json":
            look(json.loads(data), name)
            read["text files"] += 1
        elif name != "icon.png":
            if b"\0" in data:
                raise ValueError("a kind of file this script doesn't know")
            look_at_text(data.decode("utf-8"), name)
            read["text files"] += 1

    paths, unread = files(world)
    before = state(paths)
    for path in paths:
        name = path.relative_to(world).as_posix()
        try:
            data = path.read_bytes()
            digest.update(f"{name}\0{hashlib.sha256(data).hexdigest()}\n".encode())
            if path.suffix != ".mcc":
                look_into(path, name, data)
        except BROKEN as error:
            unread.append(f"{name}: {type(error).__name__}: {error}")
    unread += [f"{path.relative_to(world).as_posix()}: no region file refers to it"
               for path in paths if path.suffix == ".mcc" and path not in outside]
    try:
        same = files(world)[0] == paths and state(paths) == before
    except OSError:
        same = False
    if not same:
        unread.append("the world changed while it was being read: use a copy of a stopped server's world")

    def rows(group):
        return [{"kind": kind, "where": where, "pack": pack, "text": text, "in": holder, "field": field, "count": count,
                 "places": sorted(spot for spot in places.get((kind, where, pack, text, holder, field), ()) if spot)[:20]}
                for (kind, where, pack, text, holder, field), count in sorted(counts[group].items())]
    return {"format": FORMAT, "checked": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "world": digest.hexdigest(), "packs": sorted(packs), "read": dict(read),
            "installed": sorted({key[2] for key in counts["installed"]}),
            "statistics": sum(counts["statistics"].values()), "unread": unread, "found": rows("found")}


def refusal(result):
    """Why this result does not allow the five trial files to leave the pack, or None."""
    if not isinstance(result, dict) or result.get("format") != FORMAT:
        return "it is not a result of scripts/find_pack_references.py"
    if result.get("packs") != sorted(LEAVING):
        return "it did not look for exactly the five trial files' mods"
    if result.get("unread") != []:
        return "part of the world could not be read"
    if result.get("found") != []:
        return "the world still holds something of the trial packs"
    if not re.fullmatch(r"[0-9a-f]{64}", str(result.get("world"))) or not result.get("read", {}).get("chunks"):
        return "it does not say which world was read, or no chunk was"
    if result.get("installed") != sorted(LEAVING):
        return "that world never ran with all five trial files, so it is not the one to look at"
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("world", type=Path)
    parser.add_argument("--pack", action="append", help="a pack's mod id; default: the five trial files' ids")
    parser.add_argument("--json", type=Path, help="also write the full result here, outside the world")
    args = parser.parse_args(argv)
    if not (args.world / "level.dat").is_file():
        parser.error(f"{args.world} is not a world folder: it has no level.dat")
    if args.json and args.world.resolve() in args.json.resolve().parents:
        parser.error("the result can't go inside the world")
    result = scan(args.world, args.pack or LEAVING)
    print(f"read: {result['read']}, world {result['world'][:16]}")
    for row in result["found"]:
        print(f"{row['count']:6} {row['kind']:17} {row['pack']:18} {row['text']}  in {row['in']} "
              f"({row['where']}; {row['field']}) at {row['places'][:5]}")
    for line in result["unread"]:
        print(f"NOT READ {line}")
    kinds = collections.Counter()
    for row in result["found"]:
        kinds[row["kind"]] += row["count"]
    print(f"apart: {len(result['installed'])} of the mods listed as installed, "
          f"{result['statistics']} in players' statistics")
    print(f"{sum(kinds.values())} references {dict(kinds)} to "
          f"{len({row['pack'] for row in result['found']})} packs, {len(result['unread'])} things not read")
    if args.json:
        args.json.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return 2 if result["unread"] else 3 if result["found"] else 0


if __name__ == "__main__":
    sys.exit(main())
