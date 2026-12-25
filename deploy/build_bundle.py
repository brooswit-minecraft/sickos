#!/usr/bin/env python3
"""Build a private, exact, server-only runtime bundle, never a public artifact.

The existing full-world fixture supplies the real FreeTerraForged datapack.
The scratch preset-writer mod and its world are NOT included.
"""
from __future__ import annotations
import argparse
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(os.environ.get("SICKOS_SOURCE_ROOT", Path(__file__).resolve().parents[1])).resolve()
sys.path.insert(0, str(ROOT / "scripts"))
from prove_sickos_world import install, check_install, write_preset
from active_suite import NEOFORGE_MAVEN, fetch, pinned_hash  # noqa: E402
import sickos_pack  # noqa: E402
from server_host import CANDIDATE_SCHEMA, payload_digest, validate_bundle, safe_path  # noqa: E402


def hash_file(path, name="sha256"):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, name).hexdigest()


def install_verified_neoforge(runtime, neo):
    name = f"neoforge-{neo}-installer.jar"
    url = f"{NEOFORGE_MAVEN}/{neo}/{name}"
    content = fetch(url)
    expected = fetch(url + ".sha1").decode().strip().split()[0]
    if hashlib.sha1(content).hexdigest() != expected.lower():
        raise ValueError("official NeoForge installer SHA1 mismatch")
    (runtime / name).write_bytes(content)
    subprocess.run(["java", "-jar", name, "--installServer", "."], cwd=runtime, check=True, timeout=400)
    # Only the disposable preset writer runs with this local testing config.
    (runtime / "eula.txt").write_text("eula=true\n")
    (runtime / "user_jvm_args.txt").write_text("-Xmx5G\n")
    (runtime / "server.properties").write_text("server-ip=127.0.0.1\nserver-port=25599\nonline-mode=false\n"
                                              "level-seed=sickos\nview-distance=4\nsimulation-distance=3\n"
                                              "max-tick-time=-1\n")


def deterministic_preset(source, destination):
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(source.rglob("*")):
            if path.is_file():
                info = zipfile.ZipInfo(path.relative_to(source).as_posix(), (1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, path.read_bytes())


def package(runtime, preset, output, metadata):
    files = {"preset.zip": preset, "runtime/run.sh": runtime / "run.sh"}
    for directory in ("mods", "libraries", "config", "defaultconfigs", "resourcepacks"):
        folder = runtime / directory
        if folder.exists():
            for path in sorted(folder.rglob("*")):
                if path.is_symlink():
                    raise ValueError("runtime contains unexpected symlink")
                if path.is_file():
                    files["runtime/" + path.relative_to(runtime).as_posix()] = path
    for name in files:
        safe_path(name)
    manifest = dict(metadata, schema=CANDIDATE_SCHEMA if "asset_id" in metadata else 1, files={
        name: {"size": path.stat().st_size, "sha256": hash_file(path)} for name, path in files.items()})
    if manifest["schema"] == CANDIDATE_SCHEMA:
        manifest["payload_digest"] = payload_digest(manifest["files"])
    validate_bundle(manifest, metadata["environment"])
    content = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    with tarfile.open(output, "w:gz") as archive:
        info = tarfile.TarInfo("manifest.json")
        info.size = len(content)
        archive.addfile(info, io.BytesIO(content))
        for name, path in sorted(files.items()):
            info = tarfile.TarInfo(name)
            info.size = path.stat().st_size
            with path.open("rb") as stream:
                archive.addfile(info, stream)
    return manifest


def verify_release_pack(mrpack, roster, runtime):
    """The released server file list, URLs and both content digests must match the exact install."""
    with zipfile.ZipFile(mrpack) as archive:
        index = json.loads(archive.read("modrinth.index.json"))
        expected_config = {f"overrides/{name}" for name in sickos_pack.CONFIG_FILES}
        expected_files = {"modrinth.index.json"} | expected_config
        if {name for name in archive.namelist() if not name.endswith("/")} != expected_files:
            raise ValueError("released pack contains unreviewed files")
        for name in sickos_pack.CONFIG_FILES:
            if archive.read(f"overrides/{name}") != (ROOT / name).read_bytes():
                raise ValueError("released configuration differs")
    pack = roster["pack"]
    if index.get("name") != pack["name"] or index.get("versionId") != pack["version"] or index.get("dependencies") != dict(pack["versions"]):
        raise ValueError("released pack metadata differs")
    expected = {f"mods/{e['filename']}": e for e in sickos_pack.entries(roster)}
    actual = {f["path"]: f for f in index["files"]}
    if set(actual) != set(expected) or len(actual) != len(index["files"]):
        raise ValueError("released pack roster differs")
    import urllib.parse
    for path, entry in expected.items():
        item = actual[path]
        downloads = [urllib.parse.quote(urllib.parse.unquote(url), safe=":/") for url in item["downloads"]]
        if downloads != [sickos_pack.file_url(entry)]:
            raise ValueError(f"released URL differs: {path}")
        sides = sickos_pack.entry_sides(entry)
        if item.get("env") != {side: "required" if side in sides else "unsupported" for side in sickos_pack.SIDES}:
            raise ValueError(f"released side differs: {path}")
        if "server" in sides:
            jar = runtime / "mods" / entry["filename"]
            for algorithm in ("sha1", "sha512"):
                if item["hashes"].get(algorithm) != hash_file(jar, algorithm):
                    raise ValueError(f"released server hash differs: {path}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--environment", choices=("staging", "production"), required=True)
    p.add_argument("--sha", required=True)
    p.add_argument("--sequence", type=int, required=True)
    p.add_argument("--tag", default="")
    p.add_argument("--release-id", type=int)
    p.add_argument("--mrpack", type=Path)
    p.add_argument("--candidate-asset-id", type=int, help="one-time release candidate only")
    p.add_argument("--candidate-asset-digest", help="one-time release candidate only")
    p.add_argument("--bootstrap", type=Path, required=True)
    p.add_argument("--installer", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    if subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip() != a.sha:
        raise ValueError("source checkout differs")
    pack = tomllib.loads((ROOT / "pack.toml").read_text())
    roster = sickos_pack.load_roster()
    if a.environment == "production" and (not a.mrpack or not a.release_id):
        raise ValueError("production requires exact published release artifact")
    candidate = {}
    if a.candidate_asset_id is not None or a.candidate_asset_digest is not None:
        if a.environment != "production" or hash_file(a.mrpack) != a.candidate_asset_digest:
            raise ValueError("candidate artifact differs from the approved digest")
        candidate = {"asset_id": a.candidate_asset_id, "asset_digest": a.candidate_asset_digest}
    with tempfile.TemporaryDirectory(prefix="sickos-bundle-") as tmp:
        work = Path(tmp)
        runtime = work / "server"
        logs = work / "logs"
        logs.mkdir()
        install(runtime, a.bootstrap.resolve(), a.installer.resolve(), "server")
        check_install(roster, runtime, "server")
        if a.mrpack:
            verify_release_pack(a.mrpack.resolve(), roster, runtime)
        neo = pack["versions"]["neoforge"]
        install_verified_neoforge(runtime, neo)
        write_preset(runtime, logs)
        deterministic_preset(runtime / "preset-work" / "output", work / "preset.zip")
        # The helper's boot generated local configs. Ship only reviewed pack
        # overrides, never the test world, test properties or generated defaults.
        for directory in ("config", "defaultconfigs", "resourcepacks"):
            target = runtime / directory
            if target.exists():
                shutil.rmtree(target)
            source = ROOT / directory
            if source.exists():
                shutil.copytree(source, target)
        # The helper must never ship; check exact hashed server roster after generation.
        expected = {entry["filename"] for entry in sickos_pack.entries(roster, "server")}
        if {p.name for p in (runtime / "mods").iterdir() if p.is_file()} != expected:
            raise ValueError("preset generation modified mod roster")
        for entry in sickos_pack.entries(roster, "server"):
            algorithm, digest = pinned_hash(entry)
            if hash_file(runtime / "mods" / entry["filename"], algorithm) != digest:
                raise ValueError("preset generation modified pinned mod bytes")
        # The pack index is itself content-addressed. Include pack.toml (version and
        # loader pin) as well; a docs-only commit is not a runtime change.
        digest = hashlib.sha256((ROOT / "pack.toml").read_bytes() + (ROOT / "index.toml").read_bytes()).hexdigest()
        manifest = package(runtime, work / "preset.zip", a.output, {
            "environment": a.environment, "sha": a.sha, "version": pack["version"],
            "sequence": a.sequence, "pack_digest": digest, "tag": a.tag or None,
            "release_id": a.release_id, "neoforge": neo, "minecraft": pack["versions"]["minecraft"], **candidate})
        print(f"Exact private bundle: {len(expected)} server JARs, {len(manifest['files'])} files")


if __name__ == "__main__":
    main()
