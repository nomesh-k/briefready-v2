"""API endpoint for generating project estimates and proposal drafts from brief fields."""

from fastapi import APIRouter, status

from app.schemas.estimate import EstimateRequest, EstimateResponse
from app.services.estimator import estimate_from_fields

router = APIRouter(tags=["estimate"])


@router.post(
    "/estimate",
    response_model=EstimateResponse,
    status_code=status.HTTP_200_OK,
    summary="Generate an estimate and proposal draft from brief fields",
)
def compute_estimate(payload: EstimateRequest) -> EstimateResponse:
    """Compute complexity, hours range, timeline, cost range, risk, and proposal draft."""
    return estimate_from_fields(
        fields=payload.fields,
        hourly_rate=payload.hourly_rate,
        title=payload.title,
    )
