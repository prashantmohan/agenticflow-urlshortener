We run the URL shortener from the greenfield release and need three changes.

1. Custom names. Link owners choose their own short name (alias) and a display title when they create a link, in both the web page and the API. They can check whether a name is free before creating, and list their recent links. Existing links keep working unchanged.

2. Scale. Move the product from "works on one machine" toward an architecture that can reach 2,000 redirects per second: partition link storage by short code so it can be sharded, route reads to replicas with a safe fallback, keep clicks in a separate analytics store written asynchronously so analytics can never slow or break a redirect, and cache hot links.

3. Operator reporting. Give operators a per-minute report of request volume, success and failure rates, latency at p50, p90, p99 and p100, cache hit ratio and click-pipeline lag. Prove the scaling work with an experiment at 1, 2 and 4 replicas and report the measured numbers honestly.

Constraints: the existing tests must keep passing, schema changes ship as additive migrations that a human approves, no LLM calls in any runtime path, no payments or cards. Python standard library only for the offline reference.
