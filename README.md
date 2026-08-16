# Mini-redis
working twds mini redis architecture!
# Mini Redis

A lightweight, Redis-inspired in-memory key-value store built from scratch to understand how production-grade data stores work internally.

The goal of this project is **not to recreate Redis**, but to build a small, understandable system that explores networking, protocols, concurrency, memory management, expiration, persistence, and performance.

## 🎯 Goals

Mini Redis is designed to provide hands-on experience with:

* TCP networking
* RESP protocol parsing
* Command routing and execution
* In-memory data structures
* Key expiration and TTL
* Concurrent client handling
* Append-Only File (AOF) persistence
* Crash recovery
* Metrics and observability
* Load testing and benchmarking
* Containerized deployment

## 🏗️ Architecture

```text
                    ┌──────────────────────┐
                    │        Client        │
                    │   redis-cli / app   │
                    └──────────┬───────────┘
                               │
                              TCP
                               │
                    ┌──────────▼───────────┐
                    │     TCP Server       │
                    │ Connection Handling  │
                    └──────────┬───────────┘
                               │
                    ┌──────────▼───────────┐
                    │    RESP Parser       │
                    │ Request → Commands   │
                    └──────────┬───────────┘
                               │
                    ┌──────────▼───────────┐
                    │   Command Router     │
                    │ SET / GET / DEL ...  │
                    └──────────┬───────────┘
                               │
                    ┌──────────▼───────────┐
                    │    Storage Engine    │
                    │  In-Memory KV Store  │
                    └───────┬──────┬───────┘
                            │      │
                 ┌──────────▼─┐  ┌─▼────────────┐
                 │ TTL Engine │  │  Persistence │
                 │ Expiration │  │     AOF      │
                 └────────────┘  └──────────────┘
```

## 🚀 Current Feature Roadmap

### Phase 1 — TCP Server

* [ ] TCP listener
* [ ] Client connections
* [ ] Concurrent clients
* [ ] Graceful shutdown

### Phase 2 — RESP Protocol

* [ ] RESP request parser
* [ ] RESP response encoder
* [ ] Command parsing
* [ ] Redis CLI compatibility

### Phase 3 — Core Commands

* [ ] `SET`
* [ ] `GET`
* [ ] `DEL`
* [ ] `EXISTS`
* [ ] `INCR`
* [ ] `DECR`
* [ ] `APPEND`
* [ ] `MGET`
* [ ] `MSET`

### Phase 4 — Expiration

* [ ] `EX`
* [ ] `PX`
* [ ] `TTL`
* [ ] Lazy expiration
* [ ] Active expiration
* [ ] Background cleanup

### Phase 5 — Data Structures

* [ ] Strings
* [ ] Lists
* [ ] Hashes
* [ ] Sets

### Phase 6 — Persistence

* [ ] Append-Only File
* [ ] Command logging
* [ ] Startup recovery
* [ ] Crash recovery
* [ ] AOF rewrite/compaction

### Phase 7 — Concurrency

* [ ] Thread-safe storage
* [ ] Concurrent command execution
* [ ] Race-condition testing
* [ ] Atomic operations

### Phase 8 — Observability

* [ ] Command metrics
* [ ] Request latency
* [ ] Connected clients
* [ ] Memory statistics
* [ ] Prometheus metrics
* [ ] Profiling

### Phase 9 — Performance

* [ ] Benchmark commands
* [ ] Concurrent load testing
* [ ] Throughput measurements
* [ ] Latency measurements
* [ ] Performance profiling

### Phase 10 — Deployment

* [ ] Docker image
* [ ] Docker Compose
* [ ] Health checks
* [ ] Configuration management

---

## 🧪 Example

Once running, Mini Redis should support commands such as:

```text
SET name Varun
OK

GET name
"Varun"

SET counter 10
OK

INCR counter
11

TTL counter
-1

DEL name
1

GET name
(nil)
```

With expiration:

```text
SET session abc123 EX 60
OK

TTL session
57
```

After the TTL expires:

```text
GET session
(nil)
```

---

## ⚙️ Running Locally

### Clone

```bash
git clone https://github.com/varun-kht/mini-redis.git
cd mini-redis
```

### Build

```bash
make build
```

### Run

```bash
make run
```

The server will listen on the configured TCP port.

### Connect

Using `redis-cli`:

```bash
redis-cli -p 6380
```

Then:

```text
SET name Varun
GET name
```

---

## 🐳 Docker

Build the image:

```bash
docker build -t mini-redis .
```

Run:

```bash
docker run -p 6380:6380 mini-redis
```

Connect:

```bash
redis-cli -p 6380
```

---

## 📊 Benchmarking

Performance will be evaluated using:

* Operations per second
* Average latency
* P95 latency
* P99 latency
* Concurrent connections
* Memory usage

Example benchmark:

```text
Benchmark        Ops/sec       P95 Latency
------------------------------------------------
SET              TBD           TBD
GET              TBD           TBD
INCR             TBD           TBD
DEL              TBD           TBD
```

The benchmark numbers will be updated as the storage engine and networking implementation evolve.

---

## 🧠 What This Project Teaches

Mini Redis is intentionally designed as a systems-learning project.

### Networking

Understanding:

```text
Application
     ↓
TCP
     ↓
Socket
     ↓
Server
```

### Protocol Design

Understanding how commands are encoded, transmitted, parsed, executed, and serialized back into responses.

### Storage Engines

Understanding the difference between:

```text
In-memory state
       +
Persistent state
```

### Concurrency

Understanding how multiple clients interact with shared state safely.

### Persistence

Understanding how an in-memory system can recover its state after a process or machine failure.

### Performance

Understanding why seemingly small implementation choices can have significant effects on throughput and latency.

---

## 🛣️ Future Work

Potential future versions may explore:

* Transactions
* Pub/Sub
* Replication
* Primary/Replica architecture
* Eviction policies
* LRU/LFU caching
* Snapshots
* Distributed key-value storage
* Consistent hashing
* Sharding
* Cluster membership
* Fault tolerance

These features are intentionally outside the initial scope.

---

## 📁 Project Structure

```text
mini-redis/
│
├── cmd/
│   └── server/
│
├── internal/
│   ├── server/
│   ├── protocol/
│   ├── command/
│   ├── store/
│   ├── expiry/
│   ├── persistence/
│   └── metrics/
│
├── tests/
│
├── benchmark/
│
├── Dockerfile
├── docker-compose.yml
├── Makefile
└── README.md
```

The structure may evolve as the implementation becomes more sophisticated.

---

## 🎯 Project Philosophy

> **Build it. Measure it. Understand why it works. Then make it faster.**

This project prioritizes understanding the internals over implementing a large number of Redis-compatible commands.

Every major feature should answer:

1. Why does this component exist?
2. What problem does it solve?
3. Where does it sit in the architecture?
4. What happens when it fails?
5. How does it behave under concurrency?
6. How would the design evolve in production?

---

## 📌 Status

**Work in Progress**

Mini Redis is being developed incrementally, with each phase introducing a new systems concept.

The initial target is a functional single-node in-memory datastore with:

```text
TCP
 +
RESP
 +
Commands
 +
Concurrency
 +
TTL
 +
Persistence
 +
Benchmarks
 +
Docker
```

---

## 📄 License

This project is intended primarily as a systems/backend engineering learning project.
