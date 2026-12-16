"""Nhập link trực tiếp trong tool (bỏ hẳn file txt trên Drive): dán 1 link Shopee -> tự lấy tên sản phẩm,
tự sinh caption < 150 ký tự + 6 hashtag, tự lưu SQLite, Chờ link -> Sẵn sàng đăng -> tự tạo bài theo lịch.
Drive / Shopee / Meta đều giả lập, chạy DRY_RUN, không gọi mạng. Chạy: .venv\\Scripts\\python.exe -m tests.test_links"""
import io
import json
import re
import shutil
import tempfile
import urllib.error
from datetime import datetime, timedelta
from pathlib import Path

from tests.mp4util import fake_mp4
from tests import seed_clips
from app import config as cfg
from app import db, links, match_service, rclone_client, shopee
from app import publisher as pub
from app import caption as caption_mod
from app import scheduler as sch

TMP = Path(tempfile.mkdtemp(prefix="rap_links_"))
db.DB_PATH = TMP / "app.db"
db._initialized = False
pub.TMP_DIR = TMP / "tmp"
SETTINGS = {**cfg.DEFAULT_SETTINGS, "dry_run": True}
PAGE = {"drive_folder": "9.Nàng Sang Chảnh", "page_name": "Nàng Sang Chảnh", "page_id": "111", "enabled": True,
        "slots": [1, 2]}
cfg.load_settings = lambda: dict(SETTINGS)
cfg.load_pages = lambda: [dict(PAGE)]
cfg.load_tokens = lambda: {"111": "tok"}

SLUG = ("https://shopee.vn/%C3%81o-len-Cardigan-c%E1%BB%95-ch%E1%BB%AF-V-d%C3%A0nh-cho-n%E1%BB%AF-Phong-c%C3%A1ch-m"
        "%E1%BB%9Bi-Slim-fit-i.1046745834.54317360046?gads_t_sig=x")
SHORT = "https://s.shopee.vn/80EiREcqKI"
LONG = "https://shopee.vn/product/1046745834/54317360046"   # link dài của SHORT (bỏ mã phiên gads_t_sig)
OPENED = []


class FakeOpener:
    def open(self, req, timeout=0):
        OPENED.append(req.full_url)
        if req.full_url == SHORT:
            raise urllib.error.HTTPError(req.full_url, 301, "Moved", {"Location": SLUG}, io.BytesIO(b""))
        raise urllib.error.URLError("offline")


shopee.opener_factory = FakeOpener
DRIVE = {"done": [{"Name": "9.12.1_hook.mp4", "IsDir": False, "ID": "clip-1", "ModTime": "t", "Size": 2048},
                  {"Name": "9.12.2_hook.mp4", "IsDir": False, "ID": "clip-2", "ModTime": "t", "Size": 4096}]}
LSJSON = []


def fake_lsjson(path, timeout=0, **k):
    LSJSON.append(path)
    if path.endswith("/.done"):
        return list(DRIVE["done"]), []
    return [{"Name": ".done", "IsDir": True, "ID": "d"}], []


rclone_client.lsjson = fake_lsjson
rclone_client.copy_file = lambda *a, **k: (_ for _ in ()).throw(AssertionError("không được tải file nào từ Drive"))


def test_1_name_from_shopee_link():
    full, note = shopee.product_name(SHORT)
    assert full.startswith("Áo len Cardigan cổ chữ V dành cho nữ") and note == "Lấy từ link Shopee"
    assert OPENED == [SHORT]                                  # chỉ đi theo chuyển hướng, không tải trang sản phẩm
    assert shopee.short_name(full) == "Áo len Cardigan cổ chữ V"
    assert shopee.short_name("[CÓ SẴN] Áo Len Cổ Lọ (Hàng mới)") == "Áo Len Cổ Lọ"
    assert shopee.product_name("https://s.shopee.vn/offline")[0] is None   # mất mạng: không bịa tên
    assert shopee.is_shopee(SHORT) and shopee.is_shopee("https://shopee.vn/x-i.1.2")
    assert not shopee.is_shopee("https://evil.example.com/shopee.vn") and not shopee.is_shopee("shopee.vn/x")


def test_2_save_validates_and_builds_caption():
    seed_clips(PAGE["drive_folder"], {"9.12.1": "clip-1", "9.12.2": "clip-2"})   # đã quét thấy 2 clip
    assert not links.save(PAGE["drive_folder"], "9.12.1", "https://lazada.vn/x")["ok"]
    assert not links.save(PAGE["drive_folder"], "9.12", SHORT)["ok"]
    assert not links.save("khong-co", "9.12.1", SHORT)["ok"]
    r = links.save(PAGE["drive_folder"], "9.12.1", SHORT)
    assert r["ok"] and r["status"] == "Sẵn sàng đăng" and r["product_name"] == "Áo len Cardigan cổ chữ V"
    lines = r["caption"].split("\n")
    # 13/12/2026: caption không còn link Shopee - câu mở đầu + "Nhắn tin Page để nhận đủ link" + hashtag
    assert len(lines) == 3 and lines[1] == "💬 Nhắn tin Page để nhận đủ link" and lines[-1].startswith("#")
    assert "shopee.vn" not in r["caption"] and "Link mua" not in r["caption"]
    main = r["caption"]
    assert len(main) == r["caption_len"] < 150 and len(r["hashtags"]) == 6 and "Áo len Cardigan" in main
    assert r["comment"].startswith(f"Link mua giảm 20%: {LONG}")
    row = db.get_link(PAGE["drive_folder"], "9.12.1")
    assert row["url"] == SHORT and row["product_name"] == "Áo len Cardigan cổ chữ V"   # lưu SQLite
    assert row["caption_url"] == LONG                                                  # link dài lưu riêng cho caption


def test_3_list_wait_and_ready():
    lst = links.list_for_day("2026-12-09")
    st = {r["code"]: r["status"] for r in lst["rows"]}
    assert st == {"9.12.1": "Sẵn sàng đăng", "9.12.2": "Chờ link"} and lst["waiting"] == 1 and lst["ready"] == 1
    assert links.delete_post(PAGE["drive_folder"], "9.12.1")["ok"]
    assert {r["code"]: r["status"] for r in links.list_for_day("2026-12-09")["rows"]}["9.12.1"] == "Chờ link"


def test_4_scheduler_wait_link_then_auto_queue_and_post_dry_run():
    """Có clip, chưa link -> Chờ link; dán link -> tự tạo bài + tự đăng (DRY_RUN), caption tự sinh."""
    db.set_state("first_run_completed", "true")
    clock = [datetime(2026, 12, 9, 6, 0, tzinfo=db.VN_TZ)]
    sch._now = lambda: clock[0]
    pub._now = lambda: clock[0]
    sch.make_plan(clock[0])
    p1 = next(r for r in db.plan_for_day("2026-12-09") if r["session"] == 1)
    clock[0] = pub._parse(p1["planned_at"]) - timedelta(minutes=30)
    sch.tick()
    p1 = next(r for r in db.plan_for_day("2026-12-09") if r["session"] == 1)
    assert p1["status"] == sch.WAIT_LINK and "chưa có link" in p1["note"]
    rep = __import__("app.report", fromlist=["daily"]).daily("2026-12-09")
    prob = [x for x in rep["problems"] if x["page_folder"] == PAGE["drive_folder"] and x.get("session") == 1]
    assert prob and prob[0]["action"] == "link" and prob[0]["link_code"] == "9.12.1"
    assert not db.list_jobs()

    r = links.save(PAGE["drive_folder"], "9.12.1", SHORT)
    assert r["ok"]
    p1 = next(x for x in db.plan_for_day("2026-12-09") if x["session"] == 1)
    assert p1["checked_at"] is None                               # dán link xong kiểm tra lại ngay
    clock[0] += timedelta(minutes=1)
    sch.tick()
    p1 = next(x for x in db.plan_for_day("2026-12-09") if x["session"] == 1)
    assert p1["status"] == sch.QUEUED and p1["job_id"]
    job = db.get_job(p1["job_id"])
    assert job["clip_id"] == "clip-1" and job["caption"] == r["caption"] and job["dry_run"] == 1
    clock[0] = pub._parse(job["run_at"]) + timedelta(seconds=1)
    pub.publisher.run_due_once()
    job = db.get_job(job["id"])
    assert job["status"] == pub.SIMULATED, (job["status"], job["error_message"])
    assert all(not p.endswith(".txt") for p in LSJSON)
    row = next(x for x in links.list_for_day("2026-12-09")["rows"] if x["code"] == "9.12.1")
    assert row["done"] and row["status"] == pub.STATUS_LABEL[pub.SIMULATED]   # không còn hiện "Chờ link"


SETS_TEXT = """Set 1:
Áo mẫu trái: https://s.shopee.vn/80EiREcqKI
Áo mẫu phải: https://s.shopee.vn/BBB222

Set 2:
Áo chấm bi: https://s.shopee.vn/CCC333
Set 3:
- Quần jean ống rộng: https://s.shopee.vn/DDD444.
"""


def test_6_paste_sets_block_splits_and_builds_comment():
    """Dán nguyên đoạn Set 1/2/3 -> tách đúng tên + link từng Set, lưu, mở lại đúng; comment đủ các Set."""
    bad = links.save(PAGE["drive_folder"], "9.12.2", "Set 1:\nÁo: https://lazada.vn/x\nSet 2:")
    assert not bad["ok"] and "chỉ nhận link Shopee" in bad["message"] and "Set 2 chưa có link" in bad["message"]
    assert not links.save(PAGE["drive_folder"], "9.12.2", "Set 2:\nA: https://s.shopee.vn/A")["ok"]   # thiếu Set 1
    r = links.save(PAGE["drive_folder"], "9.12.2", SETS_TEXT)
    assert r["ok"], r
    want = [{"set_no": 1, "links": [{"name": "Áo mẫu trái", "url": SHORT},
                                    {"name": "Áo mẫu phải", "url": "https://s.shopee.vn/BBB222"}]},
            {"set_no": 2, "links": [{"name": "Áo chấm bi", "url": "https://s.shopee.vn/CCC333"}]},
            {"set_no": 3, "links": [{"name": "Quần jean ống rộng", "url": "https://s.shopee.vn/DDD444"}]}]
    assert r["sets"] == want and r["set_count"] == 3 and r["link_count"] == 4
    assert r["url"] == SHORT and r["product_name"] == "Áo len Cardigan cổ chữ V"   # link chính = đầu Set 1
    assert "Link mua" not in r["caption"] and "shopee.vn" not in r["caption"]
    assert r["comment"] == (f"Link mua giảm 20%: {LONG}\n\nSet 1:\nÁo mẫu trái: {SHORT}\n"
                            "Áo mẫu phải: https://s.shopee.vn/BBB222\n\nSet 2:\nÁo chấm bi: https://s.shopee.vn/CCC333\n\n"
                            "Set 3:\nQuần jean ống rộng: https://s.shopee.vn/DDD444")
    # mở lại (đọc từ SQLite): đúng Set, đúng tên + link, đoạn sửa dựng lại được
    row = next(x for x in links.list_for_day("2026-12-09")["rows"] if x["code"] == "9.12.2")
    assert row["sets"] == want and row["comment"] == r["comment"] and row["status"] == "Sẵn sàng đăng"
    assert links.save(PAGE["drive_folder"], "9.12.2", row["text"])["sets"] == want
    # lịch đăng dùng đúng comment đủ Set khi tạo bài
    res = match_service.match_one_page(PAGE["drive_folder"], 9, 12)
    r2 = next(x for x in res["rows"] if x["code"] == "9.12.2")
    assert r2["status"] == "READY" and r2["comment"] == r["comment"] and r2["caption"]["text"] == r["caption"]


def test_7_real_post_sends_cart_comment_once():
    """Đăng thật (Meta giả lập): comment gửi lên Meta đúng dòng link chính + Set 1, Set 2, Set 3 đủ tên + link,
    caption dòng đầu là link chính. Không gọi mạng thật."""
    from app import meta_client as meta
    sent = {}
    clock = [datetime(2026, 12, 9, 20, 0, tzinfo=db.VN_TZ)]
    pub._now = lambda: clock[0]
    old = {k: getattr(meta, k) for k in ("check_page_token", "reels_start", "reels_upload", "reels_finish",
                                         "video_status", "post_comment", "first_comment", "page_reel_ids", "page_stories")}
    old_copy, old_sleep = rclone_client.copy_file, pub._sleep

    def f_copy(src, dest_dir, timeout=120):
        (Path(dest_dir) / "clip.mp4").write_bytes(fake_mp4(4096))

    def f_finish(page_id, video_id, token, version, description, timeout, ai_label):
        sent["caption"] = description
        return {"success": True}

    def f_comment(object_id, token, version, message, timeout):
        sent["comment"], sent["target"] = message, object_id
        sent["n"] = sent.get("n", 0) + 1
        return "111_700_c1"

    meta.check_page_token = lambda *a, **k: {"ok": True, "code": "TOKEN_OK", "message": "ok"}
    meta.reels_start = lambda *a, **k: {"video_id": "900", "upload_url": ""}
    meta.reels_upload = lambda *a, **k: None
    meta.reels_finish = f_finish
    meta.video_status = lambda *a, **k: {"post_id": "700", "status": {"video_status": "ready"}}
    meta.page_reel_ids, meta.page_stories = (lambda *a, **k: []), (lambda *a, **k: [])  # không gọi mạng thật
    meta.post_comment = f_comment
    meta.first_comment = lambda *a, **k: "111_700_c1"
    rclone_client.copy_file = f_copy
    pub._sleep = lambda s: None
    SETTINGS["dry_run"] = False
    try:
        r = links.save(PAGE["drive_folder"], "9.12.2", SETS_TEXT)
        row = next(x for x in match_service.match_one_page(PAGE["drive_folder"], 9, 12)["rows"] if x["code"] == "9.12.2")
        assert row["status"] == "READY", row["status"]
        e = pub.enqueue(PAGE, row)
        assert e["ok"], e
        clock[0] = pub._parse(e["job"]["run_at"]) + timedelta(seconds=1)
        pub.publisher.run_due_once()
        job = db.get_job(e["job"]["id"])
        assert job["status"] == pub.POSTED, (job["status"], job["error_message"])
        # 13/12/2026: Page tự đăng 1 comment Set link ngay khi có post_id (để Facebook quét link -> giỏ hàng)
        assert sent["target"] == "111_700" and sent["n"] == 1
        lines = sent["comment"].split("\n")
        assert lines[0] == "❤️ SET 1:" and lines[1].startswith("👉 ") and "https://s.shopee.vn/80EiREcqKI" in lines[1]
        assert "❤️ SET 2:" in lines and "❤️ SET 3:" in lines and "Link mua" not in sent["comment"]
        assert not any(w in sent["comment"] for w in ("đ ", "giá", "inbox"))       # không giá, không chữ thừa
        job = db.get_job(e["job"]["id"])
        assert job["comment_status"] == "CART_POSTED" and job["comment_id"] == "111_700_c1"
        from app import cart_comment
        assert cart_comment.status_text(job)["state"] == "posted" and "Đã đăng lúc" in cart_comment.status_text(job)["text"]
        assert "chưa xác nhận" in pub.cart_info(job)["text"]                       # không báo giỏ đã hiện
        # khởi động lại / đối chiếu lại / đăng lại bài cùng Reel: không đăng comment lần 2
        pub._after_finish(db.get_job(e["job"]["id"]), {**SETTINGS, "dry_run": False}, "tok")
        assert sent["n"] == 1
        # Chế độ 1 - API (16/12/2026): caption KHÔNG có link Shopee; có dòng nhắn tin Page + hashtag
        cl = sent["caption"].split("\n")
        assert "shopee" not in sent["caption"] and "Link mua" not in sent["caption"]
        assert cl[1] == "💬 Nhắn tin Page để nhận đủ link" and cl[-1].startswith("#")
    finally:
        SETTINGS["dry_run"] = True
        for k, v in old.items():
            setattr(meta, k, v)
        rclone_client.copy_file, pub._sleep = old_copy, old_sleep


def test_8_manual_caption_edit_save_and_post_exact():
    """Form Nhập link: dán link -> caption tự sinh hiện để sửa; sửa tay rồi Lưu -> lưu đúng caption đã sửa,
    không sinh lại đè lên; đăng (Meta giả lập) caption gửi lên = dòng link chính + đúng y caption đã sửa."""
    from app import caption as cap_mod
    from app import meta_client as meta
    folder, code = PAGE["drive_folder"], "10.12.1"
    DRIVE["done"].append({"Name": "10.12.1_hook.mp4", "IsDir": False, "ID": "clip-3", "ModTime": "t", "Size": 4096})
    seed_clips(folder, {code: "clip-3"})
    d = links.draft(folder, code, SETS_TEXT)
    auto = d["caption_main"]
    assert d["ok"] and auto and "#" in auto and len(auto) < 150
    assert not db.get_link(folder, code)                                    # xem trước: chưa lưu gì

    # 1) không sửa (gửi đúng caption tự sinh) -> vẫn là caption tự sinh
    r = links.save(folder, code, SETS_TEXT, auto)
    assert r["ok"] and not r["caption_manual"] and r["caption_main"] == auto

    # 2) quá 150 ký tự -> báo lỗi, không lưu đè
    too_long = "A" * 151
    bad = links.save(folder, code, SETS_TEXT, too_long)
    assert not bad["ok"] and "150" in bad["message"]
    assert db.get_link(folder, code)["manual_caption"] == ""
    assert links.save(folder, code, SETS_TEXT, "B" * 150)["ok"]            # đúng 150 thì được

    # 3) sửa tay: thêm chữ, đổi hashtag
    mine = "Set đồ đi chơi cuối tuần siêu xinh 💖\n👇 Đủ link ở bình luận\n#ShopeeVN #OOTD #AoLen #DiChoi"
    mine_cap = "Set đồ đi chơi cuối tuần siêu xinh 💖\n👇 Đủ link ở bình luận\n#ShopeeVN #OOTD #AoLen #DiChoi"   # không link
    r = links.save(folder, code, SETS_TEXT, mine)
    assert r["ok"] and r["caption_manual"] and r["caption_main"] == mine
    assert r["caption"] == mine_cap
    assert db.get_link(folder, code)["manual_caption"] == mine
    # mở lại / ghép lại không sinh caption mới đè lên
    row = next(x for x in links.list_for_day("2026-12-10")["rows"] if x["code"] == code and x["page_folder"] == folder)
    assert row["caption_manual"] and row["caption_main"] == mine
    m = next(x for x in match_service.match_one_page(folder, 10, 12)["rows"] if x["code"] == code)
    assert m["status"] == "READY" and m["caption"]["text"] == mine_cap
    assert cap_mod.check_manual("Link mua giảm 20%: x\n" + "C" * 150) is None   # dòng link không tính vào 150

    # 4) đăng thật (Meta giả lập): caption lên Facebook đúng y caption đã sửa
    sent = {}
    clock = [datetime(2026, 12, 10, 8, 0, tzinfo=db.VN_TZ)]
    pub._now = lambda: clock[0]
    old = {k: getattr(meta, k) for k in ("check_page_token", "reels_start", "reels_upload", "reels_finish",
                                         "video_status", "post_comment", "first_comment", "page_reel_ids", "page_stories")}
    old_copy, old_sleep = rclone_client.copy_file, pub._sleep

    def f_copy(src, dest_dir, timeout=120):
        (Path(dest_dir) / "clip.mp4").write_bytes(fake_mp4(4096))

    def f_finish(page_id, video_id, token, version, description, timeout, ai_label):
        sent["caption"] = description
        return {"success": True}

    meta.check_page_token = lambda *a, **k: {"ok": True, "code": "TOKEN_OK", "message": "ok"}
    meta.reels_start = lambda *a, **k: {"video_id": "901", "upload_url": ""}
    meta.reels_upload = lambda *a, **k: None
    meta.reels_finish = f_finish
    meta.video_status = lambda *a, **k: {"post_id": "701", "status": {"video_status": "ready"}}
    meta.page_reel_ids, meta.page_stories = (lambda *a, **k: []), (lambda *a, **k: [])  # không gọi mạng thật
    meta.post_comment = lambda *a, **k: "c2"
    meta.first_comment = lambda *a, **k: "111_701_c2"
    rclone_client.copy_file = f_copy
    pub._sleep = lambda s: None
    SETTINGS["dry_run"] = False
    try:
        e = pub.enqueue(PAGE, m)
        assert e["ok"], e
        clock[0] = pub._parse(e["job"]["run_at"]) + timedelta(seconds=1)
        pub.publisher.run_due_once()
        job = db.get_job(e["job"]["id"])
        assert job["status"] == pub.POSTED, (job["status"], job["error_message"])
        # Chế độ 1 - API: caption sửa tay đăng đúng chữ đã sửa, không chèn link Shopee
        assert sent["caption"] == caption_mod.api_caption(mine_cap) and "shopee" not in sent["caption"], sent["caption"]
        assert "Link mua" not in sent["caption"]
    finally:
        SETTINGS["dry_run"] = True
        for k, v in old.items():
            setattr(meta, k, v)
        rclone_client.copy_file, pub._sleep = old_copy, old_sleep


def test_5_no_txt_reader_left():
    root = Path(__file__).resolve().parent.parent
    assert not (root / "app" / "txt_parser.py").exists() and not (root / "mau_txt").exists()
    code = "\n".join(p.read_text(encoding="utf-8") for p in (root / "app").glob("*.py"))
    assert not re.search(r"txt_parser|find_txt_candidates|_fetch_txt|parse-txt|HELD_NO_LINK_TXT", code)
    ui = (root / "app" / "static" / "index.html").read_text(encoding="utf-8")
    assert 'data-fold="links"' in ui and 'id="lkText"' in ui and 'id="lkUrl"' not in ui and "/api/links" in ui
    assert 'data-fold="trytxt"' not in ui and "/api/parse-txt" not in ui and "File txt" not in ui
    assert "data-golink" in ui                                    # Cần xử lý: nút Dán link


def test_9_delete_post_cancels_schedule_keeps_clip_back_to_wait_link():
    """Xóa bài đẩy nhầm: lưu link -> lịch tạo bài -> Xóa bài -> biến mất khỏi Hàng chờ, clip về Chờ link,
    tới giờ hẹn cũ không đăng; không gọi rclone (clip Drive giữ nguyên). Bài đã đăng: không xóa ở Hàng chờ."""
    from app import library
    DRIVE["done"].append({"Name": "11.12.1_hook.mp4", "IsDir": False, "ID": "clip-9", "ModTime": "t", "Size": 4096})
    seed_clips(PAGE["drive_folder"], {"11.12.1": "clip-9"})
    clock = [datetime(2026, 12, 11, 5, 0, tzinfo=db.VN_TZ)]
    sch._now = lambda: clock[0]
    pub._now = lambda: clock[0]
    sch.make_plan(clock[0])
    assert links.save(PAGE["drive_folder"], "11.12.1", SHORT)["ok"]
    p2 = next(x for x in db.plan_for_day("2026-12-11") if x["session"] == 1)
    clock[0] = pub._parse(p2["planned_at"]) - timedelta(minutes=20)
    sch.tick()
    p2 = next(x for x in db.plan_for_day("2026-12-11") if x["session"] == 1)
    assert p2["status"] == sch.QUEUED and p2["job_id"]
    jid = p2["job_id"]
    row = next(x for x in links.list_for_day("2026-12-11")["rows"] if x["code"] == "11.12.1")
    assert row["can_delete"] and row["planned_full"]
    n_ls = len(LSJSON)
    r = links.delete_post(PAGE["drive_folder"], "11.12.1")
    assert r["ok"] and "Clip trên Drive giữ nguyên" in r["message"], r
    assert len(LSJSON) == n_ls                                          # không đụng Drive
    assert db.get_job(jid)["status"] == pub.CANCELLED and db.get_link(PAGE["drive_folder"], "11.12.1") is None
    row = next(x for x in links.list_for_day("2026-12-11")["rows"] if x["code"] == "11.12.1")
    assert row["status"] == "Chờ link" and not row["url"] and not row["can_delete"]
    c = next(x for x in db._q("SELECT * FROM drive_clips WHERE drive_id='clip-9'"))
    assert library._queue_state(dict(c), library._queue_info())["queue"] == "WAIT_LINK"
    # tới đúng giờ hẹn cũ: không đăng, không tạo lại bài
    clock[0] = pub._parse(p2["planned_at"]) + timedelta(minutes=1)
    sch.tick()
    pub.publisher.run_due_once()
    assert db.get_job(jid)["status"] == pub.CANCELLED
    assert not [j for j in db.list_jobs() if j["code"] == "11.12.1" and j["status"] != pub.CANCELLED]
    assert next(x for x in db.plan_for_day("2026-12-11") if x["session"] == 1)["status"] == sch.WAIT_LINK
    # bài đã đăng: không xóa ở Hàng chờ (chỉ xóa dòng Lịch sử, không xóa Reel)
    db.update_job(jid, status=pub.POSTED)
    r = links.delete_post(PAGE["drive_folder"], "11.12.1")
    assert not r["ok"] and "không xóa Reel" in r["message"]
    db.update_job(jid, status=pub.CANCELLED)
    h = Path("app/static/index.html").read_text(encoding="utf-8")
    assert "Xóa bài" in h and "Giờ hẹn" in h and "Reel trên Facebook vẫn còn nguyên, KHÔNG bị xóa" in h


def test_browser_main_link_is_short_first_set1_link():
    from app import publisher as pub
    long1 = "https://shopee.vn/product/11/22?mmp_pid=an_1&utm_campaign=c&utm_content=x&utm_medium=affiliates&utm_source=an_1&utm_term=t"
    sets2 = json.dumps([{"set_no": 1, "links": [{"name": "A", "url": "https://s.shopee.vn/A1"}, {"name": "B", "url": long1}]},
                        {"set_no": 2, "links": [{"name": "C", "url": "https://s.shopee.vn/C3"}]}])
    db.set_link("ML", "1.2", "https://s.shopee.vn/A1", "A", "A", "", sets2, False, long1)
    assert pub._main_link({"page_folder": "ML", "code": "1.2"}) == "https://s.shopee.vn/A1"   # rút gọn, không đổi link dài
    sets = json.dumps([{"set_no": 1, "links": [{"name": "A", "url": long1}]}])
    db.set_link("ML", "1.1", "https://s.shopee.vn/ZZ", "A", "A", "", sets)
    assert pub._main_link({"page_folder": "ML", "code": "1.1"}) == "https://s.shopee.vn/ZZ"   # đầu Set 1 dài: link đã dán
    db.set_link("ML", "1.3", long1, "A", "A", "", sets)
    assert pub._main_link({"page_folder": "ML", "code": "1.3"}) == long1      # không có link rút gọn: giữ, không bịa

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

