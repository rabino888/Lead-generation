# Lead Generation Agent

B2B **lead intelligence pipeline** for operators: gather and review the client
campaign pack first, then turn that pack into contactable decision-maker lists,
with clear cost tracking per list.

**Stage 0 — Client Data-Gathering / Intake** is the first stage. No sourcing,
scraping, or enrichment runs until the campaign pack is complete and reviewed.
The pack lives in gitignored `data/clients/<client_slug>/` and a private Drive
folder: `icp.md` + `icp.json`, `offer.md`, `proofs.md`, `lead_magnets.md`, and
`campaign_brief.md`. Details: [docs/lead-gen-workflow.en.md](docs/lead-gen-workflow.en.md)
and [docs/lead-gen-workflow.md](docs/lead-gen-workflow.md).

**Save time & money per lead with any LLM.** After Stage 0, step order lives in
code (`seed_scrape → enrich → score → dedupe → export`). Those harness step
names stay unchanged. The model only fills JSON for the current step. A hard
tool-call cap kills the session before a local or cloud model can loop and burn
credits.

**What it does:** Stage 0 client campaign pack → curated company seeds →
deterministic ICP match → Apollo email + LinkedIn reveal → website/LinkedIn
enrichment → keyword scoring → Sheets/CSV delivery.

**What it is not:** outreach copy, email sequences, or CRM sync. It gathers pitch
intelligence (roles, hiring signals, site content, LinkedIn activity).

All client/geo/industry specifics live in **local** `data/` (gitignored) — never in
shared code defaults.

## Concepts

| Concept | Meaning |
|---------|---------|
| **Stage 0 / Intake** | Client Data-Gathering. Builds and reviews the campaign pack before any seed, scrape, or enrich run |
| **Client** | The company you work for. Public docs use a generic `<client_slug>`; live names stay in local `data/` |
| **ICP** | Reusable targeting rules (titles, geo, size, industries). One ICP can power many campaigns |
| **Campaign / generated list** | One funnel run after Stage 0: seeds → stages → delivered leads + cost |

Canonical disk layout (see [DATA-LAYOUT.md](DATA-LAYOUT.md)):

```
data/clients/<client_slug>/
  icp.md / offer.md / proofs.md / lead_magnets.md / campaign_brief.md   # Stage 0 pack
  icps/{icp_id}/          # library ICP (`icp.json`)
  campaigns/{campaign_id}/  # list run (campaign.json → icp_id)
```

`data/campaigns/{id}/` remains a junction for older scripts.

## Operator surfaces

| URL | Purpose |
|-----|---------|
| `/dashboard` | Cost ledger — clients, executed lists, spend |
| `/dashboard#/client/{id}` | Client page — generated lists + **Existing ICPs** (from `icps/`) |
| `/builder?new=1` | Create client / ICP / campaign |
| `/builder?campaign={id}` | Edit ICP, seeds, enrichment modules |

Serve both locally:

```powershell
python scripts/serve_cost_dashboard.py --rebuild
```

Open **http://127.0.0.1:8765/dashboard**.

## Quick start

Save time & money per lead with any LLM. Offline demo first — no API keys.

### 1. Install

```bash
python -m venv .venv
# Windows: .venv\Scripts\Activate.ps1
source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-dev.txt
cp .env.example .env   # fill keys only when you leave demo mode
```

### 2. Run the harness (minutes)

```bash
python scripts/run_harness.py --demo
```

That walks the execution harness `seed_scrape → enrich → score → dedupe → export`
on fictional companies, writes `summary.json`, `lead_records.jsonl` (validated
against `schemas/lead_record.schema.json`), a 5-tab workbook, and never asks the
model what to do next. Live campaigns still require a reviewed Stage 0 pack
before those steps run.

```bash
python scripts/export_lead_records.py --demo --output-dir /tmp/lead-export
```

Pick a provider when you want the LLM to fill step JSON:

```bash
# Cloud
LLM_PROVIDER=openai    # also: anthropic, xai, gemini
# Local OpenAI-compatible
LLM_PROVIDER=ollama    # also: vllm, lmstudio

python scripts/run_harness.py --demo --provider openai --use-llm --max-tool-calls 20
```

Missing credentials fail immediately with the env var to set. They do not retry
in a loop.

### 3. Dashboard

```bash
python scripts/serve_cost_dashboard.py --rebuild
```

Open **http://127.0.0.1:8765/dashboard**. The harness panel sets provider, max
tool calls, optional spend cap, and shows live step, calls used, and stop reason.
After a finished or stopped run writes CSV artifacts, **Download CSV** fetches
`GET /dashboard/api/harness/{run_id}/leads.csv` (optional `tab` for the other
standard sheet tabs).

### 4. Stage 0 — Client Data-Gathering / Intake

Complete and review the campaign pack **before** creating seeds or running any
stage CLI. Store it locally under gitignored `data/clients/<client_slug>/` and
keep a private Drive copy. Do not commit these files.

1. **ICP** (`icp.md` + `icp.json`): verticals, geographies, company size/revenue,
   primary and secondary buyer personas/titles, exclusions, buying triggers.
2. **Core Offer** (`offer.md`): value proposition, pillars, differentiators,
   pricing/terms constraints, persona-specific outbound angles.
3. **Proofs** (`proofs.md`): verified case studies with exact metrics, approved
   testimonials, certifications, partner/capacity stats, public review ratings.
   No fabricated claims.
4. **Lead Magnets** (`lead_magnets.md`): verified existing free assets, kept
   separate from recommended low-friction outbound angles.
5. **Campaign brief** (`campaign_brief.md`): channels, language and tone, sender
   identity and legal/compliance details, CTA/calendar link, suppression/DNC
   lists, smoke-test and QA approval criteria.

### 5. Create a campaign (portal)

1. Open `/builder?new=1` (or **Build new campaign** on the ledger).
2. Choose **existing or new client**.
3. Choose **new ICP** or **use existing ICP** (library under that client).
4. Name the campaign/list with a generic vertical label (e.g. `B2B services US 1-50`).
5. Optional brief — local heuristics prefill ICP fields (no paid LLM for ICP).
6. Draft a full-depth `icp.json` in Cursor / Claude Code against the campaign
   folder (skill: `icp-draft`, SOP: [SOP-ICP-PLANNING.md](SOP-ICP-PLANNING.md)).
7. **Reload ICP from disk** → configure enrichment modules → save plan.

### 6. Run the deterministic funnel

Run these steps only after Stage 0 is complete and reviewed. The harness still
executes `seed_scrape → enrich → score → dedupe → export`; the stage CLIs below
are the inspectable company-funnel form of that pipeline.

```powershell
python scripts/run_seed_source.py --campaign {campaign_id}
python scripts/match_campaign_icp.py --campaign {campaign_id}
python scripts/stage_dedupe.py --campaign {campaign_id}
python scripts/stage_apollo.py --campaign {campaign_id}
python scripts/stage_enrich.py --campaign {campaign_id}
python scripts/stage_score.py --campaign {campaign_id}
python scripts/stage_segment.py --campaign {campaign_id}
python scripts/stage_qa_flags.py --campaign {campaign_id}
```

Or orchestrate with `scripts/run_deterministic_campaign.py` / `POST /run` (curated seeds).

**Seed sources** (`--source`): `csv_ingest` (free), `linkedin_companies` (company search),
`google_search` (web SERP queries via Apify `apify/google-search-scraper`, one seed per
registrable domain, ~$0.14 per 150 seeds), `google_maps` (local businesses). Queries,
country and campaign-specific `exclude_domains` live in the campaign's `seed_sources.json`.

```powershell
# Add 150 Google seeds after an existing curated list
python scripts/run_seed_source.py --campaign {campaign_id} --source google_search --append
# Re-parse the saved SERP after editing exclude_domains (no SERP spend)
python scripts/run_seed_source.py --campaign {campaign_id} --source google_search --append --reuse-raw
```

**Audit sheet:** `python scripts/publish_audit_sheet.py --campaign {campaign_id}` publishes every
stage CSV (kept + rejected, with reject reasons) as one tab each in a Google Sheet in the client's
Drive folder; re-running refreshes the same file (`audit_sheet.json`).
`stage_apollo.py` reveals phones only when `enrichment_plan.json` has `modules.apollo_phone: true`.

After a run:

```powershell
python scripts/build_cost_dashboard.py
python scripts/serve_cost_dashboard.py
```

**Generated lists** on the ledger only show campaigns that have been executed
(stage CSVs and/or cost data). New ICPs appear under the client’s **Existing ICPs**.

### 7. Tests

```powershell
python -m pytest tests/ -q
```

### 8. Main API (optional)

```powershell
uvicorn main:app --reload
```

Same `/dashboard` and `/builder` routes are mounted. Production auth on `/run` is
not enabled yet — local or behind your own gateway only.

## Contactability

A lead is **contactable** only when Apollo returns:

1. Revealed **personal email**
2. Decision-maker **LinkedIn URL** (`linkedin_url`)

Missing LinkedIn → reject (unless `APOLLO_ALLOW_MISSING_DM_LINKEDIN=1` for legacy).

Company discovery is web/CSV seeded — **do not** use Apollo `mixed_companies/search`
for seeding (far more expensive than enrichment).

## Required API keys

| Service | Purpose |
|---------|---------|
| Apollo | People search, email reveal, org enrich |
| Firecrawl / Apify | Website crawl (Apify default) |
| Apify | LinkedIn company / person / posts |
| Any LLM (`LLM_PROVIDER`) | OpenAI, Claude, Grok, Gemini, or local Ollama/vLLM/LM Studio. Website stage still defaults to Gemini Flash → OpenAI mini when `LLM_PROVIDER` is unset |
| Google service account | Sheets + contact dedup tabs |

## Project layout

```
agent/
  dashboard/        # Ledger + builder UI (FastAPI routes + static)
  harness/          # Deterministic steps, schemas, tool-call cap
  integrations/     # Apollo, Firecrawl, Apify, LLM adapter, Sheets
  stages/           # Pipeline stages
  utils/            # ICP rules, client_store, cost dashboard, scoring
scripts/            # Stage CLIs, run_harness.py, serve/build dashboard
examples/           # Published campaign template + cost schema samples
data/               # Local only (gitignored) — clients / ICPs / campaigns
tests/
```

## Documentation

| File | Contents |
|------|----------|
| [DATA-LAYOUT.md](DATA-LAYOUT.md) | Client / ICP / campaign folders |
| [SOP-ICP-PLANNING.md](SOP-ICP-PLANNING.md) | Cursor-first ICP drafting |
| [PROJECT.md](PROJECT.md) | Architecture, endpoints, env vars |
| [REQUIREMENTS.md](REQUIREMENTS.md) | Functional requirements |
| [ROADMAP.md](ROADMAP.md) | Built vs planned |
| [SECURITY.md](SECURITY.md) | Secrets and reporting |
| [docs/lead-gen-workflow.md](docs/lead-gen-workflow.md) | Stage 0 intake, Lead Gen flow, architecture, and Google Sheets schema (Spanish) |
| [docs/lead-gen-workflow.en.md](docs/lead-gen-workflow.en.md) | Stage 0 intake, Lead Gen flow, architecture, and Google Sheets schema (English) |

[docs/lead-gen-workflow.md](docs/lead-gen-workflow.md) and [docs/lead-gen-workflow.en.md](docs/lead-gen-workflow.en.md) are tracked. Other files under `docs/` stay local and gitignored. The pipeline does not read them.

## Security

See [SECURITY.md](SECURITY.md). Never commit `.env`, credentials, or live client `data/`.

## License

MIT — see [LICENSE](LICENSE).
