"""Chat streaming (POST SSE) and single-session management endpoints."""

import json
from collections import defaultdict
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from langgraph.checkpoint.base import BaseCheckpointSaver
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.checkpointer import get_checkpointer, purge_checkpointer_threads
from app.agent.graph import AgentDependencies, build_agent_graph
from app.agent.guardrails import validate_chat_input
from app.agent.llm import AgentLLMClient, CloudAgentLLMClient
from app.agent.retrieval import NeonHybridRetriever, Retriever
from app.agent.schemas import (
    ChatMessageView,
    ChatStreamRequest,
    ContextUsage,
    SessionResponse,
)
from app.agent.state import build_turn_input
from app.agent.tools import ExternalToolRunner, PolicyGatedToolRunner
from app.auth.dependencies import get_current_user
from app.auth.service import deactivate_user_chat_sessions
from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.core.rate_limit import limiter
from app.db.models import ChatSession, User
from app.db.session import get_db_session
from app.ingestion.embeddings import GeminiEmbeddingClient
from app.services.audit import get_client_ip, record_audit_event

router = APIRouter(prefix="/chat", tags=["chat"])
logger = get_logger(__name__)

MAX_CONCURRENT_SSE_PER_USER = 2
_active_sse_streams: dict[UUID, int] = defaultdict(int)


@dataclass(slots=True)
class ChatRuntime:
    """Injected runtime collaborators for chat streaming and session retrieval."""

    llm: AgentLLMClient
    retriever: Retriever
    tool_runner: ExternalToolRunner
    checkpointer: BaseCheckpointSaver[Any]


def get_chat_runtime(settings: Annotated[Settings, Depends(get_settings)]) -> ChatRuntime:
    """Build default production ChatRuntime backed by Gemini/OpenRouter and NeonDB."""
    embedder = GeminiEmbeddingClient(settings)
    return ChatRuntime(
        llm=CloudAgentLLMClient(settings),
        retriever=NeonHybridRetriever(embedder=embedder, settings=settings),
        tool_runner=PolicyGatedToolRunner(settings),
        checkpointer=get_checkpointer(),
    )


def format_sse_event(event: str, data: dict[str, Any]) -> str:
    """Format an SSE frame with explicit event type and JSON payload."""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _request_id(request: Request) -> str:
    return str(getattr(request.state, "request_id", "unknown"))


async def _resolve_or_create_session(
    session: AsyncSession,
    *,
    user_id: UUID,
    requested_thread_id: UUID | None,
    request_id: str,
    ip_address: str,
    settings: Settings,
) -> ChatSession:
    if requested_thread_id is not None:
        existing = await session.scalar(
            select(ChatSession).where(ChatSession.thread_id == requested_thread_id)
        )
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Chat session not found",
            )
        if existing.user_id != user_id:
            await record_audit_event(
                session,
                request_id=request_id,
                event_type="idor_thread_access_denied",
                user_id=user_id,
                ip_address=ip_address,
                details={"requested_thread_id": str(requested_thread_id)},
                settings=settings,
                commit=True,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied for requested chat session",
            )
        return existing

    active = await session.scalar(
        select(ChatSession)
        .where(ChatSession.user_id == user_id, ChatSession.is_active.is_(True))
        .order_by(ChatSession.updated_at.desc())
    )
    if active is not None:
        return active

    created = ChatSession(thread_id=uuid4(), user_id=user_id, is_active=True)
    session.add(created)
    await session.commit()
    return created


async def _load_checkpoint_session_state(
    checkpointer: BaseCheckpointSaver[Any], thread_id: UUID
) -> tuple[list[ChatMessageView], str, dict[str, Any], ContextUsage | None]:
    tup = await checkpointer.aget_tuple({"configurable": {"thread_id": str(thread_id)}})
    if tup is None:
        return [], "", {}, None
    channel_values = (tup.checkpoint or {}).get("channel_values") or {}
    raw_messages = channel_values.get("messages") or []
    messages = [ChatMessageView.model_validate(m) for m in raw_messages]
    running_summary = str(channel_values.get("running_summary") or "")
    active_entities = dict(channel_values.get("active_entities") or {})
    raw_usage = channel_values.get("context_usage")
    context_usage: ContextUsage | None = None
    if isinstance(raw_usage, dict) and raw_usage:
        try:
            context_usage = ContextUsage.model_validate(raw_usage)
        except Exception:
            context_usage = None
    return messages, running_summary, active_entities, context_usage


@router.get("/session", response_model=SessionResponse)
async def get_active_session(
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    runtime: Annotated[ChatRuntime, Depends(get_chat_runtime)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> SessionResponse:
    """Return the authenticated user's single active session history and metadata."""
    chat_session = await _resolve_or_create_session(
        session,
        user_id=current_user.id,
        requested_thread_id=None,
        request_id=_request_id(request),
        ip_address=get_client_ip(request),
        settings=settings,
    )
    messages, summary, active_entities, context_usage = await _load_checkpoint_session_state(
        runtime.checkpointer, chat_session.thread_id
    )
    return SessionResponse(
        thread_id=chat_session.thread_id,
        messages=messages,
        running_summary=summary,
        active_entities=active_entities,
        context_usage=context_usage,
    )


@router.post("/session/reset", response_model=SessionResponse)
async def reset_active_session(
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    runtime: Annotated[ChatRuntime, Depends(get_chat_runtime)],
) -> SessionResponse:
    """Deactivate the current session, purge its checkpoints, and start a fresh thread_id."""
    old_threads = await deactivate_user_chat_sessions(session, user_id=current_user.id)
    fresh = ChatSession(thread_id=uuid4(), user_id=current_user.id, is_active=True)
    session.add(fresh)
    await session.commit()
    await purge_checkpointer_threads(runtime.checkpointer, old_threads)
    return SessionResponse(thread_id=fresh.thread_id)


@router.post("/stream")
@limiter.limit(lambda: get_settings().rate_limit_chat)
async def stream_chat(
    request: Request,
    payload: ChatStreamRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    runtime: Annotated[ChatRuntime, Depends(get_chat_runtime)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> StreamingResponse:
    """Stream 7-node LangGraph execution, tokens, citations, charts, and context usage via SSE."""
    request_id = _request_id(request)
    client_ip = get_client_ip(request)

    try:
        cleaned_message, injection_reason = validate_chat_input(
            payload.message, max_chars=settings.max_chat_input_chars
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    chat_session = await _resolve_or_create_session(
        session,
        user_id=current_user.id,
        requested_thread_id=payload.thread_id,
        request_id=request_id,
        ip_address=client_ip,
        settings=settings,
    )

    if injection_reason is not None:
        await record_audit_event(
            session,
            request_id=request_id,
            event_type="prompt_injection_blocked",
            user_id=current_user.id,
            ip_address=client_ip,
            details={"reason": injection_reason, "thread_id": str(chat_session.thread_id)},
            settings=settings,
            commit=True,
        )

        async def _blocked_stream() -> AsyncGenerator[str, None]:
            refusal = (
                "Your request could not be processed because it triggered an input safety "
                "guardrail. Please ask a direct question about Apple iPhone Product "
                "Environmental Reports or sustainability metrics."
            )
            yield format_sse_event("token", {"text": refusal})
            yield format_sse_event(
                "done",
                {"thread_id": str(chat_session.thread_id), "request_id": request_id},
            )

        return StreamingResponse(
            _blocked_stream(),
            media_type="text/event-stream",
            headers={
                "X-Accel-Buffering": "no",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
            },
        )

    if _active_sse_streams[current_user.id] >= MAX_CONCURRENT_SSE_PER_USER:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many concurrent chat streams active for user",
        )

    _active_sse_streams[current_user.id] += 1
    canonical_models = await runtime.retriever.fetch_canonical_models(session)
    turn_input = build_turn_input(
        user_input=cleaned_message,
        request_id=request_id,
        user_id=str(current_user.id),
        client_ip=client_ip,
        canonical_models=canonical_models,
    )
    deps = AgentDependencies(
        llm=runtime.llm,
        retriever=runtime.retriever,
        tool_runner=runtime.tool_runner,
        db_session=session,
        settings=settings,
    )
    graph = build_agent_graph(deps=deps, checkpointer=runtime.checkpointer)

    async def _event_generator() -> AsyncGenerator[str, None]:
        try:
            async for mode, chunk in graph.astream(
                turn_input,
                config={
                    "configurable": {"thread_id": str(chat_session.thread_id)},
                    "recursion_limit": settings.langgraph_recursion_limit,
                },
                stream_mode=["updates", "custom", "messages"],
            ):
                if mode == "custom" and isinstance(chunk, dict):
                    evt_type = str(chunk.get("type") or "")
                    evt_data = chunk.get("data")
                    if evt_type and isinstance(evt_data, dict):
                        yield format_sse_event(evt_type, evt_data)

            yield format_sse_event(
                "done",
                {"thread_id": str(chat_session.thread_id), "request_id": request_id},
            )
        except Exception as exc:
            logger.error(
                "chat_sse_stream_error",
                request_id=request_id,
                thread_id=str(chat_session.thread_id),
                error_type=type(exc).__name__,
                exc_info=exc,
            )
            yield format_sse_event(
                "error",
                {
                    "error": "An error occurred while generating the response.",
                    "request_id": request_id,
                },
            )
        finally:
            _active_sse_streams[current_user.id] = max(0, _active_sse_streams[current_user.id] - 1)

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "X-Accel-Buffering": "no",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )
