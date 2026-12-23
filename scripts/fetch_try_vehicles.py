#!/usr/bin/env python3
"""TEMPORARY, side branch only: fetch MTS Official Content Pack V29 for a disposable test client.

Source: CurseForge's own public download for project 292217, file 7933734. No key, no mirror.
"""
import hashlib, http.cookiejar, json, os, pathlib, re, sys, urllib.request, zipfile

URL = "https://www.curseforge.com/api/v1/mods/292217/files/7933734/download"
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
with opener.open(urllib.request.Request(URL, headers={"User-Agent": "sickos-pack-check"}), timeout=120) as answer:
    print("V29 served from", answer.geturl().split("?")[0], answer.status, answer.headers.get("Content-Type"))
    data = answer.read()
jar = pathlib.Path("build/try").resolve()
jar.mkdir(parents=True, exist_ok=True)
jar /= "MTS-Official-Pack-1.21.1-V29.jar"
jar.write_bytes(data)
print("V29 bytes", len(data), "sha256", hashlib.sha256(data).hexdigest(), "sha1", hashlib.sha1(data).hexdigest())
print("V29 sha512", hashlib.sha512(data).hexdigest())
archive = zipfile.ZipFile(jar)
toml = archive.read("META-INF/neoforge.mods.toml").decode()
print("V29 toml", toml)
assert 'version="29' in toml.replace(" ", "") or "V29" in toml, "this is not V29"
ids = re.findall(r'^\s*modId\s*=\s*"([^"]+)"', toml.split("[[dependencies")[0], re.M)
if "GITHUB_ENV" in os.environ:
    with open(os.environ["GITHUB_ENV"], "a") as env:
        env.write(f"TRY_JARS={jar}\nTRY_IDS={' '.join(ids)}\n")
if "--look" in sys.argv:
    names = archive.namelist()
    print("LOOK nested jars", [n for n in names if n.endswith(".jar")])
    for name in names:
        if "/jsondefs/vehicles/" in name and name.endswith(".json"):
            text = re.sub(r"(?m)//.*$|/\*(?s:.*?)\*/", "", archive.read(name).decode("utf-8-sig"))
            text = re.sub(r",(\s*[}\]])", r"\1", text)
            try:
                car = json.loads(text)
            except ValueError as error:
                print("LOOK unreadable here", name, error)
                continue
            defaults = [p.get("defaultPart") for p in car.get("parts", []) if p.get("defaultPart")]
            print("LOOK", name.split("/jsondefs/")[1], "aircraft", car["motorized"].get("isAircraft"),
                  [d["subName"] if "subName" in d else "" for d in car.get("definitions", [])][:3], "defaults", defaults[:14], "fuel", car["motorized"].get("defaultFuelQty"))
            if "merc" in name:
                for i, p in enumerate(car["parts"]):
                    print("LOOK part", i, p.get("types"), p.get("defaultPart"), p.get("isController"), p.get("pos"), p.get("conditionalDefaultParts"))
