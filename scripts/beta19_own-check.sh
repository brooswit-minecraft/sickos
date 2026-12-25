# Dynamic Atmosphere's own server check, unchanged, with this pack's Layered Blocks and its companion.
set -euo pipefail
git clone -q --depth 1 --branch v1.10.0-alpha.1 https://github.com/brooswit-minecraft/dynamic-atmosphere build/da
cd build/da
test "$(git rev-parse HEAD)" = 9ee89c0838b7cc20365554bcafa9c32fe7b0b03f
./gradlew build -x test --no-daemon -q -Pmod_version=1.10.0-alpha.1  # the test-only mods accept exactly the version they were built with
mkdir -p extra
curl -fsSL --retry 3 -o extra/dynamicatmosphere-1.10.0-alpha.1.jar https://github.com/brooswit-minecraft/dynamic-atmosphere/releases/download/v1.10.0-alpha.1/dynamicatmosphere-1.10.0-alpha.1.jar
curl -fsSL --retry 3 -o extra/companion.jar https://github.com/brooswit-minecraft/layered-blocks-flowing-fluids-immersion/releases/download/v0.3.0/layeredslopesflowingfluids-0.3.0.jar
sha256sum -c <<'SUMS'
3ca08630ccb0727f8a130f24d4627f41cf7938a387d63d6d7a25f929706c05fb  extra/dynamicatmosphere-1.10.0-alpha.1.jar
44539ffe94fd88f5447d3aa0896b836ca91653b7a19ff8becd56f3e5066ee934  extra/companion.jar
SUMS
sed -i 's/^layeredslopes_version=.*/layeredslopes_version=0.13.0/; s/^layeredslopes_sha512=.*/layeredslopes_sha512=27c6f574d6500582dbfb8f453663ecb7219f3cfab69f3e3be85bebf2412234fd47e997d3a756f1971e66f95fe7ee3fce927bd5137f3aebaafa0e3a15a03b08aa/' gradle.properties
sed -i 's|^        (mods / "flowing_fluids.jar").write_bytes(flowing_fluids)$|&\n        shutil.copy2(repo_root / "extra" / "companion.jar", mods / "companion.jar")|' scripts/boot-layered-blocks.py
git diff
grep -q 'extra" / "companion.jar' scripts/boot-layered-blocks.py
python3 scripts/boot-layered-blocks.py extra/dynamicatmosphere-1.10.0-alpha.1.jar \
  --dust-fixture "$(ls "$PWD"/forge/build/fixtures/dynamicatmosphere-dust-fixture-*.jar | head -n1)" \
  --qa-fixture "$(ls "$PWD"/forge/build/fixtures/dynamicatmosphere-qa-fixture-*.jar | head -n1)"
