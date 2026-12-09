"""Tests for environment settings and YAML configuration loading."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.config import (
    ConfigurationError,
    ScoringThresholds,
    ScoringWeights,
    Settings,
    load_app_config,
    load_yaml_model,
)
from app.config.loader import InterestsConfig


def test_load_default_app_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("USER_EMAIL", raising=False)

    config = load_app_config(Settings(_env_file=None))

    assert config.settings.app_timezone == "Asia/Kolkata"
    assert config.interests.interests
    assert config.interests.projects
    assert config.scoring.weights.personal_relevance == pytest.approx(0.25)
    assert config.sources.github.enabled is True
    assert len(config.sources.rss.feeds) == 5


def test_empty_env_strings_normalize_to_none() -> None:
    settings = Settings(
        _env_file=None,
        database_url="",
        user_email="   ",
        interests_config_path="",
    )
    assert settings.database_url is None
    assert settings.user_email is None
    assert settings.interests_config_path is None

    with pytest.raises(ConfigurationError, match="DATABASE_URL is not configured"):
        settings.get_database_url()


def test_invalid_database_url_scheme_rejected() -> None:
    settings = Settings(_env_file=None, database_url="mysql://user:pass@localhost/db")
    with pytest.raises(ConfigurationError, match="postgresql://"):
        settings.get_database_url()


def test_unencoded_at_in_database_url_rejected() -> None:
    settings = Settings(
        _env_file=None,
        database_url="postgresql://postgres.abc:my@pass@aws-1-ap-southeast-1.pooler.supabase.com:5432/postgres",
    )
    with pytest.raises(ConfigurationError, match="%40") as exc_info:
        settings.get_database_url()
    assert "my@pass" not in str(exc_info.value)


def test_statement_cache_size_pooler_detection() -> None:
    pooler_settings = Settings(
        _env_file=None,
        database_url="postgresql://postgres.abc:secret@aws-0-ap-south-1.pooler.supabase.com:6543/postgres",
    )
    assert pooler_settings.effective_statement_cache_size() == 0

    direct_settings = Settings(
        _env_file=None,
        database_url="postgresql://postgres:secret@db.abc.supabase.co:5432/postgres",
    )
    assert direct_settings.effective_statement_cache_size() == 1024

    explicit_settings = Settings(
        _env_file=None,
        database_url="postgresql://postgres.abc:secret@aws-0-ap-south-1.pooler.supabase.com:6543/postgres",
        db_statement_cache_size=128,
    )
    assert explicit_settings.effective_statement_cache_size() == 128


def test_resolve_interests_path_prefers_local_override(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    config_dir = tmp_path / "app" / "config"
    config_dir.mkdir(parents=True)
    (config_dir / "interests.yaml").write_text("interests: [ai]\n", encoding="utf-8")

    settings = Settings(_env_file=None)
    assert settings.resolve_interests_path() == Path("app/config/interests.yaml")

    (config_dir / "interests.local.yaml").write_text("interests: [mcp]\n", encoding="utf-8")
    assert settings.resolve_interests_path() == Path("app/config/interests.local.yaml")


def test_invalid_timezone_rejected() -> None:
    with pytest.raises(ValueError, match="Invalid IANA timezone"):
        Settings(_env_file=None, app_timezone="Mars/Olympus")


def test_scoring_weights_and_thresholds_validation() -> None:
    with pytest.raises(ValueError, match="sum to 1.0"):
        ScoringWeights(
            personal_relevance=0.5,
            technical_usefulness=0.5,
            community_traction=0.2,
            source_credibility=0.1,
            novelty_recency=0.1,
        )

    with pytest.raises(ValueError, match="high_priority > worth_including"):
        ScoringThresholds(high_priority=70, worth_including=75, research_selectively=50)


def test_load_yaml_model_errors(tmp_path: Path) -> None:
    missing = tmp_path / "missing.yaml"
    with pytest.raises(ConfigurationError, match="not found"):
        load_yaml_model(missing, InterestsConfig)

    bad_yaml = tmp_path / "bad.yaml"
    bad_yaml.write_text("interests: [unclosed\n", encoding="utf-8")
    with pytest.raises(ConfigurationError, match="Invalid YAML"):
        load_yaml_model(bad_yaml, InterestsConfig)

    non_mapping = tmp_path / "list.yaml"
    non_mapping.write_text("- item1\n- item2\n", encoding="utf-8")
    with pytest.raises(ConfigurationError, match="Expected mapping"):
        load_yaml_model(non_mapping, InterestsConfig)
