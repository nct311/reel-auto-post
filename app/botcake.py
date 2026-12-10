"""Gói điền Botcake sinh từ link Shopee của chính bài đó (mục 17, FR-34, FR-35).

Kênh điền tự động vào Botcake CHƯA kiểm chứng -> chế độ EXPORT_ONLY: app chỉ xuất file
gói điền sẵn (.xlsx) + bản xem trước để người vận hành dán/nhập 1 lần. Không mô phỏng
trình duyệt, không tự gõ vào Botcake. push() bị khóa khi chưa kiểm chứng.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import ROOT
from .linkdoc import LinkDoc

EXPORT_DIR = ROOT / "exports" / "botcake"
URL_RE = re.compile(r"https?://[^\s<>\"']+")

PENDING = "BOTCAKE_PENDING"      # chưa tạo gói
FILLED = "BOTCAKE_FILLED"        # đã tự điền (chỉ khi kênh đã kiểm chứng)
EXPORTED = "BOTCAKE_EXPORTED"    # đã xuất gói, chờ điền tay
MANUAL = "BOTCAKE_MANUAL"        # đã điền tay và xác nhận
FAILED = "BOTCAKE_FAILED"
STALE = "BOTCAKE_STALE"          # link đã đổi sau khi tạo gói
SKIPPED = "BOTCAKE_SKIPPED"      # Page tắt Botcake

STATUS_LABEL = {
    PENDING: "Chờ điền Botcake", FILLED: "Đã điền Botcake", EXPORTED: "Đã xuất gói - chờ điền tay",
    MANUAL: "Đã điền tay", FAILED: "Lỗi điền", STALE: "Link đã đổi - phải tạo lại gói",
    SKIPPED: "Page tắt Botcake",
}

PRODUCT_ANSWER = "Dạ link {ten_san_pham} ({ten_set}) đây chị nhé: {link}"
SET_ANSWER_HEAD = "Dạ link {ten_set} đây chị nhé:"
ASK_SET_ANSWER = "Dạ {ten_san_pham} có ở {cac_set}, chị muốn lấy link của Set nào ạ?"
GENERIC_ANSWER = "Dạ chị muốn lấy link {cac_set} ạ? Link đủ các set em để ở bình luận của bài nha."
GENERIC_KEYWORDS = ["link đâu", "link ở đâu", "xin link", "cho xin link", "cho em xin link", "link sp", "link"]


def _kw(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip().lower())


def _fill(template: str, **values: str) -> str:
    out = template
    for k, v in values.items():
        out = out.replace("{" + k + "}", v)
    return out


def build_pack(doc: LinkDoc, faq: dict | None, *, page: dict, code: str, clip: dict | None,
               caption: str, comment: str) -> dict[str, Any]:
    """BotcakeFillPack: entries[{keyword(s), answerText, productLink, setNo}] + FAQ + chuyển người thật."""
    entries: list[dict[str, Any]] = []
    sets_with_links = [s for s in doc.sets if s.links]
    set_names = [f"Set {s.set_no}" for s in sets_with_links]

    # tên sản phẩm trùng giữa các Set -> từ khóa phải kèm số Set
    by_name: dict[str, list[int]] = {}
    for lk in doc.links:
        if lk.product_name:
            by_name.setdefault(_kw(lk.product_name), []).append(lk.set_no)
    dup_names = {n for n, sets in by_name.items() if len(set(sets)) > 1}

    for lk in doc.links:
        ten_set = f"Set {lk.set_no}"
        name = lk.product_name or f"sản phẩm {lk.order_index}"
        n = _kw(name)
        if n in dup_names:
            kws = [f"{n} set {lk.set_no}", f"set {lk.set_no} {n}", f"link {n} set {lk.set_no}"]
        else:
            kws = [n, f"link {n}"]
        entries.append({"type": "SAN_PHAM", "keywords": kws, "set_no": lk.set_no, "product": name,
                        "link": lk.url, "answer": _fill(PRODUCT_ANSWER, ten_san_pham=name, ten_set=ten_set, link=lk.url)})

    for n in sorted(dup_names):
        sets = sorted(set(by_name[n]))
        display = next(lk.product_name for lk in doc.links if _kw(lk.product_name) == n)
        entries.append({"type": "HOI_LAI_SET", "keywords": [n, f"link {n}"], "set_no": None, "product": display,
                        "link": "", "answer": _fill(ASK_SET_ANSWER, ten_san_pham=display,
                                                    cac_set=" hay ".join(f"Set {x}" for x in sets))})

    for s in sets_with_links:
        ten_set = f"Set {s.set_no}"
        body = "\n".join(f"- {lk.product_name}: {lk.url}" if lk.product_name else f"- {lk.url}" for lk in s.links)
        entries.append({"type": "SET", "keywords": [f"set {s.set_no}", f"set{s.set_no}", f"link set {s.set_no}"],
                        "set_no": s.set_no, "product": "", "link": "",
                        "answer": _fill(SET_ANSWER_HEAD, ten_set=ten_set) + "\n" + body})

    entries.append({"type": "HOI_LINK_CHUNG", "keywords": GENERIC_KEYWORDS, "set_no": None, "product": "",
                    "link": "", "answer": _fill(GENERIC_ANSWER, cac_set=", ".join(set_names))})

    # FAQ 6 nhóm: thay tên + link của sản phẩm chính (sản phẩm đầu tiên của Set 1)
    main = next((s.links[0] for s in doc.sets if s.set_no == 1 and s.links), doc.links[0])
    faq = faq or {}
    faq_answers = []
    for key, g in (faq.get("groups") or {}).items():
        faq_answers.append({"group": key, "label": g.get("label", key),
                            "keywords": [_kw(k) for k in g.get("keywords") or []],
                            "answer": _fill(g.get("answer", ""), ten_san_pham=main.product_name or "sản phẩm",
                                            ten_set=f"Set {main.set_no}", link=main.url)})
    h = faq.get("handoff_to_human") or {}
    handoff = {"label": h.get("label", "Chuyển người thật"), "keywords": [_kw(k) for k in h.get("keywords") or []],
               "action": "CHUYỂN NGƯỜI THẬT - Botcake không tự trả lời"}

    return {
        "page_folder": page["drive_folder"], "page_name": page.get("page_name", ""),
        "page_id": page.get("page_id") or "", "code": code,
        "clip_id": (clip or {}).get("id", ""), "clip_name": (clip or {}).get("name", ""),
        "txt_hash": doc.link_hash, "txt_path": doc.src_path, "caption": caption, "comment": comment,
        "entries": entries, "faq_answers": faq_answers, "handoff": handoff,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def verify_pack(pack: dict[str, Any], doc: LinkDoc) -> list[str]:
    """Nghiệm thu FR-34: đủ câu trả lời mỗi sản phẩm, đúng Set, link nguyên văn, 0 link tự bịa, FAQ đã thay biến."""
    problems = []
    txt_urls = {lk.url for lk in doc.links}
    products = [e for e in pack["entries"] if e["type"] == "SAN_PHAM"]
    if len(products) != len(doc.links):
        problems.append(f"Gói có {len(products)} câu trả lời sản phẩm, bài có {len(doc.links)} link.")
    for e, lk in zip(products, doc.links):
        if e["link"] != lk.url or lk.url not in e["answer"] or e["set_no"] != lk.set_no:
            problems.append(f"Câu trả lời cho '{lk.product_name}' (Set {lk.set_no}) không khớp link/Set của bài.")
    texts = [e["answer"] for e in pack["entries"]] + [f["answer"] for f in pack["faq_answers"]]
    for t in texts:
        for u in URL_RE.findall(t):
            if u not in txt_urls:
                problems.append(f"Link không có trong bài: {u}")
        if re.search(r"\{[a-z_]+\}", t):
            problems.append(f"Còn biến chưa thay: {t[:60]}")
    return problems


def _safe(s: str) -> str:
    s = unicodedata.normalize("NFD", s).replace("đ", "d").replace("Đ", "D")
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return re.sub(r"[^A-Za-z0-9.]+", "_", s).strip("_")


def export_file(pack: dict[str, Any]) -> Path:
    """Xuất botcake_pack_<page>_<D.M.S>.xlsx (chế độ B - EXPORT_ONLY)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = EXPORT_DIR / f"botcake_pack_{_safe(pack['page_folder'])}_{pack['code']}.xlsx"
    wb = Workbook()
    head_font, head_fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="0866FF")

    def sheet(ws, headers, rows, widths):
        ws.append(headers)
        for c in ws[1]:
            c.font, c.fill = head_font, head_fill
        for r in rows:
            ws.append(r)
        for i, w in enumerate(widths):
            ws.column_dimensions[chr(65 + i)].width = w
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.freeze_panes = "A2"

    ws = wb.active
    ws.title = "Tu_khoa_link"
    sheet(ws, ["STT", "Loại", "Từ khóa (mỗi dòng 1 từ khóa)", "Câu trả lời", "Set", "Sản phẩm", "Link"],
          [[i, e["type"], "\n".join(e["keywords"]), e["answer"], e["set_no"] or "", e["product"], e["link"]]
           for i, e in enumerate(pack["entries"], start=1)], [5, 16, 32, 60, 6, 24, 40])
    sheet(wb.create_sheet("FAQ"), ["Nhóm", "Từ khóa", "Câu trả lời"],
          [[f["label"], "\n".join(f["keywords"]), f["answer"]] for f in pack["faq_answers"]], [18, 32, 70])
    h = pack["handoff"]
    sheet(wb.create_sheet("Chuyen_nguoi_that"), ["Từ khóa", "Xử lý"],
          [[k, h["action"]] for k in h["keywords"]], [32, 50])
    sheet(wb.create_sheet("Thong_tin"), ["Mục", "Giá trị"], [
        ["Page", pack["page_name"]], ["Folder Drive", pack["page_folder"]], ["page_id", pack["page_id"] or "(chưa có)"],
        ["Mã ngày/buổi", pack["code"]], ["Clip", pack["clip_name"]], ["Nguồn link", pack["txt_path"]],
        ["linkHash", pack["txt_hash"]], ["Caption tham chiếu (không đăng lại qua Botcake)", pack["caption"]],
        ["Comment link", pack["comment"]], ["Tạo lúc", pack["created_at"]],
        ["Chế độ", "EXPORT_ONLY - kênh điền Botcake tự động CHƯA kiểm chứng. Dán/nhập tay vào Botcake, "
                   "rồi bấm 'Đánh dấu đã điền Botcake' trong app."],
    ], [34, 90])
    tmp = path.with_suffix(".xlsx.tmp")
    wb.save(tmp)
    tmp.replace(path)
    return path
