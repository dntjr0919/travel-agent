from __future__ import annotations

from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.itinerary import ItineraryItem
from app.models.place_candidate import PlaceCandidate
from app.models.trip import Trip
from app.models.user import User
from app.schemas.worker_sync import (
    BatchSyncRequest,
    ItineraryReorderRequest,
    PlaceCandidateBulkRequest,
)
from app.services.permission_service import (
    require_editor_or_owner,
    require_member,
    require_trip,
)
from app.services.place_candidate_service import _serialize as serialize_place_candidate


def _get_trip_tz(trip: Trip) -> ZoneInfo:
    try:
        return ZoneInfo(trip.timezone)
    except Exception:
        return ZoneInfo("UTC")


def _parse_date(date_str: str) -> date:
    try:
        return date.fromisoformat(date_str.strip())
    except ValueError as exc:
        raise AppError(422, "INVALID_DATE_FORMAT", "날짜 형식이 올바르지 않습니다. (YYYY-MM-DD)") from exc


def _parse_time(time_str: str) -> time:
    raw = time_str.strip()
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(raw, fmt).time()
        except ValueError:
            continue
    raise AppError(422, "INVALID_TIME_FORMAT", "시간 형식이 올바르지 않습니다. (HH:MM)")


def _check_date_in_trip(trip: Trip, target_date: date) -> None:
    if target_date < trip.start_date or target_date > trip.end_date:
        raise AppError(422, "INVALID_DATE_RANGE", "일정 날짜가 여행 기간을 벗어났습니다.")


def _combine_local_dt(
    target_date: date,
    time_str: str | None,
    tz: ZoneInfo,
    *,
    default_midnight: bool = False,
) -> datetime | None:
    if time_str is None or not time_str.strip():
        if not default_midnight:
            return None
        parsed_time = time(0, 0)
    else:
        parsed_time = _parse_time(time_str)
    return datetime.combine(target_date, parsed_time, tzinfo=tz).astimezone(timezone.utc)


def _load_user_names(db: Session, items: list[ItineraryItem]) -> dict[int, str]:
    user_ids = {it.created_by for it in items} | {it.updated_by for it in items}
    if not user_ids:
        return {}
    rows = db.scalars(select(User).where(User.id.in_(user_ids))).all()
    return {u.id: u.display_name for u in rows}


def _serialize_worker_item(
    item: ItineraryItem,
    tz: ZoneInfo,
    user_names: dict[int, str],
) -> dict:
    date_str: str | None = None
    start_time_str: str | None = None
    end_time_str: str | None = None

    if item.start_at is not None:
        local_start = item.start_at.astimezone(tz)
        date_str = local_start.date().isoformat()
        start_time_str = local_start.strftime("%H:%M")

    if item.end_at is not None:
        local_end = item.end_at.astimezone(tz)
        if date_str is None:
            date_str = local_end.date().isoformat()
        end_time_str = local_end.strftime("%H:%M")

    return {
        "id": item.id,
        "trip_id": item.trip_id,
        "title": item.title,
        "category": item.category,
        "status": item.status,
        "date": date_str,
        "start_time": start_time_str,
        "end_time": end_time_str,
        "start_at": item.start_at,
        "end_at": item.end_at,
        "place_name": item.location_name,
        "location_name": item.location_name,
        "place_url": item.place_url,
        "sort_order": item.sort_order,
        "memo": item.memo,
        "place_candidate_id": item.place_candidate_id,
        "place_provider": item.place_provider,
        "external_place_id": item.external_place_id,
        "latitude": item.latitude,
        "longitude": item.longitude,
        "created_by": item.created_by,
        "updated_by": item.updated_by,
        "created_by_name": user_names.get(item.created_by, "알 수 없음"),
        "updated_by_name": user_names.get(item.updated_by, "알 수 없음"),
        "version": item.version,
        "created_at": item.created_at,
        "updated_at": item.updated_at,
    }


def batch_sync_itinerary(
    db: Session,
    trip_id: int,
    user: User,
    data: BatchSyncRequest,
) -> dict:
    trip = require_trip(db, trip_id)
    require_editor_or_owner(db, trip_id, user.id)
    tz = _get_trip_tz(trip)

    parsed_entries: list[tuple] = []
    target_dates: set[date] = set()

    for idx, item_in in enumerate(data.items):
        target_date = _parse_date(item_in.date)
        _check_date_in_trip(trip, target_date)
        start_at = _combine_local_dt(target_date, item_in.start_time, tz, default_midnight=True)
        end_at = _combine_local_dt(target_date, item_in.end_time, tz, default_midnight=False)
        if start_at and end_at and end_at < start_at:
            raise AppError(422, "INVALID_TIME_RANGE", "종료 시각은 시작 시각보다 빠를 수 없습니다.")
        target_dates.add(target_date)
        parsed_entries.append((idx, item_in, start_at, end_at))

    affected_items: list[ItineraryItem] = []
    created_count = 0
    updated_count = 0

    if data.mode == "replace_dates":
        if target_dates:
            existing_items = db.scalars(
                select(ItineraryItem).where(ItineraryItem.trip_id == trip_id)
            ).all()
            for existing in existing_items:
                if existing.start_at is not None:
                    local_d = existing.start_at.astimezone(tz).date()
                    if local_d in target_dates:
                        db.delete(existing)
            db.flush()

        for idx, item_in, start_at, end_at in parsed_entries:
            new_item = ItineraryItem(
                trip_id=trip_id,
                title=item_in.title,
                category=item_in.category,
                status=item_in.status.value,
                start_at=start_at,
                end_at=end_at,
                location_name=item_in.place_name,
                memo=item_in.memo,
                place_url=item_in.place_url,
                sort_order=item_in.sort_order if item_in.sort_order is not None else idx,
                place_candidate_id=item_in.place_candidate_id,
                place_provider=item_in.place_provider,
                external_place_id=item_in.external_place_id,
                latitude=item_in.latitude,
                longitude=item_in.longitude,
                created_by=user.id,
                updated_by=user.id,
                version=1,
            )
            db.add(new_item)
            affected_items.append(new_item)
            created_count += 1
    else:
        # mode == "upsert"
        for idx, item_in, start_at, end_at in parsed_entries:
            if item_in.id is not None:
                existing = db.get(ItineraryItem, item_in.id)
                if existing is None or existing.trip_id != trip_id:
                    raise AppError(
                        404,
                        "ITINERARY_NOT_FOUND",
                        f"일정(id={item_in.id})을 찾을 수 없습니다.",
                    )
                existing.title = item_in.title
                existing.start_at = start_at
                existing.end_at = end_at
                existing.location_name = item_in.place_name
                existing.memo = item_in.memo
                existing.place_url = item_in.place_url
                if item_in.sort_order is not None:
                    existing.sort_order = item_in.sort_order
                if "category" in item_in.model_fields_set:
                    existing.category = item_in.category
                if "status" in item_in.model_fields_set:
                    existing.status = item_in.status.value
                if "place_candidate_id" in item_in.model_fields_set:
                    existing.place_candidate_id = item_in.place_candidate_id
                if "place_provider" in item_in.model_fields_set:
                    existing.place_provider = item_in.place_provider
                if "external_place_id" in item_in.model_fields_set:
                    existing.external_place_id = item_in.external_place_id
                if "latitude" in item_in.model_fields_set:
                    existing.latitude = item_in.latitude
                if "longitude" in item_in.model_fields_set:
                    existing.longitude = item_in.longitude
                existing.updated_by = user.id
                existing.version += 1
                affected_items.append(existing)
                updated_count += 1
            else:
                new_item = ItineraryItem(
                    trip_id=trip_id,
                    title=item_in.title,
                    category=item_in.category,
                    status=item_in.status.value,
                    start_at=start_at,
                    end_at=end_at,
                    location_name=item_in.place_name,
                    memo=item_in.memo,
                    place_url=item_in.place_url,
                    sort_order=item_in.sort_order if item_in.sort_order is not None else idx,
                    place_candidate_id=item_in.place_candidate_id,
                    place_provider=item_in.place_provider,
                    external_place_id=item_in.external_place_id,
                    latitude=item_in.latitude,
                    longitude=item_in.longitude,
                    created_by=user.id,
                    updated_by=user.id,
                    version=1,
                )
                db.add(new_item)
                affected_items.append(new_item)
                created_count += 1

    db.commit()
    for item in affected_items:
        db.refresh(item)

    user_names = _load_user_names(db, affected_items)
    return {
        "synced_count": created_count + updated_count,
        "created_count": created_count,
        "updated_count": updated_count,
        "items": [_serialize_worker_item(item, tz, user_names) for item in affected_items],
    }


def bulk_upsert_place_candidates(
    db: Session,
    trip_id: int,
    user: User,
    data: PlaceCandidateBulkRequest,
) -> dict:
    require_trip(db, trip_id)
    require_editor_or_owner(db, trip_id, user.id)

    existing_candidates = db.scalars(
        select(PlaceCandidate).where(PlaceCandidate.trip_id == trip_id)
    ).all()

    by_ext_id: dict[str, PlaceCandidate] = {}
    by_provider_name: dict[tuple[str, str], PlaceCandidate] = {}
    for cand in existing_candidates:
        by_ext_id[cand.external_place_id] = cand
        by_provider_name[(cand.provider.lower(), cand.name.strip().lower())] = cand

    created_count = 0
    merged_count = 0
    skipped_count = 0

    for item in data.items:
        prov_key = item.provider.strip().lower()
        name_key = item.name.strip().lower()
        existing = by_ext_id.get(item.external_place_id) or by_provider_name.get(
            (prov_key, name_key)
        )

        if existing is not None:
            incoming_memo = (item.memo or "").strip()
            if data.merge_memo_on_duplicate and incoming_memo:
                current_memo = (existing.memo or "").strip()
                if not current_memo:
                    existing.memo = incoming_memo
                    merged_count += 1
                elif incoming_memo not in current_memo:
                    existing.memo = f"{current_memo}\n{incoming_memo}"
                    merged_count += 1
                else:
                    skipped_count += 1
            else:
                skipped_count += 1
            continue

        new_cand = PlaceCandidate(
            trip_id=trip_id,
            provider=item.provider,
            external_place_id=item.external_place_id,
            name=item.name,
            address=item.address,
            latitude=item.latitude,
            longitude=item.longitude,
            category=item.category,
            map_url=str(item.map_url) if item.map_url else None,
            source_url=str(item.source_url) if item.source_url else None,
            memo=item.memo,
            created_by=user.id,
        )
        db.add(new_cand)
        by_ext_id[item.external_place_id] = new_cand
        by_provider_name[(prov_key, name_key)] = new_cand
        created_count += 1

    db.commit()
    return {
        "created_count": created_count,
        "merged_count": merged_count,
        "skipped_count": skipped_count,
    }


def get_export_bundle(
    db: Session,
    trip_id: int,
    user_id: int,
) -> dict:
    trip = require_trip(db, trip_id)
    membership = require_member(db, trip_id, user_id)
    tz = _get_trip_tz(trip)

    itinerary_items = db.scalars(
        select(ItineraryItem)
        .where(ItineraryItem.trip_id == trip_id)
        .order_by(
            ItineraryItem.start_at.asc().nulls_last(),
            ItineraryItem.sort_order.asc().nulls_last(),
            ItineraryItem.id.asc(),
        )
    ).all()

    place_candidates = db.scalars(
        select(PlaceCandidate)
        .where(PlaceCandidate.trip_id == trip_id)
        .order_by(PlaceCandidate.created_at.desc())
    ).all()

    user_names = _load_user_names(db, list(itinerary_items))

    return {
        "trip": {
            "id": trip.id,
            "title": trip.title,
            "destination": trip.destination,
            "start_date": trip.start_date,
            "end_date": trip.end_date,
            "timezone": trip.timezone,
            "owner_id": trip.owner_id,
            "created_at": trip.created_at,
            "updated_at": trip.updated_at,
            "my_role": membership.role,
        },
        "itinerary_items": [
            _serialize_worker_item(item, tz, user_names) for item in itinerary_items
        ],
        "place_candidates": [
            serialize_place_candidate(db, cand) for cand in place_candidates
        ],
    }


def reorder_itinerary_items(
    db: Session,
    trip_id: int,
    user: User,
    data: ItineraryReorderRequest,
) -> dict:
    trip = require_trip(db, trip_id)
    require_editor_or_owner(db, trip_id, user.id)
    tz = _get_trip_tz(trip)

    target_date = _parse_date(data.date)
    _check_date_in_trip(trip, target_date)

    if not data.ordered_item_ids:
        return {"updated_count": 0, "items": []}

    items = db.scalars(
        select(ItineraryItem).where(
            ItineraryItem.trip_id == trip_id,
            ItineraryItem.id.in_(data.ordered_item_ids),
        )
    ).all()
    item_map = {item.id: item for item in items}

    for item_id in data.ordered_item_ids:
        if item_id not in item_map:
            raise AppError(
                404,
                "ITINERARY_NOT_FOUND",
                f"일정(id={item_id})을 찾을 수 없습니다.",
            )

    updates_by_id = {u.id: u for u in (data.items or [])}
    reordered_items: list[ItineraryItem] = []

    for idx, item_id in enumerate(data.ordered_item_ids):
        item = item_map[item_id]
        item.sort_order = idx

        upd = updates_by_id.get(item_id)
        if upd is not None:
            if upd.start_time is not None:
                item.start_at = _combine_local_dt(target_date, upd.start_time, tz)
            if upd.end_time is not None:
                item.end_at = _combine_local_dt(target_date, upd.end_time, tz)
            if item.start_at and item.end_at and item.end_at < item.start_at:
                raise AppError(422, "INVALID_TIME_RANGE", "종료 시각은 시작 시각보다 빠를 수 없습니다.")
            if upd.memo is not None:
                item.memo = upd.memo

        item.updated_by = user.id
        item.version += 1
        reordered_items.append(item)

    db.commit()
    for item in reordered_items:
        db.refresh(item)

    user_names = _load_user_names(db, reordered_items)
    return {
        "updated_count": len(reordered_items),
        "items": [_serialize_worker_item(item, tz, user_names) for item in reordered_items],
    }
