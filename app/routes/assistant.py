"""AI Sales/Interview Coach — profile & knowledge base CRUD API.

All endpoints require authentication. Profile ownership is enforced in
every query via .eq("user_id", user_id) since the backend uses the
service-role Supabase client (RLS is a safety net, not a primary
defense).

Routes:
    GET    /api/assistant/profiles
    POST   /api/assistant/profiles
    PUT    /api/assistant/profiles/{id}
    DELETE /api/assistant/profiles/{id}
    GET    /api/assistant/profiles/{id}/knowledge
    POST   /api/assistant/profiles/{id}/knowledge
    PUT    /api/assistant/knowledge/{id}
    DELETE /api/assistant/knowledge/{id}
    GET    /api/assistant/profiles/active?mode=interview|sales
    POST   /api/assistant/profiles/{id}/parse-cv
"""
import io
import logging
import os
import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from app.middleware.auth import require_auth
from app.services.access_control import require_service, Service
from app.services.supabase_client import get_supabase_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


# ── Pydantic models ─────────────────────────────────────────────────


# 'voice' (Feature 3 — Voice Agent) is a configurable agent persona and has its
# OWN sections (voice_role/instructions/knowledge/greeting/guardrails), NOT the
# interview coach's. See db/migrations/16_voice_knowledge_sections.sql.
VALID_MODES = ("interview", "sales", "discovery", "voice")
VALID_SECTIONS = (
    "experience", "skills", "about_me", "achievements",
    "product", "pricing", "objections", "case_studies", "projects", "free_text",
    "voice_role", "voice_instructions", "voice_knowledge",
    "voice_greeting", "voice_guardrails",
)


class ProfileCreate(BaseModel):
    mode: Literal["interview", "sales", "discovery", "voice"]
    name: str = Field(..., min_length=1, max_length=200)
    is_active: bool = False


class ProfileUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    is_active: Optional[bool] = None


class KnowledgeCreate(BaseModel):
    # content has no min_length so the user can create an empty section
    # placeholder and fill it in. (The DB CHECK constraint on section
    # is the actual data-integrity gate.)
    section: Literal[
        "experience", "skills", "about_me", "achievements",
        "product", "pricing", "objections", "case_studies", "projects", "free_text",
        "voice_role", "voice_instructions", "voice_knowledge",
        "voice_greeting", "voice_guardrails",
    ]
    content: str = ""
    sort_order: int = 0


class KnowledgeUpdate(BaseModel):
    content: str = Field(..., min_length=1)
    sort_order: Optional[int] = None


# ── Helpers ─────────────────────────────────────────────────────────


def _user_id(payload: dict) -> str:
    """Extract user_id from a require_auth payload; raise if missing."""
    uid = payload.get("sub")
    if not uid:
        raise HTTPException(status_code=401, detail="Invalid token payload")
    return uid


def _deactivate_others(client, user_id: str, mode: str, keep_id: Optional[str] = None) -> None:
    """Set is_active=False for all profiles of (user_id, mode) except keep_id.

    Best-effort. A failure here is logged but does not fail the request —
    the user's intent (to make *this* profile active) is the source of
    truth. Worst case is two profiles briefly marked active.
    """
    try:
        q = (
            client.from_("assistant_profiles")
            .update({"is_active": False})
            .eq("user_id", user_id)
            .eq("mode", mode)
        )
        if keep_id:
            q = q.neq("id", keep_id)
        q.execute()
    except Exception as e:
        logger.warning(f"[assistant] cascade-deactivate failed for {user_id}/{mode}: {e}")


def _get_owned_profile(client, profile_id: str, user_id: str) -> dict:
    """Fetch a profile and verify ownership. Returns the row dict.

    Raises 404 if the profile doesn't exist OR doesn't belong to the user
    (deliberately same status — don't leak existence of others' profiles).
    """
    try:
        res = (
            client.from_("assistant_profiles")
            .select("*")
            .eq("id", profile_id)
            .eq("user_id", user_id)
            .maybe_single()
            .execute()
        )
    except Exception as e:
        logger.error(f"[assistant] profile fetch failed: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch profile")

    row = getattr(res, "data", None)
    if not row:
        raise HTTPException(status_code=404, detail="Profile not found")
    return row


# ── Profile endpoints ───────────────────────────────────────────────


# Live Coach gate: Pro-only (per Pricing.tsx — "AI assistance — Interview, Sales &
# Discovery Call" is listed under the Pro plan). Trial users are NOT included.
# All 9 endpoints on this router are gated uniformly so a non-Pro user gets a
# consistent 403 instead of partial access.
_LIVE_COACH_GATE = require_service(Service.LIVE_COACH)


@router.get("/profiles")
async def list_profiles(user: dict = Depends(_LIVE_COACH_GATE)):
    """List all profiles for the current user, across both modes."""
    user_id = _user_id(user)
    client = get_supabase_client()
    try:
        res = (
            client.from_("assistant_profiles")
            .select("*")
            .eq("user_id", user_id)
            .order("mode", desc=False)
            .order("is_active", desc=True)
            .order("created_at", desc=False)
            .execute()
        )
    except Exception as e:
        logger.error(f"[assistant] list_profiles failed: {e}")
        raise HTTPException(status_code=500, detail="Failed to list profiles")
    return {"profiles": getattr(res, "data", None) or []}


@router.post("/profiles")
async def create_profile(body: ProfileCreate, user: dict = Depends(_LIVE_COACH_GATE)):
    """Create a new profile. If is_active=true, deactivate other profiles
    of the same mode for this user first."""
    user_id = _user_id(user)
    client = get_supabase_client()

    # One profile per (user, mode): a user gets exactly one interview
    # profile and one sales profile. Enforced at the DB level by the
    # assistant_profiles_user_mode_key unique constraint; we pre-check
    # here to return a clean 409 instead of a raw constraint error.
    try:
        existing = (
            client.from_("assistant_profiles")
            .select("id")
            .eq("user_id", user_id)
            .eq("mode", body.mode)
            .maybe_single()
            .execute()
        )
        if getattr(existing, "data", None):
            raise HTTPException(
                status_code=409,
                detail=f"You already have a {body.mode} profile. Edit it instead of creating a new one.",
            )
    except HTTPException:
        raise
    except Exception as e:
        # maybe_single() raises if zero rows on some supabase-py versions —
        # treat "no existing profile" as the green path.
        logger.debug(f"[assistant] create_profile existence check non-fatal: {e}")

    if body.is_active:
        _deactivate_others(client, user_id, body.mode)

    try:
        # supabase-py 2.16: .insert() returns SyncQueryRequestBuilder
        # which only has .execute(). The default returning='representation'
        # puts the inserted rows in res.data as a list. We must NOT
        # chain .select() / .single() here — they don't exist on the
        # builder returned by .insert().
        res = (
            client.from_("assistant_profiles")
            .insert({
                "user_id": user_id,
                "mode": body.mode,
                "name": body.name.strip(),
                "is_active": body.is_active,
            })
            .execute()
        )
    except Exception as e:
        # Unique-constraint race: another request created the profile
        # between our check and insert. Surface as 409, not 500.
        if "assistant_profiles_user_mode_key" in str(e) or "duplicate key" in str(e).lower():
            raise HTTPException(
                status_code=409,
                detail=f"You already have a {body.mode} profile. Edit it instead of creating a new one.",
            )
        logger.error(f"[assistant] create_profile failed: {e}")
        raise HTTPException(status_code=500, detail="Failed to create profile")

    data = getattr(res, "data", None) or []
    return data[0] if data else {}


@router.put("/profiles/{profile_id}")
async def update_profile(profile_id: uuid.UUID, body: ProfileUpdate, user: dict = Depends(_LIVE_COACH_GATE)):
    """Update a profile's name and/or is_active. Verifies ownership first.

    When toggling is_active to true, cascades the deactivate to other
    profiles of the same mode for this user.
    """
    profile_id = str(profile_id)  # FastAPI validated the UUID format (422 on bad input)
    user_id = _user_id(user)
    client = get_supabase_client()

    existing = _get_owned_profile(client, profile_id, user_id)
    mode = existing["mode"]

    updates = {}
    if body.name is not None:
        updates["name"] = body.name.strip()
    if body.is_active is not None and body.is_active != existing.get("is_active"):
        updates["is_active"] = body.is_active
        if body.is_active:
            _deactivate_others(client, user_id, mode, keep_id=profile_id)

    if not updates:
        return existing  # nothing to do

    try:
        # supabase-py 2.16: .update() returns SyncFilterRequestBuilder
        # which has filter methods (.eq etc.) and .execute(), but no
        # .select() / .single(). The default returning='representation'
        # puts the updated rows in res.data as a list.
        res = (
            client.from_("assistant_profiles")
            .update(updates)
            .eq("id", profile_id)
            .eq("user_id", user_id)
            .execute()
        )
    except Exception as e:
        logger.error(f"[assistant] update_profile failed: {e}")
        raise HTTPException(status_code=500, detail="Failed to update profile")

    data = getattr(res, "data", None) or []
    return data[0] if data else existing  # fall back to pre-update row if no data returned


@router.delete("/profiles/{profile_id}")
async def delete_profile(profile_id: uuid.UUID, user: dict = Depends(_LIVE_COACH_GATE)):
    """Delete a profile and (via FK cascade) all its knowledge sections."""
    profile_id = str(profile_id)  # FastAPI validated the UUID format (422 on bad input)
    user_id = _user_id(user)
    client = get_supabase_client()

    # Verify ownership before delete — returns 404 if not owned.
    _get_owned_profile(client, profile_id, user_id)

    try:
        client.from_("assistant_profiles").delete().eq("id", profile_id).eq(
            "user_id", user_id
        ).execute()
    except Exception as e:
        logger.error(f"[assistant] delete_profile failed: {e}")
        raise HTTPException(status_code=500, detail="Failed to delete profile")

    return {"status": "deleted", "id": profile_id}


# ── Knowledge endpoints ─────────────────────────────────────────────


@router.get("/profiles/{profile_id}/knowledge")
async def list_knowledge(profile_id: uuid.UUID, user: dict = Depends(_LIVE_COACH_GATE)):
    """List all knowledge sections for a profile. Verifies profile ownership."""
    profile_id = str(profile_id)  # FastAPI validated the UUID format (422 on bad input)
    user_id = _user_id(user)
    client = get_supabase_client()
    _get_owned_profile(client, profile_id, user_id)

    try:
        res = (
            client.from_("assistant_knowledge")
            .select("*")
            .eq("profile_id", profile_id)
            .order("sort_order", desc=False)
            .order("created_at", desc=False)
            .execute()
        )
    except Exception as e:
        logger.error(f"[assistant] list_knowledge failed: {e}")
        raise HTTPException(status_code=500, detail="Failed to list knowledge")

    return {"knowledge": getattr(res, "data", None) or []}


@router.post("/profiles/{profile_id}/knowledge")
async def create_knowledge(profile_id: uuid.UUID, body: KnowledgeCreate, user: dict = Depends(_LIVE_COACH_GATE)):
    """Add a knowledge section to a profile. Verifies profile ownership."""
    profile_id = str(profile_id)  # FastAPI validated the UUID format (422 on bad input)
    user_id = _user_id(user)
    client = get_supabase_client()
    _get_owned_profile(client, profile_id, user_id)

    try:
        # supabase-py 2.16: same constraint as create_profile —
        # .insert() returns a builder with only .execute(). The default
        # returning='representation' puts the inserted row in res.data.
        res = (
            client.from_("assistant_knowledge")
            .insert({
                "profile_id": profile_id,
                "section": body.section,
                "content": body.content,
                "sort_order": body.sort_order,
            })
            .execute()
        )
    except Exception as e:
        logger.error(f"[assistant] create_knowledge failed: {e}")
        raise HTTPException(status_code=500, detail="Failed to create knowledge section")

    data = getattr(res, "data", None) or []
    return data[0] if data else {}


@router.put("/knowledge/{knowledge_id}")
async def update_knowledge(knowledge_id: uuid.UUID, body: KnowledgeUpdate, user: dict = Depends(_LIVE_COACH_GATE)):
    """Update a knowledge section's content and/or sort_order.

    Verifies the section belongs to a profile owned by the user (via
    a join-style fetch)."""
    knowledge_id = str(knowledge_id)  # FastAPI validated the UUID format (422 on bad input)
    user_id = _user_id(user)
    client = get_supabase_client()

    # Fetch the knowledge row joined to its profile to check ownership.
    try:
        fetch = (
            client.from_("assistant_knowledge")
            .select("id, profile_id, assistant_profiles!inner(user_id)")
            .eq("id", knowledge_id)
            .maybe_single()
            .execute()
        )
    except Exception as e:
        logger.error(f"[assistant] knowledge ownership check failed: {e}")
        raise HTTPException(status_code=500, detail="Failed to update knowledge")

    row = getattr(fetch, "data", None)
    if not row:
        raise HTTPException(status_code=404, detail="Knowledge section not found")

    # Supabase returns the join as a nested object on the row.
    profile_info = row.get("assistant_profiles")
    if not profile_info or profile_info.get("user_id") != user_id:
        raise HTTPException(status_code=404, detail="Knowledge section not found")

    updates = {"content": body.content}
    if body.sort_order is not None:
        updates["sort_order"] = body.sort_order

    try:
        # supabase-py 2.16: same constraint as update_profile —
        # .update() returns SyncFilterRequestBuilder with no .select()
        # or .single(). The default returning='representation' puts
        # the updated row in res.data as a list.
        res = (
            client.from_("assistant_knowledge")
            .update(updates)
            .eq("id", knowledge_id)
            .execute()
        )
    except Exception as e:
        logger.error(f"[assistant] update_knowledge failed: {e}")
        raise HTTPException(status_code=500, detail="Failed to update knowledge")

    data = getattr(res, "data", None) or []
    return data[0] if data else {}


@router.delete("/knowledge/{knowledge_id}")
async def delete_knowledge(knowledge_id: uuid.UUID, user: dict = Depends(_LIVE_COACH_GATE)):
    """Delete a knowledge section. Verifies ownership via profile join."""
    knowledge_id = str(knowledge_id)  # FastAPI validated the UUID format (422 on bad input)
    user_id = _user_id(user)
    client = get_supabase_client()

    # Same ownership check as update.
    try:
        fetch = (
            client.from_("assistant_knowledge")
            .select("id, assistant_profiles!inner(user_id)")
            .eq("id", knowledge_id)
            .maybe_single()
            .execute()
        )
    except Exception as e:
        logger.error(f"[assistant] knowledge ownership check failed: {e}")
        raise HTTPException(status_code=500, detail="Failed to delete knowledge")

    row = getattr(fetch, "data", None)
    if not row:
        raise HTTPException(status_code=404, detail="Knowledge section not found")

    profile_info = row.get("assistant_profiles")
    if not profile_info or profile_info.get("user_id") != user_id:
        raise HTTPException(status_code=404, detail="Knowledge section not found")

    try:
        client.from_("assistant_knowledge").delete().eq("id", knowledge_id).execute()
    except Exception as e:
        logger.error(f"[assistant] delete_knowledge failed: {e}")
        raise HTTPException(status_code=500, detail="Failed to delete knowledge")

    return {"status": "deleted", "id": knowledge_id}


# ── Active profile lookup ───────────────────────────────────────────


@router.get("/profiles/active")
async def get_active_profile(
    mode: str = Query(..., pattern="^(interview|sales|discovery)$"),
    user: dict = Depends(_LIVE_COACH_GATE),
):
    """Return the active profile for (user, mode) plus all its knowledge.

    Used by the coach service at session start. Returns {profile: null,
    knowledge: []} if no active profile exists for the given mode —
    callers handle null as "no coach configured".
    """
    user_id = _user_id(user)
    client = get_supabase_client()

    try:
        prof_res = (
            client.from_("assistant_profiles")
            .select("*")
            .eq("user_id", user_id)
            .eq("mode", mode)
            .eq("is_active", True)
            .maybe_single()
            .execute()
        )
    except Exception as e:
        logger.error(f"[assistant] get_active_profile fetch failed: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch active profile")

    profile = getattr(prof_res, "data", None)
    knowledge = []

    if profile:
        try:
            know_res = (
                client.from_("assistant_knowledge")
                .select("*")
                .eq("profile_id", profile["id"])
                .order("sort_order", desc=False)
                .order("created_at", desc=False)
                .execute()
            )
            knowledge = getattr(know_res, "data", None) or []
        except Exception as e:
            logger.error(f"[assistant] active knowledge fetch failed: {e}")
            # Profile exists, knowledge failed — return what we have.
            knowledge = []

    return {"profile": profile, "knowledge": knowledge}


# ── CV upload & AI extraction ───────────────────────────────────────

CV_MAX_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB
CV_MIN_TEXT_CHARS = 100              # below this we treat the file as unreadable
ALLOWED_CV_EXTENSIONS = {".pdf", ".docx"}


def _extract_pdf_text(data: bytes) -> str:
    """Extract plain text from a PDF byte buffer. Requires pypdf."""
    try:
        from pypdf import PdfReader
    except ImportError:
        raise HTTPException(status_code=500, detail="PDF parsing library not available")
    reader = PdfReader(io.BytesIO(data))
    parts = []
    for page in reader.pages:
        text = page.extract_text()
        if text:
            parts.append(text)
    return "\n".join(parts)


def _extract_docx_text(data: bytes) -> str:
    """Extract plain text from a DOCX byte buffer. Requires python-docx."""
    try:
        from docx import Document
    except ImportError:
        raise HTTPException(status_code=500, detail="DOCX parsing library not available")
    doc = Document(io.BytesIO(data))
    return "\n".join(p.text for p in doc.paragraphs if p.text.strip())


@router.post("/profiles/{profile_id}/parse-cv")
async def parse_cv(
    profile_id: uuid.UUID,
    file: UploadFile = File(...),
    user: dict = Depends(_LIVE_COACH_GATE),
):
    """Upload a CV/resume (PDF or DOCX) and extract sections using Ollama.

    - Validates file extension (.pdf / .docx) and size (≤ 5 MB).
    - Extracts raw text in-memory — the file is NOT saved to disk.
    - Calls OllamaProcessor.parse_cv_to_sections() to return structured JSON.
    - Does NOT write to assistant_knowledge — the caller decides what to save.

    Returns:
        {"sections": {"experience": "...", "skills": "...", ...}}
    """
    profile_id = str(profile_id)  # FastAPI validated the UUID format (422 on bad input)
    user_id = _user_id(user)
    client = get_supabase_client()

    # Verify the profile exists and belongs to this user.
    _get_owned_profile(client, profile_id, user_id)

    # ── Validate file ──────────────────────────────────────────────
    filename = (file.filename or "").strip()
    _, ext = os.path.splitext(filename.lower())
    if ext not in ALLOWED_CV_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ext}'. Please upload a .pdf or .docx file.",
        )

    raw = await file.read()

    if len(raw) == 0:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")

    if len(raw) > CV_MAX_SIZE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File is too large ({len(raw) // 1024} KB). Maximum allowed size is 5 MB.",
        )

    # ── Extract text ───────────────────────────────────────────────
    try:
        if ext == ".pdf":
            cv_text = _extract_pdf_text(raw)
        else:
            cv_text = _extract_docx_text(raw)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[assistant] CV text extraction failed: {e}")
        raise HTTPException(
            status_code=422,
            detail="Failed to read the file. Make sure it is not password-protected or corrupted.",
        )

    # Guard against image-only PDFs and other near-empty extractions.
    if len(cv_text.strip()) < CV_MIN_TEXT_CHARS:
        raise HTTPException(
            status_code=422,
            detail=(
                "Couldn't read text from this file — it may be a scanned image PDF with no "
                "text layer. Try a text-based PDF or copy-paste your CV content instead."
            ),
        )

    # ── Call Ollama ────────────────────────────────────────────────
    try:
        from app.services.ollama_processor import OllamaProcessor
        from app.services.exceptions import OllamaProcessorError

        processor = OllamaProcessor()
        from starlette.concurrency import run_in_threadpool
        sections = await run_in_threadpool(processor.parse_cv_to_sections, cv_text)
    except Exception as e:
        logger.error(f"[assistant] CV Ollama extraction failed: {e}")
        raise HTTPException(
            status_code=503,
            detail="Couldn't process this CV — the AI model timed out or failed. Please try again.",
        )

    logger.info(
        f"[assistant] CV parsed for profile {profile_id}: "
        f"filled={[k for k, v in sections.items() if v]}"
    )
    return {"sections": sections}
