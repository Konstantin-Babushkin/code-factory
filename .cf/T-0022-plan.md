# T-0022 plan

Spec: runs/01-discuss/spec_file-T-0022-spec.md (approved).

## Index
L35: `docs/tech_debt/INDEX.md` is gone on main; the directories are the index. Do not recreate it
(spec check 4 asserts it stays absent).

## Steps

0. Rebase onto main: `git fetch origin && git rebase origin/main` (branch is behind at
   8011a7d; main 03d0f5e+). Do not carry `.cf/` into commits.
   Check: `git merge-base --is-ancestor origin/main HEAD && echo ok` -> ok.

1. Makefile `factory.daemon` recipe ->
   `$(FACTORY_COMPOSE) exec -d factory sh -c 'exec factory-daemon >/proc/1/fd/1 2>/proc/1/fd/2'`
   Update the `##` help text: "start the scheduler by hand; logs go to docker logs factory".
   Files: Makefile. Check: spec check 1 -> `1`.

2. `init` warning.
   - src/code_factory/operations.py `Operations.init`: after `self.store.initialize(config)`,
     if `not config.prices`: `logger.warning("init wrote no prices")`. Return type changes
     to a small frozen dataclass `InitResult(path: Path, is_unpriced: bool)` (decide in
     operations, print in cli).
   - src/code_factory/cli.py `handle_init`: print `created {path}` to stdout; if
     `result.is_unpriced`, print to stderr exactly
     `code-factory: warning: factory.yaml has no prices; tick refuses until prices are set for every model the agents use`.
     Exit 0.
   - Other callers of `Operations.init`: tests/test_init.py:204 and tests/factories.py:105
     ignore the return value; no change needed beyond type checks.
   - Tests (tests/test_cli.py): `test_init_warns_that_prices_are_empty` -> exit 0,
     stdout `created <store>/factory.yaml`, stderr contains the line, config loads with
     `prices == {}`. In tests/test_init.py (or operations test) assert
     `is_unpriced is True` for the default config.
   Check: spec check 2 -> `exit=0`, `created .../factory.yaml`, `found`.

3. docs/HOW_TO_DEVELOP.md, section "Алерты и планировщик": add a bullet before
   "Запустить планировщик":
   "**Цены моделей.** `code-factory init` пишет `prices: {}` и предупреждает об этом;
   пока цен нет, каждый `tick` отказывается. Добавь в `factory.yaml` блок `prices:`
   с записью на каждую модель агентов, поля `input`, `output`, `cache_write`,
   `cache_read` (USD за 1M токенов), пример:
   `prices: {claude-opus-5-5: {input: ..., output: ..., cache_write: ..., cache_read: ...}}`."
   Unit confirmed: health.py divides by `TOKENS_PER_PRICE_UNIT = 1_000_000`, so USD per
   1M tokens. Do not invent price numbers; use `...`.
   Also change "Образ пока не содержит code-factory (Фаза 5): поставь сборку в контейнер
   и выполни" to "Если демон не запущен, выполни" (stale after L28; one-line, adjacent).
   Also note in the same bullet: вывод демона, запущенного `make factory.daemon`, идёт
   в `docker logs factory`.
   Check: spec check 5 -> both counts >= 1.

4. Debt item: in docs/tech_debt/active/2026-11-11-factory-image-lacks-code-factory-and-daemon-logs.md
   set `Status: resolved`, add `Resolved in: <sha of this commit>; image part by L28`,
   `git mv` it to docs/tech_debt/resolved/. Same commit as steps 1-3 (amend to fill the
   sha, or write "this commit" as earlier items do — prefer the real sha via a follow-up
   amend before push). No INDEX edit (L35).
   Check: spec check 3 -> `1`; spec check 4 -> `ok`.

5. `make verify` -> exit 0. One commit:
   `fix(infra): keep hand-started daemon logs and warn on empty prices`.
