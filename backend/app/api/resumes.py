"""Resume router: upload, list, get, delete, parse (re-parse), versions."""
import os
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, BackgroundTasks
from sqlalchemy.orm import Session
from ..core.database import get_db
from ..core.config import UPLOAD_DIR
from ..resume.parser import parse_resume
from .. import models, schemas
from .deps import get_current_user

router = APIRouter(prefix="/resumes", tags=["resumes"])
ALLOWED = {".pdf", ".docx", ".doc", ".txt"}


def _to_out(resume: models.Resume) -> schemas.ResumeOut:
    skills = []
    if resume.structured_data:
        skills = resume.structured_data.get("skills", []) or []
    return schemas.ResumeOut(
        id=resume.id, file_name=resume.file_name, file_type=resume.file_type,
        is_master=resume.is_master, created_at=resume.created_at,
        skills=skills, has_parsed=bool(resume.parsed_text))


@router.post("/upload", response_model=schemas.ResumeOut, status_code=201)
def upload(file: UploadFile = File(...),
           user: models.User = Depends(get_current_user),
           db: Session = Depends(get_db)):
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in ALLOWED:
        raise HTTPException(status_code=400, detail=f"Unsupported file type. Allowed: {sorted(ALLOWED)}")
    # save to disk
    safe_name = f"user{user.id}_{file.filename}"
    dest = UPLOAD_DIR / safe_name
    content = file.file.read()
    dest.write_bytes(content)
    # parse immediately (small files, fast)
    parsed = parse_resume(str(dest))
    # if this is the user's first resume, mark it master
    is_master = db.query(models.Resume).filter(models.Resume.user_id == user.id).count() == 0
    resume = models.Resume(
        user_id=user.id, file_name=file.filename, file_path=str(dest),
        file_hash=parsed["file_hash"], file_type=ext.lstrip("."),
        parsed_text=parsed["parsed_text"], structured_data=parsed["structured_data"],
        is_master=is_master, version_number=1,
    )
    db.add(resume); db.commit(); db.refresh(resume)
    # link master_resume_id on profile
    if is_master and user.profile:
        user.profile.master_resume_id = resume.id
        db.commit()
    return _to_out(resume)


@router.get("", response_model=list[schemas.ResumeOut])
def list_resumes(user: models.User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    rows = db.query(models.Resume).filter(models.Resume.user_id == user.id)\
        .order_by(models.Resume.created_at.desc()).all()
    return [_to_out(r) for r in rows]


@router.get("/{resume_id}", response_model=schemas.ResumeOut)
def get_resume(resume_id: int, user: models.User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    r = db.query(models.Resume).filter(models.Resume.id == resume_id,
                                       models.Resume.user_id == user.id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Resume not found")
    return _to_out(r)


@router.delete("/{resume_id}", response_model=schemas.MessageOut)
def delete_resume(resume_id: int, user: models.User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    r = db.query(models.Resume).filter(models.Resume.id == resume_id,
                                       models.Resume.user_id == user.id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Resume not found")
    # remove file from disk if present
    try:
        if r.file_path and os.path.exists(r.file_path):
            os.remove(r.file_path)
    except Exception:
        pass
    db.delete(r); db.commit()
    return schemas.MessageOut(message="Resume deleted")


@router.post("/{resume_id}/parse", response_model=schemas.ResumeOut)
def reparse(resume_id: int, user: models.User = Depends(get_current_user),
            db: Session = Depends(get_db)):
    r = db.query(models.Resume).filter(models.Resume.id == resume_id,
                                       models.Resume.user_id == user.id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Resume not found")
    if not r.file_path or not os.path.exists(r.file_path):
        raise HTTPException(status_code=404, detail="Resume file missing on disk")
    parsed = parse_resume(r.file_path)
    r.parsed_text = parsed["parsed_text"]
    r.structured_data = parsed["structured_data"]
    r.file_hash = parsed["file_hash"]
    db.commit(); db.refresh(r)
    return _to_out(r)


@router.get("/{resume_id}/versions", response_model=list)
def versions(resume_id: int, user: models.User = Depends(get_current_user),
             db: Session = Depends(get_db)):
    r = db.query(models.Resume).filter(models.Resume.id == resume_id,
                                       models.Resume.user_id == user.id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Resume not found")
    out = []
    for v in r.versions:
        out.append({"id": v.id, "job_id": v.job_id, "created_at": v.created_at,
                    "changes": v.changes_json})
    return out
