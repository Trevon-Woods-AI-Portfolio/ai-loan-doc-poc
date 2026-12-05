# LoanFlow: Mortgage Workflow POC

**Author and sole business reviewer: Trevon Woods. Synthetic classroom demonstration only.**

This implementation follows my midterm proposal: make stage waiting visible, check incoming documents, rank follow-ups, and keep decisions and communications under my control. There is no manager or second reviewer. After 24 elapsed hours without action, an alert becomes overdue for me. Pending work stays paused until I review it.

## Start on macOS, Linux or Windows

Requires Python 3.11 or newer. Tested here with Python 3.12.16. No paid service or API key is required for the core demonstration.

```bash
cd mortgage_poc
python3 -m venv < venv name >
source < venv name >/bin/activate
python -m pip install -r requirements.txt
python -m app.server
```

On Windows use `python` instead of `python3`, and `.venv\Scripts\activate` instead of `source .venv/bin/activate`.

Open **http://127.0.0.1:8765**. Sign in as Trevon using the demonstration password **`TrevonDemo!2026`**. The first start creates synthetic records if the database is empty. The page is local to the computer running the server.

To choose a different password before launch:

```bash
export MORTGAGE_PASSWORD='choose-a-different-local-password'
python -m app.server
```

PowerShell equivalent: `$env:MORTGAGE_PASSWORD='choose-a-different-local-password'`. The default is for a synthetic demonstration, never for real borrower use. The server binds only to loopback, uses an expiring session cookie and CSRF tokens, and does not provide TLS or production identity management.

## Upload a document and see the prediction

Click **Upload document**, or open **Review queue** and use its upload form.

1. Select **DEMO-001**.
2. Choose `samples/uploads/DEMO-001_current_pay_stub.pdf` (TXT and DOCX examples are also included).
3. Click **Analyze document**. The result shows the extracted text/date checks, current confirmed ML priority, and a provisional score assuming you verify this finding.
4. Compare the inputs and source text. Click **Verify findings** only after checking them. The confirmed pipeline score then recalculates.
5. Upload the outdated example to compare it. An outdated or unrecognized document does not clear a missing type, so its provisional score may stay unchanged.

Browser uploads accept TXT, text-based PDF and DOCX, up to 2 MB. PDFs are limited to 20 pages. Scanned/image-only files require OCR and return an explanatory error. The checks still use the documented field layout; arbitrary layouts with missing labels stay for manual review. If the document contains a Loan-ID, it must match the loan you select. If there is no embedded ID, the selected loan is an explicit association made by you. No model guesses the borrower identity.

The **ML prediction is operational follow-up priority**, based on six loan-level inputs. Document type and date checks are programmed rules. Uploading a document does not predict eligibility, authenticate the document, or approve a loan. A clean recognized required type can provisionally reduce the missing-type input. All other inputs come from the selected loan. The verified file remains unchanged until you review it.

Examples use dates relative to when they were created. Regenerate current TXT examples later with `python tools/create_upload_samples.py`. With the optional development dependencies installed, use `python tools/create_upload_samples.py --all-formats` for PDF and DOCX too. Use made-up documents only.

If updating an existing installation, stop the old server, copy the updated code and static files, run `python -m pip install -r requirements.txt`, and restart `python -m app.server`. Keep your existing database. The upload feature adds no new database columns and does not reset prior evidence. Refresh the browser after restarting.

## Demonstrate the workflow

1. Open **Pipeline overview**. Inspect stage age and local ML priority scores. The score estimates a synthetic operational follow-up target, not loan eligibility.
2. Open **Review queue**. Compare `old-pay-stub.txt` with its findings. Verify the finding only after reading its source. Verification creates a confirmed document issue, not an approved loan.
3. Review the CRM event for DEMO-002. Confirm it to record the stage change. The out-of-order DEMO-004 event stays held until rejected and replaced by a corrected event.
4. Use **Prepare draft** for a confirmed alert. The offline template draft stays pending. Edit it, check the evidence and choose **Approve for manual use** or **Reject draft**. Approval does not send anything.
5. Record an action on an alert. Record a resolution separately after verifying the outcome. The historical synthetic DEMO-001 alert demonstrates the overdue state.
6. Open **Audit and evidence** and export the JSON evidence. Confirm the hash-chain status and recorded actions.

The UI can refresh every five seconds. It avoids refreshing while a text input is active. The local feed watcher also polls every five seconds. If a watcher fails, the server prints a failure and leaves work pending.

## Two monitored feeds

The assignment's artist/social-media platform examples are adapted to the mortgage workflow. This POC monitors **two local synthetic intake folders**, not two live online platforms:

- `feeds/crm/*.json`: stage events from a demonstration CRM export.
- `feeds/documents/*.txt`: UTF-8 text representing approved document intake.

New inputs are detected by the watcher or **Check intake feeds**. Content hashes prevent duplicate processing within each feed. Unsupported formats and unmatched IDs appear in feed failure history. There is no live CRM, lender, email, appraisal, title or borrower-portal connection.

Example CRM event:

```json
{"loan_id":"DEMO-002","stage":"disclosures","occurred_at":"2026-12-04T17:00:00+00:00"}
```

Use a timezone-aware timestamp after the current confirmed stage start and no later than the current time. Edit the example date for the day you demonstrate it. Each changed content hash represents a new event, which still requires review.

Example document:

```text
Loan-ID: DEMO-001
Document-Type: pay_stub
Period-Start: 2026-05-01
Period-End: 2026-05-30
Synthetic: true
```

This deliberately old example demonstrates a stale pay period. A document needs exactly one `Loan-ID`. The demo checks anchored fields, period recency, coverage and embedded instructions. Scanned PDFs and OCR are **outside the implemented scope**. Convert a synthetic scan manually to the documented text format for testing; never imply this measures OCR accuracy. The per-file checklist is demonstration configuration, not a universal lending requirement.

## Optional local generative AI

The core AI feature is a locally trained scikit-learn logistic regression model. Offline response templates are labeled as templates. They are not represented as generative AI output.

An optional Ollama adapter can generate a pending response draft on the same computer. Install Ollama separately from its official site, review the selected model's license and memory requirements, and download a local model. These steps need internet access during installation/model download.

Start the **Ollama service** in local-only mode (quit any existing Ollama service first):

```bash
OLLAMA_NO_CLOUD=1 OLLAMA_HOST=127.0.0.1:11434 ollama serve
```

In another terminal download the selected local model, then start LoanFlow:

```bash
ollama pull llama3.2:3b
export MORTGAGE_ENABLE_OLLAMA=1
export MORTGAGE_OLLAMA_MODEL='llama3.2:3b'
python -m app.server
```

For the macOS menu-bar app, configure the service environment as described in the official FAQ before restarting it. The no-cloud setting belongs to the Ollama service, not just the LoanFlow terminal. Restricting LoanFlow to a localhost URL alone does not establish the Ollama service's network policy. Do not use cloud models. Use **Use local AI** in a file detail panel. If the service fails or times out, the application leaves the draft unapproved and reports the failure. Use the labeled template fallback when needed. Actual model output quality and latency were not evaluated in the delivered test results.

Technical references: [Ollama generation API](https://docs.ollama.com/api/generate) and [local-only configuration](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features).

## Reproduce evaluation

```bash
python -m unittest discover -s tests -v
python tools/evaluate.py
```

The second command writes structured results, test logs and 24 document cases to `artifacts/`. The training split is 3,000 synthetic records and the holdout is 1,000. Scaling is fitted only on training data. The stage-age baseline uses the same holdout. The 20 dashboard files are separate seed fixtures, not the 4,000 ML records.

Optional browser acceptance checks require a running fresh demo on port 8765:

```bash
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
python tools/ui_smoke.py
```

The browser script modifies only the synthetic demo database. Use a fresh database if repeating it. If using a locally installed Chromium, set `CHROMIUM_PATH` to its executable. Browser checks are automated verification, not a claim that I completed user acceptance testing.

## Fresh demonstration without deleting prior evidence

Stop the server with Ctrl+C. Start an independent database and feed directory:

```bash
python -m app.server --db data/demo-second.sqlite3 --feeds feeds-second
```

An existing database is preserved, never silently reset. To back up a stopped demonstration, copy its database and feed directories to a controlled local location. This is a manual backup procedure; automated backup and restore administration are not implemented.

## Files

| Location | Purpose |
|---|---|
| `app/engine.py` | SQLite records, human gates, alerts, drafts and audit chain |
| `app/model.py` | Synthetic generator, train-only preprocessing and ML priority model |
| `app/intake.py` | Two-folder polling and visible feed failure history |
| `app/uploads.py` | Authenticated file upload, local text extraction and provisional ML score |
| `app/generative.py` | Optional localhost Ollama adapter |
| `app/server.py` | Loopback HTTP server, login, sessions, CSRF protection and API |
| `app/demo.py` | Synthetic open/closed files and adversarial intake fixtures |
| `static/` | Responsive dashboard, review queue, drafts and audit UI |
| `tests/` | Behavioral and HTTP tests |
| `tools/` | Reproducible evaluation and optional browser checks |
| `artifacts/` | Measured synthetic evaluation outputs |
| `docs/` | Architecture, implementation differences, ethics review and demo guide |

## Private GitHub submission

The delivered archive is ready for a private repository. No authenticated GitHub account was available during preparation, so a remote repository has **not** been created or uploaded. Do this from your own authenticated computer:

```bash
git init -b main
git add .
git commit -m "Implement mortgage workflow proof of concept"
gh auth login
gh repo create mortgage-workflow-poc --private --source=. --remote=origin --push
```

If Git requests an identity, configure your own name and GitHub email first. Confirm the repository is private before inviting an instructor. The `.gitignore` excludes runtime databases, sessions, local environments, credentials and Python caches. Never commit real borrower data, even to a private repository.

## Boundaries

- Trevon alone reviews findings, selects actions and approves manual-use drafts. No second reviewer, automatic external messages, automated underwriting, terms changes or automatic disbursement.
- One synthetic historical alert is intentionally older than 24 hours. New alert response clocks start when the alert is issued, not retroactively at the stage threshold.
- The 15-day application-to-closing target is a business goal. Seeded durations and synthetic ML scores cannot prove it.
- SQLite replaces proposed PostgreSQL for this portable single-user POC. OCR and direct CRM integrations remain future work.
- No claim of regulatory certification, real-world fairness, production security or actual ROI. Synthetic-ID checks do not detect or redact every form of PII. Use synthetic records only.
- The hash chain and SQLite triggers detect ordinary application-level tampering. Database/file administrators can still alter or replace the file.

## AI assistance disclosure

ChatGPT assisted with implementation, documentation, synthetic scenario generation, automated evaluation and presentation drafting. Trevon remains responsible for inspecting the code and results, running the system on his computer, validating the mortgage workflow and approving the final submission. No real borrower files were used. Automated checks are distinguished from Trevon's future user acceptance work.
