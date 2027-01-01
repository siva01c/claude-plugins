---
name: semgrep
description: >-
  Semgrep as the deterministic SAST layer under a Drupal security review: run it
  on custom modules and themes (local semgrep or `docker run semgrep/semgrep`,
  no global install), with the registry packs p/php, p/owasp-top-ten and
  p/secrets plus custom Drupal rules (SQL injection in query()/db_query(), XSS
  through #markup and Markup::create(), superglobals, static \Drupal:: calls in
  DI classes, debug leftovers, routes without access checks or CSRF
  protection, HTTP requests to an unchecked URL), read the JSON
  output and triage every finding to true positive / false positive / needs
  context with its OWASP ASVS requirement. Use on "run semgrep", "SAST scan",
  "static security scan of custom code", before or during a Drupal security
  review, or when a workflow asks for the optional Semgrep step.
---

# Semgrep SAST for Drupal

A security review that rests only on reading code misses what nobody read.
Semgrep gives it a deterministic floor: the same code always gives the same
findings, each with a rule id and a line. The review then judges those
findings and goes on to what a pattern cannot see (business logic, object-level
access, data flow across services).

Use it together with:

- `owasp-asvs` (this plugin) — the requirement each finding maps to;
- `drupal-dev-tools:drupal-security-review` — the manual checklist the scan
  feeds.

## What is scanned

Only custom code — contrib and core have their own security process:

```
web/modules/custom
web/themes/custom
```

Adjust to the project's docroot (`docroot/`, `html/`). Skip paths that do not
exist; a scan of a missing path is an error, not an empty result.

## Rule sets

| Config | What it covers |
|---|---|
| `p/php` | General PHP security rules (exec, eval, unserialize, weak crypto…) |
| `p/owasp-top-ten` | OWASP Top 10 rules across languages, incl. JavaScript in themes |
| `p/secrets` | Hard-coded keys, tokens and passwords |
| `rules/drupal.yml` | Custom Drupal PHP rules, below |
| `rules/drupal-routing.yml` | Routes in `*.routing.yml`: no access requirement, state-changing methods without CSRF protection, `_access: 'TRUE'` where it does not belong |
| `rules/drupal-http-client.yml` | Outgoing HTTP requests to a URL that no URL guard checked (SSRF) |

`rules/` is the directory next to this file. Pass the three rule files
explicitly — the directory also holds the test fixtures, which are not rules.

The registry packs (`p/…`) are downloaded at scan time, so they need network
access. Offline, run only the three local files and say in the report that the
registry packs were not run.

### Custom Drupal rules

| Rule id | Finds | ASVS | Severity |
|---|---|---|---|
| `drupal-sqli-concatenated-query` | `->query()` / `->queryRange()` / `db_query()` with SQL that concatenates or interpolates a variable or a call, or is built with `sprintf()` | V1.2.4 | ERROR |
| `drupal-xss-markup-unescaped` | A variable in `#markup` without `t()`, `Xss::filter()` or `Html::escape()` | V1.2.1 | WARNING |
| `drupal-xss-markup-create` | `Markup::create()` with a variable that was not filtered | V1.2.1 | WARNING |
| `drupal-superglobal-access` | `$_GET`, `$_POST`, `$_REQUEST`, `$_COOKIE`, `$_FILES`, `$_SERVER` | V2.2.2 | WARNING |
| `drupal-static-call-in-di-class` | `\Drupal::…()` in a class with a constructor or `create()` | — (design) | INFO |
| `drupal-debug-output` | `var_dump`, `print_r`, `dpm`, `kint`, `dump`, `dd` … | V13.4.2 | WARNING |
| `drupal-route-without-access-check` | A route with no access requirement (`_permission`, `_access`, `_role`, `_user_is_logged_in`, `_access_*`, `*_access`, `*_permission`) | V8.2.1 | WARNING |
| `drupal-route-state-changing-without-csrf` | A route that lists POST, PUT, PATCH or DELETE without `_csrf_token` / `_csrf_request_header_token` (form routes and routes with `_auth` excluded) | V3.5.1 | WARNING |
| `drupal-route-cookie-auth-state-changing-without-csrf` | The same, on a route whose `_auth` lists `cookie` (form routes excluded) | V3.5.1 | WARNING |
| `drupal-route-public-access-on-admin-path` | `_access: 'TRUE'` on a path under `/admin` | V8.2.1 | ERROR |
| `drupal-route-public-state-changing` | `_access: 'TRUE'` on a route with a state-changing method (audit) | V8.2.1 | WARNING |
| `drupal-http-client-without-url-guard` | `->request()`, `->get()`, `->post()` … of an HTTP client with a URL from configuration, the request, a form or a URL parameter, with no URL guard called on it first | V1.3.6 | WARNING |

The routing rules only look at `*.routing.yml` files. The ASVS IDs are
requirement IDs of ASVS 5.0.0, the same as in the `owasp-asvs` skill. Each rule also holds
them in `metadata.asvs`, with a `metadata.triage` hint. The DI rule is a design
finding (dependency inversion, see `quality-tools:solid`), not an ASVS
requirement; it is reported because a hidden `\Drupal::currentUser()` or
`\Drupal::request()` is where access and input handling hide.

### Leaving out routes and naming the project's URL guard

- **Routes with another authentication** (JWT, OAuth, API key): declare the
  provider in the route's `options: _auth:`. The CSRF rule skips such a route,
  and the cookie variant still reports it when `cookie` is on the list too.
- **The URL guard** is the service or class that validates a URL before a
  request. Semgrep sees names, not types, so
  `drupal-http-client-without-url-guard` recognises it by the name of the
  property, variable, service id or class (`urlSafety`, `UrlGuard`,
  `url_validator`, `UrlSafetyChecker` …), or by a check method such as
  `assertSafe()` or `isAllowedEndpoint()`. The URL has to be its first argument.
  When the project's guard has another name, copy the rule file into the project
  and adapt the regex marked `PROJECT GUARD`.

## Running it

From the project root. `RULES` is the absolute path of this skill's `rules/`
directory.

**Semgrep installed locally** (or without installing it: `pipx run semgrep …`,
`uvx semgrep …`):

```bash
semgrep scan --metrics=off --json --output semgrep.json \
  --config p/php --config p/owasp-top-ten --config p/secrets \
  --config "$RULES/drupal.yml" --config "$RULES/drupal-routing.yml" \
  --config "$RULES/drupal-http-client.yml" \
  web/modules/custom web/themes/custom
```

**Docker, nothing installed:**

```bash
docker run --rm \
  -v "$PWD:/src" -v "$RULES:/rules:ro" -w /src \
  semgrep/semgrep semgrep scan --metrics=off --json --output semgrep.json \
  --config p/php --config p/owasp-top-ten --config p/secrets \
  --config /rules/drupal.yml --config /rules/drupal-routing.yml \
  --config /rules/drupal-http-client.yml \
  web/modules/custom web/themes/custom
```

In a DDEV project run the same `docker run` from the host, not inside the web
container. Exit code 0 means the scan ran, whether or not it found anything;
1 with `--error` means findings; anything else is a failed scan — read
`.errors` in the JSON before reporting "no findings".

Write `semgrep.json` outside the repository or add it to `.gitignore`; scan
output is not committed.

## Reading the JSON

```bash
jq -r '.results[] | [.check_id, "\(.path):\(.start.line)", .extra.severity,
  ((.extra.metadata.asvs // []) | join(",")),
  ((.extra.metadata.cwe // []) | join("; "))] | @tsv' semgrep.json
jq '.errors' semgrep.json        # parse errors, timeouts, skipped files
```

- `check_id` of a local rule is prefixed with its path
  (`rules.drupal-sqli-concatenated-query`); report the part after the last dot.
- `extra.lines` is the matched source, `extra.message` the rule's advice.
- `.errors` with a parse error means that file was **not** scanned: list it in
  the report.

## Triage

Every finding gets one verdict, decided by reading the code around it:

| Verdict | When |
|---|---|
| **true positive** | The flagged value can be influenced by a user (request, entity field, user-editable config, external API) and reaches the sink unprotected, or the pattern is wrong in itself (debug output, a route without access) |
| **false positive** | The value is constant or already sanitised on the way, or the code never runs in production (tests, a `settings.php` guard) — say which |
| **needs context** | The value comes from another method, service or module that you did not read; name what has to be checked |

Rules for triage:

1. Read the whole method, not only `extra.lines`. Follow the variable back to
   where it is set.
2. Use the rule's `metadata.triage` hint; it lists the common false positives.
3. Do not drop a finding because "it is only admin": admin input is still
   input (V1.2.1), unless the value is filtered with `Xss::filterAdmin()` on
   purpose.
4. A false positive that recurs can be silenced in code with
   `// nosemgrep: <rule-id>` **and a reason on the same line**. Never silence
   a true positive.
5. Semgrep is syntactic. SQL concatenated into a variable and passed to
   `query()` later, input that reaches a sink through another service, and
   missing object-level access are not found — they stay on the manual
   checklist.

### ASVS for registry findings

Registry rules carry CWE and OWASP Top 10 metadata, not ASVS. Map them by CWE
to the `owasp-asvs` checklist:

| CWE | ASVS |
|---|---|
| CWE-89 SQL injection | V1.2.4 |
| CWE-79 XSS | V1.2.1, V1.3.1 |
| CWE-78 OS command injection | V1.2.5 |
| CWE-95 / CWE-94 eval, code injection | V1.3.2 |
| CWE-918 SSRF | V1.3.6 |
| CWE-502 unsafe deserialization | V1.5.2 |
| CWE-22 path traversal | V5.3.2 |
| CWE-434 unrestricted upload | V5.2.2 |
| CWE-352 CSRF | V3.5.1 |
| CWE-601 open redirect | V3.7.2 |
| CWE-798 / CWE-259 hard-coded secret | V13.3.1 |
| CWE-327 / CWE-328 weak crypto or hash | V11.3.2, V11.4.1 |
| CWE-330 weak randomness | V11.5.1 |
| CWE-862 / CWE-285 missing authorization | V8.2.1, V8.2.2 |
| CWE-295 certificate validation off | V12.3.2 |
| CWE-209 error message with internals | V16.5.1 |
| CWE-489 debug code | V13.4.2 |

A CWE that is not in the table: name the CWE and pick the closest ASVS chapter
from `owasp-asvs`, marked "(nearest)".

## Report

One row per finding, true positives first, then needs context, then false
positives:

```markdown
| Rule | Location | ASVS | Severity | Verdict | Reason |
|---|---|---|---|---|---|
| drupal-sqli-concatenated-query | web/modules/custom/foo/src/Repo.php:42 | V1.2.4 | ERROR | true positive | `$title` comes from the route parameter |
| drupal-xss-markup-unescaped | web/modules/custom/foo/src/Controller/Bar.php:18 | V1.2.1 | WARNING | needs context | value built in `BarBuilder::build()`, not read |
| drupal-debug-output | web/modules/custom/foo/foo.module:77 | V13.4.2 | WARNING | false positive | inside `if (getenv('FOO_DEBUG'))`, never set in production |
```

Below the table: the configs that ran (and which did not, e.g. offline), the
paths scanned, files listed in `.errors`, and the Semgrep version
(`semgrep --version`).

## Testing the custom rules

Each rule file has a fixture with `// ruleid: <id>` (the next line must be
reported) and `// ok: <id>` (the next line must not):

| Rules | Fixture |
|---|---|
| `rules/drupal.yml` | `rules/drupal.php` |
| `rules/drupal-routing.yml` | `rules/drupal-routing.test.yaml` |
| `rules/drupal-http-client.yml` | `rules/drupal-http-client.php` |

```bash
semgrep --test rules/
# or
docker run --rm -v "$PWD/rules:/rules:ro" semgrep/semgrep semgrep --test /rules
```

A changed rule ships with a fixture line that proves it — one `ruleid:` for
what it now finds and one `ok:` for what it must leave alone.

`rules/drupal.yml` and `rules/drupal-routing.yml` are the PHP and routing rules of
[drupal-sast-rules](https://github.com/siva01c/drupal-sast-rules) (`rules/drupal-php.yml`
is `rules/drupal.yml` here; only the file names in the header comments differ). Change a
rule there first and copy it here: a fix made only here is lost with the next copy.
`rules/drupal-http-client.yml` is not a copy: it is maintained here, in a file of its own,
so that copying the other two does not touch it.
