from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.itinerary import ItineraryStatus
from app.schemas.itinerary import CATEGORY_PATTERN
from app.schemas.place import PlaceCandidateCreate, PlaceCandidateOut
from app.schemas.trip import TripOut


class BatchSyncItemIn(BaseModel):
    id: int | None = Field(default=None, ge=1)
    date: str = Field(min_length=10, max_length=10)
    start_time: str | None = None
    end_time: str | None = None
    title: str = Field(min_length=1, max_length=200)
    memo: str | None = None
    place_name: str | None = Field(default=None, max_length=200)
    place_url: str | None = Field(default=None, max_length=1000)
    sort_order: int | None = None
    category: str = Field(default="other", pattern=CATEGORY_PATTERN)
    status: ItineraryStatus = Field(default=ItineraryStatus.PLANNED)
    place_candidate_id: int | None = Field(default=None, ge=1)
    place_provider: Literal["google", "kakao"] | None = None
    external_place_id: str | None = Field(default=None, max_length=255)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)


class BatchSyncRequest(BaseModel):
    mode: Literal["upsert", "replace_dates"] = "upsert"
    items: list[BatchSyncItemIn]


class WorkerItineraryItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    trip_id: int
    title: str
    category: str
    status: str
    date: str | None = None
    start_time: str | None = None
    end_time: str | None = None
    start_at: datetime | None = None
    end_at: datetime | None = None
    place_name: str | None = None
    location_name: str | None = None
    place_url: str | None = None
    sort_order: int | None = None
    memo: str | None = None
    place_candidate_id: int | None = None
    place_provider: str | None = None
    external_place_id: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    created_by: int
    updated_by: int
    created_by_name: str
    updated_by_name: str
    version: int
    created_at: datetime
    updated_at: datetime


class BatchSyncResponse(BaseModel):
    synced_count: int
    created_count: int
    updated_count: int
    items: list[WorkerItineraryItemOut]


class PlaceCandidateBulkRequest(BaseModel):
    items: list[PlaceCandidateCreate]
    merge_memo_on_duplicate: bool = True


class PlaceCandidateBulkResponse(BaseModel):
    created_count: int
    merged_count: int
    skipped_count: int


class ExportBundleResponse(BaseModel):
    trip: TripOut
    itinerary_items: list[WorkerItineraryItemOut]
    place_candidates: list[PlaceCandidateOut]


class ReorderItemTimeUpdate(BaseModel):
    id: int = Field(ge=1)
    start_time: str | None = None
    end_time: str | None = None
    memo: str | None = None


class ItineraryReorderRequest(BaseModel):
    date: str = Field(min_length=10, max_length=10)
    ordered_item_ids: list[int]
    items: list[ReorderItemTimeUpdate] | None = None


class ItineraryReorderResponse(BaseModel):
    updated_count: int
    items: list[WorkerItineraryItemOut]
