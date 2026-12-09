"""Core domain models for discovered and canonical technologies."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, HttpUrl, field_validator


def ensure_utc(value: datetime | None) -> datetime | None:
    """Normalize any datetime to timezone-aware UTC; preserve None."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


class Category(StrEnum):
    """Monitored technology categories."""

    MODEL = "model"
    AGENT_FRAMEWORK = "agent_framework"
    DEVELOPER_TOOL = "developer_tool"
    INFRASTRUCTURE = "infrastructure"
    OPEN_SOURCE = "open_source"
    RESEARCH = "research"


class TechnologyStatus(StrEnum):
    """Lifecycle status of a canonical technology record."""

    DISCOVERED = "discovered"
    RESEARCHED = "researched"
    BRIEFED = "briefed"
    IGNORED = "ignored"


class CollectedItem(BaseModel):
    """Normalized record emitted by an individual source collector."""

    external_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str | None = None
    category: Category
    source_name: str = Field(min_length=1)
    source_url: HttpUrl
    canonical_url: HttpUrl | None = None
    published_at: datetime | None = None
    discovered_at: datetime = Field(default_factory=utc_now)
    author: str | None = None
    github_stars: int | None = Field(default=None, ge=0)
    github_forks: int | None = Field(default=None, ge=0)
    downloads: int | None = Field(default=None, ge=0)
    likes: int | None = Field(default=None, ge=0)
    tags: list[str] = Field(default_factory=list)
    is_new_release: bool = False
    is_major_update: bool = False
    source_metrics: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("published_at", "discovered_at", mode="after")
    @classmethod
    def _normalize_timestamps(cls, value: datetime | None) -> datetime | None:
        return ensure_utc(value)


class TechnologyItem(BaseModel):
    """Canonical technology record stored in PostgreSQL."""

    id: UUID | None = None
    canonical_key: str = Field(min_length=1)
    canonical_url: HttpUrl | None = None
    title: str = Field(min_length=1)
    description: str | None = None
    category: Category
    first_seen_at: datetime = Field(default_factory=utc_now)
    published_at: datetime | None = None
    status: TechnologyStatus = TechnologyStatus.DISCOVERED
    author: str | None = None
    tags: list[str] = Field(default_factory=list)
    is_new_release: bool = False
    is_major_update: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)
    updated_at: datetime | None = None

    @field_validator("first_seen_at", "published_at", "updated_at", mode="after")
    @classmethod
    def _normalize_timestamps(cls, value: datetime | None) -> datetime | None:
        return ensure_utc(value)


class SourceObservation(BaseModel):
    """Source-specific evidence linked to a canonical technology item."""

    id: UUID | None = None
    technology_item_id: UUID
    source_name: str = Field(min_length=1)
    source_url: HttpUrl
    external_id: str | None = None
    observed_at: datetime = Field(default_factory=utc_now)
    source_metrics: dict[str, Any] = Field(default_factory=dict)

    @field_validator("observed_at", mode="after")
    @classmethod
    def _normalize_observed_at(cls, value: datetime) -> datetime:
        normalized = ensure_utc(value)
        assert normalized is not None
        return normalized


class ItemSnapshot(BaseModel):
    """Point-in-time historical traction metrics for a technology item."""

    id: UUID | None = None
    technology_item_id: UUID
    captured_at: datetime = Field(default_factory=utc_now)
    stars: int | None = Field(default=None, ge=0)
    forks: int | None = Field(default=None, ge=0)
    downloads: int | None = Field(default=None, ge=0)
    likes: int | None = Field(default=None, ge=0)

    @field_validator("captured_at", mode="after")
    @classmethod
    def _normalize_captured_at(cls, value: datetime) -> datetime:
        normalized = ensure_utc(value)
        assert normalized is not None
        return normalized
