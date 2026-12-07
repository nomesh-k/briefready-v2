"""API endpoint for Gemini-powered project brief ambiguity simulation."""

from fastapi import APIRouter, Depends, status

from app.config import Settings, get_settings
from app.schemas.ambiguity import AmbiguityRequest, AmbiguityResponse
from app.services.gemini_ambiguity import simulate_ambiguities

router = APIRouter(tags=["ambiguities"])


@router.post(
    "/ambiguities",
    response_model=AmbiguityResponse,
    status_code=status.HTTP_200_OK,
    summary="Identify ambiguities in a client message and brief fields via Gemini",
)
async def check_ambiguities(
    payload: AmbiguityRequest,
    settings: Settings = Depends(get_settings),
) -> AmbiguityResponse:
    """Analyze the original client request and assumed/open fields for scope ambiguities."""
    return await simulate_ambiguities(
        request_text=payload.request_text,
        fields=payload.fields,
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        title=payload.title,
    )
