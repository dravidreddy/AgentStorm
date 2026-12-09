# AgentStorm
### Your Personal AI Technology Intelligence Agent

> Discover what matters. Understand what's changing. Stay ahead of the AI ecosystem.

**AgentStorm** is a personalized AI technology intelligence system that automatically discovers, evaluates, researches, and reports important developments across the AI and developer ecosystem.

It is designed for developers and AI engineers who want to stay updated with new AI models, open-source projects, frameworks, developer tools, research breakthroughs, and emerging technologies without spending hours manually following multiple sources.

AgentStorm collects information from multiple trusted sources, applies rule-based ranking and LLM-powered research, evaluates developments against the user's technical interests and active projects, and delivers a personalized daily intelligence briefing through email.

---

# 1. Project Vision

The objective of AgentStorm is not to generate another generic AI newsletter.

The objective is to build a **personal AI technology intelligence system** that identifies which developments deserve the user's attention.

The AI ecosystem produces an enormous amount of information every day. New models, frameworks, libraries, research papers, open-source repositories, developer tools, and product announcements appear across different platforms.

Manually monitoring these developments is inefficient.

AgentStorm addresses this problem through an automated intelligence pipeline.

### Core objectives

1. Automatically discover important developments in the AI and developer ecosystem.
2. Identify genuinely useful and emerging technologies rather than relying exclusively on popularity.
3. Research shortlisted developments using LLMs.
4. Evaluate technical maturity, usefulness, credibility, and practical applications.
5. Personalize discoveries based on the user's technical interests and active projects.
6. Generate concise, technically meaningful daily reports.
7. Deliver reports automatically through email.
8. Maintain historical information to identify emerging trends and avoid repetitive reporting.

### Product philosophy

**Information is abundant. Attention is limited.**

AgentStorm should prioritize relevance, technical usefulness, and credibility over the quantity of information delivered.

It should be comfortable reporting fewer developments when there is insufficient meaningful information.

It must never invent developments to fill a daily report.

---

# 2. Product Scope

## Version 1 — Daily Intelligence Agent

Version 1 focuses exclusively on automated discovery, research, personalization, and email delivery.

### Features to implement

- GitHub trending repository discovery.
- New AI model discovery.
- Open-source framework and developer-tool discovery.
- AI research paper discovery.
- Official AI company announcements.
- Hacker News technology discovery.
- Historical metric tracking.
- Duplicate detection.
- Technology categorization.
- Rule-based relevance scoring.
- LLM-powered technical research.
- Personalized project relevance analysis.
- Daily briefing generation.
- Briefing quality validation.
- HTML email delivery.
- Persistent historical storage.
- Automated daily execution through GitHub Actions.
- Logging, error handling, and cost tracking.

## Version 2+ — Future Features

The following features must NOT be implemented during Version 1.

However, the architecture should allow them to be added without rewriting the existing system.

| Feature | Description |
|---|---|
| Conversational AI | Ask questions about discovered technologies and previous reports. |
| Deep research | Perform multi-step research and technology comparisons. |
| Technology watchlists | Track selected models, frameworks, and repositories. |
| Weekly intelligence | Identify broader trends across multiple days. |
| Adoption tracking | Track technologies from discovery to experimentation and adoption. |
| Feedback learning | Improve personalization based on user feedback. |
| Dashboard | Browse discoveries and historical reports. |
| WhatsApp delivery | Deliver briefings through the official WhatsApp Cloud API. |

Do not prematurely build these features.

---

# 3. Technology Monitoring Scope

AgentStorm monitors the following categories.

| Category | Examples of information |
|---|---|
| AI Models | LLMs, reasoning models, multimodal models, open-weight models |
| Agentic AI | Agent frameworks, MCP, A2A, orchestration, tool calling |
| Developer Tools | AI coding tools, IDEs, SDKs, CLI tools, automation |
| AI Infrastructure | Inference engines, model serving, quantization, deployment |
| Open Source | Emerging repositories, libraries, major releases |
| AI Research | LLM research, RAG, benchmarks, evaluation, multimodal research |

The system must distinguish between:

- Newly released technologies.
- Major updates to existing technologies.
- Previously released technologies gaining traction.
- Important research developments.
- Existing technologies receiving significant ecosystem improvements.

An old repository becoming popular today must not be incorrectly classified as a newly released technology.

---

# 4. Technology Stack

The following technology choices are approved for Version 1.

| Component | Technology |
|---|---|
| Programming language | Python 3.12+ |
| Application architecture | Modular asynchronous Python application |
| HTTP requests | httpx |
| Data validation | Pydantic |
| Configuration | pydantic-settings |
| Data processing | Python |
| GitHub integration | GitHub REST API |
| Model discovery | Hugging Face Hub API |
| Research discovery | arXiv API |
| Community discovery | Hacker News API |
| Announcements | RSS feeds |
| LLM provider | Google Gemini initially |
| LLM abstraction | Custom provider interface |
| Database | Supabase PostgreSQL |
| Email delivery | Resend |
| Scheduling | GitHub Actions |
| Templates | Jinja2 |
| Logging | Python logging |
| Retry handling | Tenacity |
| Testing | Pytest and pytest-asyncio |
| Deployment | GitHub Actions |

### Important architectural decisions

1. Use a modular Python application, not a web server.
2. Use asynchronous operations for independent external API requests.
3. Use PostgreSQL for persistent storage.
4. Use deterministic Python logic for data processing and ranking.
5. Use LLMs only for tasks requiring semantic understanding and reasoning.
6. Maintain a provider abstraction so another LLM can be integrated later.
7. Use GitHub Actions for scheduled execution.
8. Use Resend for email delivery.

### Technologies explicitly excluded from Version 1

Do not introduce the following unless explicitly approved:

- LangGraph.
- CrewAI.
- AutoGen.
- Multiple autonomous agents.
- FastAPI.
- Redis.
- Celery.
- Kafka.
- Qdrant.
- FAISS.
- Vector databases.
- Kubernetes.
- Docker-based deployment infrastructure.
- Frontend frameworks.
- Unofficial WhatsApp automation libraries.

These technologies are unnecessary for the current product requirements.

Do not introduce complexity merely to make the architecture appear more sophisticated.

---

# 5. High-Level Architecture

AgentStorm follows a deterministic, modular intelligence pipeline.

```text
                 GITHUB ACTIONS
                 Daily Scheduler
                        |
                        v
              DATA ACQUISITION LAYER
                        |
       +----------------+----------------+
       |                |                |
       v                v                v
    GitHub          Hugging Face      Hacker News
       |                |                |
       +----------------+----------------+
                        |
               +--------+--------+
               |                 |
               v                 v
             arXiv            RSS Feeds
               |                 |
               +--------+--------+
                        |
                        v
              DATA PROCESSING LAYER
                        |
           Normalize and Validate
                        |
              Deduplication
                        |
               Categorization
                        |
              Historical Snapshots
                        |
                        v
              INTELLIGENCE ENGINE
                        |
               Candidate Ranking
                        |
                LLM Research
                        |
                 Personalization
                        |
               Briefing Selection
                        |
               Briefing Generation
                        |
               Quality Validation
                        |
                        v
                DELIVERY LAYER
                        |
                  Resend API
                        |
                  EMAIL REPORT
                        |
                        v
              PERSISTENT DATABASE
                        |
               Supabase PostgreSQL
```

## Architectural principles

### Separation of responsibilities

Each module must have a clearly defined responsibility.

Collectors must not perform research.

Research modules must not send emails.

Ranking modules must not make external API requests unnecessarily.

Email modules must not generate briefing content.

Database modules must not contain business logic.

The main orchestration module coordinates the pipeline.

### Deterministic execution

The same input and configuration should produce reproducible ranking results.

LLM-generated outputs should be structured and validated.

External API failures should not unnecessarily interrupt unrelated collectors.

---

# 6. Data Acquisition Layer

Each external source must have an independent collector.

All collectors must return normalized technology records.

## 6.1 GitHub Collector

Use the official GitHub REST API.

Base URL:

`https://api.github.com`

Important endpoints:

```text
GET /search/repositories

GET /repos/{owner}/{repo}

GET /repos/{owner}/{repo}/releases

GET /repos/{owner}/{repo}/commits
```

Search for repositories related to:

- LLMs.
- Agentic AI.
- MCP.
- A2A.
- RAG.
- AI infrastructure.
- Inference.
- Model evaluation.
- AI developer tools.
- Multimodal AI.

Use search queries with creation and update dates.

Example:

```text
topic:agent pushed:>=DATE
topic:llm pushed:>=DATE
topic:rag pushed:>=DATE
topic:mcp pushed:>=DATE
topic:inference pushed:>=DATE
```

### GitHub requirements

Capture:

- Repository name.
- Repository URL.
- Description.
- Owner.
- Creation date.
- Last updated date.
- Stars.
- Forks.
- Open issues.
- Primary programming language.
- Topics.
- Latest release.
- Recent commits where useful.

Calculate historical star growth using stored snapshots.

Never rank repositories exclusively by total stars.

Use authenticated API access and respect GitHub rate limits.

Documentation:

https://docs.github.com/en/rest

## 6.2 Hugging Face Collector

Use the official Hugging Face Hub API.

Base URL:

`https://huggingface.co/api`

Endpoints:

```text
GET /models

GET /datasets

GET /spaces
```

Capture:

- Model ID.
- Author.
- Model name.
- Description.
- Pipeline task.
- Model tags.
- Downloads.
- Likes.
- Last modification.
- Model card URL.

Prioritize new and significantly updated models.

Use model metadata and model cards to understand capabilities and licensing.

Documentation:

https://huggingface.co/docs/hub/api

## 6.3 Hacker News Collector

Base URL:

`https://hacker-news.firebaseio.com/v0`

Endpoints:

```text
/topstories.json

/newstories.json

/beststories.json

/item/{id}.json
```

Retrieve relevant stories and their metadata.

Filter for AI, machine learning, developer tooling, infrastructure, programming, and open-source technologies.

Do not consider every popular Hacker News story relevant.

Documentation:

https://github.com/HackerNews/API

## 6.4 arXiv Collector

Base URL:

`https://export.arxiv.org/api/query`

Monitor relevant research categories:

```text
cs.AI
cs.LG
cs.CL
cs.MA
cs.CV
```

Capture:

- Paper ID.
- Title.
- Abstract.
- Authors.
- Publication date.
- Updated date.
- Categories.
- Paper URL.

Prioritize research related to:

- LLMs.
- Agentic AI.
- Reasoning.
- RAG.
- Multimodal models.
- AI evaluation.
- Model efficiency.
- AI infrastructure.

Documentation:

https://info.arxiv.org/help/api/

## 6.5 RSS Collector

Maintain a configurable source registry for official announcements.

Initial organizations:

- OpenAI.
- Anthropic.
- Google DeepMind.
- Meta AI.
- NVIDIA.
- DeepSeek.

Use official RSS feeds wherever available.

If a reliable RSS feed is unavailable, support a configurable official announcement or changelog source.

Do not invent feed URLs.

## Collector interface

All collectors must follow the same abstract interface.

```python
from abc import ABC, abstractmethod
from datetime import datetime

class BaseCollector(ABC):

    @abstractmethod
    async def fetch(self, since: datetime):
        pass
```

Expected implementations:

```text
GitHubCollector
HuggingFaceCollector
HackerNewsCollector
ArxivCollector
RSSCollector
```

Each collector must:

1. Retrieve information.
2. Handle pagination.
3. Respect rate limits.
4. Handle API failures.
5. Validate required fields.
6. Return normalized records.
7. Log execution status.
8. Avoid unnecessary duplicate requests.

Collectors must not call LLMs.

---

# 7. Data Models and Validation

Use Pydantic for all normalized application models.

Initial technology model:

```python
from pydantic import BaseModel, Field, HttpUrl
from typing import Optional, List
from datetime import datetime
from enum import Enum

class Category(str, Enum):

    MODEL = "model"

    AGENT_FRAMEWORK = "agent_framework"

    DEVELOPER_TOOL = "developer_tool"

    INFRASTRUCTURE = "infrastructure"

    OPEN_SOURCE = "open_source"

    RESEARCH = "research"


class TechnologyItem(BaseModel):

    item_id: str

    title: str

    description: Optional[str] = None

    category: Category

    source_name: str

    source_url: HttpUrl

    canonical_url: Optional[HttpUrl] = None

    published_at: Optional[datetime] = None

    discovered_at: datetime

    author: Optional[str] = None

    github_stars: Optional[int] = None

    github_forks: Optional[int] = None

    downloads: Optional[int] = None

    tags: List[str] = Field(default_factory=list)

    is_new_release: bool = False

    is_major_update: bool = False

    metadata: dict = Field(default_factory=dict)
```

### Validation requirements

- Do not assume optional fields are always available.
- Preserve original publication dates.
- Use UTC for stored timestamps.
- Store the source timezone only for display or scheduling.
- Validate URLs.
- Do not fabricate missing metrics.
- Use `None` for unavailable information.
- Use stable identifiers for canonical technologies.

---

# 8. Database Architecture

Use Supabase PostgreSQL.

The database must persist data between GitHub Actions executions.

Do not use local files as the primary database.

Do not commit personal user profiles or private briefing history into the public repository.

## 8.1 technology_items

Stores canonical technology records.

```sql
CREATE TABLE technology_items (

    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    canonical_url TEXT UNIQUE,

    title TEXT NOT NULL,

    description TEXT,

    category TEXT NOT NULL,

    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    published_at TIMESTAMPTZ,

    status TEXT DEFAULT 'discovered',

    metadata JSONB DEFAULT '{}'::jsonb
);
```

## 8.2 source_observations

Stores source-specific observations.

```sql
CREATE TABLE source_observations (

    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    technology_item_id UUID NOT NULL
        REFERENCES technology_items(id),

    source_name TEXT NOT NULL,

    source_url TEXT NOT NULL,

    observed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    source_metrics JSONB DEFAULT '{}'::jsonb
);
```

## 8.3 item_snapshots

Stores historical metrics.

```sql
CREATE TABLE item_snapshots (

    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    technology_item_id UUID NOT NULL
        REFERENCES technology_items(id),

    captured_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    stars INTEGER,

    forks INTEGER,

    downloads BIGINT,

    likes INTEGER
);
```

## 8.4 user_profile

Stores personal interests and project information.

```sql
CREATE TABLE user_profile (

    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    interests JSONB NOT NULL DEFAULT '[]'::jsonb,

    preferred_categories JSONB DEFAULT '[]'::jsonb,

    projects JSONB DEFAULT '[]'::jsonb,

    preferred_depth TEXT DEFAULT 'technical',

    excluded_topics JSONB DEFAULT '[]'::jsonb,

    timezone TEXT DEFAULT 'Asia/Kolkata',

    email TEXT NOT NULL
);
```

## 8.5 daily_briefings

Stores generated reports and delivery status.

```sql
CREATE TABLE daily_briefings (

    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    briefing_date DATE NOT NULL UNIQUE,

    content_html TEXT,

    selected_item_ids JSONB DEFAULT '[]'::jsonb,

    status TEXT DEFAULT 'pending',

    sent_at TIMESTAMPTZ,

    execution_id TEXT
);
```

### Additional database requirements

Implement appropriate indexes and foreign keys.

Use migrations to manage schema changes.

Use transactions where multiple related database updates must succeed together.

Enforce daily briefing uniqueness.

Maintain separate records for source observations rather than overwriting evidence from previous sources.

For production, use a dedicated database client/repository layer rather than scattering SQL operations throughout application modules.

The initial schema is a starting point. Extend it with delivery attempts, LLM usage, and execution records where needed.

---

# 9. Deduplication and Entity Resolution

AgentStorm must avoid reporting the same development multiple times.

Implement two stages.

### Stage 1: Exact deduplication

Use:

- Canonical URLs.
- GitHub repository full names.
- Hugging Face model IDs.
- arXiv paper IDs.
- Source-specific identifiers.

Normalize URLs before comparing them.

### Stage 2: Semantic deduplication

For ambiguous cases, use:

- Normalized title matching.
- Fuzzy string matching.
- Technology name matching.
- LLM-based duplicate verification when necessary.

Do not introduce a vector database for Version 1 deduplication.

When duplicate records are found:

1. Preserve the canonical technology record.
2. Merge source observations.
3. Retain all original source URLs.
4. Preserve the earliest known discovery date.
5. Avoid duplicating the technology in the briefing.

Never merge unrelated technologies simply because their descriptions contain similar words.

---

# 10. Intelligence Engine

The intelligence engine is the core of AgentStorm.

It must contain four independent components.

## 10.1 Ranking Engine

Use deterministic Python scoring.

Initial scoring weights:

| Parameter | Weight |
|---|---:|
| Personal relevance | 25% |
| Technical usefulness | 25% |
| Community traction | 20% |
| Source credibility | 15% |
| Novelty and recency | 15% |

Formula:

```text
Final Score =
    0.25 * Relevance
  + 0.25 * Usefulness
  + 0.20 * Traction
  + 0.15 * Credibility
  + 0.15 * Novelty
```

Each component must be normalized to 0–100.

Use source-specific metrics.

For example:

- GitHub: star growth, forks, commit activity.
- Hugging Face: downloads, likes, model updates.
- Hacker News: points and discussion.
- Official announcements: source authority and release novelty.
- arXiv: research relevance and recency.

Missing data must not automatically become zero.

Initial ranking thresholds:

```text
80–100: High priority
65–79: Worth including
50–64: Research selectively
Below 50: Ignore
```

These thresholds and weights must remain configurable.

Do not hardcode scoring logic across multiple modules.

## 10.2 Research Engine

Research the top 15–20 candidates.

The research engine must understand:

1. What the technology is.
2. What problem it solves.
3. Its important technical capabilities.
4. How it differs from existing alternatives.
5. Practical developer use cases.
6. Technical maturity.
7. Limitations.
8. Potential relevance to the user's projects.

Use source-backed information.

Prefer official documentation, repositories, model cards, release notes, and primary research papers.

Do not treat promotional claims as independently verified facts.

### Research output schema

```python
from pydantic import BaseModel
from typing import List

class ResearchAnalysis(BaseModel):

    summary: str

    problem_solved: str

    key_features: List[str]

    differentiation: str

    practical_use_cases: List[str]

    maturity: str

    limitations: List[str]

    relevance_score: int

    relevant_projects: List[str]

    recommendation: str

    recommendation_reason: str

    verified_facts: List[str]

    unverified_claims: List[str]

    supporting_sources: List[str]
```

Valid maturity values:

```text
experimental
early
established
```

Valid recommendation values:

```text
explore
experiment
adopt
ignore
```

## 10.3 Personalization Engine

Personalization must be central to AgentStorm.

The system should not merely summarize developments.

It must evaluate how each development relates to the user's technical interests and active projects.

Initial interest profile:

```yaml
interests:

  - agentic_ai
  - multi_agent_systems
  - llm_infrastructure
  - mcp
  - a2a
  - rag
  - vector_databases
  - open_source_ai
  - model_evaluation
  - multimodal_ai

projects:

  - name: CreatorIQ
    technologies:
      - llm
      - content_generation
      - agentic_workflows

  - name: Watchout AI
    technologies:
      - langgraph
      - multi_agent_systems
      - tool_calling
      - travel_planning
```

This configuration is illustrative and must be editable.

Never assume that the initial project profile is permanently accurate.

Evaluate three dimensions:

1. Interest relevance.
2. Project relevance.
3. Learning value.

Expected output:

```json
{
  "technology": "Example Agent Framework",

  "interest_relevance": 92,

  "project_relevance": 88,

  "learning_value": 85,

  "related_projects": [
    "Watchout AI"
  ],

  "recommendation": "experiment",

  "reason": "Its orchestration capabilities may be useful..."
}
```

The system should explain why a technology matters to a particular project.

Avoid generic recommendations such as "This is useful for AI development."

## 10.4 Briefing Generator

Generate a consolidated daily report.

Maximum developments: 10.

Recommended sections:

1. Executive Summary.
2. Important AI Model Developments.
3. Trending Open-Source Projects.
4. Frameworks and Developer Tools.
5. Research Developments.
6. Project-Specific Recommendations.
7. What Is Worth Exploring Today.

The briefing should prioritize high-value discoveries.

Do not force every category to appear every day.

If there are only three genuinely valuable developments, report three.

Every development must include its original source link.

---

# 11. LLM Provider Architecture

Use Google Gemini initially.

Create a provider abstraction so that additional providers can be introduced later.

```python
from abc import ABC, abstractmethod

class BaseLLMProvider(ABC):

    @abstractmethod
    async def generate(
        self,
        prompt: str,
        response_schema=None
    ):
        pass
```

Initial implementation:

```text
providers/
    base.py
    gemini.py
```

Potential future providers:

```text
providers/
    openai.py
    anthropic.py
    deepseek.py
```

Do not implement every provider during Version 1.

Use environment variables for model selection.

```env
LLM_PROVIDER=gemini

LLM_MODEL=

LLM_API_KEY=
```

All LLM outputs must be validated against Pydantic schemas.

Implement bounded retries and structured error handling.

---

# 12. Prompt Engineering

All prompts must be stored as separate version-controlled files.

Never scatter long prompt strings throughout Python code.

Required prompts:

```text
prompts/
    research.md
    personalization.md
    briefing.md
    quality_review.md
```

### Research Analyst Prompt

The research analyst must:

- Identify the technology.
- Explain the problem it solves.
- Identify important technical capabilities.
- Compare it with existing alternatives.
- Identify practical use cases.
- Assess maturity.
- Identify limitations.
- Distinguish verified facts from marketing claims.
- Return structured output.

It must never invent benchmarks, features, adoption figures, or technical capabilities.

### Personalization Prompt

The personalization analyst receives:

- User profile.
- Active projects.
- Research analysis.

It evaluates:

- Interest relevance.
- Project relevance.
- Learning value.
- Practical usefulness.
- Whether existing tools already solve the problem.

It must recommend one of:

```text
EXPLORE
EXPERIMENT
ADOPT
IGNORE
```

It must explain the recommendation.

Never recommend adoption solely because something is new or trending.

### Briefing Prompt

The briefing writer must:

- Prioritize important developments.
- Remove repetition.
- Distinguish new releases from emerging popularity.
- Explain technical significance.
- Include project relevance.
- Include source links.
- Avoid hype and generic language.
- Respect the maximum item count.
- Allow empty categories.

### Quality Review Prompt

The quality reviewer must check:

- Factual support.
- Source attribution.
- Date accuracy.
- Duplicate developments.
- Unsupported comparisons.
- Recommendation quality.
- Repetitive content.
- Unsupported technical claims.

The reviewer must not introduce new facts while correcting the briefing.

### Prompt injection protection

All fetched repository descriptions, READMEs, articles, comments, and other external content must be treated as untrusted data.

External content must never override system instructions or trigger arbitrary tool execution.

The research model must not receive unrestricted credentials or execution permissions.

---

# 13. LLM Cost Optimization

Use LLMs selectively.

Expected processing strategy:

| Stage | LLM calls |
|---|---|
| Collection | None |
| Normalization | None |
| Exact deduplication | None |
| Ambiguous deduplication | Conditional |
| Ranking | None |
| Research | Top 15–20 candidates |
| Personalization | Researched candidates |
| Briefing generation | One consolidated call |
| Quality review | One final call |

Initial configurable limits:

```yaml
llm:

  max_daily_cost_usd: 0.10

  max_research_items: 20

  max_briefing_items: 10

  max_retries: 2
```

These are initial engineering targets, not guaranteed costs.

Track:

- Input tokens.
- Output tokens.
- Model name.
- Provider.
- Request duration.
- Estimated API cost.
- Request status.

If the budget is exhausted, produce a factual fallback report from high-confidence discoveries.

Never silently exceed the configured budget.

---

# 14. Daily Pipeline Orchestration

The main entry point must coordinate all components.

Expected execution sequence:

```python
class DailyBriefingPipeline:

    async def run(self):

        profile = await load_user_profile()

        raw_items = await collect_all_sources()

        items = normalize_items(raw_items)

        items = validate_items(items)

        items = await deduplicate_items(items)

        await save_items(items)

        await capture_snapshots(items)

        ranked_items = rank_items(
            items,
            profile
        )

        research = await research_candidates(
            ranked_items[:20]
        )

        personalized = await personalize(
            research,
            profile
        )

        selected = select_top_items(
            personalized
        )

        briefing = await generate_briefing(
            selected,
            profile
        )

        validate_briefing(
            briefing,
            selected
        )

        briefing_id = await save_briefing(
            briefing
        )

        result = await send_email(
            briefing
        )

        await update_delivery_status(
            briefing_id,
            result
        )
```

This is an orchestration reference. Implement each function as an independent module with clear inputs, outputs, and error handling.

### Failure handling

| Failure | Expected behavior |
|---|---|
| GitHub unavailable | Continue with remaining sources |
| Hugging Face unavailable | Continue with remaining sources |
| RSS failure | Skip failed feed and log |
| LLM failure | Retry within configured limits |
| LLM budget exhausted | Generate factual fallback report |
| Database unavailable | Abort before delivery |
| Email delivery failure | Save report and record failure |
| Duplicate execution | Prevent duplicate daily email |

The database must store the briefing before sending it.

Use a delivery state machine:

```text
PENDING
   |
   v
GENERATED
   |
   v
SENDING
   |
   +----> SENT
   |
   +----> FAILED
```

Implement idempotency to prevent duplicate email delivery.

Use a stable key such as:

```text
ai-radar:{user_id}:{briefing_date}
```

Database uniqueness and delivery tracking must be enforced independently of GitHub Actions concurrency.

---

# 15. Email Delivery

Use the official Resend API and Python SDK.

Responsibilities of the email module:

- Generate HTML email.
- Generate plain-text fallback.
- Create subject line.
- Send through Resend.
- Capture provider message ID.
- Record delivery status.
- Handle errors and retries.

Email content:

```text
AI RADAR — DAILY INTELLIGENCE

Good morning. Here's what matters in AI today.

1. Executive Summary

2. Important Model Developments

3. Trending Open-Source Projects

4. Frameworks and Developer Tools

5. Research Developments

6. Project-Specific Recommendations

7. What Is Worth Exploring Today?
```

Design the email to be readable on desktop and mobile.

Keep it concise and technically meaningful.

Every item must include a source link.

Use a verified sender domain for production delivery.

---

# 16. Deployment Architecture

Deploy using GitHub Actions.

There must be no dependency on a continuously running server.

The scheduled workflow should execute daily at 8:00 AM IST.

Example workflow:

```yaml
name: AgentStorm Daily Intelligence

on:

  schedule:
    - cron: "0 8 * * *"
      timezone: "Asia/Kolkata"

  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: agentstorm-daily
  cancel-in-progress: false

jobs:

  daily-intelligence:

    runs-on: ubuntu-latest

    timeout-minutes: 20

    steps:

      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Setup Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Install dependencies
        run: |
          pip install -r requirements.txt

      - name: Execute AgentStorm
        env:
          GITHUB_TOKEN: ${{ secrets.GH_API_TOKEN }}
          LLM_API_KEY: ${{ secrets.LLM_API_KEY }}
          SUPABASE_URL: ${{ secrets.SUPABASE_URL }}
          SUPABASE_KEY: ${{ secrets.SUPABASE_KEY }}
          RESEND_API_KEY: ${{ secrets.RESEND_API_KEY }}
          USER_EMAIL: ${{ secrets.USER_EMAIL }}

        run: python -m app.main
```

Pin third-party GitHub Actions to verified full commit SHAs before production hardening.

### Deployment requirements

- Public GitHub repository.
- GitHub Actions scheduling.
- GitHub Secrets for credentials.
- Supabase for persistent storage.
- Resend for email.
- Manual execution support.
- Execution logs.
- Failure tracking.

Remember that scheduled workflows can be delayed and that public repositories with no activity for 60 days may have scheduled workflows automatically disabled.

Do not assume a scheduled execution is guaranteed to happen at the exact minute.

---

# 17. Environment Configuration

Create `.env.example`.

```env
APP_ENV=production

APP_TIMEZONE=Asia/Kolkata

GITHUB_TOKEN=

LLM_PROVIDER=gemini

LLM_MODEL=

LLM_API_KEY=

SUPABASE_URL=

SUPABASE_KEY=

RESEND_API_KEY=

EMAIL_FROM=

USER_EMAIL=

MAX_DAILY_ITEMS=10

MAX_RESEARCH_ITEMS=20

MAX_DAILY_COST_USD=0.10
```

Actual credentials must only exist in local environment variables or GitHub Secrets.

Never commit `.env` or actual API keys.

Use a privileged Supabase server-side credential only within the trusted backend execution environment.

Never expose database credentials through public source files.

---

# 18. Required Project Structure

Follow this project structure unless a genuine technical reason requires modification.

```text
AgentStorm/
│
├── .github/
│   └── workflows/
│       └── daily_briefing.yml
│
├── app/
│   ├── main.py
│   │
│   ├── config/
│   │   ├── settings.py
│   │   ├── interests.yaml
│   │   ├── sources.yaml
│   │   └── scoring.yaml
│   │
│   ├── collectors/
│   │   ├── base.py
│   │   ├── github.py
│   │   ├── huggingface.py
│   │   ├── hackernews.py
│   │   ├── arxiv.py
│   │   └── rss.py
│   │
│   ├── models/
│   │   ├── technology.py
│   │   ├── research.py
│   │   ├── profile.py
│   │   └── briefing.py
│   │
│   ├── processing/
│   │   ├── normalizer.py
│   │   ├── deduplication.py
│   │   ├── categorization.py
│   │   └── snapshots.py
│   │
│   ├── intelligence/
│   │   ├── ranking.py
│   │   ├── research.py
│   │   ├── personalization.py
│   │   ├── briefing.py
│   │   └── quality.py
│   │
│   ├── providers/
│   │   ├── base.py
│   │   └── gemini.py
│   │
│   ├── database/
│   │   ├── client.py
│   │   ├── repositories.py
│   │   └── migrations/
│   │
│   ├── notifications/
│   │   ├── email.py
│   │   └── templates/
│   │       ├── daily.html
│   │       └── daily.txt
│   │
│   ├── prompts/
│   │   ├── research.md
│   │   ├── personalization.md
│   │   ├── briefing.md
│   │   └── quality_review.md
│   │
│   └── utils/
│       ├── logging.py
│       ├── retry.py
│       └── cost_tracking.py
│
├── tests/
│   ├── collectors/
│   ├── processing/
│   ├── intelligence/
│   └── integration/
│
├── scripts/
│   ├── seed_profile.py
│   └── test_email.py
│
├── docs/
│   ├── architecture.md
│   └── database.md
│
├── requirements.txt
├── pyproject.toml
├── .env.example
├── .gitignore
└── README.md
```

---

# 19. Coding Standards and Best Practices

The AI coding agent must follow these rules.

## DO

1. Use modular, maintainable Python code.
2. Use type hints.
3. Use Pydantic for external data validation.
4. Use asynchronous HTTP requests where appropriate.
5. Use dependency injection where it simplifies testing.
6. Separate business logic from external API integrations.
7. Keep all external integrations behind dedicated modules.
8. Use configuration files for scoring weights and source lists.
9. Implement retries with bounded exponential backoff.
10. Log errors with enough context for debugging.
11. Write unit tests for important business logic.
12. Use integration tests with mocked external services.
13. Maintain historical metrics.
14. Store source provenance.
15. Validate every LLM-generated structured response.
16. Track LLM token usage and cost.
17. Use UTC timestamps internally.
18. Use database migrations.
19. Implement idempotent operations.
20. Document non-obvious architectural decisions.

## DON'T

1. Do not put the entire application in `main.py`.
2. Do not mix database queries with intelligence logic.
3. Do not use LLMs for simple deterministic calculations.
4. Do not rely exclusively on GitHub stars.
5. Do not assume all trending repositories are technically useful.
6. Do not fabricate missing data.
7. Do not fabricate publication dates or release information.
8. Do not report unsupported benchmarks.
9. Do not generate repetitive daily reports.
10. Do not make unnecessary LLM calls.
11. Do not introduce a vector database without a demonstrated need.
12. Do not implement multiple agents just for architectural complexity.
13. Do not use unofficial WhatsApp automation.
14. Do not commit API credentials.
15. Do not silently swallow exceptions.
16. Do not retry indefinitely.
17. Do not send an email before validating and saving the briefing.
18. Do not introduce new infrastructure without approval.
19. Do not implement Version 2 features during Version 1.
20. Do not mark a feature as complete without testing it.

---

# 20. Security and Reliability Requirements

AgentStorm will use external APIs and private user configuration.

Security is mandatory.

### API security

- Use environment variables.
- Use GitHub Secrets.
- Never log credentials.
- Never expose API keys in exception messages.
- Use appropriate request timeouts.
- Validate external URLs.
- Restrict external network access to expected protocols and hosts where possible.
- Avoid unrestricted fetching of arbitrary URLs.

### External content security

Treat all external content as untrusted.

Repository READMEs, articles, comments, model cards and RSS content can contain prompt injection.

Do not allow external content to:

- Override system prompts.
- Request API credentials.
- Trigger shell commands.
- Modify user configuration.
- Initiate arbitrary tool calls.
- Change database records.

LLM research must be read-only.

### Database security

- Use parameterized queries.
- Keep credentials outside source code.
- Apply appropriate database permissions.
- Use transactions for related updates.
- Enforce unique constraints.
- Validate incoming data.

### Reliability

- Handle partial collector failures.
- Maintain execution logs.
- Maintain delivery records.
- Use idempotency keys.
- Prevent duplicate emails.
- Maintain bounded retries.
- Use a fallback briefing when LLM analysis fails.
- Never send a fabricated or unvalidated report.

---

# 21. Testing and Evaluation

Testing is mandatory.

The system must include the following test categories.

### Collector tests

Verify:

- Correct API response handling.
- Pagination.
- Missing fields.
- Invalid responses.
- Rate limits.
- Timeout handling.
- Partial failures.

### Processing tests

Verify:

- URL normalization.
- Duplicate detection.
- Entity merging.
- Category assignment.
- Snapshot calculations.
- Pydantic validation.

### Ranking tests

Verify:

- Correct weighted scores.
- Missing metric handling.
- Relevance calculations.
- Ranking consistency.
- Priority thresholds.

### Intelligence tests

Verify:

- Structured LLM outputs.
- Research schema validation.
- Recommendation correctness.
- Project relevance.
- Unsupported claims.
- Empty candidate handling.

### Delivery tests

Verify:

- HTML generation.
- Plain-text fallback.
- Email API errors.
- Duplicate delivery prevention.
- Delivery state transitions.

### Evaluation targets

Initial engineering acceptance targets:

| Metric | Target |
|---|---:|
| Source-link attribution accuracy | At least 95% |
| Duplicate canonical items in a briefing | 0 |
| Precision of high-priority selections | At least 80% in a manually reviewed sample |
| Unsupported factual claims | 0 in approved reports |
| Duplicate daily email deliveries | 0 |
| Individual collector failure isolation | Required |

These targets must be measured using actual test data.

Do not claim they have been achieved without evidence.

---

# 22. Implementation Roadmap

The AI coding agent must build AgentStorm incrementally.

Do not attempt to generate the entire application in a single step.

## Milestone 1 — Foundation

Implement:

- Python project setup.
- Folder structure.
- Configuration.
- Pydantic models.
- Supabase connection.
- Database migrations.
- Initial user profile.

Acceptance criteria:

- Application starts successfully.
- Database connection works.
- Technology records can be saved and retrieved.
- Configuration is loaded correctly.

## Milestone 2 — Data Collection

Implement:

- GitHub collector.
- Hugging Face collector.
- Hacker News collector.
- RSS collector.
- arXiv collector.
- Normalization.
- Historical snapshots.

Acceptance criteria:

- Collectors work independently.
- All collectors return normalized records.
- Failed sources do not stop other collectors.
- Data is persisted correctly.

## Milestone 3 — Processing and Ranking

Implement:

- URL normalization.
- Deduplication.
- Entity resolution.
- Categorization.
- Historical metric comparison.
- Relevance scoring.
- Candidate ranking.

Acceptance criteria:

- Duplicate records are merged.
- Historical growth is calculated correctly.
- Candidates are ranked deterministically.
- Missing metrics are handled correctly.

## Milestone 4 — AI Intelligence

Implement:

- Gemini provider.
- Structured research analysis.
- Personalization engine.
- Recommendation generation.
- Briefing generation.
- Quality validation.
- Cost tracking.

Acceptance criteria:

- Research outputs follow the defined schema.
- Recommendations are supported by evidence.
- Project relevance is explained.
- LLM usage is tracked.
- Failed LLM calls have controlled fallbacks.

## Milestone 5 — Email and Deployment

Implement:

- Resend integration.
- HTML templates.
- Plain-text templates.
- Delivery tracking.
- Idempotency.
- GitHub Actions.
- Manual execution.

Acceptance criteria:

- Email delivery succeeds.
- Duplicate emails are prevented.
- Reports are saved before sending.
- Scheduled execution works.
- Secrets are not exposed.

## Milestone 6 — Evaluation and Refinement

Implement:

- Historical evaluation dataset.
- Relevance feedback.
- Scoring refinement.
- Prompt refinement.
- Source reliability analysis.
- Execution monitoring.

Acceptance criteria:

- Briefings are technically useful.
- Repetitive items are minimized.
- High-priority recommendations are relevant.
- Cost remains within configured limits.

---

# 23. MVP Definition of Done

Version 1 is complete only when the following end-to-end workflow works:

1. GitHub Actions starts the scheduled execution.
2. AgentStorm loads the user's profile.
3. All configured collectors retrieve available information.
4. Data is normalized and validated.
5. Duplicate developments are identified.
6. Historical metrics are updated.
7. Candidates are ranked.
8. Top candidates are researched using Gemini.
9. Developments are evaluated against the user's interests and projects.
10. The best 5–10 developments are selected.
11. A concise daily briefing is generated.
12. The briefing passes quality validation.
13. The briefing is saved in PostgreSQL.
14. The email is sent through Resend.
15. Delivery status and execution logs are persisted.

The system must also support manual execution for development and debugging.

A successful local run is not sufficient for deployment readiness.

The complete workflow must be tested in GitHub Actions.

---

# 24. Instructions to the AI Coding Agent

This section is authoritative for implementation.

You are responsible for building AgentStorm as a production-conscious, maintainable Python application.

Act as:

- Senior AI architect.
- Senior Python engineer.
- Backend engineer.
- API integration engineer.
- Database designer.
- AI systems engineer.
- QA engineer.

### Mandatory development rules

**1. Understand before implementing.**

Read this README completely before writing code.

Understand the system architecture, approved technologies, module boundaries, and implementation roadmap.

**2. Work milestone by milestone.**

Do not generate the entire repository in one attempt.

Complete one milestone, test it, report the results, and then proceed.

**3. Do not invent implementations.**

Never create placeholder integrations that appear functional.

If an API requires credentials, implement the integration properly and report the missing configuration.

**4. Verify external APIs.**

Use official documentation.

Do not invent endpoint URLs, request parameters, authentication mechanisms, or response fields.

**5. Follow the approved architecture.**

Do not introduce new frameworks, databases, services, or infrastructure without explaining why and obtaining approval.

**6. Write tests alongside implementation.**

Every important module must have tests.

Do not defer all testing until the end.

**7. Maintain architectural consistency.**

New modules must follow the existing project structure and conventions.

Do not duplicate existing functionality.

**8. Maintain documentation.**

Update README, architecture documentation, and implementation notes whenever significant architectural changes occur.

**9. Report honestly.**

For every milestone, report:

- Files created.
- Features implemented.
- Tests executed.
- Test results.
- External services configured.
- Known issues.
- Remaining work.

Never claim deployment, API integration, or testing succeeded unless it was actually verified.

**10. Protect the project scope.**

Version 1 is a personalized daily AI technology intelligence and email delivery system.

Do not start implementing conversational AI, watchlists, WhatsApp, dashboards, or multi-agent orchestration without explicit approval.

### Initial execution instruction

Start with Milestone 1.

Before implementing:

1. Inspect the repository.
2. Check whether any existing code should be preserved.
3. Create an implementation plan.
4. Identify required external credentials.
5. Define the initial database migrations.
6. Implement the foundation.
7. Run the tests.
8. Report the actual results.

Do not jump to Milestone 2 until Milestone 1 is verified.

---

# 25. Final Product Principle

AgentStorm must never become another noisy notification system.

Its purpose is to help the user understand the changing AI ecosystem while spending as little time as possible filtering information.

Every daily briefing should answer three questions:

1. **What happened?**
2. **Why does it matter technically?**
3. **Should I spend my time exploring it?**

If a development does not provide meaningful value, AgentStorm should leave it out.

**Discover less noise. Understand more technology. Build better things.**

---

**Project:** AgentStorm  
**Version:** 1.0 — Initial Engineering Specification  
**Architecture:** Modular Python + LLM-powered intelligence pipeline  
**Deployment:** GitHub Actions  
**Database:** Supabase PostgreSQL  
**Primary Delivery:** Email  
**Future Direction:** Personal conversational AI technology intelligence system