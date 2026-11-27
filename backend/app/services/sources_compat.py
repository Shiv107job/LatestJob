"""Shared normalization helpers used by discovery + recovery."""
import hashlib, re


def _norm_company(name: str) -> str:
    return (name or "").strip().lower()


def _normalize_title(title: str) -> str:
    return (title or "").strip().lower()


def _desc_hash(text: str) -> str:
    return hashlib.sha256((text or "").encode()).hexdigest()[:32]
