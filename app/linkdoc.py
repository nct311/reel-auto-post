"""Dữ liệu link của 1 bài (thay cho file txt trên Drive - đã bỏ hẳn ngày 09/12/2026).

Chủ shop dán nguyên đoạn "Set 1: / Tên: link / Set 2: ..." cho mỗi Page + mã ngày/buổi ngay trong tool
(form Nhập link). parse_block() tách theo dòng Set, mỗi dòng sản phẩm lấy tên trước dấu ":" và link Shopee
sau dấu ":". Link đầu tiên của Set 1 là link chính. Lưu SQLite (bảng post_links, cột sets_json) rồi dựng
LinkDoc để caption / comment / gói Botcake dùng chung 1 nguồn - không có file trung gian nào.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from urllib.parse import urlsplit

SRC_LABEL = "Nhập trong tool"


@dataclass
class ProductLink:
    set_no: int
    product_name: str
    url: str
    order_index: int  # thứ tự, bắt đầu từ 1


@dataclass
class LinkSet:
    set_no: int
    note: str
    links: list[ProductLink] = field(default_factory=list)


@dataclass
class LinkDoc:
    code: str | None
    src_path: str
    link_hash: str          # đổi link / tên -> hash đổi -> caption, comment, gói Botcake được làm lại
    sets: list[LinkSet]
    errors: list[str]
    warnings: list[str]
    main_name: str = ""     # tên dùng cho caption (tên thật lấy từ link Shopee; trống thì dùng tên đã dán)
    caption_url: str = ""   # link dài shopee.vn của link chính, dùng trong caption (11/12/2026)

    @property
    def links(self) -> list[ProductLink]:
        return [lk for s in self.sets for lk in s.links]

    @property
    def link_count(self) -> int:
        return len(self.links)

    @property
    def ok(self) -> bool:
        return not self.errors and self.link_count > 0

    def to_dict(self) -> dict:
        d = asdict(self)
        d.update(ok=self.ok, link_count=self.link_count, set_count=len(self.sets))
        return d


def is_valid_url(url: str) -> bool:
    try:
        p = urlsplit(url)
    except ValueError:
        return False
    return p.scheme in ("http", "https") and "." in (p.hostname or "")


def link_hash(url: str, name: str) -> str:
    return hashlib.sha256(f"{url}\n{name}".encode("utf-8")).hexdigest()


def from_link(url: str, product_name: str, code: str | None = None) -> LinkDoc:
    """1 Reel = 1 link Shopee chính (Set 1)."""
    name = (product_name or "").strip()
    doc = LinkDoc(code=code, src_path=SRC_LABEL, link_hash=link_hash(url, name), sets=[], errors=[], warnings=[])
    if not is_valid_url(url):
        doc.errors.append(f"Link sai định dạng: {url[:80]}")
        return doc
    doc.sets.append(LinkSet(set_no=1, note="", links=[ProductLink(1, name, url, 1)]))
    return doc


# ---------------- dán nguyên đoạn Set ----------------
SET_RE = re.compile(r"^\s*(?:set|sét|sệt)\s*(\d{1,2})\s*[:.\-–)]*\s*(.*)$", re.IGNORECASE)
URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
BULLET_RE = re.compile(r"^\s*(?:[-*•+]+|\d{1,2}[.)])\s+")
MAX_SETS, MAX_LINKS = 10, 30


def _clean_url(u: str) -> str:
    return u.rstrip(".,;)]}>»")


def parse_block(text: str, is_shopee=None) -> tuple[list[dict], list[str], list[str]]:
    """Tách đoạn dán thành [{set_no, links:[{name, url}]}] theo đúng thứ tự đã dán.
    Trả (sets, lỗi, cảnh báo). Có lỗi thì không lưu."""
    sets: list[dict] = []
    errors: list[str] = []
    warnings: list[str] = []
    cur: dict | None = None
    for n, raw in enumerate((text or "").replace("\r", "").split("\n"), 1):
        line = raw.strip()
        if not line:
            continue
        m = SET_RE.match(line)
        if m:
            no = int(m.group(1))
            if any(x["set_no"] == no for x in sets):
                errors.append(f"Dòng {n}: Set {no} bị lặp - mỗi Set chỉ ghi 1 lần.")
            cur = {"set_no": no, "links": []}
            sets.append(cur)
            line = (m.group(2) or "").strip()
            if not line:
                continue
        urls = URL_RE.findall(line)
        if not urls:
            warnings.append(f"Dòng {n} không có link - bỏ qua: {line[:60]}")
            continue
        if len(urls) > 1:
            errors.append(f"Dòng {n} có {len(urls)} link - mỗi dòng chỉ 1 sản phẩm (Tên: link).")
            continue
        url = _clean_url(urls[0])
        name = BULLET_RE.sub("", line[:line.find(urls[0])]).strip().rstrip(":：-–—").strip()
        if is_shopee and not is_shopee(url):
            errors.append(f"Dòng {n}: chỉ nhận link Shopee - {url[:60]}")
            continue
        if not name:
            warnings.append(f"Dòng {n}: chưa có tên trước dấu ':' - comment chỉ ghi link.")
        if cur is None:   # dán link mà chưa có dòng Set nào -> coi là Set 1
            cur = {"set_no": 1, "links": []}
            sets.append(cur)
        cur["links"].append({"name": name, "url": url})
    for x in sets:
        if not x["links"]:
            errors.append(f"Set {x['set_no']} chưa có link nào.")
    total = sum(len(x["links"]) for x in sets)
    if not total:
        errors.append("Chưa có link Shopee nào. Dán dạng: Set 1: / Tên sản phẩm: https://s.shopee.vn/...")
    elif not any(x["set_no"] == 1 and x["links"] for x in sets):
        errors.append("Thiếu Set 1 - link đầu tiên của Set 1 là link chính của bài.")
    if len(sets) > MAX_SETS or total > MAX_LINKS:
        errors.append(f"Tối đa {MAX_SETS} Set / {MAX_LINKS} link mỗi bài.")
    return sets, errors, warnings


def main_link(sets: list[dict]) -> dict:
    return next(x["links"][0] for x in sets if x["set_no"] == 1 and x["links"])


def to_text(sets: list[dict]) -> str:
    """Dựng lại đúng đoạn đã dán (để sửa)."""
    out = []
    for x in sets:
        out.append(f"Set {x['set_no']}:")
        out += [f"{lk['name']}: {lk['url']}" if lk["name"] else lk["url"] for lk in x["links"]]
    return "\n".join(out)


def from_sets(sets: list[dict], main_name: str = "", code: str | None = None) -> LinkDoc:
    h = hashlib.sha256((json.dumps(sets, ensure_ascii=False, sort_keys=True) + "\n" + main_name).encode("utf-8")).hexdigest()
    doc = LinkDoc(code=code, src_path=SRC_LABEL, link_hash=h, sets=[], errors=[], warnings=[], main_name=main_name)
    for x in sets:
        ls = LinkSet(set_no=int(x["set_no"]), note="")
        for i, lk in enumerate(x["links"], 1):
            if not is_valid_url(lk["url"]):
                doc.errors.append(f"Link sai định dạng: {lk['url'][:80]}")
            ls.links.append(ProductLink(ls.set_no, lk.get("name", ""), lk["url"], i))
        doc.sets.append(ls)
    return doc


def stored_sets(row: dict) -> list[dict]:
    """Bộ Set đã lưu; bản ghi cũ (1 link) -> Set 1 với 1 link."""
    try:
        sets = json.loads(row.get("sets_json") or "[]")
    except ValueError:
        sets = []
    return sets or [{"set_no": 1, "links": [{"name": row.get("product_name", ""), "url": row["url"]}]}]


def from_stored(row: dict, code: str | None = None) -> LinkDoc:
    if not row.get("sets_json"):     # bản ghi cũ: giữ đúng hash cũ để bài đã tạo không bị coi là đổi link
        doc = from_link(row["url"], row.get("product_name", ""), code=code)
    else:
        doc = from_sets(stored_sets(row), row.get("product_name", ""), code=code)
    doc.caption_url = row.get("caption_url") or ""
    return doc
