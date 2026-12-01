RUN := uv run --locked
LINTED := tests/triage.py tools evaluation
INPUTS := evaluation/container/Dockerfile.inputs
INPUTS_REGISTRY := ghcr.io/vitsalis
PROJECTS := evaluation/macro-benchmark/projects
SCALE_PROJECTS := evaluation/scale/projects
SCALE_MEMORY_MIB ?= 4096
COMPARISON := evaluation/comparison
TOOL ?=
TOOL_MEMORY_MIB ?= 16384
DYPYBENCH := evaluation/dypybench
DYPYBENCH_IMAGE := pycg-eval-dypybench
METRICS := evaluation/metrics.json
EVAL_OUT ?= $(or $(TMPDIR),/tmp)/pycg-evaluation
EVAL_JOBS ?= $(shell nproc)
BASE ?=
SUMMARY ?= /dev/stdout
LABELS ?= /dev/stdout
OUTPUTS ?= /dev/stdout
GIT_COMMON = $(abspath $(shell git rev-parse --git-common-dir))
COMMIT = $(shell git rev-parse --short=10 HEAD)
RESULT = $(EVAL_OUT)/pycg-$(COMMIT)
BASE_COMMIT = $(shell git rev-parse --short=10 $(BASE))
BASE_RESULT = $(EVAL_OUT)/pycg-$(BASE_COMMIT)
BASE_TREE = $(EVAL_OUT)/tree-$(BASE_COMMIT)
BASE_METRICS = $(EVAL_OUT)/metrics-$(BASE_COMMIT).json
sandbox = docker run --rm --network none --read-only --tmpfs /tmp \
	--memory $(1) --memory-swap $(1) --cap-drop ALL \
	--security-opt no-new-privileges --user $$(id -u):$$(id -g) \
	-e HOME=/tmp -e PYTHONHASHSEED=0 \
	-v $(CURDIR):$(CURDIR):ro -v $(GIT_COMMON):$(GIT_COMMON):ro \
	-v $(EVAL_OUT):$(EVAL_OUT) $(2) python3 -I
SANDBOX = $(call sandbox,6g,pycg-eval-runner)
RUST_IMAGE = rust:1.100.0-slim-trixie@sha256:3b199fd6db7d709274df56565b8f4003f9e30d7bfcff9d53148c86053b7855e2
CARGO_CACHE ?= $(or $(XDG_CACHE_HOME),$(HOME)/.cache)/pycg-cargo
rust_release = mkdir -p $(CARGO_CACHE) && docker run --rm --memory 4g --memory-swap 4g \
	--cap-drop ALL --security-opt no-new-privileges --user $$(id -u):$$(id -g) \
	-e HOME=/tmp -e RUSTUP_TOOLCHAIN=1.100.0 -e CARGO_HOME=$(CARGO_CACHE) \
	-v $(1):$(1) -v $(CARGO_CACHE):$(CARGO_CACHE) -w $(1) \
	$(RUST_IMAGE) cargo build --release --locked
SCALE_CONTAINER_MIB = $(shell python3 -I evaluation/scale/measure.py container-mib $(SCALE_MEMORY_MIB))
SCALE_SANDBOX = $(call sandbox,$(SCALE_CONTAINER_MIB)m,pycg-eval-runner)
SCALE_MEASURE = $(CURDIR)/evaluation/scale/measure.py
SCALE_RESULT = $(EVAL_OUT)/scale-$(COMMIT)
SCALE_BASE_RESULT = $(EVAL_OUT)/scale-$(BASE_COMMIT)
LOOP = $(SANDBOX) $(CURDIR)/evaluation/common/loop.py
GATE = $(SANDBOX) $(CURDIR)/evaluation/common/gate.py
LABELER = $(SANDBOX) $(CURDIR)/evaluation/common/labels.py
measure = $(call rust_release,$(1)) \
	&& $(SANDBOX) $(1)/evaluation/common/loop.py run --checkout $(1) \
	--name $(2) --micro-jobs $(EVAL_JOBS) --out $(EVAL_OUT) \
	&& $(GATE) digest $(1) > $(EVAL_OUT)/$(2)/benchmark_sha256
measured = test -f $(RESULT)/result.json || ($(call measure,$(CURDIR),$(notdir $(RESULT))))
base_metrics = git rev-parse --verify --quiet $(BASE)^{commit} > /dev/null \
	&& (git show $(BASE):$(METRICS) > $(BASE_METRICS) 2> /dev/null \
	|| : > $(BASE_METRICS))
need_base = $(if $(BASE),,$(error $@ needs BASE=<git ref of the base commit>))
base_is_not_head = test "$(BASE_COMMIT)" != "$(COMMIT)" \
	|| (echo "$@: BASE is this commit, whose result is $(RESULT)" >&2 && false)
need_name = $(if $(NAME),,$(error $@ needs NAME=<package of evaluation/scale/projects.toml>))
measure_scale = $(call rust_release,$(1)) \
	&& $(SCALE_SANDBOX) $(SCALE_MEASURE) run --checkout $(1) --name $(notdir $(2)) \
	--package $(NAME) --out $(EVAL_OUT) --memory-mib $(SCALE_MEMORY_MIB)
scale_record = $(1)/scale/$(NAME).record.json
tool_field = $(shell python3 -I $(COMPARISON)/measure.py field $(TOOL) $(1))
TOOL_IMAGE = $(call tool_field,image)
TOOL_SOURCE = $(call tool_field,source)
TOOL_COMMIT = $(call tool_field,commit)
TOOL_TREE = $(EVAL_OUT)/tree-$(TOOL_COMMIT)
TOOL_CHECKOUT = $(or $(call tool_field,directory),$(if $(TOOL_COMMIT),$(TOOL_TREE)),$(CURDIR))
TOOL_CONTAINER_MIB = $(shell python3 -I evaluation/scale/measure.py container-mib $(TOOL_MEMORY_MIB))
TOOL_SANDBOX = $(call sandbox,$(TOOL_CONTAINER_MIB)m,$(TOOL_IMAGE))
TOOLS_MEASURE = $(CURDIR)/$(COMPARISON)/measure.py
TOOLS_RESULT = $(EVAL_OUT)/tools-$(COMMIT)
TOOLS_CONVERTED = $(TOOLS_RESULT)-converted-$(COMMIT)
need_tool = $(if $(TOOL_IMAGE),,$(error $@ needs TOOL=<tool of $(COMPARISON)/tools.toml>))
tool_checkout = $(if $(filter repository,$(TOOL_SOURCE)),$(call rust_release,$(CURDIR)),\
	$(if $(TOOL_COMMIT),git worktree add --detach $(TOOL_TREE) $(TOOL_COMMIT)))
tool_checkout_remove = $(if $(TOOL_COMMIT),git worktree remove --force $(TOOL_TREE),true)
TOOLS_IMAGES := evaluation/container/Dockerfile.comparison
field_of_tool = $(shell python3 -I $(COMPARISON)/measure.py field $(1) $(2))
tool_image_build = docker build --target $(1) -t $(call field_of_tool,$(1),image) \
	--build-arg PIN=$(call field_of_tool,$(1),pin) -f $(TOOLS_IMAGES) $(COMPARISON)
ENGINES_TAG := python-engine-final
ENGINES_COMMIT = $(shell git rev-parse --short=10 $(ENGINES_TAG)^{commit})
ENGINES_TREE = $(EVAL_OUT)/tree-$(ENGINES_COMMIT)
ENGINES_PYTHON = $(EVAL_OUT)/pycg-$(ENGINES_COMMIT) $(EVAL_OUT)/scale-$(ENGINES_COMMIT)
ENGINES_RUST = $(EVAL_OUT)/rust-$(ENGINES_COMMIT) $(EVAL_OUT)/scale-rust-$(ENGINES_COMMIT)
ENGINES = $(SANDBOX) $(CURDIR)/$(COMPARISON)/engines.py \
	--python $(ENGINES_PYTHON) --rust $(ENGINES_RUST)

define gate
$(base_metrics)
$(GATE) check $(RESULT) $(BASE_RESULT) $(BASE_METRICS)
endef

define report
$(GATE) report $(RESULT) $(CURDIR)/$(METRICS) >> $(SUMMARY)
endef

define measure_base
$(base_is_not_head)
git worktree add --detach $(BASE_TREE) $(BASE)
$(MAKE) --no-print-directory -C $(BASE_TREE) eval-measure-pr BASE= EVAL_OUT=$(EVAL_OUT) \
	|| (git worktree remove --force $(BASE_TREE) && false)
git worktree remove --force $(BASE_TREE)
endef

define measure_scale_base
$(base_is_not_head)
git worktree add --detach $(BASE_TREE) $(BASE)
$(MAKE) --no-print-directory -C $(BASE_TREE) eval-scale BASE= NAME=$(NAME) \
	SCALE_MEMORY_MIB=$(SCALE_MEMORY_MIB) EVAL_OUT=$(EVAL_OUT) \
	|| (git worktree remove --force $(BASE_TREE) && false)
git worktree remove --force $(BASE_TREE)
endef

define measure_engines
git worktree add --detach $(ENGINES_TREE) $(ENGINES_TAG)
$(MAKE) --no-print-directory -C $(ENGINES_TREE) $(1) BASE= EVAL_OUT=$(EVAL_OUT) \
	EVAL_JOBS=1 SCALE_MEMORY_MIB=$(TOOL_MEMORY_MIB) \
	|| (git worktree remove --force $(ENGINES_TREE) && false)
git worktree remove --force $(ENGINES_TREE)
endef

define compare
$(LOOP) compare $(BASE_RESULT) $(RESULT) > $(RESULT)-changes.txt
$(base_metrics)
$(GATE) summary $(RESULT) $(BASE_RESULT) $(BASE_METRICS) \
	--changes $(RESULT)-changes.txt >> $(SUMMARY)
endef

.PHONY: setup test test-rust test-python lint check format eval-inputs eval-inputs-build eval \
	eval-record eval-diff eval-measure-pr eval-measure-base eval-gate eval-report eval-compare \
	eval-labels changes eval-scale eval-tools eval-tools-scale eval-engines \
	eval-engines-record eval-tools-convert eval-tools-record eval-trace \
	eval-dypybench-inputs eval-tools-dypybench

setup:
	uv sync --locked

test: test-rust test-python

test-rust:
	cargo test --locked

test-python:
	$(RUN) python tools/test.py

lint:
	$(RUN) ruff check $(LINTED)
	$(RUN) ruff format --check $(LINTED)
	$(RUN) python tools/no_comments.py
	cargo fmt --check
	cargo clippy --locked --all-targets -- -D warnings

check:
	$(RUN) python tools/check.py $(if $(FULL),--full) $(if $(BASE),--base $(BASE))

format:
	$(RUN) ruff check --select I --fix $(LINTED)
	$(RUN) ruff format $(LINTED)
	cargo fmt

eval-inputs-build:
	docker build --target macro -t pycg-eval-macro -f $(INPUTS) .
	docker build --target network -t pycg-eval-runner -f $(INPUTS) .

eval-inputs:
	@key=$$(python3 -I tools/inputs_key.py) && \
	if docker pull $(INPUTS_REGISTRY)/pycg-eval-macro:$$key \
		&& docker pull $(INPUTS_REGISTRY)/pycg-eval-runner:$$key; then \
		docker tag $(INPUTS_REGISTRY)/pycg-eval-macro:$$key pycg-eval-macro \
		&& docker tag $(INPUTS_REGISTRY)/pycg-eval-runner:$$key pycg-eval-runner \
		&& echo "eval-inputs: pulled the inputs images of key $$key from $(INPUTS_REGISTRY)"; \
	else \
		echo "eval-inputs: no inputs images of key $$key at $(INPUTS_REGISTRY): building them" \
		&& $(MAKE) --no-print-directory eval-inputs-build \
		&& echo "eval-inputs: built the inputs images of key $$key"; \
	fi
	@copy=$(EVAL_OUT)/inputs-$$(python3 -I tools/inputs_key.py) && \
	if [ -f $$copy/done ]; then echo "eval-inputs: the sources are copied in $$copy"; \
	else partial=$$copy.partial-$$$$ && mkdir -p $$partial/macro $$partial/scale && \
		docker run --rm --network none --user $$(id -u):$$(id -g) \
			-v $$partial/macro:/out -v $$partial/scale:/scale \
			pycg-eval-macro sh -c \
			'cp -RP /inputs/macro-benchmark/projects/. /out/ && cp -RP /inputs/scale/projects/. /scale/' && \
		touch $$partial/done && chmod -R a-w $$partial && \
		{ mv -T $$partial $$copy 2> /dev/null || { chmod -R u+w $$partial && rm -rf $$partial; }; } && \
		test -f $$copy/done && echo "eval-inputs: copied the sources to $$copy"; fi && \
	rm -rf $(PROJECTS) $(SCALE_PROJECTS) && mkdir $(PROJECTS) $(SCALE_PROJECTS) && \
	for source in $$copy/macro/* $$copy/scale/*; do \
		case $$source in $$copy/macro/*) into=$(PROJECTS);; *) into=$(SCALE_PROJECTS);; esac; \
		ln -s $$source $$into/ || exit 1; \
	done

eval: eval-inputs
	$(call measure,$(CURDIR),$(notdir $(RESULT)))
	$(report)

eval-record: eval-inputs
	$(measured)
	$(GATE) record $(RESULT) $(CURDIR)/$(METRICS) > $(EVAL_OUT)/metrics-$(COMMIT).json
	cp $(EVAL_OUT)/metrics-$(COMMIT).json $(METRICS)

eval-diff: eval-inputs
	$(need_base)
	$(measured)
	$(measure_base)
	$(compare)

eval-measure-pr: eval-inputs
	$(call measure,$(CURDIR),$(notdir $(RESULT)))

eval-measure-base: eval-inputs
	$(need_base)
	$(measure_base)

eval-gate: eval-inputs
	$(need_base)
	$(gate)

eval-report: eval-inputs
	$(report)

eval-compare: eval-inputs
	$(need_base)
	$(compare)

eval-labels: eval-inputs
	$(need_base)
	git diff --no-renames --name-only $(BASE) HEAD > $(EVAL_OUT)/changed-$(COMMIT).txt
	$(LABELER) $(RESULT)/result.json $(BASE_RESULT)/result.json \
		$(EVAL_OUT)/changed-$(COMMIT).txt $(EVAL_OUT)/labels-$(COMMIT).txt >> $(SUMMARY)
	cat $(EVAL_OUT)/labels-$(COMMIT).txt >> $(LABELS)

eval-scale: eval-inputs
	$(need_name)
	$(if $(BASE),$(measure_scale_base))
	$(call measure_scale,$(CURDIR),$(SCALE_RESULT))
	$(if $(BASE),$(SCALE_SANDBOX) $(SCALE_MEASURE) compare \
		$(call scale_record,$(SCALE_BASE_RESULT)) $(call scale_record,$(SCALE_RESULT)))

eval-tools: eval-inputs
	$(need_tool)
	$(tool_checkout)
	$(TOOL_SANDBOX) $(TOOLS_MEASURE) run $(TOOL) --checkout $(TOOL_CHECKOUT) \
		--out $(TOOLS_RESULT) --memory-mib $(TOOL_MEMORY_MIB) \
		--image-id $$(docker image inspect --format '{{.Id}}' $(TOOL_IMAGE)) \
		|| ($(tool_checkout_remove) && false)
	$(tool_checkout_remove)

eval-tools-scale: eval-inputs
	$(need_tool)
	$(need_name)
	$(tool_checkout)
	$(TOOL_SANDBOX) $(TOOLS_MEASURE) scale $(TOOL) --checkout $(TOOL_CHECKOUT) \
		--package $(NAME) --out $(TOOLS_RESULT) --memory-mib $(TOOL_MEMORY_MIB) \
		--image-id $$(docker image inspect --format '{{.Id}}' $(TOOL_IMAGE)) \
		|| ($(tool_checkout_remove) && false)
	$(tool_checkout_remove)

eval-engines: eval-inputs
	$(call measure_engines,$(if $(NAME),eval-scale eval-scale-rust NAME=$(NAME),eval-rust))
	$(ENGINES)

eval-engines-record: eval-inputs
	$(ENGINES) --now $(TOOLS_RESULT)/pycg --write $(TOOLS_RESULT)/engines.json

eval-tools-convert: eval-dypybench-inputs
	$(SANDBOX) $(CURDIR)/$(COMPARISON)/convert.py $(TOOLS_RESULT) $(TOOLS_CONVERTED)

eval-tools-record: eval-inputs
	$(SANDBOX) $(TOOLS_MEASURE) record $(TOOLS_RESULT) $(TOOLS_RESULT)-record
	rm -rf $(COMPARISON)/results
	cp -R $(TOOLS_RESULT)-record $(COMPARISON)/results

.PHONY: eval-tools-inputs
eval-tools-inputs:
	$(call tool_image_build,pyan3)
	$(call tool_image_build,jarvis)

eval-dypybench-inputs: eval-inputs
	docker build --provenance=false -t $(DYPYBENCH_IMAGE) \
		-f evaluation/container/Dockerfile.dypybench .
	@id=$$(docker image inspect --format '{{.Id}}' $(DYPYBENCH_IMAGE)) && \
	copy=$(EVAL_OUT)/dypybench-$${id#sha256:} && \
	if [ -f $$copy/done ]; then echo "eval-dypybench-inputs: the inputs are copied in $$copy"; \
	else partial=$$copy.partial-$$$$ && mkdir -p $$partial && \
		docker run --rm --network none --user $$(id -u):$$(id -g) -v $$partial:/out \
			$(DYPYBENCH_IMAGE) cp -RP /inputs/dypybench/. /out/ && \
		touch $$partial/done && chmod -R a-w $$partial && \
		{ mv -T $$partial $$copy 2> /dev/null || { chmod -R u+w $$partial && rm -rf $$partial; }; } && \
		test -f $$copy/done && echo "eval-dypybench-inputs: copied the inputs to $$copy"; fi && \
	rm -f $(DYPYBENCH)/inputs && ln -s $$copy $(DYPYBENCH)/inputs

eval-tools-dypybench: eval-dypybench-inputs
	$(need_tool)
	$(tool_checkout)
	$(TOOL_SANDBOX) $(CURDIR)/$(DYPYBENCH)/recall.py run $(TOOL) --checkout $(TOOL_CHECKOUT) \
		--out $(TOOLS_RESULT) --memory-mib $(TOOL_MEMORY_MIB) \
		--image-id $$(docker image inspect --format '{{.Id}}' $(TOOL_IMAGE)) \
		$(foreach name,$(NAME),--project $(name)) \
		|| ($(tool_checkout_remove) && false)
	$(tool_checkout_remove)

changes:
	$(need_base)
	python3 -I tools/check.py --base $(BASE) --detect $(OUTPUTS) >> $(SUMMARY)

eval-trace:
	$(if $(NAME),,$(error $@ needs NAME=<project of evaluation/macro-benchmark/projects.toml>))
	mkdir -p evaluation/results/trace
	NAME=$(NAME) EVAL_UID=$$(id -u) EVAL_GID=$$(id -g) docker compose -f evaluation/compose.yaml \
		run --rm trace $(if $(wildcard evaluation/macro-benchmark/dynamic/$(NAME).json),--compare)
