# Reference URL shortener

Standard library only. No install step.

    python -m app --port 8000            # then open http://127.0.0.1:8000
    python -m pytest -q                  # tests
    python loadtest.py --url http://127.0.0.1:8000 --requests 500

    curl -s -X POST localhost:8000/api/links -d '{"url":"https://example.com"}'
    curl -i localhost:8000/<code>        # 302
    curl -s localhost:8000/api/links/<code>/stats
    curl -s localhost:8000/api/metrics   # success/failure rate, p50/p90/p99/p100

With Docker: `docker compose up`.

This is a single-process SQLite reference, not a Tier C deployment. It has no accounts or API keys.
