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

The following command starts the local server with persistence and metrics enabled.

```sh
make run ARGS="--aof ./data/appendonly.aof --metrics-port 9121"
curl http://127.0.0.1:9121/metrics
```

## Run with Docker

Build an image on any Docker host and run it without a local Python installation.

```sh
docker build -t mini-redis .
docker run --rm -p 127.0.0.1:6380:6380 mini-redis
```

For persistent storage and Prometheus metrics, use Compose instead.

```sh
docker compose up --build -d
docker compose ps
redis-cli -2 -p 6380 PING
curl http://127.0.0.1:9121/metrics
```

Compose stores the AOF in the `mini-redis-data` named volume. The image includes a TCP health check that sends `PING` to the server.

| CLI flag | Environment variable | Local default |
| --- | --- | --- |
| `--host` | `MINI_REDIS_HOST` | `127.0.0.1` |
| `--port` | `MINI_REDIS_PORT` | `6380` |
| `--max-clients` | `MINI_REDIS_MAX_CLIENTS` | `128` |
| `--aof` | `MINI_REDIS_AOF` | Disabled |
| `--metrics-host` | `MINI_REDIS_METRICS_HOST` | `127.0.0.1` |
| `--metrics-port` | `MINI_REDIS_METRICS_PORT` | Disabled |

The image binds to `0.0.0.0` inside the container. Use environment variables to configure the Docker listener so the server and health check use the same address. The example port mappings publish to loopback on the Docker host. Connections use plaintext RESP2 and require no authentication.

## Commands

| Area | Commands |
| --- | --- |
| Connection | `PING [message]`, `ECHO message`, `QUIT` |
| Strings | `SET key value [EX seconds\|PX milliseconds]`, `GET`, `INCR`, `DECR`, `APPEND`, `MGET`, `MSET` |
| Keys | `DEL`, `EXISTS`, `TTL`, `PTTL`, `PEXPIREAT key unix-milliseconds` |
| Lists | `LPUSH`, `RPUSH`, `LRANGE` |
| Hashes | `HSET`, `HGET`, `HGETALL` |
| Sets | `SADD`, `SISMEMBER`, `SMEMBERS` |
| Maintenance | `AOFREWRITE` |

`TTL` reports seconds and `PTTL` reports milliseconds. Both return `-1` for a key without a deadline and `-2` for a missing key. `SET` and `MSET` replace values and their deadlines. Commands that update an existing value in place preserve its deadline.

## Architecture

```text
TCP client → connection worker → RESP2 decoder → command router → store
                    ↑                                 │            ↑
                    └──────── RESP2 response ──────────┘            │
                                                      │       expiry worker
                                                      ↓
                                              append-only file
```

- [TCP server](internal/server.py) gives each accepted client its own worker. Requests can be pipelined and responses preserve each connection’s request order. Shutdown closes client sockets and waits for workers to exit.
- [Protocol](internal/protocol.py) reads RESP2 arrays of binary-safe bulk strings and encodes replies. Requests are bounded to 1,024 arguments, 8 MiB per bulk string, and 16 MiB per frame.
- [Command router](internal/command.py) and [store](internal/store.py) use a shared lock for atomic operations across clients, including multi-key writes. [Expiration](internal/expiry.py) removes stale keys during lookup and scans deadlines every 100 milliseconds.
- [AOF](internal/persistence.py) records timestamped writes and syncs each record before applying its mutation. Startup replays complete records using their original timestamps, discards an incomplete final record, and fails on malformed records. `AOFREWRITE` compacts the file using an atomic replacement and holds the store lock while it runs.
- [Metrics](internal/metrics.py) exposes connected clients, key counts, approximate Python object memory, command errors, and a command-duration histogram at `/metrics`. Command duration includes lock wait and AOF sync time. The separate TCP benchmark measures client round trips.

A single store lock makes command ordering straightforward to follow. Its effects are measurable under load, especially with AOF sync enabled.

## Test and measure

```sh
make test
make benchmark ARGS="--port 6380 --clients 8 --requests 5000"
make profile
python -m pstats mini-redis.prof
```

The TCP benchmark reports operations per second and mean, P95, and P99 latency for `SET`, `GET`, `INCR`, and `DEL`. The request count applies to each command. The profile runs the RESP and storage path in one process using in-memory streams.

Future experiments include transactions, pub/sub, eviction, replication, and sharding.
