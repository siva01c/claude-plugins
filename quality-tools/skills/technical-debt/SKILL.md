---
name: technical-debt
description: >
  Find the technical debt of one project and define the tasks it needs: outdated and end-of-life
  versions (PHP, Drupal core, Node, Python, databases, base images, CI runners) and debt in the
  code and process (deprecations, TODO/FIXME, skipped tests, bypassed checks, CI that tests
  nothing, unpinned images, config drift). Use on "technical debt", "what needs upgrading",
  "is anything end of life", "audit this project's versions", or when planning what a project
  needs before a release. Read-only: it reports and proposes tasks, and files nothing until the
  user agrees. Pair it with the dry and solid skills for design debt and with owasp-asvs or
  composer audit for security advisories.
---

# Technical Debt

One project per run. The result is a **report plus proposed tasks**: findings ranked by
priority, each with evidence, and tasks (a big upgrade as a story with subtasks) that are filed
only when the user says so. Versions count as much as code: debt that nobody noticed is what
this skill is for.

## Rules

- **Read the default branch on the remote, not the working tree.** `git fetch origin`, then
  `git show origin/<branch>:<path>`. A local checkout lags behind and can sit on a feature
  branch, so it shows versions the project no longer has.
- **Read-only.** No edits, no `composer update`, no deploy. A server is read only when the user
  says so; without that, "deployed" in the report comes from release notes and says so.
- **A date or version from a web page is a lead until checked.** Prefer the primary source
  (drupal.org release schedule, php.net, nodejs.org, the project's own lifecycle page);
  endoflife.date and blogs are secondary. When sources disagree, report both and mark the date
  *unverified* — never pick one quietly.
- Report a *kind* of debt once with its size ("14 TODOs, oldest from March, 3 in billing"), not
  one finding per line.

## 1. Versions

| What | Where |
|---|---|
| Drupal core, Symfony, Guzzle, Twig, Drush | `composer.lock` (`packages` and `packages-dev`) |
| PHP | the PHP image's `FROM`, `composer.json` `require.php` and `config.platform` |
| Node, Python, Hugo | `Dockerfile`, compose `image:`, CI (`setup-*`, `runs-on`), `package.json` `engines`, `pyproject.toml`, `.nvmrc` |
| Databases and services | compose `image:` (MariaDB, MySQL, PostgreSQL, Redis, Elasticsearch, …) |
| Advisories | `composer audit --locked`, `npm audit`, `pip-audit` |
| Outdated packages | `composer outdated --direct`, `npm outdated`, `pip list --outdated` |

Run these in a throwaway container on the project's own PHP / Node / Python line, not on
whatever is installed on the host.

Classify each component:

- **update** — a newer patch in the same line. Routine: one periodic task per project, not one
  per package.
- **upgrade** — another line is needed (Drupal 11.4 → 11.5, PHP 8.3 → 8.5, Node 20 → 22).
- **eol** — the line has ended, or ends within 180 days. Always an upgrade task.

Gotchas that cost real time:

- **Drupal 12 needs PHP ≥ 8.5 and Symfony 8.** Every Drupal 12 migration is also a PHP jump, so
  the PHP upgrade comes first.
- **A Drupal minor changes configuration.** 11.5 moved the `text_with_summary` field type into
  its own module, so a config sync exported on 11.4 fails on import ("the field type is used
  in…"); `user_login_finalize()` is deprecated in favour of the `LoginFinalizer` service. Diff
  `drush config:status` after `updb` and export the changed config.
- **Run `composer update` on the project's PHP line, never with `--ignore-platform-reqs`.** An
  update on a newer PHP locks packages that do not install on the project's own PHP, and the
  failure appears only in CI (`doctrine/instantiator` 2.2 requires PHP ^8.4).
- **`^11.0` lets composer jump a whole minor.** To take only a security fix, pin the minor:
  `composer update "drupal/core*" --with drupal/core:11.4.15 --with drupal/core-recommended:11.4.15 -W`.
- **A project whose application directory is in `.gitignore`** has no lock anyone can verify on
  the remote. That is debt in itself.
- **Floating image tags** (`latest`, a bare `nginx`) make an update an accident and a rollback
  impossible. A mainline-only nginx line stops getting fixes once the next one is out.

## 2. Debt in the code and process

Use signals that already exist before running anything heavy: open issues, CI history
(`gh run list`), the last audit.

| Look for | How |
|---|---|
| Deprecations | PHPStan with deprecation rules, `upgrade_status`, static `\Drupal::` calls in classes that should use injection, the deprecations named in the next version's release notes |
| TODO / FIXME / HACK / XXX | `grep -rn` on tracked code; count and oldest, not every line |
| Skipped or disabled tests | `markTestSkipped`, `@group skip`, `xit`, `.skip(`, `pytest.mark.skip`; a test directory with nothing in it |
| Bypassed checks | PHPStan baseline size, `phpcs:ignore`, `@phpstan-ignore`, `continue-on-error`, `--no-verify` or hook-exclusion variables in scripts and docs |
| CI that does not test | `paths:` filters that miss what changes (a PHP test job that ignores `composer.lock` never tests a dependency update), no test job, tests that do not run on pull requests |
| Config drift | `drush config:status` "Different" items against the sync directory |
| Untracked code | application directories in `.gitignore`, files that exist only on a server |
| Duplicated knowledge and design | the `dry` and `solid` skills |
| Docs that lie | versions in READMEs and handbooks against the lock |
| Abandoned packages | the abandoned list in `composer audit` |

## 3. Findings

Every finding has a **topic** (short and stable), a **kind** (`update`, `upgrade`, `code`,
`process`), **evidence** (file:line, the command and the output that proves it), **impact**
(what breaks or what it costs), **priority**, **effort** (S ≤ half a day, M ≤ two days, L more)
and the **proposed action**.

| Priority | When |
|---|---|
| Urgent | a critical advisory, or a line that has ended on an internet-facing production site |
| High | end of support passed or within 90 days; a bypassed check that hides failures |
| Normal | end of support in 90–180 days; deprecations, skipped tests, config drift |
| Low | no deadline; cleanup |

Give each task a **stable key** — `debt:<project>:<topic>`, for an upgrade
`debt:<project>:<component>:<target line>` — with no line number and no date. Put it at the end
of the issue title, so a later run finds the existing issue instead of filing it again.

## 4. Do not duplicate

Search the open issues by that key and by keywords (the component, the version, "Drupal 12")
before proposing a task. A finding that already has an issue is **linked, not repeated**: name
the issue, and say if it is stale or its scope is wrong.

## 5. Shape the tasks

- A **task** is one change a worker can finish and review: one image, one tool version, one CI
  fix.
- A **story with subtasks** when it changes a framework or runtime line (Drupal minor or
  major, PHP, Node, Python), a database engine, touches two or more projects, or is bigger than
  L. A story that spans projects is a parent with a link to each project's own story.
- Subtask templates, in order (each one blocks the next):
  - **Drupal minor:** contrib and custom module compatibility (`upgrade_status`) → composer
    update on the project's PHP line → configuration changes (`config:status` against sync) →
    CI green and a local `updb` + `cim` → deployment plan (production needs the owner's
    go-ahead) → update the version table in the docs.
  - **Drupal major:** the above, plus the new PHP image, Symfony major, Rector.
  - **PHP minor:** image and `require.php`, extensions, CI matrix, test every project.
  - **Node / Python:** image, CI `setup-*`, lockfile, tests.
  - **Database:** dump and restore, migration test, deployment plan.
- Order the stories: what unblocks the others goes first (PHP 8.5 before Drupal 12).

## 6. Output

A short report in this order:

1. **Summary** — the project, the branch and commit that were read, the date, and what was *not*
   checked (server not read, dates unverified).
2. **Findings** — a table by priority: topic, kind, evidence, priority, effort.
3. **Proposed tasks** — per task or story: title with the key at the end, a 2–4 line
   description, subtasks, a link to an existing issue if there is one.
4. **Unverified** — dates and versions from a secondary source or in conflict.

End with the question whether to file these tasks, in a paragraph of its own. Create issues only
after the answer: status *To do*, the key last in the title, and do not mark them ready for
automated pickup unless the user does.
