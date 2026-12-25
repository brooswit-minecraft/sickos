#!/usr/bin/env python3
"""List what a Minecraft world still holds from content packs that are to leave.

Read-only: it opens the world's files for reading, writes nothing and prints a
report. Run it on a copy of a stopped server's world, never on a live one.

Every NBT string in every dimension is looked at: blocks, containers, placed
vehicles with their parts, dropped items, players and the world's saved data.
Items of Immersive Vehicles packs are named "mts:<pack>.<item>", placed things
carry the bare pack name.

Usage: find_pack_references.py WORLD [--pack ID ...] [--json FILE]
Exit code: 0 nothing found, 3 something found, 2 some file could not be read.
"""

from __future__ import annotations

import argparse
import collections
import gzip
import json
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


def matcher(packs):
    names = "|".join(re.escape(name) for name in sorted(packs, key=len, reverse=True))
    return re.compile(rf"(?:^|(?<![A-Za-z0-9_.-]))(?:mts:)?({names})(?=$|[.:])")


def parse(data):
    """One named root tag; a malformed file raises struct.error, ValueError or IndexError."""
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
    return value(10)


def region_chunks(path):
    data = path.read_bytes()
    _, rx, rz, _ = path.name.split(".")
    for slot in range(min(1024, len(data) // 4)):
        offset = int.from_bytes(data[slot * 4:slot * 4 + 3], "big") * 4096
        if not offset:
            continue
        x, z = int(rx) * 32 + slot % 32, int(rz) * 32 + slot // 32
        length, kind = int.from_bytes(data[offset:offset + 4], "big"), data[offset + 4]
        body = data[offset + 5:offset + 4 + length]
        if kind & 128:  # an oversized chunk lives in its own file
            body = path.with_name(f"c.{x}.{z}.mcc").read_bytes()
        unpack = {1: gzip.decompress, 2: zlib.decompress, 3: bytes}.get(kind & 127)
        if unpack is None:
            raise ValueError(f"chunk {x},{z} uses compression {kind & 127}, which this script can't read")
        yield x, z, unpack(body)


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
    """(path, kind) of everything in the world folder that holds NBT."""
    for path in sorted(world.rglob("*")):
        if path.is_file() and path.suffix == ".mca":
            yield path, "region"
        elif path.is_file() and path.suffix in (".dat", ".dat_old", ".nbt"):
            yield path, "data"


def scan(world, packs=LEAVING):
    wanted, found, unread, read = matcher(packs), collections.Counter(), [], collections.Counter()
    places = {}

    def look(tag, where):
        for text, holder, trail in strings(tag):
            match = wanted.search(text)
            if match:
                holder_name, spot = holder or ("saved data", None)
                key = (where, match.group(1), text[:120], holder_name, ".".join(trail[-3:]))
                found[key] += 1
                places.setdefault(key, set()).add(spot)

    for path, kind in files(world):
        name = path.relative_to(world).as_posix()
        read[kind] += 1
        try:
            if kind == "region":
                if path.stat().st_size:
                    for x, z, body in region_chunks(path):
                        read["chunks"] += 1
                        look(parse(body), path.parent.relative_to(world).as_posix())
            else:
                data = path.read_bytes()
                look(parse(gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data), name)
        except (OSError, EOFError, ValueError, IndexError, struct.error, zlib.error, RecursionError) as error:
            unread.append(f"{name}: {type(error).__name__}: {error}")
    rows = [{"where": where, "pack": pack, "text": text, "in": holder, "field": field, "count": count,
             "places": sorted(spot for spot in places[where, pack, text, holder, field] if spot)[:20]}
            for (where, pack, text, holder, field), count in sorted(found.items())]
    return {"read": dict(read), "unread": unread, "found": rows}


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
    print(f"read: {result['read']}")
    for row in result["found"]:
        print(f"{row['count']:6} {row['pack']:18} {row['text']}  in {row['in']} ({row['where']}; {row['field']}) "
              f"at {row['places'][:5]}")
    for line in result["unread"]:
        print(f"NOT READ {line}")
    print(f"{sum(row['count'] for row in result['found'])} references to "
          f"{len({row['pack'] for row in result['found']})} packs, {len(result['unread'])} files not read")
    if args.json:
        args.json.write_text(json.dumps(result, indent=1), encoding="utf-8")
    return 2 if result["unread"] else 3 if result["found"] else 0


if __name__ == "__main__":
    sys.exit(main())
