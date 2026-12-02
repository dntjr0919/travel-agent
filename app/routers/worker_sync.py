from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.user import User
from app.schemas.worker_sync import (
    BatchSyncRequest,
    BatchSyncResponse,
    ExportBundleResponse,
    ItineraryReorderRequest,
    ItineraryReorderResponse,
    PlaceCandidateBulkRequest,
    PlaceCandidateBulkResponse,
)
from app.services.worker_sync_service import (
    batch_sync_itinerary,
    bulk_upsert_place_candidates,
    get_export_bundle,
    reorder_itinerary_items,
)

router = APIRouter(prefix="/api", tags=["worker-sync"])


@router.post(
    "/trips/{trip_id}/itinerary/batch-sync",
    response_model=BatchSyncResponse,
)
def batch_sync_trip_itinerary(
    trip_id: int,
    data: BatchSyncRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return batch_sync_itinerary(db, trip_id, current_user, data)


@router.post(
    "/trips/{trip_id}/place-candidates/bulk",
    response_model=PlaceCandidateBulkResponse,
)
def bulk_upsert_trip_place_candidates(
    trip_id: int,
    data: PlaceCandidateBulkRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return bulk_upsert_place_candidates(db, trip_id, current_user, data)


@router.get(
    "/trips/{trip_id}/export-bundle",
    response_model=ExportBundleResponse,
)
def export_trip_bundle(
    trip_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return get_export_bundle(db, trip_id, current_user.id)


@router.patch(
    "/trips/{trip_id}/itinerary/reorder",
    response_model=ItineraryReorderResponse,
)
def reorder_trip_itinerary(
    trip_id: int,
    data: ItineraryReorderRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return reorder_itinerary_items(db, trip_id, current_user, data)
