# ng-ont

- Plan and what counts as done: `docs/plan.md`. Setup and operation: `docs/playbook.md`.
- **Any UI work starts with `docs/design.md`.** User experience comes before layout: name the user's one question on the page, make the
  answer the first thing they see, then polish. Keep to its parts, and update it when a new pattern proves better.
- The model never publishes. Every change to live rules goes through `ngont/control/governance.py`.
- No patient data anywhere, also not in tests, logs or examples.
- Tests: `pytest -q`. For Postgres set `PG_TEST_URL`. `site/files.js` is generated: `python tools/embed_files.py`.
- Work on branch `dev`. A push there deploys once the repository variables are set.
