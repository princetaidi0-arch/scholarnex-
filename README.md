# ScholarSync

ScholarSync is currently a source-first study library for the inventoried FUTMINNA Drive collection. It organizes source files by level and semester, links back to their original Drive locations, and labels local download verification status. File titles and folder names are not presented as generated lessons or question text.

## Run locally

Python 3.10 or later is required. Install the declared PDF extraction dependency, then run the integrated application:

```powershell
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python server.py
```

Open <http://127.0.0.1:4173/> for the source library or <http://127.0.0.1:4173/premium.html> for student services. The same-origin Python server provides the account and API functionality; `python -m http.server` is not sufficient for premium features.

The application uses SQLite at `data/scholarsync.sqlite3` by default. Keep `.env` and the database out of source control. Set `DATABASE_PATH` to use another location.

## Configuration

- `AI_API_KEY`: optional server-only OpenAI-compatible provider key. `AI_API_URL` and `AI_MODEL` select the provider endpoint and model. Until configured, the AI tutor reports that it is unavailable; it does not return simulated answers.
- `PAYSTACK_SECRET_KEY`: optional server-only key. Use a Paystack **test** secret (`sk_test_…`) during development. Checkout remains unavailable until configured. Never put a secret key in browser code or commit it.
- `AI_FREE_DAILY_LIMIT` / `AI_PREMIUM_DAILY_LIMIT`: server-enforced per-account daily quotas; defaults are 5 and 50.
- `SITE_URL`: public application origin used to construct Paystack's return URL. It defaults to `http://127.0.0.1:4173` for local work. Production must use HTTPS.

Create an administrator using the hidden password prompt:

```powershell
python server.py --create-admin
```

The command creates a new administrator or promotes the matching existing account and sets the password entered at the prompt. Keep administrator credentials private.

## Paystack setup

1. Configure the merchant account for Nigerian NGN payments and add a test secret key to the server environment.
2. Set `SITE_URL` to the origin users actually access, then restart the server.
3. Configure the Paystack webhook URL as `https://your-domain.example/api/paystack/webhook` in production (or the equivalent reachable test endpoint).
4. Paystack's `charge.success` webhook and the student return flow both verify the transaction with Paystack server-to-server. Only a verified ₦5,000 NGN payment owned by the initiating account activates a three-calendar-month membership.

There are no recurring charges. Renewal while active extends the existing expiry; an expired plan restarts from the next successful verification. Without merchant credentials, checkout and payment activation cannot be tested end to end.

### Moniepoint settlement destination

The settlement bank account belongs to the Paystack merchant integration, not to an individual ScholarSync payment request. A merchant account administrator must add and verify the Moniepoint MFB account and select it as the settlement destination in Paystack's official merchant dashboard, subject to Paystack's eligibility checks. The website has no bank-account credentials, does not initiate transfers, and cannot confirm the selected payout account. A successful transaction means Paystack confirmed collection; it is not proof that settlement reached Moniepoint.

ScholarSync records payment references, Paystack transaction identifiers, signed webhook events, and verified payment statuses. It does not currently ingest Paystack settlement statements, so settlement records and destination confirmation must be checked in Paystack's dashboard. No fallback bank is selected if Moniepoint is not accepted.

## Source-grounded AI

The course catalog and original source-library UI remain available at `/`. The backend RAG index is separate from the catalog: use the administrator dashboard to upload text-readable copies of sources marked verified, or index local files from the saved audit:

```powershell
python tools/index_verified_materials.py --audit "PATH_TO_download_audit.json"
```

The indexer only processes locally verified files. PDF, DOCX, PPTX, HTML, TXT, Markdown, and CSV text can be extracted; scanned/image-only files require OCR and are skipped as unreadable. The admin upload accepts those same supported formats. Do not index material unless you have permission to use it.

## Existing source inventory

The catalog records 144 folders, 52 course folders, and 567 files: 227 verified local copies, 7 failed downloads, 1 partial download, and 332 files without a verified local copy. “Past question” is determined from source-folder labels, not by inspecting every file's contents. Image OCR has not been run.

## Production notes

Use a supported WSGI/ASGI deployment or managed process supervisor appropriate to your hosting environment, bind only behind a trusted HTTPS reverse proxy, set `APP_ENV=production`, configure `SITE_URL` with HTTPS, and provide secrets through the host's secret manager. Back up the SQLite database and restrict filesystem access to it. This standard-library development server is not intended to be exposed directly to the public internet.

AI provider calls and live Paystack payment flows require credentials and were not simulated. The source library continues to work independently when those integrations are not configured.
