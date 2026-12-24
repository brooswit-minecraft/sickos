# packwiz modpack build.
#
# CI calls these same targets, so local and CI cannot drift.
# Requires Go (for `make tools`) or packwiz already on PATH.

# Pinned packwiz revision. packwiz publishes no tagged releases, so we pin a
# commit SHA. Bump deliberately, and re-run `make refresh` when you do.
PACKWIZ_REF ?= dfd8b68a4796c763e25bad50265ea1f1233e24f1

PACK_NAME    := $(shell sed -n 's/^name = "\(.*\)"/\1/p' pack.toml)
PACK_VERSION := $(shell sed -n 's/^version = "\(.*\)"/\1/p' pack.toml)
BUILD_DIR    := build
MRPACK       := $(BUILD_DIR)/$(PACK_NAME)-$(PACK_VERSION).mrpack

# Prefer a packwiz already on PATH; otherwise use the one `make tools` installs.
PACKWIZ ?= $(shell command -v packwiz 2>/dev/null || echo $(CURDIR)/bin/packwiz)

.PHONY: all build pack pack-check pack-verify refresh check verify-runtime tools clean \
	active-suite active-suite-check active-suite-verify active-suite-mrpack \
	curseforge curseforge-verify

all: build

## tools: install the pinned packwiz into ./bin (needs Go).
tools:
	@mkdir -p bin
	GOBIN=$(CURDIR)/bin go install github.com/packwiz/packwiz@$(PACKWIZ_REF)

## pack: rewrite mods/, the manifests and the index from pack/roster.toml.
pack:
	python3 scripts/sickos_pack.py generate --packwiz $(PACKWIZ)

## pack-check: fail if the committed pack differs from the roster (offline).
pack-check:
	python3 scripts/sickos_pack.py check

## pack-verify: compare every pin with its official source, check the mod ids
## and dependencies inside the jars, then check the exported mrpack.
pack-verify: build
	python3 scripts/sickos_pack.py verify --download-dir $(BUILD_DIR)/jars
	python3 scripts/sickos_pack.py check-mrpack --mrpack $(MRPACK) --jars $(BUILD_DIR)/jars

## refresh: rewrite index.toml from the files on disk.
refresh:
	$(PACKWIZ) refresh

## check: fail if `packwiz refresh` changes anything that is tracked in git.
check: refresh
	@if ! git diff --quiet -- pack.toml index.toml mods; then \
		echo "ERROR: 'packwiz refresh' produced a diff. Run 'make refresh' and commit the result."; \
		git --no-pager diff -- pack.toml index.toml mods; \
		exit 1; \
	fi
	@echo "OK: index is up to date."

## verify-runtime: prove the exported mrpack and a materialized server use the
## same NeoForge version, and that Dynamic Immersive Vehicles accepts it.
verify-runtime: build
	python3 scripts/verify-neoforge-runtime.py --mrpack $(MRPACK)

## build: export the pack to build/$(PACK_NAME)-$(PACK_VERSION).mrpack.
# Without --restrictDomains=false packwiz puts a CurseForge jar inside the .mrpack,
# which its license doesn't allow. With it the file holds only a link and the hashes.
build: refresh
	@mkdir -p $(BUILD_DIR)
	$(PACKWIZ) modrinth export --restrictDomains=false -o $(MRPACK)
	@echo "Built $(MRPACK)"

## curseforge: export the pack in CurseForge's format. Refuses, and names what is
## missing, unless CurseForge has every exact file. Uploads nothing.
curseforge:
	python3 scripts/curseforge_pack.py export --output $(BUILD_DIR)/$(PACK_NAME)-$(PACK_VERSION)-curseforge.zip

## curseforge-verify: list what CurseForge has and hasn't, and compare its files
## with the roster's hashes.
curseforge-verify:
	python3 scripts/curseforge_pack.py verify

## active-suite: regenerate active-suite/stable and /preview from suite.toml.
active-suite:
	python3 scripts/active_suite.py generate --packwiz $(PACKWIZ)

## active-suite-check: fail if the generated packs differ from suite.toml.
active-suite-check:
	python3 scripts/active_suite.py check --packwiz $(PACKWIZ)

## active-suite-verify: compare every pin with GitHub, Modrinth and the files.
active-suite-verify:
	python3 scripts/active_suite.py verify --download-dir $(BUILD_DIR)/active-suite-jars

## active-suite-mrpack: export one Prism import file per channel into build/.
active-suite-mrpack: active-suite-check
	@mkdir -p $(BUILD_DIR)
	cd active-suite/stable && $(PACKWIZ) modrinth export -o $(CURDIR)/$(BUILD_DIR)/active-suite-stable.mrpack
	cd active-suite/preview && $(PACKWIZ) modrinth export -o $(CURDIR)/$(BUILD_DIR)/active-suite-preview.mrpack

clean:
	rm -rf $(BUILD_DIR) bin
