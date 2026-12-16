# M2 plan

Harness changes: `schemas.py` (Conflict, Decision), `gates.py` (conflicts open the ambiguity gate; summary lists questions), `clarify.py` (parse answers, defaults, record decisions), `agents/handlers.py` (requirements consumes answers; spec gate routes ambiguity back to specifying), `offline/` (ambiguous bundle, baseline built from the two earlier products), `cli.py` (ambiguous seeds a baseline).

Product overlay (`offline/ambiguous/product/`) on top of the v2 product: `app/accounts.py` (users, workspaces, roles, sessions, audit), `app/portal.py` (API and permission checks on top of the v2 handler), `app/ui.py` (the single-page app), `app/__main__.py`, tests. Planned as A1 accounts, A2 portal API, A3 web app, A4 packaging.

Decision: roles are enforced in `portal.py` in one `can(role, action)` function that the UI also receives from `/api/v1/me`, so the UI and the server cannot disagree.
