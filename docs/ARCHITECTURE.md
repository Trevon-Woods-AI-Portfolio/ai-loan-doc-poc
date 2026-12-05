# Architecture and algorithms

## Scope and owner

Trevon Woods is the sole user, reviewer, tester and business decision-maker for this implementation. There is no manager/backup account. A 24-hour missed response becomes an overdue item for Trevon. The application never invents a second person to handle it.

## Data flow

```mermaid
flowchart TD
  CRM[Local CRM event folder] --> I[Bounded intake and content hash]
  DOC[Local document text folder] --> I
  I --> Q[Pending findings and stage events]
  Q --> R[Trevon reviews original evidence]
  R --> DB[Confirmed SQLite records]
  DB --> A[Stage alerts and overdue queue]
  DB --> ML[Local ML priority score]
  A --> D[Template or optional local AI draft]
  ML --> UI[Dashboard]
  D --> REVIEW[Trevon edits and approves or rejects]
  REVIEW --> MANUAL[Manual communication outside this POC]
  MANUAL --> ACTION[Record action and verified resolution]
  ACTION --> DB
```

The browser calls a loopback Python server. A background thread polls local feeds every five seconds. Each HTTP request opens a short-lived SQLite connection with foreign keys enabled. SQLite serializes writes. The deployment is one machine and one business reviewer, not a multi-tenant service.

## Delegation mapping

| Midterm tier | Implemented responsibility | Human boundary |
|---|---|---|
| Tier 4 | Record verified stages, calculate stage ages, create internal alerts and retain action history | Trevon confirms source events and demo thresholds |
| Tier 3 | Parse bounded text fields and flag old, short, future or malformed periods | Every finding starts pending, including apparently clean files |
| Tier 2 | Rank follow-ups with ML and prepare template/optional Ollama drafts | Trevon chooses work order and reviews every draft |
| Tier 1 | Explicit human closing record and consequential decisions outside the model | No AI eligibility decision or automatic closing |

## Schema and state transitions

- `loans`: synthetic ID, loan type, application receipt, confirmed current stage/start, target closing, optional verified closing, status and per-file checklist.
- `documents`: content-hash source key, source text, parsed output, pending/verified/rejected state and review time.
- `events`: stage/date/source with pending/hold/verified/rejected state. Out-of-order, future and refinance property-search events are held.
- `alerts`: confirmed issue, issue time, first response, optional verified resolution and action note. `open -> acted -> resolved`; direct resolution also records a first response. Overdue means no response after 24 elapsed hours.
- `suggestions`: a snapshot of outstanding confirmed evidence, editable text, method, pending draft, approved/rejected disposition and review note. A resolved source alert invalidates approval of the old draft.
- `audit`: timestamp, actor, action, entity, JSON payload, previous hash and current SHA-256 hash. Database triggers reject ordinary update/delete operations.
- `feed_errors`: visible history of unsupported, malformed or unmatched input. It is a failure history, not a current incident-resolution workflow.

A verified new stage resolves the prior stage-wait alert with an audit record. Document issues stay separate. A feed event with stage `closed` cannot close a file. The dedicated human closing action requires a file already at closing, no pending documents and no outstanding alerts. It records Trevon's independent verification note. It does not replace lender approval or other closing requirements.

## ML priority model

The local scikit-learn pipeline combines `StandardScaler` and logistic regression. Six operational inputs drive it: current-stage age, time to target close, missing verified document types, external waiting, unresolved conditions and prior follow-ups. The model never receives income, credit score, loan terms or protected characteristics.

The synthetic generator samples 4,000 independent feature rows. It creates a Bernoulli outcome from an explicit logistic formula in `app/model.py`. The outcome means an unresolved follow-up at the next synthetic checkpoint. It is a simulated learning target, not an empirically observed delay label. Seed 4373 controls generation. A stratified split with seed 42 reserves 1,000 rows for final testing and fits preprocessing on the other 3,000. A threshold of 0.5 is fixed before evaluation. The baseline flags stage age at or above 72 hours and uses the same test rows.

Priority equals predicted synthetic-target probability multiplied by 100. The UI names the inputs contributing most to the fitted log-odds score. Contributions describe the fitted model, not causal bottlenecks. The favorable holdout result partly reflects the match between logistic generator and logistic estimator, so it cannot establish real-world predictive validity. A future company-approved evaluation should split by file/time and test new periods, document formats and loan groups.

## Document algorithm

The checks use anchored fields in extracted text. Folder intake supports UTF-8 TXT with exactly one matching synthetic Loan-ID. Authenticated browser uploads also extract text locally from text-based PDFs and DOCX. Uploads bind to the loan explicitly selected by Trevon; any embedded Loan-ID must agree. No model infers a borrower identity. One document-type field and valid ISO pay-period dates feed per-file recency and coverage rules. Missing/invalid dates, future dates, stale periods, short coverage and selected embedded-instruction phrases create review findings. Coverage is measured for the individual document, and the wording asks the reviewer to inspect the full set. Requirements are configured per file. This is not OCR, document authenticity verification, complete prompt-injection detection or a determination of borrower eligibility.

## Draft generation

The offline method uses a cautious, evidence-bound template. The optional adapter calls `http://127.0.0.1:11434/api/generate` and sends only confirmed alert summaries. It disables proxy use for that request and provides no cloud fallback. The Ollama service must independently run with cloud features disabled. Generated text remains unverified. The application has no email-send endpoint or email credentials.

## Access, operations and limitations

Login uses a PBKDF2 comparison, random session token, HttpOnly/SameSite cookie, one-hour expiry and a request CSRF token. Invalid logins are rate limited per local address. Static UI requests are public, while state and action API routes require authentication. Sessions remain in memory and end on restart. The server binds only to 127.0.0.1 and uses HTTP for local demonstration. SQLite stores plaintext synthetic records. Encryption, production TLS, SSO, durable service management, database migrations and automatic backups remain outside scope.

The reviewer needs to inspect failed feeds, pending work, overdue items and audit status. Missing inputs do not become approvals. Unsupported files stay in failure history. A local model failure returns an error and keeps the action pending. No retry loop runs indefinitely. The watcher tries again on its next scheduled scan; source hashes make successful inputs idempotent. On a service failure, stop work, preserve the database and feeds, use a manual record and reconcile before restarting.

## Changes from the proposal

SQLite replaces PostgreSQL for a portable single-user prototype. Two local folders replace unapproved live connectors. Structured text checks replace proposed OCR. A local logistic model provides a measurable operational score. Generative drafting is opt-in; offline templates remain explicitly labeled. These are scoped implementation choices, not evidence that the planned live integrations or OCR were completed.

## Upload prediction boundary

`app/uploads.py` limits raw files to 2 MB, extracted text to 200,000 characters, and PDFs to 20 pages. It rejects encrypted/image-only PDFs, unsupported file types, oversized DOCX expansion, conflicting Loan-IDs and uploads to closed files. Raw uploaded bytes are not saved as executable files or trusted paths. The database retains extracted text, a content hash, filename, extraction method and the explicit selected-loan association.

The upload endpoint returns a current confirmed score and a conditional score. It uses the same trained model as Pipeline overview, with the same loan inputs. Only a clean recognized required document type can reduce the missing-type count in the conditional preview. It never reduces unresolved lender conditions or invents a stage event. The pending upload does not change the confirmed score. Verification then makes a clean required document part of the verified set; rejection excludes it. Existing verified documents prevent a duplicate type from clearing a second missing type.
