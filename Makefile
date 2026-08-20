PYTHON ?= python
ARGS ?=

.PHONY: build run test

build:
	$(PYTHON) -m compileall -q mini_redis.py internal

run:
	$(PYTHON) -m mini_redis $(ARGS)

test:
	$(PYTHON) -m unittest discover -s tests -v
