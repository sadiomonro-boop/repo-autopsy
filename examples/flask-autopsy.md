# Repo Autopsy: https://github.com/pallets/flask

- Whole repo in **one** Savant request: 225 files, 34,829 lines
- Prompt tokens (API-reported): 397,015
- Completion tokens: 33920, latency 399.2s, model `subq-savant-1.4`
- Citation check: 77/77 citations verified against the repo

---
# Flask repository audit

## 1. What this repo actually is

This is the Flask source tree at `3.2.0.dev`, packaged as `Flask` (`pyproject.toml:2-3`) with runtime dependencies on blinker, click, itsdangerous, jinja2, markupsafe, and werkzeug (`pyproject.toml:23-30`). The concrete WSGI application is `Flask(App)` in `src/flask/app.py` (`src/flask/app.py:108`), while reusable no-IO pieces live under `src/flask/sansio/` (`src/flask/sansio/README.md:1-6`). The 3.2 line is mid-migration: `RequestContext` is a deprecated alias of `AppContext` (`src/flask/ctx.py:286-288`, `src/flask/ctx.py:528-538`), and dispatch methods now take `ctx: AppContext` with compatibility shims for old override signatures (`src/flask/app.py:251-306`). The repository also contains Sphinx docs, a pytest suite, and examples, all included in the sdist (`pyproject.toml:91-98`).

## 2. Cross-file inconsistencies

- `CHANGES.rst:80-82` says `Flask.open_resource`, `open_instance_resource`, and `Blueprint.open_resource` default the new `encoding` parameter to UTF-8. `Flask.open_resource` actually defaults to `None` (`src/flask/app.py:412-413`), while `open_instance_resource` and `Blueprint.open_resource` default to `"utf-8"` (`src/flask/app.py:445-446`, `src/flask/blueprints.py:104-105`).
- `AppContext`’s class doc says the session is loaded the first time it is accessed (`src/flask/ctx.py:295-297`), but `push()` opens it immediately through `_get_session()` (`src/flask/ctx.py:436-439`). `tests/test_session_interface.py:6-18` relies on the session being open during push.
- `docs/quickstart.rst:437-442` says string templates have autoescaping disabled and omits `.svg`. `docs/templating.rst:20-24` says strings do autoescape and `.svg` is included, matching `select_jinja_autoescape` (`src/flask/sansio/app.py:546-548`).
- `docs/patterns/fileuploads.rst:136-139` says Flask accepts uploads with unlimited memory by default. Flask now defaults `MAX_FORM_MEMORY_SIZE=500_000` and `MAX_FORM_PARTS=1_000` (`src/flask/app.py:225-226`), as described in `docs/web-security.rst:29-33`.
- `docs/config.rst:205-206` says `SESSION_COOKIE_PARTITIONED` implicitly enables `SESSION_COOKIE_SECURE`. `save_session` reads `secure` and `partitioned` independently (`src/flask/sessions.py:343-346`) and passes both independently to `set_cookie` (`src/flask/sessions.py:381-383`).
- `docs/cli.rst:41-42` says `--app src/hello` changes the working directory to `src`. `prepare_import` only inserts the parent path into `sys.path` (`src/flask/cli.py:200-226`, especially `src/flask/cli.py:223-224`).
- `examples/javascript/tests/test_js_example.py:8-11` expects `/plain` to render `xhr.html`, but the view only matches `xhr`, `jquery`, or `fetch`, with `/` defaulting to fetch (`examples/javascript/js_example/views.py:8-11`). Because the assertion runs only inside the `template_rendered` callback (`examples/javascript/tests/test_js_example.py:14-19`), the `/plain` case can pass without rendering anything.
- `docs/tutorial/tests.rst:514` shows Python 3.6.4 and pytest 3.5.0 while the project requires Python >=3.11 (`pyproject.toml:22`). The same block says “collected 23 items” (`docs/tutorial/tests.rst:516`) but reports “24 passed” (`docs/tutorial/tests.rst:523`).
- `.devcontainer/on-create-command.sh:5` installs `requirements/dev.txt`, which is not present in the repository tree; dev dependencies are declared as groups in `pyproject.toml:36-72`.
- `examples/celery/requirements.txt:30` pins Flask 2.3.2 while the example declares `flask` (`examples/celery/pyproject.toml:7`) and the repo itself is `3.2.0.dev` (`pyproject.toml:3`).

## 3. Dead or unreachable code

- `src/flask/app.py:72-76` defines `_make_timedelta`. No reference to `flask.app._make_timedelta` appears in the provided repo; the only `_make_timedelta` use is `src/flask/sansio/app.py:225`, which resolves to the sansio definition at `src/flask/sansio/app.py:53-57`.
- `src/flask/typing.py:54` defines `BeforeFirstRequestCallable`; no caller or import appears in the provided repo.
- `tests/test_json.py:260-267` defines `_has_encoding`; no test in the provided file calls it.
- `tests/test_apps/subdomaintestmodule/__init__.py:1-3` imports the removed `flask.Module`. The only use of that directory is as a static-file root in `tests/test_helpers.py:84-91`, so the broken module is never imported.

## 4. Security & correctness smells

- `docs/gevent.rst:79` uses `asyncio.EventLoop()`, which is not an asyncio API. `docs/gevent.rst:96` also nests double quotes inside an f-string, invalid on Python 3.11, which the project supports (`pyproject.toml:22`).
- `docs/views.rst:115` omits the colon in `def dispatch_request(self, id)`. `docs/views.rst:172` calls `UserList.as_view()` without the required view name (`src/flask/views.py:85-87`). `docs/views.rst:298` returns `jsonify(item.to_json())` where `item` is never defined.
- `docs/errorhandling.rst:495-497` defines `def user_api(user_id):` on route `/api/user`, which supplies no `user_id` argument; the function would fail before reading `request.args`.
- `docs/testing.rst:164-175` passes `variables={"id": 2}` inside a dict literal; that is invalid Python and should be `"variables": {"id": 2}`.
- `tests/test_basic.py:1518` compares Werkzeug version strings lexicographically (`>= "3.2."`), which misorders versions such as 3.10. `tests/test_basic.py:1631-1642` builds `rv` but never asserts it, so the passthrough-errors test cannot fail on a wrong value.
- `src/flask/sessions.py:312` comments that the current key is at the top, but the code appends it after all fallbacks (`src/flask/sessions.py:307-312`). The rotation test (`tests/test_basic.py:397-422`) checks readability, not which key signs new cookies.
- `src/flask/config.py:210-212` treats `ENOTDIR` as silent for `from_pyfile`, but `from_file` only silences `ENOENT` and `EISDIR` (`src/flask/config.py:295-297`), so `silent=True` behaves differently for the same bad path shape.
- `src/flask/app.py:305-306` mutates the base `Flask` class from inside `__init_subclass__` while wrapping old signatures (`src/flask/app.py:251-306`); repeated subclasses can stack wrappers globally rather than only on the subclass.
- `.github/workflows/publish.yaml:7` uses `github.event.push.ref` even though the workflow triggers on tag pushes (`publish.yaml:3-4`); the push payload ref is `github.event.ref`, not `github.event.push.ref`. Combined with `cancel-in-progress: true` (`publish.yaml:8`), this can put unrelated releases in the same cancellation group.

## 5. TODO/FIXME debt map

No TODO/FIXME markers were found in the provided files. The tracked debt visible here is deprecation debt: `should_ignore_error` (`CHANGES.rst:18-19`, `src/flask/app.py:1034-1043`) and the old dispatch signatures (`CHANGES.rst:12-16`, `src/flask/app.py:251-306`).

## 6. The three fixes that matter most

1. **Resolve the session-open lifecycle mismatch.** Decide whether `AppContext.push()` should keep opening the session (`src/flask/ctx.py:436-439`) or whether `AppContext`’s docstring is correct (`src/flask/ctx.py:295-297`). Touch `src/flask/ctx.py` and `tests/test_session_interface.py`.
2. **Make secret-key rotation ordering explicit.** Reconcile the comment and list order in `src/flask/sessions.py:303-321`, and add a test in `tests/test_basic.py:397-422` that proves which key signs a new cookie, not only that an old cookie can be read.
3. **Fix release workflow concurrency.** Replace `github.event.push.ref` with `github.ref` in `.github/workflows/publish.yaml:7`, and reconsider `cancel-in-progress: true` at `publish.yaml:8` for release jobs.

---

## What chunking/RAG would have seen instead

The same repo split into 712 chunks of 60 lines; top-8 keyword retrieval per audit question:

| Audit question | Files retrieved | Repo coverage |
|---|---|---|
| documentation drift config defaults contradict tests | 4 of 225 | 1.47% |
| dead code unused unreachable functions | 6 of 225 | 1.53% |
| security injection unsafe deserialization secrets | 5 of 225 | 1.49% |
| TODO FIXME hack workaround debt | 7 of 225 | 1.41% |

Retrieval answers from a sliver of the repo and cannot prove absence (dead code, missing docs, contradictions between files it never co-retrieved). The one-shot audit above saw 100% of it in a single context.
