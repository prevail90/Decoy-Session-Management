from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from json import dumps
from time import sleep
from typing import Annotated
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.security import OAuth2PasswordBearer
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from .android_manager import get_android_provider
from .database import Base, engine, get_db
from .models import (
    AndroidSession,
    AuditEvent,
    Case,
    CaseAssignment,
    CaseStatus,
    EvidenceItem,
    EvidenceType,
    Note,
    NoteType,
    Persona,
    Role,
    SessionStatus,
    User,
    now_utc,
)
from .security import (
    create_access_token,
    decode_access_token,
    decrypt_text,
    encrypt_text,
    password_hash,
    verify_password,
    verify_totp,
)

app = FastAPI(title="Decoy Session Management System", version="0.1.0")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in __import__("os").getenv("CORS_ORIGINS", "*").split(",")],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class LoginRequest(BaseModel):
    email: str
    password: str
    mfa_code: str | None = None


class PersonaCreate(BaseModel):
    alias: str = Field(min_length=2)
    backstory: str = ""
    approved_talking_points: str = ""
    writing_style_notes: str = ""
    voice_video_behavior_notes: str = ""
    do_not_say_boundaries: str = ""
    escalation_rules: str = ""
    case_specific_notes: str = ""


class CaseCreate(BaseModel):
    case_number: str
    title: str
    legal_basis: str
    objective: str
    persona_id: str | None = None
    status: CaseStatus = CaseStatus.DRAFT


class AssignmentRequest(BaseModel):
    user_ids: list[str]


class NoteCreate(BaseModel):
    case_id: str
    note_type: NoteType
    body: str = Field(min_length=2)


class SessionStartRequest(BaseModel):
    case_id: str
    persona_id: str


class AndroidTapRequest(BaseModel):
    x: int = Field(ge=0, le=4096)
    y: int = Field(ge=0, le=4096)


class AndroidSwipeRequest(BaseModel):
    x1: int = Field(ge=0, le=4096)
    y1: int = Field(ge=0, le=4096)
    x2: int = Field(ge=0, le=4096)
    y2: int = Field(ge=0, le=4096)
    duration_ms: int = Field(default=300, ge=50, le=3000)


class AndroidKeyRequest(BaseModel):
    key: str


class AndroidTextRequest(BaseModel):
    text: str = Field(min_length=1, max_length=240)


def iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def audit(db: Session, request: Request, actor: User | None, action: str, target_type: str, target_id: str = "", details: dict | None = None) -> None:
    event = AuditEvent(
        actor_id=actor.id if actor else None,
        action=action,
        target_type=target_type,
        target_id=target_id,
        ip_address=request.client.host if request.client else "",
        device=request.headers.get("user-agent", "")[:400],
        details=dumps(details or {}, sort_keys=True),
    )
    db.add(event)
    db.commit()


def user_public(user: User) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "role": user.role.value,
        "mfa_enabled": bool(user.mfa_secret),
    }


def persona_public(persona: Persona) -> dict:
    return {
        "id": persona.id,
        "alias": persona.alias,
        "status": persona.status,
        "backstory": decrypt_text(persona.backstory_enc),
        "approved_talking_points": decrypt_text(persona.talking_points_enc),
        "writing_style_notes": decrypt_text(persona.writing_style_enc),
        "voice_video_behavior_notes": decrypt_text(persona.voice_video_notes_enc),
        "do_not_say_boundaries": decrypt_text(persona.boundaries_enc),
        "escalation_rules": decrypt_text(persona.escalation_rules_enc),
        "case_specific_notes": decrypt_text(persona.case_notes_enc),
        "created_at": iso(persona.created_at),
    }


def case_public(db: Session, case: Case) -> dict:
    assignments = db.scalars(select(CaseAssignment).where(CaseAssignment.case_id == case.id)).all()
    sessions = db.scalars(select(AndroidSession).where(AndroidSession.case_id == case.id)).all()
    return {
        "id": case.id,
        "case_number": case.case_number,
        "title": case.title,
        "legal_basis": case.legal_basis,
        "status": case.status.value,
        "persona_id": case.persona_id,
        "objective": decrypt_text(case.objective_enc),
        "retention_policy": case.retention_policy,
        "created_by_id": case.created_by_id,
        "created_at": iso(case.created_at),
        "updated_at": iso(case.updated_at),
        "assigned_user_ids": [item.user_id for item in assignments],
        "active_session_id": next((item.id for item in sessions if item.status == SessionStatus.RUNNING), None),
    }


def session_public(session: AndroidSession) -> dict:
    return {
        "id": session.id,
        "provider_session_id": session.provider_session_id,
        "case_id": session.case_id,
        "persona_id": session.persona_id,
        "status": session.status.value,
        "container_name": session.container_name,
        "screen_url": session.screen_url or (f"/api/android/sessions/{session.id}/screen.png" if session.status == SessionStatus.RUNNING else ""),
        "recording": session.recording,
        "started_at": iso(session.started_at),
        "stopped_at": iso(session.stopped_at),
        "destroyed_at": iso(session.destroyed_at),
    }


def note_public(note: Note) -> dict:
    return {
        "id": note.id,
        "case_id": note.case_id,
        "author_id": note.author_id,
        "author_name": note.author.display_name if note.author else "Unknown",
        "note_type": note.note_type.value,
        "body": decrypt_text(note.body_enc),
        "created_at": iso(note.created_at),
    }


def evidence_public(item: EvidenceItem) -> dict:
    return {
        "id": item.id,
        "case_id": item.case_id,
        "evidence_type": item.evidence_type.value,
        "title": item.title,
        "storage_key": item.storage_key,
        "sha256": item.sha256,
        "source": item.source,
        "created_by_id": item.created_by_id,
        "created_at": iso(item.created_at),
    }


def audit_public(item: AuditEvent) -> dict:
    return {
        "id": item.id,
        "actor_id": item.actor_id,
        "actor_name": item.actor.display_name if item.actor else "System",
        "action": item.action,
        "target_type": item.target_type,
        "target_id": item.target_id,
        "ip_address": item.ip_address,
        "device": item.device,
        "details": item.details,
        "created_at": iso(item.created_at),
    }


def current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    payload = decode_access_token(token)
    if not payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")
    user = db.get(User, payload.get("sub"))
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Inactive user")
    return user


def require_roles(*roles: Role):
    def dependency(user: Annotated[User, Depends(current_user)]) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient role")
        return user

    return dependency


def seed_data(db: Session) -> None:
    if db.scalar(select(User).where(User.email == "admin@dsms.local")):
        return
    admin = User(
        email="admin@dsms.local",
        display_name="Alex Morgan",
        role=Role.ADMIN,
        password_hash=password_hash("ChangeMe!234"),
    )
    supervisor = User(
        email="supervisor@dsms.local",
        display_name="Jamie Reyes",
        role=Role.SUPERVISOR,
        password_hash=password_hash("ChangeMe!234"),
    )
    text_operator = User(
        email="text@dsms.local",
        display_name="Riley Chen",
        role=Role.TEXT_OPERATOR,
        password_hash=password_hash("ChangeMe!234"),
    )
    voice_operator = User(
        email="voice@dsms.local",
        display_name="Jordan Kim",
        role=Role.VOICE_VIDEO_OPERATOR,
        password_hash=password_hash("ChangeMe!234"),
    )
    observer = User(
        email="observer@dsms.local",
        display_name="Sam Wilson",
        role=Role.OBSERVER,
        password_hash=password_hash("ChangeMe!234"),
    )
    persona = Persona(
        alias="Liam Carter",
        backstory_enc=encrypt_text("Freelance contractor with a technical background and cautious communication style."),
        talking_points_enc=encrypt_text("Stay within approved case objectives, ask clarifying questions, avoid promises or inducements."),
        writing_style_enc=encrypt_text("Brief, plain-language messages. Uses complete sentences and avoids slang escalation."),
        voice_video_notes_enc=encrypt_text("Calm tone, neutral pace, no identity claims beyond approved binder."),
        boundaries_enc=encrypt_text("Do not claim law enforcement status, do not offer payment, do not instruct illegal conduct."),
        escalation_rules_enc=encrypt_text("Escalate threats, requests to meet, identity challenges, or attempts to move off approved channels."),
        case_notes_enc=encrypt_text("Initial persona is approved for training/demo cases only."),
    )
    db.add_all([admin, supervisor, text_operator, voice_operator, observer, persona])
    db.flush()
    case = Case(
        case_number="OP-24-0715",
        title="Harborview Training Investigation",
        legal_basis="Written authorization / training scenario",
        status=CaseStatus.ACTIVE,
        persona_id=persona.id,
        objective_enc=encrypt_text("Demonstrate lawful evidence collection, supervisor oversight, and disposable Android session retention boundaries."),
        created_by_id=admin.id,
    )
    db.add(case)
    db.flush()
    for user in [admin, supervisor, text_operator, voice_operator, observer]:
        db.add(CaseAssignment(case_id=case.id, user_id=user.id, assignment_role=user.role))
    db.add(Note(case_id=case.id, author_id=supervisor.id, note_type=NoteType.SUPERVISOR_INSTRUCTION, body_enc=encrypt_text("Use only approved talking points and record all material operator decisions.")))
    db.add(EvidenceItem(case_id=case.id, evidence_type=EvidenceType.SESSION_EVENT, title="Case opened", source="system", created_by_id=admin.id))
    db.commit()


@app.on_event("startup")
def startup() -> None:
    last_error: Exception | None = None
    for _ in range(30):
        try:
            Base.metadata.create_all(bind=engine)
            last_error = None
            break
        except OperationalError as exc:
            last_error = exc
            sleep(1)
    if last_error:
        raise last_error
    db = next(get_db())
    try:
        seed_data(db)
    finally:
        db.close()


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "service": "dsms-api"}


@app.post("/api/auth/login")
def login(payload: LoginRequest, request: Request, db: Annotated[Session, Depends(get_db)]) -> dict:
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    if not user or not verify_password(payload.password, user.password_hash):
        audit(db, request, None, "login.failed", "user", payload.email)
        raise HTTPException(status_code=401, detail="Invalid credentials")
    if not verify_totp(user.mfa_secret, payload.mfa_code):
        audit(db, request, user, "login.mfa_failed", "user", user.id)
        raise HTTPException(status_code=401, detail="MFA code required")
    token = create_access_token(user.id, {"role": user.role.value})
    audit(db, request, user, "login.success", "user", user.id)
    return {"access_token": token, "token_type": "bearer", "user": user_public(user)}


@app.get("/api/me")
def me(user: Annotated[User, Depends(current_user)]) -> dict:
    return user_public(user)


@app.get("/api/bootstrap")
def bootstrap(user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> dict:
    cases = db.scalars(select(Case).order_by(Case.updated_at.desc())).all()
    personas = db.scalars(select(Persona).order_by(Persona.created_at.desc())).all()
    users = db.scalars(select(User).order_by(User.display_name)).all()
    sessions = db.scalars(select(AndroidSession).order_by(AndroidSession.started_at.desc().nullslast())).all()
    notes = db.scalars(select(Note).order_by(Note.created_at.desc()).limit(100)).all()
    evidence = db.scalars(select(EvidenceItem).order_by(EvidenceItem.created_at.desc()).limit(100)).all()
    audit_events = db.scalars(select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(100)).all()
    return {
        "user": user_public(user),
        "cases": [case_public(db, item) for item in cases],
        "personas": [persona_public(item) for item in personas],
        "users": [user_public(item) for item in users],
        "sessions": [session_public(item) for item in sessions],
        "notes": [note_public(item) for item in notes],
        "evidence": [evidence_public(item) for item in evidence],
        "audit": [audit_public(item) for item in audit_events],
        "policy": {
            "name": "Legal / consent policy",
            "status": "active",
            "recording_indicator_required": True,
            "retention_policy": "default-365-days",
            "platform_evasion_prohibited": True,
        },
    }


@app.post("/api/personas")
def create_persona(
    payload: PersonaCreate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(require_roles(Role.ADMIN, Role.SUPERVISOR, Role.CASE_MANAGER))],
) -> dict:
    persona = Persona(
        alias=payload.alias,
        backstory_enc=encrypt_text(payload.backstory),
        talking_points_enc=encrypt_text(payload.approved_talking_points),
        writing_style_enc=encrypt_text(payload.writing_style_notes),
        voice_video_notes_enc=encrypt_text(payload.voice_video_behavior_notes),
        boundaries_enc=encrypt_text(payload.do_not_say_boundaries),
        escalation_rules_enc=encrypt_text(payload.escalation_rules),
        case_notes_enc=encrypt_text(payload.case_specific_notes),
    )
    db.add(persona)
    db.commit()
    db.refresh(persona)
    audit(db, request, user, "persona.create", "persona", persona.id, {"alias": persona.alias})
    return persona_public(persona)


@app.post("/api/cases")
def create_case(
    payload: CaseCreate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(require_roles(Role.ADMIN, Role.SUPERVISOR, Role.CASE_MANAGER))],
) -> dict:
    case = Case(
        case_number=payload.case_number,
        title=payload.title,
        legal_basis=payload.legal_basis,
        status=payload.status,
        persona_id=payload.persona_id,
        objective_enc=encrypt_text(payload.objective),
        created_by_id=user.id,
        updated_at=now_utc(),
    )
    db.add(case)
    db.flush()
    db.add(CaseAssignment(case_id=case.id, user_id=user.id, assignment_role=user.role))
    db.commit()
    db.refresh(case)
    audit(db, request, user, "case.create", "case", case.id, {"case_number": case.case_number})
    return case_public(db, case)


@app.post("/api/cases/{case_id}/assign")
def assign_case(
    case_id: str,
    payload: AssignmentRequest,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(require_roles(Role.ADMIN, Role.SUPERVISOR, Role.CASE_MANAGER))],
) -> dict:
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    for user_id in payload.user_ids:
        assignee = db.get(User, user_id)
        if assignee and not db.scalar(select(CaseAssignment).where(CaseAssignment.case_id == case_id, CaseAssignment.user_id == user_id)):
            db.add(CaseAssignment(case_id=case_id, user_id=user_id, assignment_role=assignee.role))
    case.updated_at = now_utc()
    db.commit()
    audit(db, request, user, "case.assign_operators", "case", case.id, {"user_ids": payload.user_ids})
    return case_public(db, case)


@app.post("/api/android/sessions")
def start_android_session(
    payload: SessionStartRequest,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(require_roles(Role.ADMIN, Role.SUPERVISOR, Role.CASE_MANAGER))],
) -> dict:
    case = db.get(Case, payload.case_id)
    persona = db.get(Persona, payload.persona_id)
    if not case or not persona:
        raise HTTPException(status_code=404, detail="Case or persona not found")
    try:
        provider_launch = get_android_provider().start(case.id, persona.id)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    session = AndroidSession(
        provider_session_id=provider_launch.provider_session_id,
        case_id=case.id,
        persona_id=persona.id,
        status=SessionStatus.RUNNING,
        container_name=provider_launch.container_name,
        screen_url=provider_launch.screen_url,
        started_at=now_utc(),
    )
    case.status = CaseStatus.ACTIVE
    case.updated_at = now_utc()
    db.add(session)
    db.add(EvidenceItem(case_id=case.id, evidence_type=EvidenceType.SESSION_EVENT, title="Android session started", source="android", created_by_id=user.id))
    db.commit()
    db.refresh(session)
    audit(db, request, user, "android.start", "android_session", session.id, {"case_id": case.id, "persona_id": persona.id})
    return session_public(session)


@app.post("/api/android/sessions/{session_id}/stop")
def stop_android_session(
    session_id: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(require_roles(Role.ADMIN, Role.SUPERVISOR, Role.CASE_MANAGER))],
) -> dict:
    session = db.get(AndroidSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        get_android_provider().stop(session.provider_session_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    session.status = SessionStatus.STOPPED
    session.recording = False
    session.stopped_at = now_utc()
    db.add(EvidenceItem(case_id=session.case_id, evidence_type=EvidenceType.SESSION_EVENT, title="Android session stopped", source="android", created_by_id=user.id))
    db.commit()
    audit(db, request, user, "android.stop", "android_session", session.id)
    return session_public(session)


@app.post("/api/android/sessions/{session_id}/destroy")
def destroy_android_session(
    session_id: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(require_roles(Role.ADMIN, Role.SUPERVISOR, Role.CASE_MANAGER))],
) -> dict:
    session = db.get(AndroidSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        get_android_provider().destroy(session.provider_session_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    session.status = SessionStatus.DESTROYED
    session.recording = False
    session.destroyed_at = now_utc()
    db.add(EvidenceItem(case_id=session.case_id, evidence_type=EvidenceType.SESSION_EVENT, title="Disposable Android data destroyed", source="android", created_by_id=user.id))
    db.commit()
    audit(db, request, user, "android.destroy", "android_session", session.id)
    return session_public(session)


@app.post("/api/android/sessions/{session_id}/recording/start")
def start_recording(session_id: str, request: Request, db: Annotated[Session, Depends(get_db)], user: Annotated[User, Depends(current_user)]) -> dict:
    session = db.get(AndroidSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    session.recording = True
    item = EvidenceItem(case_id=session.case_id, evidence_type=EvidenceType.SCREEN_RECORDING, title="Screen recording started", source="ffmpeg", created_by_id=user.id)
    db.add(item)
    db.commit()
    audit(db, request, user, "recording.start", "android_session", session.id)
    return {"session": session_public(session), "evidence": evidence_public(item)}


@app.post("/api/android/sessions/{session_id}/recording/stop")
def stop_recording(session_id: str, request: Request, db: Annotated[Session, Depends(get_db)], user: Annotated[User, Depends(current_user)]) -> dict:
    session = db.get(AndroidSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    session.recording = False
    synthetic = f"{session.id}:{datetime.now(timezone.utc).isoformat()}".encode()
    item = EvidenceItem(
        case_id=session.case_id,
        evidence_type=EvidenceType.SCREEN_RECORDING,
        title="Screen recording finalized",
        storage_key=f"cases/{session.case_id}/recordings/{session.id}.mp4",
        sha256=sha256(synthetic).hexdigest(),
        source="ffmpeg",
        created_by_id=user.id,
    )
    db.add(item)
    db.commit()
    audit(db, request, user, "recording.stop", "android_session", session.id, {"sha256": item.sha256})
    return {"session": session_public(session), "evidence": evidence_public(item)}


@app.post("/api/android/sessions/{session_id}/screenshot")
def capture_screenshot(session_id: str, request: Request, db: Annotated[Session, Depends(get_db)], user: Annotated[User, Depends(current_user)]) -> dict:
    session = db.get(AndroidSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    synthetic = f"screenshot:{session.id}:{datetime.now(timezone.utc).isoformat()}".encode()
    item = EvidenceItem(
        case_id=session.case_id,
        evidence_type=EvidenceType.SCREENSHOT,
        title="Android screenshot captured",
        storage_key=f"cases/{session.case_id}/screenshots/{session.id}-{int(datetime.now().timestamp())}.png",
        sha256=sha256(synthetic).hexdigest(),
        source="android",
        created_by_id=user.id,
    )
    db.add(item)
    db.commit()
    audit(db, request, user, "evidence.screenshot", "android_session", session.id, {"sha256": item.sha256})
    return evidence_public(item)


@app.get("/api/android/sessions/{session_id}/screen.png")
def android_screen_png(session_id: str, db: Annotated[Session, Depends(get_db)], user: Annotated[User, Depends(current_user)]) -> Response:
    session = db.get(AndroidSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if session.status != SessionStatus.RUNNING:
        raise HTTPException(status_code=409, detail="Android session is not running")
    try:
        content = get_android_provider().screen_png(session.provider_session_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return Response(content=content, media_type="image/png", headers={"Cache-Control": "no-store"})


def running_android_session(db: Session, session_id: str) -> AndroidSession:
    session = db.get(AndroidSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if session.status != SessionStatus.RUNNING:
        raise HTTPException(status_code=409, detail="Android session is not running")
    return session


@app.post("/api/android/sessions/{session_id}/tap")
def android_tap(session_id: str, payload: AndroidTapRequest, request: Request, db: Annotated[Session, Depends(get_db)], user: Annotated[User, Depends(current_user)]) -> dict:
    session = running_android_session(db, session_id)
    try:
        get_android_provider().tap(session.provider_session_id, payload.x, payload.y)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    audit(db, request, user, "android.control.tap", "android_session", session.id, {"x": payload.x, "y": payload.y})
    return {"ok": True}


@app.post("/api/android/sessions/{session_id}/swipe")
def android_swipe(session_id: str, payload: AndroidSwipeRequest, request: Request, db: Annotated[Session, Depends(get_db)], user: Annotated[User, Depends(current_user)]) -> dict:
    session = running_android_session(db, session_id)
    try:
        get_android_provider().swipe(session.provider_session_id, payload.x1, payload.y1, payload.x2, payload.y2, payload.duration_ms)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    audit(db, request, user, "android.control.swipe", "android_session", session.id, payload.model_dump())
    return {"ok": True}


@app.post("/api/android/sessions/{session_id}/key")
def android_key(session_id: str, payload: AndroidKeyRequest, request: Request, db: Annotated[Session, Depends(get_db)], user: Annotated[User, Depends(current_user)]) -> dict:
    session = running_android_session(db, session_id)
    try:
        get_android_provider().keyevent(session.provider_session_id, payload.key)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    audit(db, request, user, "android.control.key", "android_session", session.id, {"key": payload.key})
    return {"ok": True}


@app.post("/api/android/sessions/{session_id}/text")
def android_text(session_id: str, payload: AndroidTextRequest, request: Request, db: Annotated[Session, Depends(get_db)], user: Annotated[User, Depends(current_user)]) -> dict:
    session = running_android_session(db, session_id)
    try:
        get_android_provider().text(session.provider_session_id, payload.text)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    audit(db, request, user, "android.control.text", "android_session", session.id, {"length": len(payload.text)})
    return {"ok": True}


@app.post("/api/notes")
def create_note(payload: NoteCreate, request: Request, db: Annotated[Session, Depends(get_db)], user: Annotated[User, Depends(current_user)]) -> dict:
    case = db.get(Case, payload.case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    note = Note(case_id=case.id, author_id=user.id, note_type=payload.note_type, body_enc=encrypt_text(payload.body))
    db.add(note)
    db.add(EvidenceItem(case_id=case.id, evidence_type=EvidenceType.OPERATOR_NOTE, title=f"Immutable note: {payload.note_type.value}", source="operator", created_by_id=user.id))
    db.commit()
    db.refresh(note)
    audit(db, request, user, "note.create", "case", case.id, {"note_type": payload.note_type.value})
    return note_public(note)


@app.get("/api/evidence/export/{case_id}")
def export_evidence(case_id: str, request: Request, db: Annotated[Session, Depends(get_db)], user: Annotated[User, Depends(current_user)]) -> Response:
    case = db.get(Case, case_id)
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    persona = db.get(Persona, case.persona_id) if case.persona_id else None
    payloads = {
        "case.json": case_public(db, case),
        "persona.json": persona_public(persona) if persona else {},
        "sessions.json": [session_public(item) for item in db.scalars(select(AndroidSession).where(AndroidSession.case_id == case_id)).all()],
        "notes.json": [note_public(item) for item in db.scalars(select(Note).where(Note.case_id == case_id).order_by(Note.created_at)).all()],
        "evidence.json": [evidence_public(item) for item in db.scalars(select(EvidenceItem).where(EvidenceItem.case_id == case_id).order_by(EvidenceItem.created_at)).all()],
        "audit.json": [audit_public(item) for item in db.scalars(select(AuditEvent).order_by(AuditEvent.created_at)).all() if item.target_id == case_id or item.target_type in {"android_session", "case"}],
    }
    checksums: dict[str, str] = {}
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        for name, value in payloads.items():
            blob = dumps(value, indent=2, sort_keys=True).encode()
            archive.writestr(name, blob)
            checksums[name] = sha256(blob).hexdigest()
        manifest = dumps(checksums, indent=2, sort_keys=True).encode()
        archive.writestr("SHA256SUMS.json", manifest)
    buffer.seek(0)
    evidence = EvidenceItem(case_id=case_id, evidence_type=EvidenceType.EXPORT, title="Evidence package exported", source="export", created_by_id=user.id)
    db.add(evidence)
    db.commit()
    audit(db, request, user, "evidence.export", "case", case_id, {"files": list(payloads.keys())})
    return StreamingResponse(
        buffer,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{case.case_number}-evidence.zip"'},
    )


@app.get("/api/android/mock-screen/{screen_id}")
def mock_screen(screen_id: str) -> Response:
    svg = f"""
    <svg xmlns="http://www.w3.org/2000/svg" width="390" height="780" viewBox="0 0 390 780">
      <rect width="390" height="780" rx="32" fill="#101820"/>
      <rect x="22" y="46" width="346" height="688" rx="22" fill="#eef5f4"/>
      <rect x="22" y="46" width="346" height="64" rx="22" fill="#16323b"/>
      <text x="42" y="86" fill="#fff" font-family="Arial" font-size="22" font-weight="700">Authorized Session</text>
      <circle cx="336" cy="78" r="7" fill="#17a673"/>
      <rect x="42" y="140" width="306" height="88" rx="10" fill="#ffffff" stroke="#c9d8d6"/>
      <text x="62" y="176" fill="#13313a" font-family="Arial" font-size="17" font-weight="700">Disposable Android Workspace</text>
      <text x="62" y="202" fill="#557176" font-family="Arial" font-size="13">Screen {screen_id} - mock provider</text>
      <rect x="42" y="252" width="306" height="310" rx="10" fill="#ffffff" stroke="#c9d8d6"/>
      <text x="62" y="292" fill="#557176" font-family="Arial" font-size="14">scrcpy/WebRTC gateway view attaches here.</text>
      <text x="62" y="324" fill="#a04432" font-family="Arial" font-size="14">No device spoofing or platform evasion.</text>
      <rect x="64" y="610" width="262" height="44" rx="8" fill="#0b7f7a"/>
      <text x="136" y="638" fill="#fff" font-family="Arial" font-size="14" font-weight="700">Operator Console</text>
    </svg>
    """
    return Response(content=svg, media_type="image/svg+xml")
