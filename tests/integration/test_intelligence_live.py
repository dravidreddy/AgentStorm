"""Live Gemini + Supabase intelligence pipeline integration test."""

from __future__ import annotations

import pytest

from app.config import Settings, load_app_config
from app.intelligence import render_briefing_markdown
from app.main import create_database_client, run_intelligence_stage


@pytest.mark.integration
async def test_live_intelligence_pipeline_with_gemini() -> None:
    settings = Settings()
    if settings.database_url is None or settings.llm_api_key is None:
        pytest.skip("DATABASE_URL or LLM_API_KEY not configured; skipping live intelligence test.")

    config = load_app_config(settings)
    db = create_database_client(config)
    async with db:
        outcome = await run_intelligence_stage(
            db,
            config,
            top_research_limit=2,
        )

    assert outcome.validated.content.subject
    assert outcome.validated.content.executive_summary
    rendered = render_briefing_markdown(outcome.validated.content)
    assert len(rendered) > 50
