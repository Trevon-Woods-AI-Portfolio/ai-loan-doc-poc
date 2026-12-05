# Local API reference

All API responses use JSON. The only account is Trevon. A successful login sets an HttpOnly, SameSite=Strict session cookie and returns a CSRF token. Every authenticated POST must send that token in `X-CSRF-Token`. Sessions expire after one hour and end on server restart. The API has no permissive cross-origin configuration.

| Method and path | Body | Behavior |
|---|---|---|
| POST `/api/login` | `{"password":"..."}` | Establish local session; returns user and CSRF token |
| GET `/api/session` | None | Return current user and token; requires session cookie |
| GET `/api/state` | None | Dashboard records, metrics and model evaluation metadata |
| GET `/api/export` | None | Same synthetic state for local evidence export |
| POST `/api/scan` | `{}` | Check both feed folders, return new input/error counts |
| POST `/api/document/upload` | `{"loan_id":"DEMO-001","filename":"pay.pdf","content_base64":"..."}` | Extract text and return pending findings, confirmed score and a provisional ML score; 2 MB file limit |
| GET `/api/document/prediction?id=1` | None | Recalculate confirmed and provisional scores for an existing document; requires a session |
| POST `/api/document/review` | `{"id":1,"decision":"verified"}` | Verify or reject a pending finding; never approve the loan |
| POST `/api/event/review` | `{"id":1,"decision":"verified"}` | Confirm or reject an event; held events require rejection and correction |
| POST `/api/alert/action` | `{"id":1,"note":"Called provider for status","resolve":false}` | Record the first response and an action; use `resolve:true` only for a verified resolution |
| POST `/api/draft/create` | `{"loan_id":"DEMO-001","use_ai":false}` | Create a pending template or optional local AI draft from confirmed outstanding alerts |
| POST `/api/draft/review` | `{"id":1,"decision":"approved","body":"...","note":"Checked sources and wording"}` | Approve for manual use or reject; changed/resolved evidence prevents approval |
| POST `/api/loan/close` | `{"loan_id":"DEMO-006","note":"Independently verified synthetic closing evidence"}` | Record a separately verified closing for a file at closing with no pending documents or outstanding alerts |
| POST `/api/logout` | `{}` | End the session |

Document decisions are `verified` or `rejected`. Draft decisions are `approved` or `rejected`. Successful POST responses return `{"ok":true,"result":...}`. Validation failures return HTTP 400, missing sessions 401, failed CSRF 403, unknown routes 404, login throttling 429, and unexpected failures 500. API validation errors leave the transaction uncommitted. No endpoint sends email, changes loan terms, trains on company data, or authorizes funds.

## Clock and state definitions

- Application receipt and closing are timezone-aware recorded timestamps. Application-to-closing duration includes all elapsed calendar time.
- Stage age is current UTC time minus the confirmed stage start. Demo limits are in `app/engine.py` and need company validation.
- Alert response time starts when an alert is issued. It becomes overdue after 24 elapsed hours with no recorded action. A historical seed alert is explicitly synthetic.
- `response_at` records first action. `resolved_at` records verified completion. A response does not imply resolution.
- Closed-file medians exclude open files. Purchase and refinance medians use separate groups. Current-stage age is a snapshot, not the sum of historical stage time.

## Reproducibility

Use the pinned requirements and run `python tools/evaluate.py`. The evaluation creates an isolated temporary database and fixed UTC clock, so it does not alter the working demonstration database. Runtime timings are hardware-dependent. Model metric values reproduce for the supplied generator, seeds, split and dependency versions. The seeded dashboard inventory and ML corpus have different purposes and must not be combined into one sample size.
