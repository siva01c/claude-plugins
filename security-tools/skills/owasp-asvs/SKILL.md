---
name: owasp-asvs
description: OWASP ASVS v5.0 security verification skill with Drupal 11 mappings. Use when performing security code reviews, implementing security requirements, or verifying security compliance in Drupal projects.
---

# ASVS Security Verification Skill

Reference: OWASP ASVS v5.0.0. Every ID below was checked against the requirement list of that release (https://github.com/OWASP/ASVS/tree/v5.0.0/5.0); when you add one, check it the same way.

## When This Activates

- Performing security code reviews
- Implementing security features
- Responding to security review findings
- Security compliance verification

---

## ASVS Requirements Checklist

The IDs and levels (L1–L3) are those of ASVS 5.0.0. The list is a selection for Drupal code
reviews, not the whole standard: for a requirement that is not here, look it up in the
standard instead of guessing an ID.

### V1 — Encoding and Sanitization (Critical)

| ID | Level | Requirement | Drupal Validation |
|----|-------|-------------|-------------------|
| V1.2.1 | L1 | Output encoding for the HTML/HTTP context | Twig auto-escape, `#plain_text`, `Html::escape()` |
| V1.2.2 | L1 | Untrusted data encoded when building URLs; only safe protocols | `Url::fromRoute()`, `UrlHelper::buildQuery()`, never string concat |
| V1.2.3 | L1 | Encoding when building JavaScript / JSON | `Json::encode()`, `drupalSettings` instead of inline script |
| V1.2.4 | L1 | **Parameterized database queries** | **Query builder or placeholders, never concatenated SQL** |
| V1.2.5 | L1 | OS command injection prevention | Avoid `shell_exec`, `exec`, `system`; `Process` with an argument array |
| V1.2.6 | L2 | LDAP injection prevention | Escape filter values (`ldap_escape()`) |
| V1.2.9 | L2 | Special characters escaped in regular expressions | `preg_quote()` on user input |
| V1.3.1 | L1 | Untrusted HTML sanitized with a known library | Text formats, `Xss::filter()` / `Xss::filterAdmin()` |
| V1.3.2 | L1 | No `eval()` or other dynamic code execution | Avoid `eval()`; plugins, callbacks or `Json::decode()` instead |
| V1.3.6 | L2 | SSRF: untrusted URLs validated against an allowlist | Check scheme, host and resolved address before `http_client` requests |
| V1.3.7 | L2 | No templates built from untrusted input | `inline_template` with a constant `#template`, data in `#context` |
| V1.5.2 | L2 | Safe deserialization of untrusted data | `unserialize($data, ['allowed_classes' => FALSE])` or JSON |

### V2 — Validation and Business Logic

| ID | Level | Requirement | Drupal Validation |
|----|-------|-------------|-------------------|
| V2.2.1 | L1 | Input validated against expectations (allowlist, pattern, range) | Form API validation, entity constraints, typed data |
| V2.2.2 | L1 | Validation enforced at a trusted service layer | Validate server-side; never trust client-only validation |
| V2.3.1 | L1 | Business flows processed in the expected order, no skipped steps | Enforce workflow states server-side |
| V2.3.2 | L2 | Business logic limits implemented | Limits per user / per operation in the service |
| V2.3.3 | L2 | Transactions at the business logic level | `Connection::startTransaction()` |
| V2.4.1 | L2 | **Anti-automation against excessive calls** | Flood service or a custom rate limit service |

### V3 — Web Frontend Security

| ID | Level | Requirement | Drupal Validation |
|----|-------|-------------|-------------------|
| V3.3.1 | L1 | Cookie `Secure` attribute | `session.cookie_secure` (Drupal sets it on HTTPS) |
| V3.3.2 | L2 | Cookie `SameSite` attribute | `cookie_samesite` in `services.yml` (`Lax` by default) |
| V3.3.4 | L2 | Cookie `HttpOnly` for values scripts do not need | `session.cookie_httponly` |
| V3.4.1 | L1 | **HSTS header** | `Strict-Transport-Security` response header |
| V3.4.2 | L1 | **CORS `Access-Control-Allow-Origin` fixed or from an allowlist** | **Validate Origin; never use a wildcard with credentials** |
| V3.4.3 | L2 | Content-Security-Policy header | `Content-Security-Policy` response header (`seckit`, `csp`) |
| V3.4.4 | L2 | `X-Content-Type-Options: nosniff` | Sent by core; check custom responses |
| V3.4.5 | L2 | Referrer policy | `Referrer-Policy` header |
| V3.4.6 | L2 | CSP `frame-ancestors` against clickjacking | CSP `frame-ancestors` (and `X-Frame-Options`) |
| V3.5.1 | L1 | **Anti-forgery (CSRF) protection of sensitive requests** | Form API tokens (automatic); `_csrf_token` / `_csrf_request_header_token` on routes |
| V3.5.3 | L1 | Sensitive functionality uses POST/PUT/PATCH/DELETE, not GET | `methods:` in `routing.yml`; no state change behind a plain GET link |
| V3.7.2 | L2 | Redirects to other hosts only from an allowlist | Redirect to routes; `TrustedRedirectResponse` only with a checked URL |

### V4 — API and Web Service

| ID | Level | Requirement | Drupal Validation |
|----|-------|-------------|-------------------|
| V4.1.1 | L1 | Content-Type header matches the response body | Set the correct `Content-Type` on custom responses |
| V4.1.4 | L3 | Only explicitly supported HTTP methods are accepted | `methods:` key in `routing.yml` |
| V4.2.1 | L2 | HTTP message boundaries handled consistently (request smuggling) | Server and proxy configuration; no custom HTTP parsing |

Authentication and authorization of API routes are in V8 (V8.2.1).

### V5 — File Handling

| ID | Level | Requirement | Drupal Validation |
|----|-------|-------------|-------------------|
| V5.2.1 | L1 | File size limits | `FileSizeLimit` upload validator, `upload_max_filesize` |
| V5.2.2 | L1 | File extension and content type checked | `FileExtension` upload validator plus a MIME check (`FileIsImage` for images) |
| V5.3.1 | L1 | Uploaded files are not executed as server-side code | Core `.htaccess` in files directories; `private://` for sensitive files |
| V5.3.2 | L1 | No user-submitted file names in file paths (path traversal) | `basename()`, `FileSystem::realpath()` and a prefix check |
| V5.4.3 | L2 | Files from untrusted sources scanned for malware | `clamav` module |

### V6 — Authentication

| ID | Level | Requirement | Drupal Validation |
|----|-------|-------------|-------------------|
| V6.2.1 | L1 | Passwords of at least 8 characters (15 recommended) | `password_policy` module (core sets no minimum) |
| V6.2.4 | L1 | New passwords checked against common passwords | `password_policy` with a common-password list |
| V6.2.5 | L1 | No composition rules restricting characters | Allow all printable characters |
| V6.2.9 | L2 | Passwords of at least 64 characters permitted | Do not cap the length below 64 |
| V6.2.12 | L2 | New passwords checked against breached passwords | HaveIBeenPwned range API or a `password_policy` plugin |
| V6.3.1 | L1 | Controls against credential stuffing and brute force | Core login flood control (`user.flood`), rate limits on custom login |
| V6.3.3 | L2 | Multi-factor authentication | `tfa` module or SAML/OIDC with MFA |

Secrets are in V13 (V13.3.1).

### V7 — Session Management

| ID | Level | Requirement | Drupal Validation |
|----|-------|-------------|-------------------|
| V7.2.3 | L1 | Session tokens unique, from a CSPRNG, at least 128 bits of entropy | Core session handling; do not build your own tokens |
| V7.2.4 | L1 | New session token on authentication | `$session->migrate()` (core does it on login) |
| V7.3.1 | L2 | Inactivity timeout | `gc_maxlifetime` in `services.yml`, `autologout` module |
| V7.4.1 | L1 | Session unusable after logout or expiry | `user_logout()` destroys the session |

### V8 — Authorization

| ID | Level | Requirement | Drupal Validation |
|----|-------|-------------|-------------------|
| V8.1.1 | L1 | Authorization rules documented | Roles and permissions described per module (`*.permissions.yml`) |
| V8.2.1 | L1 | **Function-level access restricted by explicit permission** | `_permission`, `_entity_access` or `_custom_access` on every route |
| V8.2.2 | L1 | **Data-specific access (no IDOR / broken object-level authorization)** | `$entity->access()`, `accessCheck(TRUE)` on entity queries |
| V8.2.3 | L2 | Field-level access | `hook_entity_field_access()`, field permissions |
| V8.3.1 | L1 | Authorization enforced at a trusted service layer | Access checks in PHP, never only in JavaScript or by hiding links |

### V11 — Cryptography

| ID | Level | Requirement | Drupal Validation |
|----|-------|-------------|-------------------|
| V11.3.2 | L1 | Only approved ciphers and modes (AES-GCM) | `encrypt` / `real_aes`, libsodium; no home-made crypto |
| V11.4.1 | L1 | Only approved hash functions; no MD5 for security | SHA-256+, `Crypt::hashBase64()`, `Crypt::hmacBase64()` |
| V11.4.2 | L2 | Passwords stored with an approved key derivation function | Core `password` service; never hash passwords yourself |
| V11.5.1 | L2 | Non-guessable values from a CSPRNG | `random_bytes()`, `Crypt::randomBytesBase64()` |

### V12 — Secure Communication

| ID | Level | Requirement | Drupal Validation |
|----|-------|-------------|-------------------|
| V12.1.1 | L1 | Only current TLS versions (1.2, 1.3) | Web server / proxy configuration |
| V12.2.1 | L1 | TLS for all external traffic, no fallback to plain HTTP | Enforce HTTPS; redirect HTTP → HTTPS for browser pages |
| V12.2.2 | L1 | Publicly trusted certificates on external services | Valid certificate, no self-signed in production |
| V12.3.2 | L2 | TLS clients validate the server certificate | Never `'verify' => FALSE` in `http_client` options |

### V13 — Configuration

| ID | Level | Requirement | Drupal Validation |
|----|-------|-------------|-------------------|
| V13.3.1 | L2 | **Secrets in a secrets management solution, not in code or build artifacts** | `getenv()` or the Key module — never exported config or source |
| V13.4.1 | L1 | No source control metadata (`.git`) reachable | Docroot is `web/`; block dot-directories in the web server |
| V13.4.2 | L2 | Debug modes disabled in production | No `twig.config.debug`, no `devel`, `error_level: hide` |
| V13.4.3 | L2 | No directory listings | `Options -Indexes` (core `.htaccess`) |

### V14 — Data Protection

| ID | Level | Requirement | Drupal Validation |
|----|-------|-------------|-------------------|
| V14.2.1 | L1 | Sensitive data only in the body or headers, never in the URL | No tokens, session ids or PII in query parameters |
| V14.2.7 | L3 | Data retention: outdated sensitive data is deleted | Retention implemented in cron / queue workers |
| V14.3.2 | L2 | Anti-caching headers on responses with sensitive data | `Cache-Control: no-store`, `page_cache_kill_switch` |

### V15 — Secure Coding and Architecture

| ID | Level | Requirement | Drupal Validation |
|----|-------|-------------|-------------------|
| V15.1.2 | L2 | Inventory of third-party components (SBOM) | `composer.lock` committed |
| V15.2.1 | L1 | No component past its update / remediation time frame | `composer audit`, security updates of core and contrib |
| V15.2.3 | L2 | Production holds only required functionality | Uninstall unused modules; no `devel` or test modules in production |
| V15.3.2 | L2 | Backend requests do not follow redirects unless intended | `'allow_redirects' => FALSE` for user-influenced URLs |

### V16 — Security Logging and Error Handling

| ID | Level | Requirement | Drupal Validation |
|----|-------|-------------|-------------------|
| V16.2.5 | L2 | Sensitive data not logged, or logged per its protection level | Strip credentials, tokens and PII from logger calls |
| V16.3.1 | L2 | Authentication operations logged | Core logs logins; log custom authentication too |
| V16.3.2 | L2 | Failed authorization attempts logged | Core logs access denied; log custom access checks |
| V16.4.1 | L2 | Log data encoded against log injection | Logger placeholders (`@name`), never concatenated messages |
| V16.5.1 | L2 | Generic error message to the consumer | `error_level: hide`; no `$e->getMessage()` in responses |

---

## Critical Security Patterns for Drupal

### SQL Injection (V1.2.4)

```php
// VULNERABLE
$query = "SELECT * FROM users WHERE name = '" . $name . "'";

// SAFE — Drupal Query Builder
$result = $this->connection->select('users', 'u')
  ->fields('u')
  ->condition('name', $name)
  ->execute();

// SAFE — Placeholder
$result = $this->connection->query(
  'SELECT * FROM {users} WHERE name = :name',
  [':name' => $name]
);
```

### XSS Prevention (V1.2.1, V1.3.1)

```php
// VULNERABLE
['#markup' => $user_input]

// SAFE — plain text
['#plain_text' => $user_input]

// SAFE — Twig auto-escape (always prefer)
{{ variable }}

// SAFE — Admin HTML (trusted editors only)
use Drupal\Component\Utility\Xss;
$safe = Xss::filterAdmin($html);

// SAFE — plain text in arbitrary context
use Drupal\Component\Utility\Html;
$safe = Html::escape($user_input);
```

### CORS Configuration (V3.4.2)

```php
// VULNERABLE — wildcard
$response->headers->set('Access-Control-Allow-Origin', '*');

// SAFE — explicit allowlist; only add Credentials header when the
// endpoint actually requires cookie/auth-header sharing
$allowed = $config->get('allowed_origins') ?: [];
$origin = $request->headers->get('Origin', '');
if ($origin && in_array($origin, $allowed, TRUE)) {
  $response->headers->set('Access-Control-Allow-Origin', $origin);
  $response->headers->set('Vary', 'Origin');
  // Only add if this endpoint specifically requires credentialed requests:
  // $response->headers->set('Access-Control-Allow-Credentials', 'true');
}
```

### Authorization — Entity Access (V8.2.1, V8.2.2)

```php
// VULNERABLE — route access only, no object-level check
$node = Node::load($nid);
return $node->get('field_secret')->value;

// SAFE — always check entity access
$node = Node::load($nid);
if (!$node || !$node->access('view')) {
  throw new AccessDeniedHttpException();
}
return $node->get('field_secret')->value;

// SAFE — AccessResult in access checker service
use Drupal\Core\Access\AccessResult;
public function access(AccountInterface $account): AccessResult {
  return AccessResult::allowedIfHasPermission($account, 'view secret content')
    ->cachePerPermissions();
}
```

### CSRF for Custom Endpoints (V3.5.1)

```php
// VULNERABLE — custom route with no CSRF check
public function myAction(Request $request): Response { ... }

// SAFE — Form API handles CSRF automatically. For non-form endpoints add a
// route requirement; Drupal then checks the token itself:
//   requirements: { _csrf_token: 'TRUE' }                 (links built with Url::fromRoute())
//   requirements: { _csrf_request_header_token: 'TRUE' }  (JavaScript, X-CSRF-Token header)
// Only where no route requirement can be used, validate by hand:
$token = $request->query->get('token');
if (!$this->csrfTokenGenerator->validate($token, 'my-action')) {
  throw new AccessDeniedHttpException();
}
```

### Rate Limiting — Flood Control (V2.4.1)

```php
// Drupal's built-in flood control service
$flood = \Drupal::service('flood');
$identifier = $request->getClientIp();

if (!$flood->isAllowed('my_module.action', $threshold = 10, $window = 3600, $identifier)) {
  throw new TooManyRequestsHttpException(null, 'Rate limit exceeded.');
}

// Register the flood event after processing
$flood->register('my_module.action', $window = 3600, $identifier);
```

### Secret Management (V13.3.1)

```php
// VULNERABLE — stored in config
$secret = $config->get('jwt_secret');

// SAFE — environment variable
$secret = getenv('JWT_SECRET');

// SAFE — Key module (preferred for Drupal)
$key = \Drupal::service('key.repository')->getKey('jwt_secret');
$secret = $key->getKeyValue();

// Always fail hard in production if secret is missing
if ($is_production && empty($secret)) {
  throw new \RuntimeException('JWT secret is required in production.');
}
```

### Security Headers (V3.4.1–V3.4.6)

```php
// In an EventSubscriber on KernelEvents::RESPONSE:
$response->headers->set('Strict-Transport-Security', 'max-age=31536000; includeSubDomains; preload');
$response->headers->set('X-Content-Type-Options', 'nosniff');
$response->headers->set('Content-Security-Policy', "default-src 'self'; script-src 'self'");
$response->headers->set('Referrer-Policy', 'strict-origin-when-cross-origin');
$response->headers->set('X-Frame-Options', 'SAMEORIGIN');
```

### File Upload Validation (V5.2.1, V5.2.2)

```php
// SAFE — validate extension and size (validator plugins; the file_validate_*
// functions were removed in Drupal 11)
$validators = [
  'FileExtension' => ['extensions' => 'pdf jpg png'],
  'FileSizeLimit' => ['fileLimit' => 10 * 1024 * 1024], // 10 MB
  'FileImageDimensions' => ['maxDimensions' => '2000x2000'],
];
$file = file_save_upload('my_field', $validators, 'private://', 0);
if (!$file) {
  // Upload failed validation
}
```

### Cryptographic Operations (V11.5.1, V11.4.2, V11.4.1)

```php
// SAFE — cryptographically secure random bytes
use Drupal\Component\Utility\Crypt;
$token = Crypt::randomBytesBase64(32);

// SAFE — password hashing (Drupal core)
$hashed = \Drupal::service('password')->hash($plain);
$valid  = \Drupal::service('password')->check($plain, $hashed);

// UNSAFE — never use for security-sensitive hashing
$bad = md5($input);
$bad = sha1($input);
```

---

## Quick Verification Checklist

Before any code is committed:

- [ ] **V1.2.4** SQL uses parameterized queries (Query Builder or placeholders)
- [ ] **V1.2.1** Output uses `#plain_text`, `Html::escape()`, or Twig auto-escape
- [ ] **V3.4.2** CORS uses explicit allowlist — no `*`
- [ ] **V3.4.3** CSP header defined and restrictive
- [ ] **V3.4.1** HSTS enforced for all HTTPS traffic
- [ ] **V3.5.1** CSRF tokens present (Form API or `_csrf_token` routing requirement)
- [ ] **V2.4.1** Rate limiting via flood control on sensitive endpoints
- [ ] **V13.3.1** Secrets from Key module or environment — not from `config.get()`
- [ ] **V7.4.1** Session destroyed on logout
- [ ] **V8.2.2** Entity access checked on every object load (not just route)
- [ ] **V12.2.1** All traffic over TLS; HTTP redirects to HTTPS
- [ ] **V15.2.1** `composer audit` passes
- [ ] **V15.1.2** `composer.lock` committed
- [ ] **V13.4.2** Debug/verbose error modes disabled in production
- [ ] **V11.4.1** No MD5/SHA-1 for security-sensitive operations

---

## Red Flags

| Pattern | ASVS | Risk |
|---------|------|------|
| String concat in SQL | V1.2.4 | SQL injection |
| `#markup` with user data | V1.2.1 | XSS |
| `Access-Control-Allow-Origin: *` | V3.4.2 | Cross-origin data leakage |
| `eval()` with input | V1.3.2 | Code injection |
| `config.get()` for secrets | V13.3.1 | Credential exposure |
| No rate limiting on auth/forms | V2.4.1, V6.3.1 | Brute force / DoS |
| Missing CSRF token | V3.5.1 | CSRF |
| No entity access check | V8.2.2 | Broken object-level auth |
| MD5/SHA-1 for passwords or tokens | V11.4.1, V11.4.2 | Weak cryptography |
| Uploaded files in public:// without type check | V5.2.2 | Remote code execution |
| HTTP-only routes in production | V12.2.1 | Credential interception |
| Debug mode / verbose errors in prod | V13.4.2, V16.5.1 | Information disclosure |

---

## Drupal-Specific Module References

| Concern | Recommended Module / Core API |
|---------|-------------------------------|
| Secrets / key storage | `drupal/key` + `drupal/key_asymmetric` |
| Rate limiting | Core Flood service or `drupal/rate_limiter` |
| MFA | `drupal/tfa` |
| Password policy | `drupal/password_policy` |
| Security headers | `drupal/seckit` |
| SAML / OIDC SSO | `drupal/samlauth` or `drupal/openid_connect` |
| File scanning | `drupal/clamav` |
| Security audit | `drupal/security_review` |
| Dependency audit | `composer audit` (built-in) |

---

## References

- [OWASP ASVS v5.0](https://owasp.org/www-project-application-security-verification-standard/)
- [ASVS v5.0 GitHub (authoritative IDs)](https://github.com/OWASP/ASVS)
- [Drupal Security Documentation](https://www.drupal.org/docs/security-in-drupal)
- [Drupal Secure Coding Standards](https://www.drupal.org/docs/security-in-drupal/writing-secure-code-for-drupal)
