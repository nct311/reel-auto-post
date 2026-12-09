"""Tự sinh caption (dưới 150 ký tự + 6 hashtag), comment link và gói Botcake cho các bài READY (có clip + link)."""
from __future__ import annotations

import json
from typing import Any

from . import botcake as bc
from . import config as cfg
from . import db
from .caption import build_caption, build_comment, manual_caption
from .logs import log
from .matcher import READY

CAPTION_MESSAGES = {
    "HELD_CAPTION_TOO_LONG": "Không sinh được caption dưới 150 ký tự - kiểm tra hashtag trong config/categories.yaml.",
    "CAPTION_HASHTAG_CONFIG": "Cấu hình hashtag sai - sửa config/categories.yaml.",
}
DONE_STATES = (bc.EXPORTED, bc.MANUAL, bc.FILLED)


def enrich_rows(page: dict[str, Any], rows: list[dict[str, Any]]) -> None:
    faq, cats = cfg.load_faq(), cfg.load_categories()
    folder = page["drive_folder"]
    for r in rows:
        doc = r.pop("_doc", None)
        if r["status"] != READY or doc is None:
            existing = db.get_pack(folder, r["code"])
            if existing:  # bài bị giữ sau khi đã có gói -> báo gói cũ không còn dùng được
                r["botcake"] = {"status": existing["status"], "label": bc.STATUS_LABEL.get(existing["status"], ""),
                                "note": "Bài đang bị giữ - không dùng gói này cho tới khi bài hợp lệ lại."}
            continue
        code = r["code"]
        day_key = code.rsplit(".", 1)[0]

        # ---- caption (FR-11) ----
        stored = db.get_caption(folder, code)
        used = db.openings_for_day(day_key, folder, code)
        cap = build_caption(doc, category=page.get("category"), categories=cats, seed=f"{folder}|{code}",
                            used_openings=used,
                            prefer_opening=stored["opening"] if stored and stored["txt_hash"] == doc.link_hash else None)
        manual = (db.get_link(folder, code) or {}).get("manual_caption") or ""
        if manual:   # chủ shop đã sửa caption trong form Nhập link -> đăng đúng y caption đó
            cap = manual_caption(manual, doc)
        r["caption"] = cap.to_dict()
        if not cap.ok:
            r["status"] = cap.error
            r["message"] = cap.message or CAPTION_MESSAGES.get(cap.error, "")
            log.warning("CAPTION_HELD page=%s code=%s %s", folder, code, cap.error)
            continue
        db.save_caption(folder, code, day_key, cap.opening, cap.text, doc.link_hash)

        # ---- comment link (FR-15) ----
        r["comment"] = build_comment(doc)

        # ---- gói Botcake (FR-34) ----
        if not page.get("botcake_enabled", True):
            r["botcake"] = {"status": bc.SKIPPED, "label": bc.STATUS_LABEL[bc.SKIPPED]}
            continue
        pack = bc.build_pack(doc, faq, page=page, code=code, clip=r.get("clip"), caption=cap.text,
                             comment=r["comment"])
        problems = bc.verify_pack(pack, doc)
        existing = db.get_pack(folder, code)
        status = existing["status"] if existing else bc.PENDING
        if existing and status in DONE_STATES and existing["exported_hash"] != doc.link_hash:
            status = bc.STALE
            log.warning("BOTCAKE_STALE page=%s code=%s - link đã đổi sau khi tạo gói", folder, code)
        db.upsert_pack_draft(folder, code, (r.get("clip") or {}).get("id", ""), status, doc.link_hash,
                             json.dumps(pack, ensure_ascii=False), json.dumps(problems, ensure_ascii=False))
        r["botcake"] = {"status": status, "label": bc.STATUS_LABEL[status], "problems": problems, "pack": pack,
                        "has_file": bool(existing and existing.get("file_path") and status in DONE_STATES)}


# ---------------- thao tác trên gói ----------------
def export_pack(folder: str, code: str) -> dict[str, Any]:
    row = db.get_pack(folder, code)
    if not row:
        return {"ok": False, "message": "Chưa có bản nháp gói - dán link cho bài này trước."}
    problems = json.loads(row["problems"] or "[]")
    if problems:
        return {"ok": False, "message": "Gói chưa khớp link của bài, không xuất: " + "; ".join(problems[:3])}
    pack = json.loads(row["draft_json"])
    path = bc.export_file(pack)
    db.set_pack_status(folder, code, bc.EXPORTED, exported_hash=row["draft_hash"], file_path=str(path),
                       exported_at=db.now_iso())
    log.info("BOTCAKE_EXPORTED page=%s code=%s file=%s", folder, code, path.name)
    return {"ok": True, "status": bc.EXPORTED, "file": path.name,
            "message": f"Đã xuất gói {path.name} - dán/nhập vào Botcake rồi bấm Đánh dấu đã điền Botcake."}


def mark_manual(folder: str, code: str) -> dict[str, Any]:
    row = db.get_pack(folder, code)
    if not row or row["status"] != bc.EXPORTED:
        return {"ok": False, "message": "Chỉ đánh dấu được gói đang ở trạng thái Đã xuất gói (và link chưa đổi)."}
    db.set_pack_status(folder, code, bc.MANUAL, manual_at=db.now_iso())
    log.info("BOTCAKE_MANUAL page=%s code=%s", folder, code)
    return {"ok": True, "status": bc.MANUAL, "message": "Đã ghi nhận: gói đã được điền tay vào Botcake."}


def push_pack(folder: str, code: str) -> dict[str, Any]:
    """Chế độ A - chỉ khi đã kiểm chứng kênh chính thức. Hiện chưa có kênh nào được kiểm chứng."""
    s = cfg.load_settings()
    if not s.get("botcake_verified") or s.get("botcake_mode") != "AUTO_IF_VERIFIED":
        return {"ok": False, "message": "Kênh điền Botcake chưa kiểm chứng - chỉ xuất được gói để điền tay."}
    return {"ok": False, "message": "Kênh điền tự động chưa được lập trình: cần thông tin kênh nhập file / API chính "
                                    "thức của Botcake đã kiểm chứng ở Phase 0."}
