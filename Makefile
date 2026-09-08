PYTHON ?= python
ARGS ?=

.PHONY: build run test benchmark profile

build:
	$(PYTHON) -m compileall -q mini_redis.py internal benchmark

run:
	$(PYTHON) -m mini_redis $(ARGS)

test:
	$(PYTHON) -m unittest discover -s tests -v

benchmark:
	$(PYTHON) -m benchmark.run $(ARGS)

profile:
	$(PYTHON) -m cProfile -o mini-redis.prof -m benchmark.profile_server
