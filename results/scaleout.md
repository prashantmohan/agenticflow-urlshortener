# Scale-out experiment

Machine: 2 cores, Linux-6.18.44-fc-v1607-x86_64-with-glibc2.39, Python 3.13.18.
Duration per run: 8.0 s; load processes: 2 x 4 threads. Storage: 4 shards, separate analytics, async clicks.

| replicas | requests | errors | req/s | p50 ms | p90 ms | p99 ms | p100 ms |
|---|---|---|---|---|---|---|---|
| 1 | 49055 | 0 | 6121.0 | 1.04 | 2.49 | 4.81 | 14.46 |
| 2 | 82556 | 0 | 10307.2 | 0.67 | 1.35 | 2.59 | 6.07 |
| 4 | 68544 | 0 | 8557.3 | 0.87 | 1.49 | 2.33 | 6.67 |

**Result:** Throughput did NOT scale: 4 replicas gave 1.4x of one replica on 2 cores. The load generator shares those cores with the replicas, each replica is one Python process, and SQLite serializes writers, so this machine cannot show more. This is not evidence for or against Tier D.
