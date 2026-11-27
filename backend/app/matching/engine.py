"""Explainable resume→job match engine.

Score = weighted combination of:
  - skill coverage (required skills present in resume)  — primary signal
  - skill overlap ratio
  - location/work-type alignment with user settings
  - title keyword alignment with target titles

Every score carries matching_skills, missing_skills, and a human-readable explanation.
No random numbers. The resume is the source of truth — never inferred beyond its text.
"""
from __future__ import annotations
import re
from typing import Iterable
from ..core.config import SKILL_VOCAB


def _find_skills_in_text(text: str) -> set[str]:
    if not text:
        return set()
    found = set()
    lowered = text.lower()
    for skill in SKILL_VOCAB:
        if re.search(r"\b" + re.escape(skill.lower()) + r"\b", lowered):
            found.add(skill)
    aliases = {
        "ml": "Machine Learning", "k8s": "Kubernetes", "ts": "TypeScript",
        "js": "JavaScript", "postgres": "PostgreSQL", "gcp": "GCP", "aws": "AWS", "azure": "Azure",
    }
    for alias, canonical in aliases.items():
        if re.search(r"\b" + re.escape(alias) + r"\b", lowered):
            found.add(canonical)
    return found


def score_match(resume_skills: Iterable[str], job_title: str, job_description: str,
                job_location: str | None, workplace_type: str | None,
                user_settings: dict | None = None) -> dict:
    """Return {match_score, matching_skills, missing_skills, explanation}."""
    resume_set = {s for s in resume_skills if s}
    job_text = f"{job_title}\n{job_description or ''}"
    job_skills = _find_skills_in_text(job_text)

    if not job_skills:
        # No identifiable skills in the job — fall back to a neutral mid score
        # so the job still surfaces for manual review, with a clear explanation.
        return {
            "match_score": 50.0,
            "matching_skills": [],
            "missing_skills": [],
            "explanation": "No specific technical skills detected in the job description; "
                           "scored 50% pending manual review of fit.",
        }

    matching = sorted(resume_set & job_skills)
    missing = sorted(job_skills - resume_set)
    coverage = len(matching) / len(job_skills) if job_skills else 0.0

    # Base score from coverage (0-70)
    score = 70.0 * coverage

    # Overlap bonus (0-15): rewards broad overlap
    overlap_ratio = len(matching) / max(len(resume_set), 1) if resume_set else 0.0
    score += 15.0 * overlap_ratio

    # Title alignment (0-10): does the job title match a target title?
    us = user_settings or {}
    target_titles = us.get("target_titles") or []
    title_lower = (job_title or "").lower()
    title_bonus = 0.0
    for tt in target_titles:
        tt_tokens = [t for t in re.split(r"\W+", tt.lower()) if len(t) > 2]
        if tt_tokens and all(tok in title_lower for tok in tt_tokens):
            title_bonus = 10.0
            break
        elif tt_tokens and any(tok in title_lower for tok in tt_tokens):
            title_bonus = max(title_bonus, 5.0)
    score += title_bonus

    # Work-type alignment (0-5)
    wt = (workplace_type or "").lower()
    if wt == "remote" and us.get("remote_ok", True):
        score += 5.0
    elif wt == "hybrid" and us.get("hybrid_ok", True):
        score += 5.0
    elif wt == "on-site" and us.get("onsite_ok", False):
        score += 5.0

    score = round(min(score, 99.0), 1)  # cap under 100 — never claim perfect

    # Build explanation
    parts = []
    parts.append(f"Skill coverage: {len(matching)}/{len(job_skills)} required skills present "
                 f"({int(coverage*100)}%).")
    if matching:
        parts.append("Matching skills: " + ", ".join(matching) + ".")
    if missing:
        parts.append("Missing keywords: " + ", ".join(missing) + ".")
    if title_bonus >= 10:
        parts.append("Job title aligns with your target titles.")
    elif title_bonus > 0:
        parts.append("Job title partially aligns with your target titles.")
    if score >= 80:
        parts.append("Strong match — prioritize this opportunity.")
    elif score >= 60:
        parts.append("Moderate match — review missing skills before applying.")

    return {
        "match_score": score,
        "matching_skills": matching,
        "missing_skills": missing,
        "explanation": " ".join(parts),
    }
