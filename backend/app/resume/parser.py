"""Resume parsing: extract text from PDF/DOCX, then extract a structured skill profile.
No external model is used — only deterministic text + a fixed skill vocabulary.
Resumes are NEVER used to train any model."""
from __future__ import annotations
import hashlib, re
from pathlib import Path
from typing import Optional
from ..core.config import SKILL_VOCAB


def extract_text(file_path: str) -> str:
    """Extract plain text from a .pdf or .docx file."""
    p = Path(file_path)
    suffix = p.suffix.lower()
    if suffix == ".pdf":
        import pdfplumber
        text_parts = []
        with pdfplumber.open(file_path) as pdf:
            for page in pdf.pages:
                t = page.extract_text() or ""
                text_parts.append(t)
        return "\n".join(text_parts).strip()
    elif suffix in (".docx", ".doc"):
        import docx
        doc = docx.Document(file_path)
        return "\n".join(para.text for para in doc.paragraphs).strip()
    elif suffix == ".txt":
        return p.read_text(encoding="utf-8", errors="ignore")
    else:
        # best-effort: treat as text
        try:
            return p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return ""


def file_hash(file_path: str) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def extract_skills(text: str) -> list[str]:
    """Match the resume text against the skill vocabulary (case-insensitive, word-boundary aware)."""
    if not text:
        return []
    found = []
    lowered = text.lower()
    for skill in SKILL_VOCAB:
        # word-boundary regex; escape any regex-special chars
        pat = r"\b" + re.escape(skill.lower()) + r"\b"
        if re.search(pat, lowered):
            found.append(skill)
    # also detect common variants / aliases
    aliases = {
        "ml": "Machine Learning", "machine learning": "Machine Learning",
        "k8s": "Kubernetes", "kubernetes": "Kubernetes",
        "ts": "TypeScript", "typescript": "TypeScript",
        "js": "JavaScript", "javascript": "JavaScript",
        "postgres": "PostgreSQL", "postgresql": "PostgreSQL",
        "gcp": "GCP", "aws": "AWS", "azure": "Azure",
    }
    for alias, canonical in aliases.items():
        if re.search(r"\b" + re.escape(alias) + r"\b", lowered):
            if canonical not in found:
                found.append(canonical)
    return found


def parse_resume(file_path: str) -> dict:
    """Parse a resume file → {parsed_text, structured_data, file_hash}."""
    text = extract_text(file_path)
    skills = extract_skills(text)
    fh = file_hash(file_path)
    structured = {
        "skills": skills,
        "line_count": len(text.splitlines()) if text else 0,
        "char_count": len(text),
    }
    return {
        "parsed_text": text,
        "structured_data": structured,
        "file_hash": fh,
    }
