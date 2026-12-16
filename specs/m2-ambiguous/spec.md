# M2 specification: Ambiguous ("Make the shortener safe and enterprise-ready for business customers")

The seed has no measurable target, so the harness must not guess. It finds the ambiguities, asks, waits, and only then plans and builds. The code that results is accounts, roles and a web app for business customers (this replaces the earlier "teams and roles are out of scope" line in the roadmap, at the user's request).

## Requirements

### Harness: clarification
- **OR-201** Ambiguity detection: for an ambiguous requirement the Requirements agent returns 3 to 7 open questions, each with why it matters, options and a recommended default, and names which requirements each question blocks.
- **OR-202** Conflicts: contradictions between the seed and the project's constraints (for example "enterprise-ready" against "no paid services") are listed in `spec.conflicts`, each with options and a recommended default.
- **OR-203** No code before approval: while questions or conflicts are open the run is paused at the ambiguity gate; planning, executing and every later stage have not started and the workspace holds only the unchanged baseline. The gate is never auto-approved.
- **OR-204** Answering: a human answers through the CLI or the web page as comment lines `Q-1: <answer>` and `C-1: <answer>`. An answer may be an option, `default`, or free text. A question left unanswered takes its recommended default, and an approval with no comment accepts all defaults. Each decision is recorded with its source (`human` or `default`) in `answers.json`, in the spec's `decisions`, and in the audit log.
- **OR-205** Revision: after the answers, the Requirements agent runs again with the decisions, the spec version increases, and the harness (not the model) removes answered questions and conflicts. If questions remain after two answer rounds the run stops at a retries gate.
- **OR-206** The gate summary lists every question, its options and its default, and every conflict, so the person can answer from the approval card.
- **OR-207** The offline provider serves the ambiguous bundle (first pass with questions, second pass resolved), labelled offline.

### Product: what the answers resolve into (business customers)
- **OR-211** Accounts: sign up with email, name and password creates a user and a workspace. Passwords are stored as scrypt hashes with a per-user salt; a password of 10 or more characters is required.
- **OR-212** Roles: Owner, Admin, Editor, Viewer inside a workspace, with the permission matrix below enforced on the server for every API call. The UI hides what a role cannot do, but the server is the authority.
- **OR-213** Sessions: random token in an HttpOnly, SameSite=Strict cookie; only a hash of the token is stored; sign-out and expiry end it; sign-in is throttled after repeated failures; state-changing calls need an `X-Portal` header and a same-origin `Origin`.
- **OR-214** Workspace isolation: a user can see and change only the links of their own workspace; another workspace's code returns 404.
- **OR-215** Team management: Owner and Admin add members (a temporary password is shown once), change roles and remove members, with these rules: Admin cannot change an Owner; the last Owner cannot be demoted or removed.
- **OR-216** Link management: Editors create links and rename or disable their own links; Admins and Owners manage all links; Viewers read. Disabled links return 410.
- **OR-217** Audit trail: sign-ins, link creation and changes, and every team change are recorded with actor, time and target and shown to Owners and Admins.
- **OR-218** Web app: a single-page app with sign-in, overview (totals, clicks over time, top links), links (create with live alias check, copy, detail analytics), team (roles) and activity pages, in light and dark themes, usable at phone width.
- **OR-219** Input safety stays on: every new endpoint validates types and lengths; the app renders stored values as text, never as HTML; the page sends a nonce-based content security policy.

### Permission matrix
| Action | Owner | Admin | Editor | Viewer |
|---|---|---|---|---|
| View links and analytics | yes | yes | yes | yes |
| Create links | yes | yes | yes | no |
| Rename or disable own links | yes | yes | yes | no |
| Rename or disable any link | yes | yes | no | no |
| View team | yes | yes | yes | yes |
| Add, change or remove members | yes | yes (not Owners) | no | no |
| View activity | yes | yes | no | no |

## Exit test (M2)
1. The run pauses at the ambiguity gate with 3 to 7 questions and at least one named conflict; the workspace holds only the unchanged baseline and no plan exists.
2. A scripted answer (some answered, some left to defaults) is recorded with sources; the spec version increases and no open questions remain.
3. The run then plans, builds (accounts, roles, web app), passes the baseline tests and the new tests, and stops at the deploy gate.
4. The permission matrix holds when exercised over HTTP for all four roles.
5. `agentflow trace` passes.

## Honest limits
- Passwords and sessions are implemented with the standard library for a prototype. No email delivery, no password reset, no SSO, no multi-factor, no per-IP rate limiting beyond sign-in throttling.
- The offline run serves canned questions and code. A live model's questions will differ and have not been tested.
