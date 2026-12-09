# AgentStorm

A personal AI intelligence agent that collects, deduplicates, ranks, researches, and emails you daily AI releases, open-source tools, models, and research papers tailored to your interests and active projects.

> Looking for the full internal build specification & milestone log? See [READMEforME.md](READMEforME.md).  
> Looking for future multi-user / hosted plans? See [FutureImprovements.txt](FutureImprovements.txt) and the [Roadmap](#roadmap--future-improvements) below.

---

## How AgentStorm Works

AgentStorm runs a 5-stage pipeline designed to maximize signal-to-noise ratio while keeping daily LLM costs predictable:

1. **Collect ([`app/collectors/`](app/collectors/))** — Runs concurrent async collectors across **GitHub**, **Hugging Face** (models, datasets, spaces), **Hacker News**, **arXiv**, and official AI lab **RSS** feeds ([`app/config/sources.yaml`](app/config/sources.yaml)).
2. **Normalize, Deduplicate & Track Velocity ([`app/processing/`](app/processing/))** — Merges cross-source duplicates by canonical key/URL, classifies items into categories and development types (`new_release`, `major_update`, etc.), and tracks metric deltas in PostgreSQL (`item_snapshots`).
3. **Deterministic Ranking ([`app/intelligence/ranking.py`](app/intelligence/ranking.py))** — Scores candidates `0–100` using [`app/config/scoring.yaml`](app/config/scoring.yaml), source credibility weights, recency/staleness decay, excluded-topic filters, and your active profile before any LLM call runs.
4. **Enrich, Research, Personalize & Quality Gate ([`app/intelligence/`](app/intelligence/))** — Fetches primary-source evidence (GitHub READMEs, Hugging Face model cards, arXiv abstracts) for shortlisted candidates, runs structured Gemini calls via [`app/prompts/`](app/prompts/), enforces grounded citations/URLs, and logs token + USD cost (`llm_usage`).
5. **Email Delivery & Idempotency ([`app/notifications/`](app/notifications/))** — Renders responsive HTML + plain-text emails from Jinja2 templates, sends via **Resend**, updates delivery state (`GENERATED -> SENDING -> SENT / FAILED`), and prevents duplicate emails for the same local date.

---

## Prerequisites

- **Python 3.12+**
- **Supabase PostgreSQL** (or any PostgreSQL database; direct `DATABASE_URL` via `asyncpg`)
- **Google Gemini API Key** (`LLM_API_KEY` — default model: `gemini-3.5-flash-lite`)
- **Resend API Key** (`RESEND_API_KEY` + verified sender `EMAIL_FROM`, e.g. `AgentStorm <onboarding@resend.dev>` for testing or your verified domain)
- **GitHub Personal Access Token** (`GITHUB_TOKEN` locally / `GH_API_TOKEN` in GitHub Actions) — recommended for 5,000 req/hr API rate limits
- **Optional:** `HUGGINGFACE_TOKEN` if you want authenticated Hugging Face API requests

---

## Quick Start (Build & Run Locally)

### 1. Fork & Clone
```bash
git clone https://github.com/<your-username>/AgentStorm.git
cd AgentStorm
```

### 2. Install Dependencies
```bash
python -m venv .venv

# Windows PowerShell
.venv\Scripts\Activate.ps1

# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```
For local linting/testing tools (`pytest`, `pytest-asyncio`, `ruff`):
```bash
pip install -e ".[dev]"
```

### 3. Configure Environment Variables
Copy [`.env.example`](.env.example) to `.env` and fill in your credentials:
```bash
cp .env.example .env
```
Key variables (defined in [`app/config/settings.py`](app/config/settings.py)):
- `DATABASE_URL`: Supabase **Pooler** URI with `?sslmode=require` (recommended for IPv4 networks and GitHub Actions). If your database password contains `@`, URL-encode it as `%40`. (`Settings.effective_statement_cache_size()` automatically sets `statement_cache_size=0` for pooler hosts / port `6543`.)
- `GITHUB_TOKEN`: GitHub token for collector API queries and README enrichment.
- `LLM_PROVIDER`: `gemini` (default).
- `LLM_MODEL`: `gemini-3.5-flash-lite` (default).
- `LLM_API_KEY`: Your Gemini API key.
- `RESEND_API_KEY`: Your Resend API key.
- `EMAIL_FROM`: Sender address (defaults in `.env.example` to `AgentStorm <onboarding@resend.dev>`).
- `USER_EMAIL`: Your recipient email address.
- `APP_TIMEZONE`: IANA timezone such as `Asia/Kolkata`, `America/New_York`, or `UTC`.

> Note: On Resend's sandbox sender (`onboarding@resend.dev`), Resend only delivers to the email address registered on your Resend account. Verify a custom sending domain in Resend before emailing other recipients.

### 4. Initialize Database & Seed Your Profile
Verify connectivity, apply SQL migrations ([`app/database/migrations/001_initial_schema.sql`](app/database/migrations/001_initial_schema.sql)), and seed your `user_profile` row in PostgreSQL:
```bash
python -m app.main --check
python -m app.main --migrate
python -m scripts.seed_profile
```

### 5. Verify Email & Run the Pipeline
Test Resend delivery directly:
```bash
python -m scripts.test_email
```
Run individual stages or the full pipeline via [`app/main.py`](app/main.py):
```bash
python -m app.main --config-only                     # Validate .env + YAML configs offline
python -m app.main --collect --since-hours 24        # Collect from enabled sources + save snapshots
python -m app.main --rank --top 20                   # Score & print top ranked candidates
python -m app.main --briefing --top 10               # Run AI intelligence & print Markdown (no email)
python -m app.main --run-daily                       # Full pipeline: migrate, collect, briefing, email
python -m app.main --briefing --send-email --force-resend  # Bypass same-day duplicate email guard
```
*(Running `python -m app.main` with no flags executes `--run-daily`.)*

---

## How to Personalize AgentStorm for Yourself

Everything needed to tailor topics, source weights, data sources, LLM prompts, and email layout is cleanly separated into configuration, prompt, and collector files:

| What You Want to Change | Where to Edit | Extra Step Required? |
|---|---|---|
| Interests, active projects, categories, exclusions | [`app/config/interests.yaml`](app/config/interests.yaml) | **Yes** — run `python -m scripts.seed_profile` to update `user_profile` in DB |
| Scoring dimension weights & priority cutoffs | [`app/config/scoring.yaml`](app/config/scoring.yaml) | No (`weights` must sum to `1.0`) |
| Per-source credibility base weights | `_SOURCE_CREDIBILITY_BASE` in [`app/intelligence/ranking.py`](app/intelligence/ranking.py) | No |
| Enable/disable sources, topics, min stars, RSS feeds | [`app/config/sources.yaml`](app/config/sources.yaml) | No |
| Add a brand-new data source collector | [`app/collectors/`](app/collectors/base.py) + [`runner.py`](app/collectors/runner.py) + [`loader.py`](app/config/loader.py) | Register in `SourcesConfig`, `build_collectors()`, and `_SOURCE_CREDIBILITY_BASE` |
| AI research, personalization, briefing & QA prompts | [`app/prompts/`](app/prompts/) (`*.md`) | No |
| Daily item counts, cost cap, model choice | `.env` / GitHub Secrets (`MAX_DAILY_ITEMS`, `MAX_RESEARCH_ITEMS`, `MAX_DAILY_COST_USD`, `LLM_MODEL`) | No |
| Email HTML & plain-text design | [`app/notifications/templates/`](app/notifications/templates/) (`daily.html`, `daily.txt`) | No |
| Daily send schedule & timezone | [`APP_TIMEZONE`](.env.example) + `cron` in [`.github/workflows/daily_briefing.yml`](.github/workflows/daily_briefing.yml) | Commit & push workflow changes |

### 1. Personal Interests, Projects & Exclusions
Edit [`app/config/interests.yaml`](app/config/interests.yaml) (for local-only overrides ignored by git, copy it to `app/config/interests.local.yaml` or set `INTERESTS_CONFIG_PATH`; note that GitHub Actions will read `app/config/interests.yaml` or the `user_profile` already stored in Supabase):

- **`interests`**: Technical topics scored by matching titles, descriptions, tags, and categories (see `_SYNONYM_HINTS` in [`app/intelligence/ranking.py`](app/intelligence/ranking.py) if you want custom synonym expansions).
- **`preferred_categories`**: Subset of `model`, `agent_framework`, `developer_tool`, `infrastructure`, `open_source`, `research`.
- **`preferred_depth`**: Target explanation depth (default: `technical`).
- **`excluded_topics`**: Any matching item gets personal relevance `0.0` and is downgraded to `ignore`.
- **`projects`**: List your active projects (`name`, optional `description`, `technologies`). Both the deterministic ranker and LLM personalization prompt prioritize items useful to these projects.

> **Important:** [`_load_effective_profile()`](app/main.py) reads `user_profile` from PostgreSQL first, falling back to YAML only when the database table is empty. Whenever you edit your interests, projects, `USER_EMAIL`, or `APP_TIMEZONE`, re-run:
> ```bash
> python -m scripts.seed_profile
> ```

### 2. Changing Scoring & Source Weights
1. **Ranking Dimension Weights ([`app/config/scoring.yaml`](app/config/scoring.yaml)):**
   ```yaml
   weights:
     personal_relevance: 0.25
     technical_usefulness: 0.25
     community_traction: 0.20
     source_credibility: 0.15
     novelty_recency: 0.15

   thresholds:
     high_priority: 80
     worth_including: 65
     research_selectively: 50
   ```
   All 5 `weights` must sum to `1.0`, and thresholds must obey `high_priority > worth_including > research_selectively >= 0` (validated at startup by Pydantic).
2. **Per-Source Credibility Weights ([`app/intelligence/ranking.py`](app/intelligence/ranking.py)):**
   Adjust `_SOURCE_CREDIBILITY_BASE` to boost or dampen specific platforms:
   ```python
   _SOURCE_CREDIBILITY_BASE: dict[str, float] = {
       "rss": 88.0,
       "huggingface": 76.0,
       "arxiv": 74.0,
       "github": 74.0,
       "hackernews": 66.0,
   }
   ```

### 3. Tuning Sources or Adding New Sources
Edit [`app/config/sources.yaml`](app/config/sources.yaml) to customize what each collector pulls:
- **`github`**: Change `topics`, `min_stars`, `per_page`, `max_pages`, or release enrichment limits.
- **`huggingface`**: Adjust `models_limit`, `datasets_limit`, `spaces_limit`, or toggle `include_datasets` / `include_spaces`.
- **`hackernews`**: Customize `story_feeds`, `min_score`, and the keyword filter list (`keywords`).
- **`arxiv`**: Change `categories` (e.g., `cs.AI`, `cs.LG`, `cs.CL`, `cs.MA`, `cs.CV`), `max_results`, and `request_delay_seconds`.
- **`rss`**: Add, disable, or edit official RSS/Atom feeds directly in YAML (`name`, `organization`, `url`, `enabled`)—no Python code needed.

To add an entirely new **custom source collector**:
1. Subclass `BaseCollector` ([`app/collectors/base.py`](app/collectors/base.py)) and return normalized `CollectedItem` records.
2. Add its config schema to `SourcesConfig` in [`app/config/loader.py`](app/config/loader.py) and its block to [`app/config/sources.yaml`](app/config/sources.yaml).
3. Wire it inside `build_collectors()` in [`app/collectors/runner.py`](app/collectors/runner.py).
4. Add its base credibility score to `_SOURCE_CREDIBILITY_BASE` in [`app/intelligence/ranking.py`](app/intelligence/ranking.py) (and optional full-text enrichment in [`app/intelligence/enrichment.py`](app/intelligence/enrichment.py)).

### 4. Customizing AI Prompts & LLM Provider
- **Prompts (`app/prompts/`):**
  - [`research.md`](app/prompts/research.md): Controls how evidence is extracted and maturity (`experimental`, `early`, `established`) is judged.
  - [`personalization.md`](app/prompts/personalization.md): Controls how candidates are evaluated against your `interests` and `projects`, and how `explore`, `experiment`, `adopt`, or `ignore` recommendations are assigned.
  - [`briefing.md`](app/prompts/briefing.md): Controls briefing tone, length, and formatting.
  - [`quality_review.md`](app/prompts/quality_review.md): Controls the grounding and no-hallucination review gate.
- **LLM Budget & Limits:** Tune `LLM_MODEL`, `MAX_DAILY_ITEMS`, `MAX_RESEARCH_ITEMS`, `MAX_DAILY_COST_USD`, and `LLM_THINKING_BUDGET` in `.env` or GitHub Secrets.
- **Swap/Add an LLM Backend:** Implement `BaseLLMProvider` ([`app/providers/base.py`](app/providers/base.py)) and register it in `create_llm_provider()` ([`app/main.py`](app/main.py)).

### 5. Email Templates & Schedule
- Customize HTML and plain-text layouts in [`app/notifications/templates/daily.html`](app/notifications/templates/daily.html) and [`app/notifications/templates/daily.txt`](app/notifications/templates/daily.txt).
- Adjust the delivery schedule in [`.github/workflows/daily_briefing.yml`](.github/workflows/daily_briefing.yml) (`cron` runs in **UTC** — default `"30 2 * * *"` is **08:00 AM IST**).

---

## Deploy on GitHub Actions

1. Push your fork to GitHub (ensuring `.github/workflows/daily_briefing.yml` is on `main`).
2. Go to **Settings → Secrets and variables → Actions → New repository secret** and add:
   - `DATABASE_URL` *(Supabase Pooler URI, IPv4-compatible, ending with `?sslmode=require`)*
   - `GH_API_TOKEN` *(your GitHub PAT; GitHub reserves secret names starting with `GITHUB_`)*
   - `LLM_API_KEY` *(Gemini API key)*
   - `LLM_MODEL` *(optional; defaults to `gemini-3.5-flash-lite`)*
   - `RESEND_API_KEY` *(Resend API key)*
   - `EMAIL_FROM` *(verified sender, e.g. `AgentStorm <onboarding@resend.dev>`)*
   - `USER_EMAIL` *(your destination email)*
3. Ensure **Actions** are enabled under **Settings → Actions → General**.
4. Go to **Actions → AgentStorm Daily Intelligence → Run workflow**:
   - Run once with **`dry_run: true`** to verify collection, database migration, and AI briefing output in logs without sending email.
   - Run with **`dry_run: false`** (or wait for the scheduled cron) for live email delivery.

---

## Testing & Linting

```bash
ruff check .
pytest -v
```
*(Integration tests in [`tests/integration/`](tests/integration/) connect to live services when configured in `.env`.)*

---

## Roadmap & Future Improvements

Planned next steps tracked in [FutureImprovements.txt](FutureImprovements.txt) and [READMEforME.md](READMEforME.md):

- **Evaluation & Refinement (Milestone 6):** Track open/click feedback signals, measure duplicate-prevention and grounding accuracy over multi-week runs, and tune ranking weights and source thresholds systematically.
- **Public Forkable Self-Hosting (Ready Today):** Clear configuration & prompt separation so developers can fork the repo, bring their own API keys, customize source weights/interests/prompts, and deploy on GitHub Actions or any Python host.
- **Generalized Hosted Agent + Web Subscription:** Launch a shared, general-purpose AI briefing agent backed by a simple webpage where visitors can subscribe for general daily AI updates without running their own infrastructure—while pointing power users back to this repository when they want full personal customization.
