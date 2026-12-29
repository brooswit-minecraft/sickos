#!/usr/bin/env python3
"""Root-owned fixed-command receiver for the independently provisioned Sickos hosts.

Do not run received code as root. Only the systemd service starts the Minecraft
runtime, as its environment-specific unprivileged user. stdin is an authorized
CI bundle, NOT a shell command. This module also exposes a local test seam.
"""
from __future__ import annotations

import argparse
import contextlib
import dataclasses
import fcntl
import hashlib
import json
import os
import pwd
import grp
import re
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid
import zipfile
from pathlib import Path, PurePosixPath

SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")
VERSION = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?")
ENVIRONMENTS = {"staging", "production"}
MAX_MANIFEST = 8 * 1024 * 1024
MAX_FILE = 1024 * 1024 * 1024
MAX_TOTAL = 3 * 1024 * 1024 * 1024
MAX_FILES = 20_000
# Additional space for world growth, save writes, filesystem metadata and state files.
MIN_FREE_GROWTH_BYTES = 2 * 1024**3
MIN_FREE_GROWTH_INODES = 4096
PLAYERS = ("ops.json", "whitelist.json", "banned-players.json", "banned-ips.json", "usercache.json")
PRESET = "freeterraforged-preset.zip"
# One-time release-candidate promotion. Only the canonical form vX.Y.Z-rc.N
# (N from 1, no leading zero, nothing after it) is a candidate.
CANDIDATE = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)-rc\.([1-9][0-9]*)")
CANDIDATE_SCHEMA = 2
PERMIT_FIELDS = ("tag", "sha", "release_id", "asset_id", "asset_digest", "pack_digest", "payload_digest")
USED_PERMITS = "used-candidate-permits"
MAX_PERMIT = 4096


def require(ok, message):
    if not ok:
        raise ValueError(message)


def safe_path(name):
    require(isinstance(name, str) and 0 < len(name) <= 500, "invalid file name")
    require("\\" not in name and not any(ord(c) < 32 or ord(c) == 127 for c in name), "invalid file name")
    parts = name.split("/")
    require(all(p not in ("", ".", "..") for p in parts), "unsafe archive path")
    require(name == "preset.zip" or name == "runtime/run.sh" or (
        len(parts) >= 3 and parts[0] == "runtime" and parts[1] in
        {"mods", "libraries", "config", "defaultconfigs", "resourcepacks"}), "unexpected bundle path")
    return PurePosixPath(name)


def exact_keys(obj, keys):
    require(type(obj) is dict and set(obj) == set(keys), "unexpected metadata fields")


def strict_json(data):
    def pairs(values):
        result = {}
        for key, value in values:
            require(key not in result, "duplicate JSON key")
            result[key] = value
        return result
    return json.loads(data, object_pairs_hook=pairs, parse_constant=lambda x: (_ for _ in ()).throw(ValueError("nonfinite JSON")))


def validate_manifest(manifest, environment):
    exact_keys(manifest, ("schema", "environment", "sha", "version", "sequence", "pack_digest",
                          "tag", "release_id", "neoforge", "minecraft", "files"))
    require(type(manifest["schema"]) is int and manifest["schema"] == 1, "unknown schema")
    require(environment in ENVIRONMENTS and manifest["environment"] == environment, "wrong environment")
    require(isinstance(manifest["sha"], str) and SHA.fullmatch(manifest["sha"]), "invalid SHA")
    require(isinstance(manifest["version"], str) and VERSION.fullmatch(manifest["version"]), "invalid version")
    require(type(manifest["sequence"]) is int and 0 < manifest["sequence"] < 2**63, "invalid sequence")
    require(isinstance(manifest["pack_digest"], str) and DIGEST.fullmatch(manifest["pack_digest"]), "invalid pack digest")
    require(manifest["minecraft"] == "1.21.1" and isinstance(manifest["neoforge"], str) and
            re.fullmatch(r"21\.1\.\d+", manifest["neoforge"]), "unexpected Minecraft/NeoForge pin")
    if environment == "production":
        require("-" not in manifest["version"] and manifest["tag"] == "v" + manifest["version"], "prerelease or wrong tag")
        require(type(manifest["release_id"]) is int and manifest["release_id"] > 0, "invalid release id")
    else:
        require(manifest["tag"] is None and manifest["release_id"] is None, "staging must not claim a release")
    files = manifest["files"]
    require(type(files) is dict and 0 < len(files) <= MAX_FILES, "invalid file count")
    total = 0
    for name, info in files.items():
        safe_path(name)
        exact_keys(info, ("sha256", "size"))
        require(isinstance(info["sha256"], str) and DIGEST.fullmatch(info["sha256"]), "invalid file hash")
        require(type(info["size"]) is int and 0 <= info["size"] <= MAX_FILE, "invalid file size")
        total += info["size"]
    require(total <= MAX_TOTAL, "bundle too large")
    neo = manifest["neoforge"]
    required = {"preset.zip", "runtime/run.sh",
                f"runtime/libraries/net/neoforged/neoforge/{neo}/neoforge-{neo}-server.jar",
                f"runtime/libraries/net/neoforged/neoforge/{neo}/unix_args.txt"}
    require(required <= files.keys(), "missing runtime/preset")
    require(any(name.startswith("runtime/mods/") and name.endswith(".jar") for name in files), "missing mods")
    return manifest


def payload_digest(files):
    """One SHA-256 over every file of a bundle: its sorted names, sizes and hashes.

    Mods, loader libraries, start script, configs and world preset are all in
    it. Host settings (server.properties, EULA, JVM arguments) are never part
    of a bundle, and the commit, run number and release are not files, so the
    same build has the same digest in both environments.
    """
    lines = [[name, info["size"], info["sha256"]] for name, info in sorted(files.items())]
    return hashlib.sha256(json.dumps(lines, separators=(",", ":")).encode()).hexdigest()


def validate_candidate_manifest(manifest, environment):
    """The separate form for a one-time release candidate, production only."""
    exact_keys(manifest, ("schema", "environment", "sha", "version", "sequence", "pack_digest", "tag", "release_id",
                          "asset_id", "asset_digest", "payload_digest", "neoforge", "minecraft", "files"))
    require(type(manifest["schema"]) is int and manifest["schema"] == CANDIDATE_SCHEMA, "unknown schema")
    require(environment == "production" and manifest["environment"] == "production", "candidate is for production only")
    # Everything a candidate shares with any other bundle goes through the one
    # existing check. That check sees the prerelease as staging does: no claim.
    shared = {k: v for k, v in manifest.items() if k not in ("asset_id", "asset_digest", "payload_digest")}
    validate_manifest(dict(shared, schema=1, environment="staging", tag=None, release_id=None), "staging")
    require(CANDIDATE.fullmatch(manifest["version"]) and manifest["tag"] == "v" + manifest["version"],
            "not an exact release candidate tag")
    for key in ("release_id", "asset_id"):
        require(type(manifest[key]) is int and manifest[key] > 0, f"invalid {key}")
    require(isinstance(manifest["asset_digest"], str) and DIGEST.fullmatch(manifest["asset_digest"]), "invalid asset digest")
    require(manifest["payload_digest"] == payload_digest(manifest["files"]), "payload digest is not that of the files")
    return manifest


def validate_bundle(manifest, environment):
    if type(manifest) is dict and manifest.get("schema") == CANDIDATE_SCHEMA:
        return validate_candidate_manifest(manifest, environment)
    return validate_manifest(manifest, environment)


def unpack(stream, destination, environment):
    """Never extract archive metadata, links, permissions, or executable paths."""
    with tarfile.open(fileobj=stream, mode="r|gz") as archive:
        first = archive.next()
        require(first is not None and first.name == "manifest.json" and first.type in
                (tarfile.REGTYPE, tarfile.AREGTYPE) and 0 < first.size <= MAX_MANIFEST, "missing/invalid first manifest")
        manifest = validate_bundle(strict_json(archive.extractfile(first).read()), environment)
        seen = set()
        for entry in iter(archive.next, None):
            name = entry.name
            path = safe_path(name)
            require(entry.type in (tarfile.REGTYPE, tarfile.AREGTYPE), "archive links/directories/devices forbidden")
            require(name not in seen and name in manifest["files"], "duplicate/unlisted file")
            info = manifest["files"][name]
            require(entry.size == info["size"], "archive size mismatch")
            target = destination.joinpath(*path.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256()
            with target.open("xb") as out, archive.extractfile(entry) as inp:
                while chunk := inp.read(1024 * 1024):
                    digest.update(chunk)
                    out.write(chunk)
            require(digest.hexdigest() == info["sha256"], "file digest mismatch")
            seen.add(name)
        require(seen == set(manifest["files"]), "incomplete bundle")
    with zipfile.ZipFile(destination / "preset.zip") as preset:
        require("pack.mcmeta" in preset.namelist(), "invalid terrain preset")
        require(len(preset.namelist()) == len(set(preset.namelist())), "duplicate preset path")
        for entry in preset.infolist():
            p = PurePosixPath(entry.filename)
            require(not p.is_absolute() and ".." not in p.parts and "\\" not in entry.filename and
                    not stat.S_ISLNK(entry.external_attr >> 16), "unsafe preset path")
    return manifest


def deployment_decision(candidate, previous):
    if previous is None:
        return "deploy"
    if candidate["environment"] == "staging":
        if candidate["sequence"] < previous["sequence"]:
            return "stale"
        if candidate["sequence"] == previous["sequence"]:
            require(candidate["sha"] == previous["sha"] and candidate["pack_digest"] == previous["pack_digest"],
                    "staging sequence reused for different content")
            return "replay"
        if candidate["sha"] == previous["sha"]:
            require(candidate["pack_digest"] == previous["pack_digest"], "same SHA changed content")
            return "advance"
        return "advance" if candidate["pack_digest"] == previous["pack_digest"] else "deploy"
    new = tuple(map(int, candidate["version"].split(".")))
    old = tuple(map(int, previous["version"].split(".")))
    if new < old:
        return "stale"
    if new == old:
        require(all(candidate[k] == previous[k] for k in ("sha", "pack_digest", "tag", "release_id")),
                "released version reused or changed")
        return "replay"
    return "deploy"


def candidate_key(version):
    match = CANDIDATE.fullmatch(version) if isinstance(version, str) else None
    return tuple(map(int, match.groups())) if match else None


def candidate_decision(candidate, previous):
    """Order of a one-time candidate against what production runs now.

    Anything but "newer" or "exactly this one already" is an error, never a
    quiet skip: a person started this by hand and has to see why it stopped.
    """
    new = candidate_key(candidate["version"])
    require(new is not None, "not a release candidate")
    if previous is None:
        return "deploy"
    require(previous.get("environment") == "production", "production state is not a production record")
    old = candidate_key(previous["version"])
    if old is None:
        require("-" not in previous["version"], "production runs an unknown prerelease")
        core = tuple(map(int, previous["version"].split(".")))
        require(new[:3] > core, "a stable release of the same or a newer version is already in production")
        return "deploy"
    require(new >= old, "a newer candidate is already in production")
    if new == old:
        require(all(candidate[k] == previous.get(k) for k in PERMIT_FIELDS), "candidate version reused or changed")
        return "replay"
    return "deploy"


def production_order(manifest, previous):
    """Send each bundle to its own rule; stable over stable stays as it was."""
    if manifest["schema"] == CANDIDATE_SCHEMA:
        return candidate_decision(manifest, previous)
    installed = candidate_key(previous["version"]) if previous and manifest["environment"] == "production" else None
    if installed:
        # A stable release follows a candidate of the same or a lower version.
        return "deploy" if tuple(map(int, manifest["version"].split("."))) >= installed[:3] else "stale"
    return deployment_decision(manifest, previous)


def fixed_dir(path):
    require(path.is_dir() and not path.is_symlink(), f"expected real directory: {path}")


def protected_dir(path):
    fixed_dir(path)
    info = path.stat()
    require(info.st_uid == os.geteuid() and not info.st_mode & 0o022, f"unsafe owner/mode: {path}")


def regular(path):
    require(path.is_file() and not path.is_symlink(), f"expected regular file: {path}")


def run(*args, **kwargs):
    return subprocess.run(args, check=True, text=True, **kwargs)


@dataclasses.dataclass(frozen=True)
class Config:
    root: Path
    environment: str
    user: str
    group: str
    port: int
    properties: Path
    eula: Path
    jvm_args: Path
    timeout: int = 600
    # Production only: where the owner may put one candidate permit, and the
    # staging root on this same host. Unset means no candidate, ever.
    permit: Path | None = None
    staging: Path | None = None

    @property
    def service(self):
        return f"sickos-{self.environment}.service"


class Systemd:
    def __init__(self, config):
        self.config = config

    def stop(self, require_saved=False):
        active = subprocess.run(["systemctl", "is-active", "--quiet", self.config.service]).returncode == 0
        invocation = None
        if active and require_saved:
            invocation = run("systemctl", "show", "-p", "InvocationID", "--value", self.config.service,
                             capture_output=True).stdout.strip()
            require(re.fullmatch(r"[0-9a-f]{32}", invocation) and invocation != "0" * 32, "missing prior service invocation")
        stopping_at = int(time.time())
        run("systemctl", "stop", self.config.service)
        require(subprocess.run(["systemctl", "is-active", "--quiet", self.config.service]).returncode != 0,
                "service did not stop")
        if invocation:
            result = run("systemctl", "show", "-p", "Result", "--value", self.config.service,
                         capture_output=True).stdout.strip()
            require(result == "success", "prior server stop was not successful; inspect before proceeding")
            # systemd can label SIGTERM as success. A normal Minecraft stop
            # must instead make the startup script exit successfully itself.
            status = run("systemctl", "show", "-p", "ExecMainStatus", "--value", self.config.service,
                         capture_output=True).stdout.strip()
            code = run("systemctl", "show", "-p", "ExecMainCode", "--value", self.config.service,
                       capture_output=True).stdout.strip()
            require(status == "0" and code == "1", "prior server did not exit normally; inspect before proceeding")
            log = run("journalctl", "--no-pager", "-o", "cat", "--since", f"@{stopping_at}",
                      f"_SYSTEMD_INVOCATION_ID={invocation}", capture_output=True).stdout
            require("All dimensions are saved" in log, "prior server did not report clean world save; inspect before proceeding")

    def start_and_wait(self):
        run("systemctl", "start", self.config.service)
        invocation = run("systemctl", "show", "-p", "InvocationID", "--value", self.config.service,
                         capture_output=True).stdout.strip()
        require(re.fullmatch(r"[0-9a-f]{32}", invocation) and invocation != "0" * 32, "no new service invocation")
        deadline = time.monotonic() + self.config.timeout
        while time.monotonic() < deadline:
            if subprocess.run(["systemctl", "is-active", "--quiet", self.config.service]).returncode != 0:
                raise RuntimeError("new server exited before readiness")
            log = run("journalctl", "--no-pager", "-o", "cat", f"_SYSTEMD_INVOCATION_ID={invocation}",
                      capture_output=True).stdout
            if re.search(r'Done \(.*\)! For help, type "help"', log):
                try:
                    with socket.create_connection(("127.0.0.1", self.config.port), timeout=3):
                        return
                except OSError:
                    pass
            time.sleep(5)
        raise RuntimeError("server did not reach fresh logged readiness")


def atomic_json(path, value):
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex)
    with temporary.open("x") as stream:
        json.dump(value, stream, sort_keys=True)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def atomic_current(root, release):
    link = root / ("current." + uuid.uuid4().hex)
    link.symlink_to(release.relative_to(root))
    os.replace(link, root / "current")


def chown_tree(path, uid, gid):
    os.chown(path, uid, gid, follow_symlinks=False)
    for root, dirs, files in os.walk(path, followlinks=False):
        for name in dirs + files:
            os.chown(Path(root) / name, uid, gid, follow_symlinks=False)


def safe_properties(config):
    for path in (config.properties, config.eula, config.jvm_args):
        regular(path)
        info = path.stat()
        require(info.st_uid == os.geteuid() and not info.st_mode & 0o022, f"unsafe owner/mode: {path}")
    require(config.eula.read_text().strip() == "eula=true", "owner has not accepted EULA")
    source = config.properties.read_text()
    # Reject escaped property syntax/duplicate keys rather than letting Java parse
    # an alternate conflicting spelling. Root's explicit properties are canonical.
    pairs = {}
    for line in source.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "!")):
            continue
        require("=" in line and "\\" not in line, "unsupported properties syntax")
        key, value = line.split("=", 1)
        require(re.fullmatch(r"[a-z0-9.-]+", key) and key not in pairs, "duplicate/invalid property")
        pairs[key] = value
    expected = {"server-port": str(config.port), "server-ip": "", "level-name": "world",
                "online-mode": "true", "enable-rcon": "false", "enable-query": "false",
                "enable-status": "true"}
    if config.environment == "staging":
        expected["max-players"] = "4"
    for key, value in expected.items():
        require(pairs.get(key) == value, f"unsafe/missing property: {key}")
    return source


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def install_preset(shared, incoming, uid, gid):
    world = shared / "world"
    fixed_dir(world)
    datapacks = world / "datapacks"
    if datapacks.exists() or datapacks.is_symlink():
        fixed_dir(datapacks)
    else:
        require(not any(world.iterdir()), "existing world lacks datapacks; migration required")
        datapacks.mkdir()
        os.chown(datapacks, uid, gid)
    target = datapacks / PRESET
    if target.exists() or target.is_symlink():
        regular(target)
        require(file_digest(target) == file_digest(incoming), "terrain preset changed; migration required")
        return
    require(not (world / "level.dat").exists() and not (world / "level.dat").is_symlink()
            and not any(p.name != "datapacks" for p in world.iterdir()),
            "existing world lacks verified terrain preset; migration required")
    shutil.copyfile(incoming, target)
    os.chown(target, uid, gid)


def mount_points():
    """Read the kernel mount table, including same-device bind mounts.

    Mountinfo uses octal escapes for spaces, tabs, newlines and backslashes.
    Missing or malformed mount metadata is not a reason to guess.
    """
    points = set()
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        fields = line.split(" ")
        require(len(fields) >= 10 and "-" in fields, "invalid mount metadata")
        point = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), fields[4])
        require(point.startswith("/"), "invalid mount point")
        points.add(Path(point))
    require(points, "missing mount metadata")
    return points


def checked_staging_world(config):
    """Only the canonical staging world's ordinary, same-device tree is resettable."""
    root = config.root
    require(config.environment == "staging" and root.name == "staging" and
            root.is_absolute() and root.resolve(strict=True) == root,
            "not the canonical staging root")
    protected_dir(root)
    shared = root / "shared"
    protected_dir(shared)
    world = shared / "world"
    fixed_dir(world)
    require(world.resolve(strict=True) == world, "not the canonical staging world")
    device = root.stat().st_dev
    require(shared.stat().st_dev == device and world.stat().st_dev == device,
            "staging world spans filesystems")
    points = mount_points()
    require(not any(point == world or world in point.parents for point in points),
            "staging world contains a mount")

    def onerror(exc):
        raise exc

    for _, folders, files, fd in os.fwalk(world, follow_symlinks=False, onerror=onerror):
        directory = os.fstat(fd)
        require(directory.st_dev == device, "staging world spans filesystems")
        for name in folders + files:
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            require(info.st_dev == device, "staging world spans filesystems")
            require(stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode),
                    "staging world contains a link or special file")
    return world


def reset_staging_world(config, backup, uid, gid):
    """Called only after the clean stop and complete shared snapshot.

    A rename under the protected backup directory separates the runtime from
    the old world. The existing stopped snapshot is the rollback source. The
    duplicate retired directory is removed before starting the candidate.
    """
    world = checked_staging_world(config)
    protected_dir(backup)
    require(backup.parent == config.root / "backups" and
            backup.resolve(strict=True) == backup, "unsafe staging backup")
    protected_dir(backup / "shared")
    fixed_dir(backup / "shared" / "world")
    retired = backup / "retired-world"
    require(not retired.exists() and not retired.is_symlink(), "retired world already exists")
    require(shutil.rmtree.avoids_symlink_attacks, "safe tree removal is unavailable")
    os.rename(world, retired)
    world.mkdir(mode=0o750)
    os.chown(world, uid, gid)
    # The old tree was checked immediately before its move, and is now
    # unreachable by the stopped runtime through its shared-world path.
    shutil.rmtree(retired)
    sync_dir(world.parent)
    sync_dir(backup)


def copy_shared(source, destination):
    # cp -a retains symlinks as symlinks, never follows game-owned links.
    run("cp", "-a", "--reflink=auto", "--", str(source), str(destination))


def shared_usage(path, device, block_size):
    """Conservatively size one physical copy without following game-owned links.

    Count a hard-linked/sparse file by its full logical length, even though cp
    may use less. Give each directory entry an extra allocation block for
    metadata. Reject nested mounts/special files rather than estimate a tree
    the stopped snapshot/rollback may not safely rename or copy.
    """
    size = entries = 0

    def count(info):
        nonlocal size, entries
        require(info.st_dev == device, "shared data spans filesystems; inspect mounts before deploying")
        require(stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode),
                "shared data contains a special file; inspect before deploying")
        logical = ((info.st_size + block_size - 1) // block_size) * block_size
        size += max(logical, info.st_blocks * 512) + block_size
        entries += 1

    def onerror(exc):
        raise exc

    # Descriptor-relative fwalk keeps the scan inside the game-owned tree
    # even if the live server renames a directory or replaces it with a link.
    for _, folders, files, fd in os.fwalk(path, follow_symlinks=False, onerror=onerror):
        directory = os.fstat(fd)
        require(directory.st_dev == device, "shared data spans filesystems; inspect mounts before deploying")
        if not entries:
            count(directory)  # root; child directories are counted by their parent
        for name in folders + files:
            count(os.stat(name, dir_fd=fd, follow_symlinks=False))
    require(entries > 0, "could not inspect shared data safely")
    return size, entries


def require_snapshot_headroom(root):
    """Before any service or shared-data mutation, budget a full snapshot and
    a second full copy for restoration while the failed shared tree is kept.
    The extracted candidate already occupies space on this filesystem.
    """
    dev = root.stat().st_dev
    for name in ("releases", "shared", "backups"):
        require((root / name).stat().st_dev == dev,
                "runtime, shared and backups must be on the same filesystem")
    fs = os.statvfs(root)
    block = fs.f_frsize or fs.f_bsize
    require(block > 0 and fs.f_bavail >= 0 and fs.f_favail >= 0, "cannot measure deploy filesystem headroom")
    try:
        size, entries = shared_usage(root / "shared", dev, block)
    except OSError as exc:
        raise ValueError("could not size shared data safely; retry fresh deployment") from exc
    # Retaining failed-shared costs no new copy, but it can grow after the
    # snapshot. Keep a separate margin for writes during save/start/rollback.
    # This is a conservative check, not an exclusive space reservation.
    need = 2 * size + max(MIN_FREE_GROWTH_BYTES, size // 2)
    inodes = 2 * entries + max(MIN_FREE_GROWTH_INODES, entries // 2)
    # Re-read availability after the tree scan, while the service still runs.
    # Do not use reserved blocks or assume reflinks will save space.
    fs = os.statvfs(root)
    require((fs.f_frsize or fs.f_bsize) == block and fs.f_bavail >= 0 and fs.f_favail >= 0,
            "cannot measure deploy filesystem headroom")
    free = fs.f_bavail * block
    require(free >= need, f"insufficient deployment disk headroom: need {need} bytes, have {free}; service left unchanged")
    require(fs.f_favail >= inodes,
            f"insufficient deployment inode headroom: need {inodes}, have {fs.f_favail}; service left unchanged")


def same(left, right):
    """Equal in type too, so that true is not 1 and 1.0 is not 1."""
    return type(left) is type(right) and left == right


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def read_permit(path):
    """The owner's single permit. Absent is the normal state and means no."""
    protected_dir(path.parent)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        raise ValueError("no candidate permit on this host; a candidate is refused by default") from None
    except OSError as exc:
        raise ValueError("candidate permit is not a plain file") from exc
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode):
        os.close(fd)
        raise ValueError("candidate permit is not a plain file")
    with os.fdopen(fd, "rb") as stream:
        require(info.st_uid == os.geteuid(), "candidate permit has the wrong owner")
        require(stat.S_IMODE(info.st_mode) in (0o400, 0o600), "candidate permit has the wrong mode")
        require(info.st_nlink == 1, "candidate permit has a second name")
        require(0 < info.st_size <= MAX_PERMIT, "candidate permit has the wrong size")
        permit = strict_json(stream.read(MAX_PERMIT + 1))
    exact_keys(permit, ("schema", "permit", "environment", "staging") + PERMIT_FIELDS)
    exact_keys(permit["staging"], ("sha", "sequence", "release"))
    require(same(permit["schema"], 1), "unknown permit schema")
    require(isinstance(permit["permit"], str) and re.fullmatch(r"[0-9a-f]{32}", permit["permit"]), "invalid permit number")
    require(permit["environment"] == "production", "permit is not for production")
    return permit


def mod_jars(release):
    """SHA-256 of each JAR directly in a runtime's mods folder, never following links."""
    result = {}
    for _, _, files, fd in os.fwalk(release / "mods", follow_symlinks=False):
        for name in files:
            if not name.endswith(".jar"):
                continue
            with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as stream:
                require(stat.S_ISREG(os.fstat(stream.fileno()).st_mode), "staging mod is not a plain file")
                result[name] = hashlib.file_digest(stream, "sha256").hexdigest()
        break  # the loader reads this folder only, not the ones below it
    return result


@contextlib.contextmanager
def tested_on_staging(staging, permit, manifest):
    """Production takes only what staging started, and only while staging is
    still exactly as the permit describes it. Reads staging, never writes it.

    Staging's own deployment lock is held, shared, until the caller is done.
    A staging deployment that arrives meanwhile waits for it. Only a candidate
    takes both locks, always production's first, so neither waits forever.
    """
    protected_dir(staging)
    protected_dir(staging / "releases")
    try:
        fd = os.open(staging / "deploy.lock", os.O_RDONLY | os.O_NOFOLLOW)
    except OSError as exc:
        raise ValueError("no staging deployment on this host to compare with") from exc
    with os.fdopen(fd) as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("staging is being deployed right now") from None
        pending, state, current = (staging / name for name in ("pending.json", "state.json", "current"))
        require(not pending.exists() and not pending.is_symlink(), "staging has an unfinished deployment")
        require(state.is_file() and not state.is_symlink() and current.is_symlink(), "staging has no finished deployment")
        record = strict_json(state.read_bytes())
        running = current.resolve(strict=True)
        require(running.parent == (staging / "releases").resolve(), "unsafe staging current symlink")
        live = {"sha": record["sha"], "sequence": record["sequence"], "release": running.name}
        for key, value in live.items():
            require(same(permit["staging"][key], value), f"staging changed since the permit: {key}")
        for key in ("version", "pack_digest", "neoforge", "minecraft"):
            require(record["environment"] == "staging" and same(record[key], manifest[key]),
                    f"staging did not test this candidate: {key}")
        # The fields above move on with a commit that starts nothing. "started"
        # stays with the build that staging really runs, whole payload included.
        started = record.get("started")
        require(started is not None, "staging has no record of the files it started; deploy there with this receiver first")
        exact_keys(started, ("sha", "release", "payload_digest"))
        require(same(started["release"], running.name), "staging's started record is for another release folder")
        require(same(started["sha"], manifest["sha"]), "staging did not start this candidate's own commit")
        require(same(started["payload_digest"], manifest["payload_digest"]), "staging started different files")
        prefix = "runtime/mods/"
        ours = {name[len(prefix):]: info["sha256"] for name, info in manifest["files"].items()
                if name.startswith(prefix) and name.endswith(".jar") and "/" not in name[len(prefix):]}
        require(ours and mod_jars(running) == ours, "staging runs different mod files")
        yield


@contextlib.contextmanager
def approved_candidate(config, manifest):
    """Every check of a candidate, then its permit while staging is held still."""
    require(config.permit is not None and config.staging is not None, "this host has no candidate path")
    permit = read_permit(config.permit)
    used = config.permit.parent / USED_PERMITS / (permit["permit"] + ".json")
    require(not used.exists() and not used.is_symlink(), "candidate permit number was already used")
    for key in PERMIT_FIELDS:
        require(same(permit[key], manifest[key]), f"permit is for a different candidate: {key}")
    with tested_on_staging(config.staging, permit, manifest):
        yield permit


def use_permit(config, permit):
    """Spend the permit: from the rename on, it can never allow anything again.

    Called under both deployment locks, after every check and before anything
    is installed, so a missing or changed permit leaves nothing behind. The
    rename is one step, so a crash leaves the permit either still whole or
    already in the used folder, never neither.
    """
    require(read_permit(config.permit) == permit, "candidate permit changed during the deployment")
    folder = config.permit.parent / USED_PERMITS
    if not folder.exists() and not folder.is_symlink():
        folder.mkdir(mode=0o700)
        sync_dir(folder.parent)
    protected_dir(folder)
    used = folder / (permit["permit"] + ".json")
    require(not used.exists() and not used.is_symlink(), "candidate permit number was already used")
    os.rename(config.permit, used)
    sync_dir(folder)
    sync_dir(folder.parent)
    print(f"candidate permit {permit['permit']} is now used, whatever happens next", flush=True)
    # The owner could have replaced the file between the look above and the rename.
    require(read_permit(used) == permit, "candidate permit was replaced while it was being used")


def deploy(config, stream, system=None):
    system = system or Systemd(config)
    root = config.root
    protected_dir(root)
    for name in ("releases", "shared", "backups"):
        protected_dir(root / name)
    uid, gid = pwd.getpwnam(config.user).pw_uid, grp.getgrnam(config.group).gr_gid
    require(uid != 0 and gid != 0, "runtime must be unprivileged")
    properties = safe_properties(config)
    fd = os.open(root / "deploy.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        # On power loss mid-deploy, refuse to guess which world is safe.
        pending = root / "pending.json"
        require(not pending.exists() and not pending.is_symlink(), "unfinished deployment; recover manually from backup")
        current = root / "current"
        state = root / "state.json"
        old = None
        if state.exists() or state.is_symlink():
            regular(state)
            old = strict_json(state.read_bytes())
        old_release = None
        if current.is_symlink():
            old_release = current.resolve(strict=True)
            require(old_release.parent == root / "releases" and old_release.is_dir(), "unsafe current symlink")
        else:
            require(not current.exists(), "current is not a symlink")
        require((old is None) == (old_release is None), "deployment state/current mismatch")
        with tempfile.TemporaryDirectory(prefix=".incoming-", dir=root) as tmp, contextlib.ExitStack() as held:
            incoming = Path(tmp)
            manifest = unpack(stream, incoming, config.environment)
            decision = production_order(manifest, old)
            new_state = {k: v for k, v in manifest.items() if k != "files"}
            if decision in ("replay", "stale"):
                print(decision)
                return decision
            if decision == "advance":
                # Nothing is started, so these files must not pass for the running ones.
                if "started" in old:
                    new_state["started"] = old["started"]
                atomic_json(state, new_state)
                print("same pack; no restart")
                return decision
            permit = None
            if manifest["schema"] == CANDIDATE_SCHEMA:
                # Staging stays locked until this deployment has ended, rollback included.
                permit = held.enter_context(approved_candidate(config, manifest))
                new_state["permit"] = permit["permit"]
            # The archive was completely verified/extracted; its real disk
            # usage is already reflected in statvfs. Replays and same-pack
            # advances above never stop or snapshot a world.
            if config.environment == "staging":
                checked_staging_world(config)
            require_snapshot_headroom(root)
            release = root / "releases" / (manifest["sha"] + "-" + uuid.uuid4().hex[:12])
            if config.environment == "staging":
                # Saved with the rest only after the new server is ready.
                new_state["started"] = {"sha": manifest["sha"], "release": release.name,
                                        "payload_digest": payload_digest(manifest["files"])}
            runtime = incoming / "runtime"
            # Owner-configured launch files, never archive-supplied.
            (runtime / "server.properties").write_text(properties)
            shutil.copyfile(config.eula, runtime / "eula.txt")
            shutil.copyfile(config.jvm_args, runtime / "user_jvm_args.txt")
            (runtime / "run.sh").chmod(0o755)
            shared = root / "shared"
            fixed_dir(shared / "world")
            # Everything above only read, or wrote to the temporary folder.
            if permit:
                use_permit(config, permit)
            for name in PLAYERS:
                target = shared / name
                if target.exists() or target.is_symlink():
                    regular(target)
                else:
                    target.write_text("[]\n")
                    os.chown(target, uid, gid)
                (runtime / name).symlink_to(target)
            (runtime / "world").symlink_to(shared / "world")
            # Ownership only, not symlink following; the runtime never executes as root.
            os.rename(runtime, release)
            backup = root / "backups" / (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + uuid.uuid4().hex[:12])
            backup.mkdir(mode=0o700)
            # Write a persistent recovery marker before the first service mutation.
            atomic_json(pending, {"candidate": new_state, "old_release": str(old_release) if old_release else None,
                                  "backup": str(backup), "new_release": str(release)})
            stopped = switched = backed_up = False
            try:
                system.stop(require_saved=True)
                stopped = True
                if config.environment == "staging":
                    checked_staging_world(config)
                chown_tree(release, uid, gid)
                copy_shared(shared, backup / "shared")
                backed_up = True
                if config.environment == "staging":
                    reset_staging_world(config, backup, uid, gid)
                install_preset(shared, incoming / "preset.zip", uid, gid)
                atomic_current(root, release)
                switched = True
                system.start_and_wait()
                atomic_json(state, new_state)
            except BaseException:
                # A failed new world may have changed data. Never boot the old
                # runtime against those mutations; restore the stopped snapshot.
                if not stopped:
                    raise
                system.stop()
                if backed_up:
                    os.rename(shared, backup / "failed-shared")
                    copy_shared(backup / "shared", shared)
                if switched:
                    if old_release:
                        atomic_current(root, old_release)
                    else:
                        current.unlink()
                if old_release:
                    system.start_and_wait()
                pending.unlink()
                raise
            # State is committed; a failure removing the recovery marker is
            # a safe stop for manual inspection, not a rollback after commit.
            pending.unlink()
            print(f"deployed {manifest['version']} {manifest['sha']}")
            return "deployed"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("environment", choices=sorted(ENVIRONMENTS))
    args = parser.parse_args()
    require(os.geteuid() == 0, "receiver must be run by the fixed root-owned command")
    env = args.environment
    directory = Path("/etc/sickos") / env
    # Root fixes these values. Nothing from SSH or the archive is used as a path.
    config = Config(Path("/srv/sickos") / env, env, f"sickos-{env}", f"sickos-{env}",
                    25566 if env == "staging" else 25565, directory / "server.properties",
                    directory / "eula.txt", directory / "user_jvm_args.txt",
                    permit=directory / "candidate-permit.json" if env == "production" else None,
                    staging=Path("/srv/sickos/staging") if env == "production" else None)
    deploy(config, sys.stdin.buffer)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"deployment refused/failed: {error}", file=sys.stderr)
        raise SystemExit(1)
