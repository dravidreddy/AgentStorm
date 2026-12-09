"""User profile and project interest models."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator

from app.models.technology import Category, ensure_utc


class ProjectProfile(BaseModel):
    """An active user project used for personalization scoring."""

    name: str = Field(min_length=1)
    description: str | None = None
    technologies: list[str] = Field(default_factory=list)


class UserProfile(BaseModel):
    """Persistent personalization profile for daily intelligence briefings."""

    id: UUID | None = None
    interests: list[str] = Field(default_factory=list)
    preferred_categories: list[Category] = Field(default_factory=list)
    projects: list[ProjectProfile] = Field(default_factory=list)
    preferred_depth: str = "technical"
    excluded_topics: list[str] = Field(default_factory=list)
    timezone: str = "Asia/Kolkata"
    email: str = Field(min_length=3)
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @field_validator("timezone")
    @classmethod
    def _validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Invalid IANA timezone: {value}") from exc
        return value

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        cleaned = value.strip()
        if "@" not in cleaned or "." not in cleaned.split("@", 1)[-1]:
            raise ValueError(f"Invalid email address: {value}")
        return cleaned

    @field_validator("created_at", "updated_at", mode="after")
    @classmethod
    def _normalize_timestamps(cls, value: datetime | None) -> datetime | None:
        return ensure_utc(value)
