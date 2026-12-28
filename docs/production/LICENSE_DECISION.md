# License Decision

**Status:** **OWNER DECISION REQUIRED** — no license has been selected or
added. This document records facts and options only; it is not legal advice and
does not choose a license on the owner's behalf.

## 1. Current repository facts (inspected 2026-12-27)

| Check | Observed result |
|---|---|
| Root `LICENSE`, `COPYING`, `NOTICE` | None present in tracked files. (`git ls-files` found only `.agents/skills/security-threat-model/LICENSE.txt`, which is the license of a bundled third-party skill, not a project license.) |
| `README.md` License section | States: "No open-source license has been selected for this repository yet. Until the repository owner adds a `LICENSE` file, all rights are reserved; contact the owner before redistributing or reusing the code." |
| `backend/pyproject.toml` | No `license` field (project metadata has name/version/description/requires-python/dependencies). |
| `frontend/package.json` | `"private": true`; no `license` field. |
| Remote GitHub metadata (observed earlier in Phase 23 via public API) | Repository `license: null`. |
| `SECURITY.md` | Describes the project as "a best-effort open-source project" while the repository has no license; this inconsistency should be resolved by the owner's decision. |
| `CONTRIBUTING.md` | Present; contribution terms should be aligned with the selected license/CLA/DCO decision. |

No license file or metadata was modified in this round.

## 2. What "no license" means today

Without a `LICENSE` file, default copyright applies: all rights are reserved,
and third parties have no explicit right to use, modify or redistribute the
code even though the repository is publicly visible. That conflicts with the
README/SECURITY wording implying open-source expectations and creates ambiguity
for contributors, deployments, package registries and downstream reuse.

## 3. Decision options

The owner (with legal counsel if needed) should select one option and record
the decision. Common choices:

| Option | Summary | Considerations | Fit / action |
|---|---|---|---|
| **MIT** | Short permissive license; allows reuse/modification/distribution with copyright/license notice; no patent grant language | Simple and widely adopted; no explicit patent grant; preserve copyright notice | If the goal is broad, low-friction open-source reuse, approve MIT; add `LICENSE`, update README and package metadata |
| **Apache-2.0** | Permissive license with express patent grant, notice and change-marking obligations | More formal; include `NOTICE` handling if required; not compatible with some older copyleft-only contexts | If explicit patent protection/formal contribution terms matter, approve Apache-2.0; add `LICENSE`, README/package metadata and notice |
| **Proprietary / all rights reserved** | No open-source grant; explicit copyright/terms file or source-available terms | Public visibility must not be confused with permission; contributors need clear terms | If commercial control is intended, approve explicit proprietary LICENSE/COPYRIGHT terms and revise README "open-source" wording |
| **Other OSS (e.g. BSD-2/3-Clause, MPL-2.0, AGPL-3.0, dual license)** | Alternative permissive/copyleft/dual terms | Copyleft/network-copyleft and patent/attribution obligations differ materially; compatibility with dependencies and deployment model must be reviewed | Only with explicit owner/legal decision; do not assume |

**Recommendation (not selected):** if the owner wants this to be an
open-source project as `SECURITY.md` currently implies, **MIT or Apache-2.0**
are the usual low-friction choices; Apache-2.0 adds an explicit patent grant.
If commercialization/proprietary distribution is intended, choose explicit
proprietary terms and update the docs. Do not merge a license choice without
owner/legal sign-off.

## 4. Third-party dependency considerations

Before distributing images/code, the owner/legal reviewer should confirm
third-party license obligations are compatible with the chosen project license
and distribution model. Evidence gathered in this review (metadata only, not a
legal audit):

- **Frontend** (`frontend/package-lock.json`, 269 package entries): license
  metadata observed includes MIT (207), Apache-2.0 (21), MPL-2.0 (12), ISC
  (11), BSD-2-Clause (7), BSD-3-Clause (3), BlueOak-1.0.0 (3), MIT-0 (2),
  CC-BY-4.0 (1), CC0-1.0 (1). Many are dev/test dependencies; verify runtime
  versus dev scope and include required notices (especially MPL-2.0 or
  attribution-required licenses) if distributing the frontend bundle or source.
- **Backend** (`backend/pyproject.toml` / `backend/uv.lock`): direct runtime
  dependencies are FastAPI, uvicorn, Pydantic/pydantic-settings, SQLAlchemy,
  Alembic, psycopg, PyJWT/cryptography, httpx, Celery, redis, packaging, and
  optional boto3; dev tools include pytest/pytest-cov/ruff/mypy. A full
  license inventory was not produced in this round and no license gate exists
  in CI; inspect transitive dependency licenses/metadata before distribution
  (some installed distributions lacked standard metadata license fields in a
  quick local check, so do not rely on metadata absence as proof of no
  license).
- **Bundled skill files** under `.agents/skills/security-threat-model/` carry
  their own `LICENSE.txt`; keep that third-party notice separate from the
  project license and review any redistribution terms.
- **Runtime images** include OS packages and Python/Node dependencies. If
  `LICENSE`/notices are distributed with images or source, include necessary
  third-party notices and verify compliance with any copyleft/attribution
  terms. This is not legal advice; consult counsel for a binding decision.

No dependency licenses were changed, and no dependency license scan was
performed beyond the metadata inspection above.

## 5. Actions required after the owner decides

### If an open-source license is selected

1. Add a root `LICENSE` file with the exact chosen license text (and
   `NOTICE` if Apache-2.0/third-party notices require it). Preserve copyright
   holder/year accurately.
2. Update `README.md` License section to name the selected license and link to
   `LICENSE`; remove "all rights reserved" wording if an OSS license is chosen.
3. Add `license` metadata:
   - `backend/pyproject.toml`: appropriate SPDX license field/classifier for
     the chosen license;
   - `frontend/package.json`: if the package remains private, still document
     the license or intentionally keep `private: true` with the repo license
     recorded; if ever published, add matching `license`.
4. Update `CONTRIBUTING.md` with contribution licensing terms (inbound =
   outbound license; DCO/CLA if chosen) and align `SECURITY.md` "open-source"
   wording with the chosen terms.
5. Add third-party notices/attribution if required by the chosen license and
   dependencies; consider a license check in CI as follow-up engineering.
6. Verify GitHub license detection after pushing (requires owner-approved
   commit/push; not done now).

### If proprietary/all-rights-reserved is chosen

1. Add an explicit copyright/terms file (not an OSS license) and keep
   redistribution restrictions clear; update README/SECURITY/CONTRIBUTING
   wording accordingly.
2. Ensure public GitHub visibility is deliberate and contributors understand
   no contribution license is granted unless agreed; document contribution
   terms.
3. Do not label the project "open-source" in docs or package metadata.

## 6. Current recommendation and boundary

- Current recommendation: **OWNER DECISION REQUIRED**; the repository remains
  unlicensed/all-rights-reserved until the owner approves and adds terms.
- This round made no changes to `LICENSE`, README license text, package
  metadata, CONTRIBUTING or SECURITY, and performed no commit/push.
- Public source distribution should not be treated as cleared for reuse until
  the license decision and metadata updates are completed.
