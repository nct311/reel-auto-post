"""Link rút gọn s.shopee.vn -> link dài shopee.vn cho caption (11/12/2026). Shopee giả lập, không gọi mạng.
Chạy: .venv\\Scripts\\python.exe -m tests.test_long_link"""
import io
import urllib.error

from app import caption as cap_mod
from app import publisher as pub
from app import shopee

SHORT = "https://s.shopee.vn/TESTshort1"
# đúng dạng Shopee trả về thật (11/12/2026): trang mở app + mã phiên dùng 1 lần + tham số affiliate
REDIRECT = ("https://shopee.vn/opaanlp/111111111/22222222222?__mobile__=1&credential_token=abc&exp_group=rollout"
            "&gads_t_sig=xyz&mmp_pid=an_10000000001&uls_trackid=trackid001&utm_campaign=id_TESTCAMPAIGN"
            "&utm_content=TESTCONTENT&utm_medium=affiliates&utm_source=an_10000000001"
            "&utm_term=testterm01")
LONG = ("https://shopee.vn/product/111111111/22222222222?mmp_pid=an_10000000001&uls_trackid=trackid001"
        "&utm_campaign=id_TESTCAMPAIGN&utm_content=TESTCONTENT&utm_medium=affiliates"
        "&utm_source=an_10000000001&utm_term=testterm01")
OPENED = []


class FakeShopee:
    def open(self, req, timeout=0):
        OPENED.append(req.full_url)
        if req.full_url == SHORT:
            raise urllib.error.HTTPError(req.full_url, 301, "Moved", {"Location": REDIRECT}, io.BytesIO(b""))
        raise urllib.error.URLError("offline")


def test_1_short_to_long_keeps_affiliate_drops_session_tokens():
    shopee.opener_factory = FakeShopee
    OPENED.clear()
    url, note = shopee.long_link(SHORT)
    assert url == LONG, url
    assert "credential_token" not in url and "gads_t_sig" not in url and "__mobile__" not in url
    assert "utm_source=an_10000000001" in url and "mmp_pid=an_10000000001" in url   # giữ hoa hồng affiliate
    assert OPENED == [SHORT]                         # chỉ đi theo chuyển hướng, không tải trang sản phẩm
    assert note == "Đã đổi sang link dài shopee.vn"


def test_2_other_forms_and_failures():
    shopee.opener_factory = FakeShopee
    assert shopee.long_link("https://shopee.vn/Ao-len-i.1046745834.54317360046?gads_t_sig=x")[0] \
        == "https://shopee.vn/product/1046745834/54317360046"
    assert shopee.long_link("https://shopee.vn/product/1/2?utm_source=an_1")[0] == "https://shopee.vn/product/1/2?utm_source=an_1"
    url, note = shopee.long_link("https://s.shopee.vn/offline")      # mất mạng: không bịa link
    assert url is None and "Không mở được" in note
    assert shopee.canonical("https://evil.example.com/product/1/2") is None
    assert shopee.is_short(SHORT) and not shopee.is_short(LONG)


def test_3_publish_expands_old_short_caption_and_link_is_line_2():
    shopee.opener_factory = FakeShopee
    old = f"Áo nâu xinh\n💬 Nhắn tin Page để nhận đủ link\n#a #b\nLink mua giảm 20%: {SHORT}"   # bài lưu trước 11/12
    cap = pub._long_link_caption({"id": "j", "page_folder": "p", "code": "11.12.2"}, cap_mod.link_second(old))
    assert cap == f"Áo nâu xinh\nLink mua giảm 20%: {LONG}\n💬 Nhắn tin Page để nhận đủ link\n#a #b", cap
    # đổi không được -> giữ link cũ, vẫn đăng (không chặn)
    shopee.opener_factory = None

    class Off:
        def open(self, req, timeout=0):
            raise urllib.error.URLError("offline")
    shopee.opener_factory = Off
    keep = pub._long_link_caption({"id": "j", "page_folder": "p", "code": "x"}, cap_mod.link_second(old))
    assert SHORT in keep


if __name__ == "__main__":
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
            print("PASS", name)
    print(f"OK {n}/{n}")
