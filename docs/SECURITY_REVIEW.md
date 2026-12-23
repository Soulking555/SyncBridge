# Security review

Reviewed on 2026-12-23 against the security requirements in [ARCHITECTURE.md](ARCHITECTURE.md), section 8. Every rule is met. Evidence is a test that runs on every full test run, or a check made on the running stack.

| Rule | Met | Evidence |
|---|---|---|
| SEC-1 Secrets only from environment variables; services refuse to start without them | Yes | `.env` is in `.gitignore`; `.env.example` has placeholders only. Tests `test_missing_secret_stops_startup_and_is_named` and `test_missing_settings_stop_startup_and_are_named` in each service; `test_every_placeholder_gets_a_different_secret` |
| SEC-2 Every call needs an API key, compared in constant time | Yes | `hmac.compare_digest` in `syncbridge_common/auth.py`; each service's tests refuse a missing or wrong key |
| SEC-3 Sensitive operations accept only the Engine's key | Yes | Payment, refund, stock deduction and order status tests refuse the other keys |
| SEC-4 Webhooks signed with HMAC-SHA256; old signatures refused | Yes | `test_old_or_future_signature_is_rejected`, `test_changed_body_secret_or_time_is_rejected`, `test_unsigned_webhook_is_refused` |
| SEC-5 Short-lived JWT in an `HttpOnly`, `SameSite=Strict` cookie; password kept as a salted scrypt hash | Yes | `test_operator_signs_in_with_a_protected_cookie`, `test_cookie_is_secure_unless_switched_off`, `test_password_is_compared_as_a_salted_hash` |
| SEC-6 Service API keys never reach the browser | Yes | The dashboard holds no key; it calls only `/api` with its cookie. Its Content Security Policy lets the page load only its own files (ADR-023) |
| SEC-7 Input validated; unknown fields refused; sizes limited | Yes | Every request model forbids extra fields; `test_huge_webhook_is_refused`; dashboard demo order accepts only customer, items and token |
| SEC-8 Prices calculated on the server | Yes | `test_order_is_priced_by_the_server_and_can_be_read_back` |
| SEC-9 Parameterized queries; one database user per service | Yes | Queries go through SQLAlchemy or the MongoDB driver; no query is built from text. `infra/` gives each service a user for its own database |
| SEC-10 Logs hold IDs, never personal data or secrets | Yes | `test_engine_runs_as_a_normal_user_and_logs_nothing_private` and the same test per service. On the running stack, 109,091 log lines held no secret from `.env`, no email address and no payment token |
| SEC-11 Errors show no stack traces or connection details | Yes | `test_errors_show_no_internal_details`; `test_unknown_route_uses_the_standard_format` |
| SEC-12 Fake payment tokens only; no card fields | Yes | Payment and Engine tests refuse a `card_number` field |
| SEC-13 Containers run as non-root; ports bound to `127.0.0.1` | Yes | `test_every_program_runs_without_administrator_rights` covers all 7 programs. PostgreSQL, MongoDB and RabbitMQ start as root only to hand over to their own users (`postgres`, `mongo`, `rabbitmq`), checked with `docker compose top`. Every published port is on `127.0.0.1` |
| SEC-14 CI checks dependencies and secrets | Yes | `pip-audit`, `npm audit` and `gitleaks` run on every push |
| SEC-15 Repeated failed sign-ins are limited | Yes | 5 failures per address in 15 minutes, then 429. Behind the dashboard, every browser counts as one address (ADR-023) |

## Not covered

- No outside penetration test.
- Local use only: no TLS. `SECURE_COOKIES=false` is set for local HTTP; a deployment would need HTTPS and that setting removed.
- One operator account.
