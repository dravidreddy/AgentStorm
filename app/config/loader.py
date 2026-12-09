"""YAML configuration schemas and loaders."""

from __future__ import annotations

import math
from pathlib import Path

import yaml
from pydantic import BaseModel, Field, model_validator

from app.config.settings import ConfigurationError, Settings
from app.models.profile import ProjectProfile
from app.models.technology import Category


class InterestsConfig(BaseModel):
    """Schema for app/config/interests.yaml."""

    interests: list[str] = Field(default_factory=list)
    preferred_categories: list[Category] = Field(default_factory=list)
    preferred_depth: str = "technical"
    excluded_topics: list[str] = Field(default_factory=list)
    projects: list[ProjectProfile] = Field(default_factory=list)


class ScoringWeights(BaseModel):
    """Deterministic ranking weights normalized to sum to 1.0."""

    personal_relevance: float = Field(default=0.25, ge=0.0, le=1.0)
    technical_usefulness: float = Field(default=0.25, ge=0.0, le=1.0)
    community_traction: float = Field(default=0.20, ge=0.0, le=1.0)
    source_credibility: float = Field(default=0.15, ge=0.0, le=1.0)
    novelty_recency: float = Field(default=0.15, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _validate_sum(self) -> ScoringWeights:
        total = (
            self.personal_relevance
            + self.technical_usefulness
            + self.community_traction
            + self.source_credibility
            + self.novelty_recency
        )
        if not math.isclose(total, 1.0, rel_tol=1e-6, abs_tol=1e-6):
            raise ValueError(f"Scoring weights must sum to 1.0, got {total:.6f}")
        return self


class ScoringThresholds(BaseModel):
    """Priority score cutoffs on a 0-100 scale."""

    high_priority: int = Field(default=80, ge=0, le=100)
    worth_including: int = Field(default=65, ge=0, le=100)
    research_selectively: int = Field(default=50, ge=0, le=100)

    @model_validator(mode="after")
    def _validate_order(self) -> ScoringThresholds:
        if not (self.high_priority > self.worth_including > self.research_selectively >= 0):
            raise ValueError(
                "Thresholds must satisfy "
                "high_priority > worth_including > research_selectively >= 0"
            )
        return self


class ScoringConfig(BaseModel):
    """Schema for app/config/scoring.yaml."""

    weights: ScoringWeights = Field(default_factory=ScoringWeights)
    thresholds: ScoringThresholds = Field(default_factory=ScoringThresholds)


class GitHubSourceConfig(BaseModel):
    """Configuration for the GitHub collector."""

    enabled: bool = True
    base_url: str = "https://api.github.com"
    topics: list[str] = Field(default_factory=list)
    per_page: int = Field(default=30, ge=1, le=100)
    max_pages: int = Field(default=1, ge=1, le=10)
    min_stars: int = Field(default=10, ge=0)
    fetch_latest_releases: bool = True
    max_release_lookups: int = Field(default=15, ge=0, le=50)


class HuggingFaceSourceConfig(BaseModel):
    """Configuration for the Hugging Face collector."""

    enabled: bool = True
    base_url: str = "https://huggingface.co/api"
    models_limit: int = Field(default=40, ge=1, le=100)
    datasets_limit: int = Field(default=15, ge=1, le=100)
    spaces_limit: int = Field(default=15, ge=1, le=100)
    include_datasets: bool = True
    include_spaces: bool = True


class HackerNewsSourceConfig(BaseModel):
    """Configuration for the Hacker News collector."""

    enabled: bool = True
    base_url: str = "https://hacker-news.firebaseio.com/v0"
    story_feeds: list[str] = Field(
        default_factory=lambda: ["topstories", "beststories", "newstories"]
    )
    max_items_per_feed: int = Field(default=35, ge=1, le=200)
    min_score: int = Field(default=10, ge=0)
    max_concurrency: int = Field(default=10, ge=1, le=30)
    keywords: list[str] = Field(default_factory=list)


class ArxivSourceConfig(BaseModel):
    """Configuration for the arXiv collector."""

    enabled: bool = True
    base_url: str = "https://export.arxiv.org/api/query"
    categories: list[str] = Field(default_factory=list)
    max_results: int = Field(default=40, ge=1, le=200)
    page_size: int = Field(default=40, ge=1, le=100)
    request_delay_seconds: float = Field(default=3.0, ge=0.0, le=30.0)


class RSSFeedEntry(BaseModel):
    """Individual RSS/Atom announcement feed entry."""

    name: str = Field(min_length=1)
    url: str = Field(min_length=1)
    organization: str | None = None
    enabled: bool = True


class RSSSourceConfig(BaseModel):
    """Configuration for official announcement RSS feeds."""

    enabled: bool = True
    max_entries_per_feed: int = Field(default=25, ge=1, le=100)
    feeds: list[RSSFeedEntry] = Field(default_factory=list)


class SourcesConfig(BaseModel):
    """Schema for app/config/sources.yaml."""

    github: GitHubSourceConfig = Field(default_factory=GitHubSourceConfig)
    huggingface: HuggingFaceSourceConfig = Field(default_factory=HuggingFaceSourceConfig)
    hackernews: HackerNewsSourceConfig = Field(default_factory=HackerNewsSourceConfig)
    arxiv: ArxivSourceConfig = Field(default_factory=ArxivSourceConfig)
    rss: RSSSourceConfig = Field(default_factory=RSSSourceConfig)


class AppConfig(BaseModel):
    """Aggregated validated runtime configuration."""

    settings: Settings
    interests: InterestsConfig
    scoring: ScoringConfig
    sources: SourcesConfig


def load_yaml_model[T: BaseModel](path: Path, model_cls: type[T]) -> T:
    """Load and validate a YAML file into a Pydantic model."""
    if not path.exists():
        raise ConfigurationError(f"Required configuration file not found: {path}")
    try:
        raw_text = path.read_text(encoding="utf-8")
        data = yaml.safe_load(raw_text)
    except yaml.YAMLError as exc:
        raise ConfigurationError(f"Invalid YAML in {path}: {exc}") from exc

    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ConfigurationError(f"Expected mapping at root of {path}, got {type(data).__name__}")

    try:
        return model_cls.model_validate(data)
    except Exception as exc:
        raise ConfigurationError(f"Configuration validation failed for {path}: {exc}") from exc


def load_app_config(settings: Settings | None = None) -> AppConfig:
    """Load environment settings and all YAML config files."""
    resolved_settings = settings or Settings()
    interests_path = resolved_settings.resolve_interests_path()
    interests = load_yaml_model(interests_path, InterestsConfig)
    scoring = load_yaml_model(resolved_settings.scoring_config_path, ScoringConfig)
    sources = load_yaml_model(resolved_settings.sources_config_path, SourcesConfig)
    return AppConfig(
        settings=resolved_settings,
        interests=interests,
        scoring=scoring,
        sources=sources,
    )
