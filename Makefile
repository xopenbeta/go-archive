PYTHON ?= python3
VERSION ?= 1.27.5
PLATFORM ?= macos-x86_64
OUTPUT_DIR ?= dist
WORK_DIR ?= .work

PACKAGE_NAME := go-$(VERSION)-$(PLATFORM)
ifeq ($(findstring windows,$(PLATFORM)),windows)
ARCHIVE := $(PACKAGE_NAME).zip
else
ARCHIVE := $(PACKAGE_NAME).tar.gz
endif

.PHONY: help check-versions check-versions-check package smoke clean

help:
	@echo "go-archive Makefile"
	@echo ""
	@echo "Targets:"
	@echo "  check-versions         Update versions.json from go.dev"
	@echo "  check-versions-check   Fail if versions.json is stale"
	@echo "  package                Package one Go version/platform"
	@echo "  smoke                  Package and smoke test (host platform only)"
	@echo "  clean                  Remove dist/ and .work/"
	@echo ""
	@echo "Variables:"
	@echo "  VERSION    Go version without the go prefix (default: $(VERSION))"
	@echo "  PLATFORM   go-archive platform id (default: $(PLATFORM))"
	@echo "  PYTHON     Python interpreter (default: $(PYTHON))"
	@echo ""
	@echo "Examples:"
	@echo "  make package VERSION=1.27.5 PLATFORM=linux-x86_64"
	@echo "  make smoke VERSION=1.26.12 PLATFORM=macos-arm64"

check-versions:
	./scripts/check-versions.sh

check-versions-check:
	./scripts/check-versions.sh --check

package:
	$(PYTHON) scripts/package-go.py \
		--version $(VERSION) \
		--platform $(PLATFORM) \
		--output-dir $(OUTPUT_DIR) \
		--work-dir $(WORK_DIR)

smoke: package
	$(PYTHON) scripts/smoke-test.py \
		--archive $(OUTPUT_DIR)/$(ARCHIVE) \
		--platform-id $(PLATFORM) \
		--version $(VERSION)

clean:
	rm -rf $(OUTPUT_DIR) $(WORK_DIR)
