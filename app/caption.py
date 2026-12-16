"""Caption + comment link tự sinh từ link Shopee nhập trong tool (mục 7, FR-11, FR-15).

13/12/2026 (bản 0.9.5, chủ shop chốt): caption KHÔNG còn link Shopee. Caption = câu mở đầu + "💬 Nhắn tin Page để
nhận đủ link" + hashtag. Link Set nằm ở comment đầu tiên của Page (cart_comment) + Botcake + nhắn riêng khi khách
comment. Dòng "Link mua giảm 20%: ..." của bài lưu trước đó bị bỏ lúc đăng (strip_link). Mô tả cũ bên dưới để tham khảo.

Caption đăng lên Meta (chủ shop chốt 11/12/2026: dòng link ngay SAU dòng caption chính, TRƯỚC hashtag;
link là link dài shopee.vn - Facebook không đọc được link rút gọn s.shopee.vn):
    <câu mở đầu>                                        ┐ caption chính
    Link mua giảm 20%: <link dài shopee.vn>              <- dòng 2, tính NGOÀI 150 ký tự
    💬 Nhắn tin Page để nhận đủ link                     ├ dưới 150 ký tự, đúng 6 hashtag
    #ShopeeVN #ShopeeFinds #ShopeeHaul #<3 hashtag danh mục> ┘
Từ 10/12/2026 KHÔNG đăng comment ghim nữa: link Set chỉ đưa vào Botcake (khách nhắn inbox -> Botcake trả link).

Tên hiển thị "Link mua giảm 20%": Graph API (Reels finish / comments) KHÔNG có trường đặt tên cho link;
thẻ xem trước link do Facebook tự lấy tiêu đề từ trang Shopee (og:title) và tool không đổi được.
Cách thay thế (chủ shop chốt 08/12/2026): dòng đầu caption và dòng đầu comment đều là
"Link mua giảm 20%: <link chính>" - người xem đọc đúng tên đó trước khi bấm link.

Link chính = link Shopee chủ shop dán ở Hàng chờ › Nhập link cho đúng Page + mã ngày/buổi.
Comment ghim: dòng đầu là đúng link chính đó với cùng tên "Link mua giảm 20%", sau đó tên sản phẩm + link.
Đây là cách thay thế việc gắn giỏ hàng (chủ shop chốt 08/12/2026): Graph API không có lệnh gắn giỏ hàng /
liên kết sản phẩm cho Reels của Page, nên app KHÔNG bịa link giỏ hàng và KHÔNG gọi endpoint gắn sản phẩm nào.

- Không ai nhập tay caption / hashtag: câu mở đầu tự viết từ tên sản phẩm (tool tự lấy từ link Shopee),
  theo các mẫu câu không chứa giá / khuyến mãi / quà tặng / thông số; không trùng giữa các bài trong 1 ngày.
- 6 hashtag = 3 cố định + 3 theo danh mục của Page (config/categories.yaml).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from .linkdoc import LinkDoc

MAX_LEN = 149  # caption chính "dưới 150 ký tự" (không tính dòng link chính)
LINK_LABEL = "Link mua giảm 20%"  # tên hiển thị link chính - dùng y hệt ở caption và dòng đầu comment ghim
POINTER = "💬 Nhắn tin Page để nhận đủ link"  # 10/12/2026: bỏ comment ghim, link Set gửi qua Botcake

# Mẫu câu mở đầu: chỉ khen / gợi ý phối đồ, KHÔNG có giá, khuyến mãi, quà tặng, thông số.
OPENINGS = [
    "{sp} xinh xỉu nè", "Mê {sp} quá trời", "{sp} lên đồ là xinh", "Phối {sp} siêu dễ",
    "Nay mặc {sp} nha", "Ai mê {sp} hong?", "Outfit nay: {sp}", "{sp} chuẩn gu nàng",
    "Lên đồ cùng {sp}", "{sp} mặc là mê", "Gợi ý: {sp}", "Đổi gió với {sp}",
    "{sp} cho nàng nè", "Thử ngay {sp} nha", "{sp} xinh hết nấc", "Cực xinh với {sp}",
    "Nàng ơi, {sp} nè", "{sp} đi chơi là chuẩn", "Mix nhanh {sp}", "{sp} - mặc là xinh",
    "Tủ đồ cần {sp}", "Xinh xắn cùng {sp}", "Hôm nay diện {sp}", "{sp} nhìn là thích",
    "Nhẹ nhàng với {sp}", "{sp} cho ngày mới", "Bật mood với {sp}", "{sp} đáng yêu ghê",
    "Góc phối đồ: {sp}", "{sp} - gu của nàng?", "Diện {sp} đi nàng", "Cùng phối {sp} nha",
    "{sp} xinh khỏi bàn", "Lưu ngay {sp} nha", "{sp} hợp đi làm nè", "Dạo phố với {sp}",
]

ERR_TOO_LONG = "HELD_CAPTION_TOO_LONG"
ERR_HASHTAGS = "CAPTION_HASHTAG_CONFIG"


@dataclass
class CaptionResult:
    ok: bool
    text: str             # caption đăng lên Meta = dòng "Link mua giảm 20%: <link chính>" + caption chính
    opening: str
    source: str           # AUTO
    main_link: str
    main_product: str
    length: int           # độ dài caption chính (không tính dòng link) - luôn < 150 khi ok
    error: str | None = None
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


def hashtags_for(category: str | None, categories: dict | None) -> tuple[list[str], str | None]:
    cats = categories or {}
    fixed = list(cats.get("fixed_hashtags") or [])
    cat_key = category or cats.get("default_category")
    cat = (cats.get("categories") or {}).get(cat_key) or {}
    tags = fixed + list(cat.get("hashtags") or [])
    norm = [t if t.startswith("#") else "#" + t for t in (x.strip() for x in tags) if t]
    if len(fixed) != 3 or len(norm) != 6 or len({t.lower() for t in norm}) != 6:
        return norm, (f"Danh mục '{cat_key}' không ra đúng 6 hashtag khác nhau (3 cố định + 3 danh mục). "
                      "Sửa config/categories.yaml.")
    return norm, None


def main_product(doc: LinkDoc) -> tuple[str, str, bool]:
    """(tên, link, có đúng là Set 1 không). Link chính duy nhất của mỗi Reel."""
    for s in doc.sets:
        if s.set_no == 1 and s.links:
            return doc.main_name or s.links[0].product_name, doc.caption_url or s.links[0].url, True
    first = doc.links[0]
    return doc.main_name or first.product_name, doc.caption_url or first.url, False


def link_line(link: str) -> str:
    return f"{LINK_LABEL}: {link}"


def _assemble(opening: str, tags: list[str]) -> str:
    """Caption chính - phần bị giới hạn dưới 150 ký tự."""
    return f"{opening}\n{POINTER}\n{' '.join(tags)}"


def _with_link(main: str, link: str) -> str:
    """Từ 13/12/2026 caption không còn dòng link Shopee - giữ tên hàm cho chỗ gọi cũ, trả nguyên caption chính."""
    return main


def strip_link(text: str) -> str:
    """Bỏ mọi dòng "Link mua giảm 20%: ..." (bài lưu trước 13/12/2026) - caption đăng lên không có link Shopee."""
    return "\n".join(ln for ln in (text or "").split("\n") if not ln.startswith(LINK_LABEL + ":"))


def set_lines(doc: LinkDoc) -> list[str]:
    """Các Set dạng ❤️Set 1: / 👉 tên sản phẩm: link (giống comment / ảnh mẫu của chủ shop 16/12/2026)."""
    out: list[str] = []
    for st in doc.sets:
        if not st.links:
            continue
        out.append(f"❤️Set {st.set_no}:")
        out += [f"👉 {lk.product_name}: {lk.url}" if lk.product_name else f"👉 {lk.url}" for lk in st.links]
    return out


def post_caption(text: str, link: str, doc: LinkDoc | None = None, with_sets: bool = False) -> str:
    """Caption lúc đăng (16/12/2026, chủ shop chốt - cả API và trình duyệt): dòng 1 caption chính, dòng 2
    "Link mua giảm 20%: <link chính>" (ngay sau caption chính, trước hashtag, không để cuối), rồi phần còn lại.
    Caption chỉ có 1 link Shopee (link chính); đủ Set link nằm ở comment đầu tiên + Botcake. with_sets chỉ để
    dự phòng, publisher KHÔNG dùng (chủ shop chốt 16/12/2026: không dán link Set vào caption).
    Link chính đứng đầu tiên trong caption -> Facebook lấy đúng link chính cho biểu ngữ sản phẩm."""
    lines = strip_link(text).split("\n")
    head, rest = lines[:1], lines[1:]
    mid = [link_line(link)] if link else []
    sets = set_lines(doc) if (with_sets and doc is not None) else []
    if sets:
        mid += sets
        rest = [ln for ln in rest if ln.strip() != POINTER]
    return "\n".join(head + mid + rest)


def api_caption(text: str) -> str:
    """Chế độ 1 - đăng qua API (16/12/2026, chủ shop chốt): caption KHÔNG có link Shopee - dòng caption chính, dòng
    "💬 Nhắn tin Page để nhận đủ link", hashtag (caption tool tạo luôn có dòng này). Chỉ bỏ dòng link Shopee, phần
    còn lại giữ đúng chữ (caption sửa tay đăng đúng như đã sửa). Đủ Set link nằm ở comment đầu tiên + Botcake."""
    return strip_link(text)


def link_second(text: str) -> str:
    """Caption: bảo đảm dòng "Link mua giảm 20%: ..." là dòng 2 (bài cũ để dòng này ở đầu / ở cuối)."""
    lines = (text or "").split("\n")
    for i, ln in enumerate(lines):
        if ln.startswith(LINK_LABEL + ":"):
            rest = lines[:i] + lines[i + 1:]
            return "\n".join(rest[:1] + [ln] + rest[1:]) if rest else ln
    return text


link_last = link_second   # tên cũ (trước 11/12/2026)


def second_line_ok(text: str, link: str) -> bool:
    lines = (text or "").split("\n")
    return len(lines) > 1 and lines[1] == link_line(link)


def replace_link(text: str, old: str, new: str) -> str:
    """Thay link trong dòng "Link mua giảm 20%: ..." (đổi link rút gọn sang link dài lúc đăng)."""
    return "\n".join(link_line(new) if ln == link_line(old) else ln for ln in (text or "").split("\n"))


last_line_ok = second_line_ok   # tên cũ


def link_first(text: str) -> str:
    """Comment ghim: bảo đảm dòng "Link mua giảm 20%: ..." là dòng đầu."""
    lines = (text or "").split("\n")
    for i, ln in enumerate(lines):
        if ln.startswith(LINK_LABEL + ":"):
            return "\n".join([ln] + lines[:i] + lines[i + 1:]) if i else text
    return text


def first_line_ok(text: str, link: str) -> bool:
    return (text or "").split("\n", 1)[0] == link_line(link)


def _start_index(seed: str) -> int:
    return int(hashlib.sha256(seed.encode("utf-8")).hexdigest(), 16) % len(OPENINGS)


def build_caption(doc: LinkDoc, *, category: str | None, categories: dict | None,
                  seed: str, used_openings: set[str] | None = None,
                  prefer_opening: str | None = None) -> CaptionResult:
    """seed (vd Page + mã D.M.S) để chọn mẫu câu ổn định; used_openings = câu mở đầu
    đã dùng cho bài khác trong cùng ngày, để không lặp lại."""
    used = {u.casefold() for u in (used_openings or set())}
    name, link, from_set1 = main_product(doc)
    tags, tag_err = hashtags_for(category, categories)
    if tag_err:
        return CaptionResult(False, "", "", "", link, name, 0, ERR_HASHTAGS, tag_err)
    budget = MAX_LEN - len(_assemble("", tags))
    note = "" if (name or "").strip() else "Chưa lấy được tên sản phẩm - caption dùng tên chung. "

    if budget < 8:
        return CaptionResult(False, "", "", "AUTO", link, name, 0, ERR_TOO_LONG,
                             "Hashtag quá dài, không còn chỗ cho câu mở đầu dưới 150 ký tự.")
    sp = (name or "Outfit").strip()
    start = _start_index(seed)
    order = [OPENINGS[(start + i) % len(OPENINGS)] for i in range(len(OPENINGS))]
    chosen = None
    # 0) giữ câu đã sinh lần trước cho đúng bài này (ổn định khi bấm Ghép lại)
    if prefer_opening and len(prefer_opening) <= budget and prefer_opening.casefold() not in used:
        chosen = prefer_opening
    # 1) mẫu đủ chỗ với tên đầy đủ, chưa dùng trong ngày
    for tpl in order if chosen is None else []:
        o = tpl.format(sp=sp)
        if len(o) <= budget and o.casefold() not in used:
            chosen = o
            break
    # 2) tên quá dài: rút gọn tên (chỉ ở caption, link giữ nguyên)
    if chosen is None:
        for tpl in order:
            room = budget - len(tpl.replace("{sp}", ""))
            if room >= 4:
                short = sp if len(sp) <= room else sp[:room - 1].rstrip() + "…"
                o = tpl.format(sp=short)
                if o.casefold() not in used:
                    chosen = o
                    note += "Tên sản phẩm dài - đã rút gọn trong caption. "
                    break
    if chosen is None:
        return CaptionResult(False, "", "", "AUTO", link, name, 0, ERR_TOO_LONG,
                             "Không tạo được câu mở đầu khác các bài cùng ngày trong giới hạn 150 ký tự.")
    text = _assemble(chosen, tags)
    return CaptionResult(True, _with_link(text, link), chosen, "AUTO", link, name, len(text), None, note.strip())


# ---------- caption sửa tay trong form Nhập link (09/12/2026) ----------
MANUAL_MAX = 150   # caption chính sửa tay: tối đa 150 ký tự (không tính dòng "Link mua giảm 20%: ...")
ERR_MANUAL = "HELD_CAPTION_TOO_LONG"


def main_part(text: str) -> str:
    """Phần caption chính (bỏ dòng "Link mua giảm 20%: ..." do tool tự thêm)."""
    lines = [ln for ln in (text or "").splitlines() if not ln.startswith(LINK_LABEL + ":")]
    return "\n".join(lines).strip()


def check_manual(text: str) -> str | None:
    """None nếu dùng được; ngược lại là lý do."""
    t = main_part(text)
    if not t:
        return "Caption trống."
    if len(t) > MANUAL_MAX:
        return f"Caption dài {len(t)} ký tự - vượt quá {MANUAL_MAX} ký tự."
    return None


def manual_caption(text: str, doc: LinkDoc) -> CaptionResult:
    """Dùng ĐÚNG caption chủ shop đã sửa; tool chỉ thêm dòng link chính lên đầu như mọi bài."""
    name, link, _ = main_product(doc)
    t = main_part(text)
    err = check_manual(t)
    if err:
        return CaptionResult(False, "", "", "MANUAL", link, name, len(t), ERR_MANUAL, err)
    return CaptionResult(True, _with_link(t, link), t.split("\n", 1)[0], "MANUAL", link, name, len(t), None, "")


def build_comment(doc: LinkDoc) -> str:
    """Comment link: dòng đầu là link chính (cùng tên "Link mua giảm 20%" như caption), sau đó từng Set
    đúng thứ tự đã dán, mỗi Set liệt kê đủ "Tên: link"."""
    _, link, _ = main_product(doc)
    lines = [link_line(link)]
    for s in doc.sets:
        if not s.links:
            continue
        lines += ["", f"Set {s.set_no}:"]
        lines += [f"{lk.product_name}: {lk.url}" if lk.product_name else lk.url for lk in s.links]
    return "\n".join(lines)
