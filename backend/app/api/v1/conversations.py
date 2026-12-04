"""API v1 Conversations endpoints."""

from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend.app.db.session import get_db
from backend.app.repositories.conversation import ConversationRepository
from backend.app.schemas.conversation import (
    ConversationCreate,
    ConversationResponse,
    ConversationUpdate,
)

router = APIRouter(prefix="/conversations", tags=["conversations"])


@router.get("", response_model=list[ConversationResponse])
def list_conversations(
    session: Annotated[Session, Depends(get_db)],
    include_archived: bool = Query(False, description="Include archived conversations"),
    limit: int = Query(50, ge=1, le=100, description="Page limit"),
    offset: int = Query(0, ge=0, description="Page offset"),
) -> list[ConversationResponse]:
    """List active conversations ordered by pinned status and recent activity."""
    repo = ConversationRepository(session)
    conversations = repo.list_active(
        include_archived=include_archived,
        limit=limit,
        offset=offset,
    )
    return [ConversationResponse.model_validate(c) for c in conversations]


@router.post("", response_model=ConversationResponse, status_code=status.HTTP_201_CREATED)
def create_conversation(
    payload: ConversationCreate,
    session: Annotated[Session, Depends(get_db)],
) -> ConversationResponse:
    """Create a new conversation session."""
    repo = ConversationRepository(session)
    conv = repo.create(payload)
    session.commit()
    session.refresh(conv)
    return ConversationResponse.model_validate(conv)


@router.get("/{conversation_id}", response_model=ConversationResponse)
def get_conversation(
    conversation_id: str,
    session: Annotated[Session, Depends(get_db)],
) -> ConversationResponse:
    """Get single conversation by ID."""
    repo = ConversationRepository(session)
    conv = repo.get_by_id(conversation_id)
    if conv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Conversation '{conversation_id}' not found",
        )
    return ConversationResponse.model_validate(conv)


@router.patch("/{conversation_id}", response_model=ConversationResponse)
def update_conversation(
    conversation_id: str,
    payload: ConversationUpdate,
    session: Annotated[Session, Depends(get_db)],
) -> ConversationResponse:
    """Update conversation metadata (title, pinned, archived)."""
    repo = ConversationRepository(session)
    conv = repo.update(conversation_id, payload)
    if conv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Conversation '{conversation_id}' not found",
        )
    session.commit()
    session.refresh(conv)
    return ConversationResponse.model_validate(conv)


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conversation_id: str,
    session: Annotated[Session, Depends(get_db)],
) -> None:
    """Soft delete a conversation."""
    repo = ConversationRepository(session)
    success = repo.soft_delete(conversation_id)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Conversation '{conversation_id}' not found",
        )
    session.commit()
