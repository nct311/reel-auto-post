"""Lấy tên sản phẩm từ link Shopee - không cần đăng nhập, không gọi API riêng của Shopee.

Link rút gọn (s.shopee.vn/..., shope.ee/...) chuyển hướng sang trang sản phẩm có dạng
    https://shopee.vn/<Tên-sản-phẩm-có-gạch-nối>-i.<shopid>.<itemid>?...
Tool chỉ đi theo chuyển hướng (không tải trang sản phẩm) và đọc tên từ đường dẫn đó.
Link dạng /product/<shopid>/<itemid> (không có tên) -> thử thẻ og:title của trang; vẫn không có thì báo
"không lấy được tên" và caption dùng tên chung - KHÔNG bịa tên.
"""
from __future__ import annotations

import html
import re
import urllib.error
import urllib.request
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlsplit

from .logs import log

SHOPEE_HOSTS = ("shopee.vn", "shope.ee", "shp.ee")
_SLUG_RE = re.compile(r"^/(.+)-i\.(\d+)\.(\d+)/?$")
_OG_RE = re.compile(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', re.I)
_BRACKET_RE = re.compile(r"[\[\(【][^\]\)】]{0,40}[\]\)】]")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
MAX_NAME = 28  # tên ngắn dùng trong caption (link giữ nguyên văn)

opener_factory = None  # thay được trong test


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # tự đi từng bước để đọc tên ngay ở bước có tên, không tải trang
        return None


def is_shopee(url: str) -> bool:
    try:
        p = urlsplit(url.strip())
    except ValueError:
        return False
    host = (p.hostname or "").lower()
    return p.scheme in ("http", "https") and any(host == h or host.endswith("." + h) for h in SHOPEE_HOSTS)


def name_from_url(url: str) -> str | None:
    m = _SLUG_RE.match(urlsplit(url).path)
    if not m:
        return None
    name = unquote(m.group(1)).replace("-", " ")
    return re.sub(r"\s+", " ", name).strip() or None


def short_name(full: str, limit: int = MAX_NAME) -> str:
    """Tên gọn cho caption: bỏ [CÓ SẴN] / (Hàng mới)..., cắt ở ranh giới chữ, tối đa ~28 ký tự."""
    s = _BRACKET_RE.sub(" ", html.unescape(full or ""))
    s = re.sub(r"[|•★✨🔥⭐]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" -,.;:")
    if len(s) <= limit:
        return s
    cut = s[:limit + 1].rsplit(" ", 1)[0].strip(" -,.;:")
    return cut or s[:limit]


def _open(url: str, timeout: int):
    op = opener_factory() if opener_factory else urllib.request.build_opener(_NoRedirect)
    return op.open(urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "vi-VN,vi;q=0.9"}),
                   timeout=timeout)


def product_name(url: str, timeout: int = 12) -> tuple[str | None, str]:
    """(tên đầy đủ hoặc None, ghi chú). Không ném lỗi: mất mạng / Shopee chặn -> None kèm lý do."""
    url = url.strip()
    name = name_from_url(url)
    if name:
        return name, "Lấy từ link"
    cur = url
    try:
        for _ in range(6):
            try:
                resp = _open(cur, timeout)
            except urllib.error.HTTPError as e:
                loc = e.headers.get("Location") if e.code in (301, 302, 303, 307, 308) else None
                if not loc:
                    return None, f"Shopee trả về lỗi {e.code}"
                cur = urljoin(cur, loc)
                name = name_from_url(cur)
                if name:
                    return name, "Lấy từ link Shopee"
                continue
            with resp:
                body = resp.read(400_000).decode("utf-8", "ignore")
            m = _OG_RE.search(body)
            if m and m.group(1).strip() and "shopee" not in m.group(1).lower()[:12]:
                return html.unescape(m.group(1)).strip(), "Lấy từ trang Shopee"
            return None, "Trang Shopee không ghi tên sản phẩm"
        return None, "Link chuyển hướng quá nhiều lần"
    except (OSError, ValueError) as e:
        log.warning("SHOPEE_NAME_FAIL url=%s %s", url[:60], type(e).__name__)
        return None, f"Không mở được link ({type(e).__name__})"


# ---------- link dài cho caption (11/12/2026) ----------
# Facebook không đọc được link rút gọn s.shopee.vn trong caption -> đổi sang link dài shopee.vn của ĐÚNG sản phẩm.
# Giữ tham số tiếp thị liên kết (utm_*, mmp_pid, uls_trackid) để Shopee vẫn tính hoa hồng; bỏ mã phiên dùng 1 lần
# (credential_token, gads_t_sig, exp_group, __mobile__...) vì chúng đổi mỗi lần mở và làm link dài ~700 ký tự.
_ITEM_RES = (re.compile(r"-i\.(\d+)\.(\d+)/?$"), re.compile(r"/product/(\d+)/(\d+)/?$"),
             re.compile(r"^/[A-Za-z0-9_]+/(\d+)/(\d+)/?$"))
KEEP_PARAMS = ("utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term", "mmp_pid", "uls_trackid")
SHORT_HOSTS = ("s.shopee.vn", "shope.ee", "shp.ee")


def is_short(url: str) -> bool:
    host = (urlsplit((url or "").strip()).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in SHORT_HOSTS)


def _item_ids(url: str) -> tuple[str, str] | None:
    p = urlsplit(url)
    if (p.hostname or "").lower() not in ("shopee.vn", "www.shopee.vn"):
        return None
    for rx in _ITEM_RES:
        m = rx.search(p.path)
        if m:
            return m.group(1), m.group(2)
    return None


def canonical(url: str) -> str | None:
    """https://shopee.vn/product/<shopid>/<itemid>?<tham số affiliate> - None nếu không phải trang 1 sản phẩm."""
    ids = _item_ids(url)
    if not ids:
        return None
    q = [(k, v) for k, v in parse_qsl(urlsplit(url).query, keep_blank_values=False) if k in KEEP_PARAMS]
    return f"https://shopee.vn/product/{ids[0]}/{ids[1]}" + (f"?{urlencode(q)}" if q else "")


def long_link(url: str, timeout: int = 12) -> tuple[str | None, str]:
    """(link dài hoặc None, ghi chú). Chỉ đi theo chuyển hướng (không tải trang), không ném lỗi."""
    url = (url or "").strip()
    if not is_short(url):
        c = canonical(url)
        return (c or url), ("Link đã là link dài" if c else "Không phải link rút gọn - giữ nguyên")
    cur = url
    try:
        for _ in range(6):
            try:
                resp = _open(cur, timeout)
                resp.close()
                return None, "Link rút gọn không chuyển hướng tới trang sản phẩm"
            except urllib.error.HTTPError as e:
                loc = e.headers.get("Location") if e.code in (301, 302, 303, 307, 308) else None
                if not loc:
                    return None, f"Shopee trả về lỗi {e.code}"
                cur = urljoin(cur, loc)
                c = canonical(cur)
                if c:
                    return c, "Đã đổi sang link dài shopee.vn"
        return None, "Link chuyển hướng quá nhiều lần"
    except (OSError, ValueError) as e:
        log.warning("SHOPEE_LONG_FAIL url=%s %s", url[:60], type(e).__name__)
        return None, f"Không mở được link ({type(e).__name__})"
