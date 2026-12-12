"""Nghiệm thu Phase 3 (FR-11, FR-15, FR-34, FR-35) - caption, comment, gói Botcake tự sinh từ 1 link Shopee
nhập trong tool (không còn file txt). Chạy: .venv\\Scripts\\python.exe -m tests.test_phase3"""
import json
import re
import shutil
import tempfile
from pathlib import Path

import yaml

from app import botcake as bc
from app import content, db, linkdoc
from app.caption import OPENINGS, build_caption, build_comment, link_line
from app.matcher import READY

TMP = Path(tempfile.mkdtemp(prefix="rap_p3_"))
db.DB_PATH = TMP / "app.db"
db._initialized = False
bc.EXPORT_DIR = TMP / "exports"
CATS = yaml.safe_load(open("config/categories.yaml", encoding="utf-8"))
FAQ = yaml.safe_load(open("config/faq.yaml", encoding="utf-8"))
URL = "https://s.shopee.vn/AAA111"
DOC = linkdoc.from_link(URL, "Áo len Cardigan cổ chữ V", code="2.12.1")
PRICE_WORDS = re.compile(r"\d+\s*k\b|\d+\.?\d*\s*(đ|vnđ|vnd)|giảm|sale|freeship|quà|tặng|khuyến mãi|%", re.I)


def tags(text):
    return re.findall(r"#\w+", text)


# ---------------- caption ----------------
def cap_main(text):
    return "\n".join(ln for ln in text.split("\n") if not ln.startswith("Link mua giảm 20%:"))


def test_caption_auto_from_link_name():
    c = build_caption(DOC, category=None, categories=CATS, seed="p|2.12.1")
    lines = c.text.split("\n")
    main = c.text
    assert c.ok and c.source == "AUTO" and "Áo len Cardigan" in c.opening and c.main_link == URL
    # 13/12/2026: caption không còn link Shopee - câu mở đầu + "Nhắn tin Page để nhận đủ link" + hashtag
    assert lines[1] == "💬 Nhắn tin Page để nhận đủ link" and "Link mua" not in c.text
    assert lines[0] == c.opening and lines[-1].startswith("#")                  # hashtag ở cuối
    assert "http" not in main and len(main) == c.length < 150 and len(tags(c.text)) == 6


def test_30_auto_captions_unique_short_6_tags_no_price():
    used, texts = set(), []
    for i in range(30):
        c = build_caption(DOC, category=None, categories=CATS, seed=f"page{i % 15}|2.12.{i // 15 + 1}",
                          used_openings=used)
        assert c.ok, c.message
        assert c.length < 150 and len(cap_main(c.text)) == c.length, (c.length, c.text)
        assert "http" not in c.text and "Link mua" not in c.text
        t = tags(c.text)
        assert len(t) == 6 and t[:3] == ["#ShopeeVN", "#ShopeeFinds", "#ShopeeHaul"], t
        assert not PRICE_WORDS.search(c.opening), c.opening
        assert c.opening.casefold() not in {u.casefold() for u in used}
        used.add(c.opening)
        texts.append(c.text)
    assert len({t.split("\n")[0] for t in texts}) == 30


def test_openings_have_no_price_or_promo():
    for o in OPENINGS:
        assert not PRICE_WORDS.search(o), o


def test_long_product_name_shortened():
    d = linkdoc.from_link("https://s.shopee.vn/LONG1", "Đầm " + "rất " * 30 + "dài")
    c = build_caption(d, category=None, categories=CATS, seed="s")
    assert c.ok and c.length < 150 and "http" not in c.text and c.main_link == "https://s.shopee.vn/LONG1"


def test_no_name_uses_generic_and_says_so():
    c = build_caption(linkdoc.from_link("https://s.shopee.vn/X", ""), category=None, categories=CATS, seed="s")
    assert c.ok and "Outfit" in c.opening and "tên chung" in c.message


def test_bad_hashtag_config():
    c = build_caption(DOC, category=None, categories={"fixed_hashtags": ["#a"], "categories": {}}, seed="s")
    assert not c.ok and c.error == "CAPTION_HASHTAG_CONFIG"


def test_comment_first_line_is_main_link():
    cm = build_comment(DOC)
    c = build_caption(DOC, category=None, categories=CATS, seed="p|2.12.1")
    assert cm.split("\n", 1)[0] == link_line(c.main_link) == f"Link mua giảm 20%: {URL}"   # comment cũ: dòng đầu
    assert re.findall(r"https?://\S+", cm) == [URL, URL] and "Áo len Cardigan" in cm


def test_link_label_last_line_in_caption_first_line_in_comment():
    """Caption: dòng 'Link mua giảm 20%' ở dòng 2 (chốt 11/12/2026) - bài cũ để ở đầu / ở cuối được chuyển
    về dòng 2 lúc đăng. Comment (cũ): dòng đó vẫn ở ĐẦU."""
    from app.caption import first_line_ok, link_first, link_second, second_line_ok
    want = "Set đồ xinh\nLink mua giảm 20%: https://s.shopee.vn/Z\n👇 Đủ link ở bình luận\n#a #b"
    old_first = "Link mua giảm 20%: https://s.shopee.vn/Z\nSet đồ xinh\n👇 Đủ link ở bình luận\n#a #b"
    old_last = "Set đồ xinh\n👇 Đủ link ở bình luận\n#a #b\nLink mua giảm 20%: https://s.shopee.vn/Z"
    assert link_second(old_first) == want == link_second(old_last) == link_second(want)
    assert link_second("không có link") == "không có link"
    assert link_first(want) == old_first
    c = build_caption(DOC, category=None, categories=CATS, seed="p|2.12.1")
    assert not second_line_ok(c.text, c.main_link) and not first_line_ok(c.text, c.main_link)   # 13/12: không link
    assert first_line_ok(build_comment(DOC), c.main_link)
    from app.caption import strip_link
    assert strip_link(old_first) == strip_link(old_last) == "Set đồ xinh\n👇 Đủ link ở bình luận\n#a #b"


# ---------------- Botcake ----------------
PAGE = {"drive_folder": "8.Chị Em Phối Đồ", "page_name": "Chị Em Phối Đồ", "page_id": "", "botcake_enabled": True}


def make_pack(doc=DOC):
    return bc.build_pack(doc, FAQ, page=PAGE, code="2.12.1", clip={"id": "c1", "name": "2.12.1_hook.mp4"},
                         caption="cap", comment=build_comment(doc))


def test_pack_matches_link():
    pack = make_pack()
    prods = [e for e in pack["entries"] if e["type"] == "SAN_PHAM"]
    assert [(e["set_no"], e["product"], e["link"]) for e in prods] == [(1, "Áo len Cardigan cổ chữ V", URL)]
    assert all(e["link"] in e["answer"] for e in prods)
    for f in pack["faq_answers"]:
        assert "{" not in f["answer"] and "AAA111" in f["answer"]
    assert bc.verify_pack(pack, DOC) == []


def test_invented_link_detected():
    pack = make_pack()
    pack["entries"][0]["answer"] += " https://evil.example.com/x"
    assert any("không có trong bài" in p for p in bc.verify_pack(pack, DOC))


def _row(doc):
    return {"status": READY, "code": "2.12.1", "clip": {"id": "c1", "name": "2.12.1_hook.mp4"}, "_doc": doc}


def test_export_then_stale_when_link_changes():
    r = _row(DOC)
    content.enrich_rows(PAGE, [r])
    assert r["botcake"]["status"] == bc.PENDING and r["caption"]["ok"] and r["comment"].startswith("Link mua giảm 20%")
    res = content.export_pack(PAGE["drive_folder"], "2.12.1")
    assert res["ok"] and res["status"] == bc.EXPORTED and (bc.EXPORT_DIR / res["file"]).exists()
    assert content.mark_manual(PAGE["drive_folder"], "2.12.1")["status"] == bc.MANUAL
    # đổi link sau khi tạo gói -> STALE, không điền link cũ
    r2 = _row(linkdoc.from_link("https://s.shopee.vn/NEW999", "Áo len Cardigan cổ chữ V"))
    content.enrich_rows(PAGE, [r2])
    assert r2["botcake"]["status"] == bc.STALE
    assert "NEW999" in json.dumps(r2["botcake"]["pack"]) and "AAA111" not in json.dumps(r2["botcake"]["pack"])
    assert not content.mark_manual(PAGE["drive_folder"], "2.12.1")["ok"]


def test_caption_stable_on_rematch_and_unique_across_pages():
    pa = {**PAGE, "drive_folder": "A"}
    pb = {**PAGE, "drive_folder": "B"}
    r1, r2 = _row(DOC), _row(DOC)
    content.enrich_rows(pa, [r1])
    content.enrich_rows(pb, [r2])
    assert r1["caption"]["opening"] != r2["caption"]["opening"]  # cùng sản phẩm, 2 Page, cùng ngày
    r1b = _row(DOC)
    content.enrich_rows(pa, [r1b])
    assert r1b["caption"]["opening"] == r1["caption"]["opening"]  # ghép lại không đổi caption


def test_botcake_skipped_when_page_disabled():
    r = _row(DOC)
    content.enrich_rows({**PAGE, "drive_folder": "C", "botcake_enabled": False}, [r])
    assert r["botcake"]["status"] == bc.SKIPPED


if __name__ == "__main__":
    n = 0
    try:
        for name, fn in [(k, v) for k, v in globals().items() if k.startswith("test_")]:
            fn()
            n += 1
            print("PASS", name)
        print(f"{n} test PASS")
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
