# M2 tasks

Status is updated only when the task's tests exist and pass.

### T201 Schema: conflicts and decisions
- satisfies: OR-202, OR-204
- depends: none
- status: done
- tests: tests/test_clarify.py
- done when: Spec accepts conflicts and decisions; conflicts open the ambiguity gate.

### T202 Clarification: answers, defaults and recording
- satisfies: OR-204, OR-206
- depends: T201
- status: done
- tests: tests/test_clarify.py
- done when: answer lines parse; unanswered questions take defaults; sources are recorded; the gate summary lists questions and conflicts.

### T203 Requirements revision loop and bounded rounds
- satisfies: OR-203, OR-205
- depends: T202
- status: done
- tests: tests/test_clarify_run.py
- done when: the ambiguity gate routes back to specifying; the harness removes answered questions; the version increases; a third round stops the run.

### T204 Offline ambiguous bundle
- satisfies: OR-201, OR-207
- depends: T203
- status: done
- tests: tests/test_ambiguous_bundle.py
- done when: the provider serves 3 to 7 questions and a conflict first, a resolved spec after decisions, and a plan covering every criterion.

### T205 Product: accounts, roles, sessions, audit
- satisfies: OR-211, OR-212, OR-213, OR-214, OR-215, OR-216, OR-217
- depends: none
- status: done
- tests: tests/test_webapp.py
- done when: the permission matrix, isolation, last-owner rule, throttling and audit hold, over HTTP, for all four roles.

### T206 Product: web app
- satisfies: OR-218, OR-219
- depends: T205
- status: done
- tests: tests/test_webapp.py
- done when: the page is served with a nonce CSP, escapes stored values, and its script passes a syntax check.

### T207 Ambiguous end to end
- satisfies: OR-203, OR-204, OR-205, OR-207
- depends: T204, T206
- status: done
- tests: tests/test_e2e_ambiguous.py
- done when: exit test items 1 to 3.
