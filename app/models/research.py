"""Models for objective LLM research and personalization evaluations."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class MaturityLevel(StrEnum):
    """Assessed technical maturity of a technology."""

    EXPERIMENTAL = "experimental"
    EARLY = "early"
    ESTABLISHED = "established"


class RecommendationAction(StrEnum):
    """Actionability recommendation for the user."""

    EXPLORE = "explore"
    EXPERIMENT = "experiment"
    ADOPT = "adopt"
    IGNORE = "ignore"


class ResearchAnalysis(BaseModel):
    """Objective technical analysis produced by the research engine."""

    summary: str = Field(min_length=1)
    problem_solved: str = Field(min_length=1)
    key_features: list[str] = Field(default_factory=list)
    differentiation: str = Field(min_length=1)
    practical_use_cases: list[str] = Field(default_factory=list)
    maturity: MaturityLevel
    limitations: list[str] = Field(default_factory=list)
    verified_facts: list[str] = Field(default_factory=list)
    unverified_claims: list[str] = Field(default_factory=list)
    supporting_sources: list[str] = Field(default_factory=list)


class PersonalizationResult(BaseModel):
    """Personalized relevance and project-fit evaluation."""

    technology: str = Field(min_length=1)
    interest_relevance: int = Field(ge=0, le=100)
    project_relevance: int = Field(ge=0, le=100)
    learning_value: int = Field(ge=0, le=100)
    related_projects: list[str] = Field(default_factory=list)
    recommendation: RecommendationAction
    reason: str = Field(min_length=1)
