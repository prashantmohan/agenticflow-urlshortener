# M1 tasks

Status is updated only when the task's tests exist and pass.

### T101 Brownfield baseline seeding and hashes
- satisfies: OR-101
- depends: none
- status: done
- tests: tests/test_brownfield.py
- done when: a baseline directory is copied into the run workspace, every file is hashed, and the CLI accepts --baseline.

### T102 Regression run and protected baseline tests
- satisfies: OR-103, OR-115
- depends: T101
- status: done
- tests: tests/test_regression.py
- done when: pristine baseline tests run against new code; a modified or removed baseline test blocks the release; failures feed the fix loop.

### T103 Migration gate summary and destructive lint
- satisfies: OR-104
- depends: none
- status: done
- tests: tests/test_migrations_gate.py
- done when: a task writing a migration pauses with a summary naming the files, and DROP, DELETE, TRUNCATE and ALTER DROP are flagged DESTRUCTIVE.

### T104 Brownfield-aware Requirements and Planner prompts
- satisfies: OR-102
- depends: T101
- status: done
- tests: tests/test_brownfield_agents.py
- done when: the baseline file list and test names are in both prompts and the spec scenario is brownfield.

### T105 Operator web page viewer
- satisfies: OR-105
- depends: none
- status: done
- tests: tests/test_web.py
- done when: runs, a run's detail, and pending approvals render; values are HTML-escaped; it binds to 127.0.0.1.

### T106 Operator web page decide and resume
- satisfies: OR-106
- depends: T105
- status: done
- tests: tests/test_web_decide.py
- done when: approve, reject, edit and abort work over HTTP with a token; a request without the token is refused; first decision wins; resume continues the run.

### T107 Offline brownfield bundle
- satisfies: OR-116
- depends: T102, T104
- status: done
- tests: tests/test_brownfield_agents.py
- done when: the provider serves the delta spec, plan and per-task files for scenario brownfield, and the overlay applied to the baseline passes all tests.

### T108 Product: migrations and custom names
- satisfies: OR-107, OR-108
- depends: T107
- status: done
- tests: tests/test_product_v2.py
- done when: the migration runner applies once; alias and title work in API and page; availability and list endpoints work.

### T109 Product: shards, read routing, cache, analytics isolation
- satisfies: OR-109, OR-110, OR-111, OR-112
- depends: T108
- status: done
- tests: tests/test_product_v2.py
- done when: shard spread is even, reader misses fall back, analytics failure does not break redirects, cache hit ratio is reported.

### T110 Product: operator report
- satisfies: OR-113
- depends: T109
- status: done
- tests: tests/test_product_v2.py
- done when: per-minute report has rates, percentiles, hit ratio and click lag.

### T111 Scale-out experiment
- satisfies: OR-114
- depends: T110
- status: done
- tests: tests/test_scaleout.py
- done when: the experiment runs at 1, 2 and 4 replicas, writes results, and states whether it scaled.

### T113 Product v2 security tests
- satisfies: OR-117
- depends: T110
- status: done
- tests: tests/test_product_v2.py
- done when: the injection, XSS, header and malformed-input suite passes against the v2 product, including the new endpoints and fields.

### T112 Brownfield end to end with the migration gate decided on the web page
- satisfies: OR-101, OR-104, OR-106, OR-115, OR-116
- depends: T106, T111, T113
- status: done
- tests: tests/test_e2e_brownfield.py
- done when: exit test items 1 to 5.

