"""Ghép clip trên Drive với link Shopee nhập trong tool - chỉ bằng mã D.M.S + Page (mục 6, FR-07, FR-09).

Clip vẫn quét trong .done của từng Page theo mã ngày/buổi như cũ.
Link + caption KHÔNG lấy từ file txt nữa (bỏ hẳn 09/12/2026): mỗi Page + mã có 1 link Shopee
chủ shop dán trong tool (bảng post_links). Có clip mà chưa có link -> WAIT_LINK (Chờ link);
có link -> READY (Sẵn sàng đăng).

Hàm thuần: nhận danh sách lsjson của .done và 1 hàm tra link, nên test được mà không cần Drive.
"""
from __future__ import annotations

from typing import Any, Callable

from . import linkdoc
from .codes import CodeInfo, is_video, parse_code

READY = "READY"
NO_CLIP = "NO_CLIP"
WAIT_LINK = "WAIT_LINK"
HELD_DUPLICATE_CLIP = "HELD_DUPLICATE_CLIP"
ALREADY_POSTED = "ALREADY_POSTED"

MESSAGES = {
    READY: "Có clip + link - sẵn sàng đăng.",
    NO_CLIP: "Không có clip cho buổi này trong .done.",
    WAIT_LINK: "Chờ link: dán link Shopee cho mã này ở Hàng chờ › Nhập link.",
    HELD_DUPLICATE_CLIP: "Có nhiều clip cùng mã - app không tự chọn. Đổi tên/xóa bớt trên Drive cho còn 1 clip.",
    "HELD_BAD_CODE": "Tên clip có mã ngày/buổi sai dạng (thiếu buổi hoặc thừa dấu chấm) - đổi tên theo dạng D.M.1 / D.M.2.",
    "HELD_BAD_SESSION": "Buổi trong mã khác .1 (sáng) / .2 (tối) - đổi tên clip.",
    ALREADY_POSTED: "Clip của buổi này đã đăng (theo Lịch sử) - không ghép lại, không đăng trùng.",
}


def _entry(e: dict[str, Any], rel: str) -> dict[str, Any]:
    return {"name": e["Name"], "path": rel, "id": e.get("ID", ""),
            "mod_time": e.get("ModTime", ""), "size": e.get("Size", 0)}


def match_page(page: dict[str, Any], day: int, month: int,
               done_entries: list[dict],
               get_link: Callable[[str], dict | None],
               posted_ids: set[str] | None = None) -> dict[str, Any]:
    """get_link(mã) -> {"url", "product_name"} hoặc None."""
    posted_ids = posted_ids or set()
    folder = page["drive_folder"]
    slots = [s for s in (page.get("slots") or [1, 2]) if s in (1, 2)]

    clips_by_key: dict[str, list[dict]] = {}
    posted_by_key: dict[str, list[dict]] = {}
    for e in done_entries:
        if e.get("IsDir") or not is_video(e["Name"]):
            continue
        c: CodeInfo | None = parse_code(e["Name"])
        if c is None or not c.same_date(day, month):
            continue
        item = {**_entry(e, f".done/{e['Name']}"), "marked_dang": c.marked_dang}
        if e.get("ID") in posted_ids:
            if c.key:
                posted_by_key.setdefault(c.key, []).append(item)  # FR-21: bỏ qua ngay clip Đã đăng
            continue
        if not c.error:  # clip đặt tên sai mã: bỏ qua, không đăng
            clips_by_key.setdefault(c.key, []).append(item)

    rows = []
    for s in slots:
        key = f"{day}.{month}.{s}"
        clips = clips_by_key.get(key, [])
        link = get_link(key)
        row: dict[str, Any] = {"page": folder, "page_name": page.get("page_name", folder),
                               "page_id": page.get("page_id") or "", "code": key, "session": s,
                               "clip": None, "clips": clips, "link": None, "doc": None,
                               "posted_clips": posted_by_key.get(key, [])}
        if link:
            row["link"] = {"url": link["url"], "product_name": link.get("product_name", "")}
        if not clips and row["posted_clips"]:
            row["status"] = ALREADY_POSTED
        elif not clips:
            row["status"] = NO_CLIP
        elif len(clips) > 1:
            row["status"] = HELD_DUPLICATE_CLIP
        else:
            row["clip"] = clips[0]
            if not link:
                row["status"] = WAIT_LINK
            else:
                doc = linkdoc.from_stored(link, code=key)
                row["doc"] = doc.to_dict()
                row["_doc"] = doc  # dùng cho caption / gói Botcake, không trả về giao diện
                row["status"] = READY if doc.ok else WAIT_LINK
        row["message"] = MESSAGES[row["status"]]
        rows.append(row)
    return {"page": folder, "rows": rows}
