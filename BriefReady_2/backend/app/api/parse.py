"""API endpoint for parsing client requests into structured briefs."""

from fastapi import APIRouter, Depends, status

from app.config import Settings, get_settings
from app.schemas.parse import ParseRequest, ParseResponse
from app.services.gemini_parser import parse_with_gemini

router = APIRouter(tags=["parse"])


@router.post(
    "/parse",
    response_model=ParseResponse,
    status_code=status.HTTP_200_OK,
    summary="Parse client request into a structured brief",
    description="Uses Google Gemini (free tier) with a fixed JSON schema and server-side validation/scoring.",
)
async def parse_request(
    payload: ParseRequest,
    settings: Settings = Depends(get_settings),
) -> ParseResponse:
    """Parse raw client message text via Gemini and return validated fields and score."""
    return await parse_with_gemini(
        request_text=payload.request_text,
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
    )
