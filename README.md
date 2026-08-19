# Mini Redis

Mini Redis is a single-node, in-memory key-value store for learning how TCP, RESP, concurrency, expiration, and persistence work together. It uses Python 3.11 and the standard library.

## Run locally

Use your existing Conda environment. `make` uses the `python` on your active PATH.

```sh
conda activate work
python --version
make build
make run
```

To create `work` on a new machine, run `conda env create -f environment.yml` first. The server defaults to `127.0.0.1:6380` and starts in memory-only mode.

Open a second terminal to try the RESP2 commands with `redis-cli`.

```sh
redis-cli -2 -p 6380
```

```text
127.0.0.1:6380> SET name Varun
OK
127.0.0.1:6380> GET name
"Varun"
127.0.0.1:6380> SET counter 10
OK
127.0.0.1:6380> INCR counter
(integer) 11
127.0.0.1:6380> TTL counter
(integer) -1
127.0.0.1:6380> SET session abc123 EX 60
OK
```
