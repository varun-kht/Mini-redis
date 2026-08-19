PYTHON ?= python
ARGS ?=

.PHONY: build run

build:
	$(PYTHON) -m compileall -q mini_redis.py internal

run:
	$(PYTHON) -m mini_redis $(ARGS)
