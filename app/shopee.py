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
from urllib.parse import unquote, urljoin, urlsplit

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
