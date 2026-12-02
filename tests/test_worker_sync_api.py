from __future__ import annotations

from tests.conftest import login, register_and_login


def _create_trip(client, title: str = "도쿄 여행") -> dict:
    res = client.post(
        "/api/trips",
        json={
            "title": title,
            "destination": "도쿄",
            "start_date": "2026-05-01",
            "end_date": "2026-05-03",
            "timezone": "Asia/Seoul",
        },
    )
    assert res.status_code == 201
    return res.json()


def _invite_member(client, trip_id: int, email: str, role: str) -> None:
    inv_res = client.post(
        f"/api/trips/{trip_id}/invitations",
        json={"email": email, "role": role},
    )
    assert inv_res.status_code == 201
    token = inv_res.json()["invite_url"].rstrip("/").split("/")[-1]
    client.post("/api/auth/logout")

    register_and_login(client, email, display_name=role.capitalize())
    accept_res = client.post(f"/api/invitations/{token}/accept")
    assert accept_res.status_code == 200


def test_batch_sync_upsert_and_replace_dates(client):
    register_and_login(client, "owner-sync@example.com", "Owner")
    trip = _create_trip(client)
    trip_id = trip["id"]

    # 1. upsert 생성 (5월 1일, 5월 2일)
    res1 = client.post(
        f"/api/trips/{trip_id}/itinerary/batch-sync",
        json={
            "mode": "upsert",
            "items": [
                {
                    "date": "2026-05-01",
                    "start_time": "09:00",
                    "end_time": "10:30",
                    "title": "센소지 방문",
                    "memo": "오전 방문",
                    "place_name": "센소지",
                    "place_url": "https://maps.google.com/?q=sensoji",
                    "sort_order": 0,
                },
                {
                    "date": "2026-05-02",
                    "start_time": "12:00",
                    "end_time": "13:30",
                    "title": "츠키지 점심",
                    "place_name": "츠키지 장외시장",
                    "sort_order": 0,
                },
            ],
        },
    )
    assert res1.status_code == 200
    body1 = res1.json()
    assert body1["synced_count"] == 2
    assert body1["created_count"] == 2
    assert body1["updated_count"] == 0
    item_day1_id = body1["items"][0]["id"]
    item_day2_id = body1["items"][1]["id"]
    assert body1["items"][0]["place_name"] == "센소지"
    assert body1["items"][0]["place_url"] == "https://maps.google.com/?q=sensoji"

    # 2. upsert 수정 + 신규 추가 혼합
    res2 = client.post(
        f"/api/trips/{trip_id}/itinerary/batch-sync",
        json={
            "mode": "upsert",
            "items": [
                {
                    "id": item_day1_id,
                    "date": "2026-05-01",
                    "start_time": "09:30",
                    "end_time": "11:00",
                    "title": "센소지 방문 (수정)",
                    "memo": "[⚠️ 브레이크타임 확인]",
                    "place_name": "센소지",
                    "sort_order": 1,
                },
                {
                    "date": "2026-05-01",
                    "start_time": "11:30",
                    "end_time": "12:30",
                    "title": "아사쿠사 라멘",
                    "place_name": "아사쿠사 라멘집",
                    "sort_order": 2,
                },
            ],
        },
    )
    assert res2.status_code == 200
    body2 = res2.json()
    assert body2["synced_count"] == 2
    assert body2["created_count"] == 1
    assert body2["updated_count"] == 1
    assert body2["items"][0]["version"] == 2
    assert body2["items"][0]["start_time"] == "09:30"

    # 3. replace_dates: 5월 1일 일정만 교체하고 5월 2일 일정은 유지
    res3 = client.post(
        f"/api/trips/{trip_id}/itinerary/batch-sync",
        json={
            "mode": "replace_dates",
            "items": [
                {
                    "date": "2026-05-01",
                    "start_time": "10:00",
                    "end_time": "12:00",
                    "title": "도쿄 스카이트리",
                    "place_name": "도쿄 스카이트리",
                    "sort_order": 0,
                }
            ],
        },
    )
    assert res3.status_code == 200
    body3 = res3.json()
    assert body3["created_count"] == 1
    assert body3["updated_count"] == 0

    bundle = client.get(f"/api/trips/{trip_id}/export-bundle").json()
    titles = [it["title"] for it in bundle["itinerary_items"]]
    assert titles == ["도쿄 스카이트리", "츠키지 점심"]
    assert bundle["itinerary_items"][1]["id"] == item_day2_id


def test_batch_sync_permissions_and_rollback(client):
    register_and_login(client, "owner-perm@example.com", "Owner")
    trip = _create_trip(client)
    trip_id = trip["id"]

    _invite_member(client, trip_id, "viewer-sync@example.com", "viewer")

    # viewer는 batch-sync 불가 (403)
    res_viewer = client.post(
        f"/api/trips/{trip_id}/itinerary/batch-sync",
        json={
            "mode": "upsert",
            "items": [{"date": "2026-05-01", "title": "불법 일정"}],
        },
    )
    assert res_viewer.status_code == 403

    # editor 초대 후 다시 시도 -> 성공 + 잘못된 ID 포함 시 전체 롤백 확인
    login(client, "owner-perm@example.com")
    _invite_member(client, trip_id, "editor-sync@example.com", "editor")

    res_rollback = client.post(
        f"/api/trips/{trip_id}/itinerary/batch-sync",
        json={
            "mode": "upsert",
            "items": [
                {"date": "2026-05-01", "title": "정상 항목"},
                {"id": 999999, "date": "2026-05-01", "title": "없는 항목"},
            ],
        },
    )
    assert res_rollback.status_code == 404

    bundle = client.get(f"/api/trips/{trip_id}/export-bundle").json()
    assert bundle["itinerary_items"] == []


def test_place_candidates_bulk_upsert_dedup_and_memo_merge(client):
    register_and_login(client, "owner-bulk@example.com", "Owner")
    trip = _create_trip(client)
    trip_id = trip["id"]

    # 최초 2건 등록
    res1 = client.post(
        f"/api/trips/{trip_id}/place-candidates/bulk",
        json={
            "merge_memo_on_duplicate": True,
            "items": [
                {
                    "provider": "google",
                    "external_place_id": "g-1",
                    "name": "시부야 스카이",
                    "address": "Shibuya, Tokyo",
                    "latitude": 35.658,
                    "longitude": 139.702,
                    "category": "전망대",
                    "memo": "일몰 예약 필수",
                },
                {
                    "provider": "google",
                    "external_place_id": "g-2",
                    "name": "이치란 시부야점",
                    "memo": "본점 대신 지점",
                },
            ],
        },
    )
    assert res1.status_code == 200
    assert res1.json() == {"created_count": 2, "merged_count": 0, "skipped_count": 0}

    # 중복 2건 (하나는 external_place_id 일치 + 새 메모, 하나는 provider+name 일치 + 동일 메모) + 신규 1건
    res2 = client.post(
        f"/api/trips/{trip_id}/place-candidates/bulk",
        json={
            "merge_memo_on_duplicate": True,
            "items": [
                {
                    "provider": "google",
                    "external_place_id": "g-1",
                    "name": "시부야 스카이",
                    "memo": "유튜브 추천",
                },
                {
                    "provider": "google",
                    "external_place_id": "g-2-other-id",
                    "name": "이치란 시부야점",
                    "memo": "본점 대신 지점",
                },
                {
                    "provider": "kakao",
                    "external_place_id": "k-3",
                    "name": "블루보틀 아오야마",
                    "memo": "아침 커피",
                },
            ],
        },
    )
    assert res2.status_code == 200
    assert res2.json() == {"created_count": 1, "merged_count": 1, "skipped_count": 1}

    # merge_memo_on_duplicate=False 일 때는 모두 skip
    res3 = client.post(
        f"/api/trips/{trip_id}/place-candidates/bulk",
        json={
            "merge_memo_on_duplicate": False,
            "items": [
                {
                    "provider": "google",
                    "external_place_id": "g-1",
                    "name": "시부야 스카이",
                    "memo": "추가되지 않아야 할 메모",
                }
            ],
        },
    )
    assert res3.status_code == 200
    assert res3.json() == {"created_count": 0, "merged_count": 0, "skipped_count": 1}

    cands = client.get(f"/api/trips/{trip_id}/place-candidates").json()
    by_ext = {c["external_place_id"]: c for c in cands}
    assert "일몰 예약 필수\n유튜브 추천" == by_ext["g-1"]["memo"]
    assert "추가되지 않아야 할 메모" not in by_ext["g-1"]["memo"]


def test_export_bundle_and_reorder(client):
    register_and_login(client, "owner-export@example.com", "Owner")
    trip = _create_trip(client)
    trip_id = trip["id"]

    sync_res = client.post(
        f"/api/trips/{trip_id}/itinerary/batch-sync",
        json={
            "mode": "upsert",
            "items": [
                {
                    "date": "2026-05-01",
                    "start_time": "09:00",
                    "end_time": "10:00",
                    "title": "장소 A",
                    "place_name": "장소 A",
                    "sort_order": 0,
                },
                {
                    "date": "2026-05-01",
                    "start_time": "10:30",
                    "end_time": "11:30",
                    "title": "장소 B",
                    "place_name": "장소 B",
                    "sort_order": 1,
                },
            ],
        },
    )
    assert sync_res.status_code == 200
    id_a = sync_res.json()["items"][0]["id"]
    id_b = sync_res.json()["items"][1]["id"]

    # 순서 뒤집기 + 시간/메모 갱신
    reorder_res = client.patch(
        f"/api/trips/{trip_id}/itinerary/reorder",
        json={
            "date": "2026-05-01",
            "ordered_item_ids": [id_b, id_a],
            "items": [
                {"id": id_b, "start_time": "09:00", "end_time": "10:00", "memo": "TSP 1번"},
                {"id": id_a, "start_time": "10:20", "end_time": "11:20", "memo": "TSP 2번"},
            ],
        },
    )
    assert reorder_res.status_code == 200
    reordered = reorder_res.json()
    assert reordered["updated_count"] == 2
    assert [it["id"] for it in reordered["items"]] == [id_b, id_a]
    assert reordered["items"][0]["sort_order"] == 0
    assert reordered["items"][0]["start_time"] == "09:00"
    assert reordered["items"][0]["memo"] == "TSP 1번"

    # viewer도 export-bundle 조회 가능
    _invite_member(client, trip_id, "viewer-export@example.com", "viewer")
    bundle_res = client.get(f"/api/trips/{trip_id}/export-bundle")
    assert bundle_res.status_code == 200
    bundle = bundle_res.json()
    assert bundle["trip"]["id"] == trip_id
    assert bundle["trip"]["my_role"] == "viewer"
    assert [it["id"] for it in bundle["itinerary_items"]] == [id_b, id_a]
    assert bundle["place_candidates"] == []

    # viewer는 reorder 불가 (403)
    forbidden_reorder = client.patch(
        f"/api/trips/{trip_id}/itinerary/reorder",
        json={"date": "2026-05-01", "ordered_item_ids": [id_a, id_b]},
    )
    assert forbidden_reorder.status_code == 403
