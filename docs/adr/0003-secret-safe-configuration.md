# ADR-0003: Secret-safe configuration with Pydantic Settings

- **Status:** Accepted
- **Date:** 2026-11-19

## Context

The application needs database credentials, and later GitHub App private keys,
webhook secrets and OAuth client secrets. Leaks usually happen accidentally:
a settings object printed in a debug log, a validation error echoing the
offending value, or a committed `.env` file.

## Decision

- One `Settings` class (pydantic-settings), validated once at startup and cached.
- Every secret is typed `SecretStr`, so `repr()`/`str()` render `**********`.
- `hide_input_in_errors=True` prevents Pydantic from echoing the input value in
  `ValidationError` output.
- Validators raise messages that describe the rule, never the value.
- `.env` is git-ignored; `.env.example` documents every variable with
  placeholders. `alembic.ini` contains no URL.
- `DEBUG=true` is rejected when `ENVIRONMENT=production`.

## Consequences

**Positive**

- A stray `logger.info(settings)` or a failed startup does not print the
  database password.
- The same validated object is used by the app and by Alembic, so they cannot
  point at different databases.
- Adding a new secret has one obvious, safe pattern.

**Negative**

- Reading a secret requires `.get_secret_value()`, which is a deliberate
  speed bump and easy to grep for in review.
- `SecretStr` does not protect against someone explicitly logging
  `get_secret_value()`; code review remains necessary.

## Alternatives considered

| Alternative | Why rejected |
|---|---|
| Plain `str` fields | No protection against accidental logging. |
| `PostgresDsn` | Rich validation, but its error output can include the URL (and password). |
| `python-dotenv` + `os.environ` | No type validation, no defaults, no single schema; every module reads env ad hoc. |
| Vault/AWS Secrets Manager now | Operationally heavy for local development; the `Settings` boundary lets us swap the source later without touching callers. |
