"""Nghiệm thu Phase 2 (mục 6, FR-06..FR-09) - ghép clip trên Drive với link nhập trong tool (không còn txt).
Chạy: .venv\Scripts\python.exe -m tests.test_phase2"""
from app import linkdoc
from app.codes import parse_code
from app.matcher import match_page


# ---------------- mã D.M.S ----------------
def test_codes_real_names():
    cases = {
        "2.12.1_hook.mp4": "2.12.1", "2.12.2_hook.mp4": "2.12.2", "01.10.1.mp4": "1.10.1",
        "10.11.2cepđ_hook.mp4": "10.11.2", "( đăng )27.10.1.mp4": "27.10.1", "( đăng)17.10.2.mp4": "17.10.2",
        "25.9.1.cepd.mp4": "25.9.1", "6.11.2 cepd.mp4": "6.11.2", "5.12.1_hook 2.mp4": "5.12.1",
        "23.9.1.1.mp4": "23.9.1", "14.10.1new.mp4": "14.10.1",
    }
    for name, key in cases.items():
        c = parse_code(name)
        assert c and c.key == key, (name, c)
    assert parse_code("( đăng )27.10.1.mp4").marked_dang
    assert parse_code("2.12.1_hook.mp4").is_morning and not parse_code("2.12.2_hook.mp4").is_morning
    for name in ("25.10.mp4", "15.11.mp4", "8.11.mp4"):
        assert parse_code(name).error == "HELD_BAD_CODE", name
    assert parse_code("5.10.4.mp4").error == "HELD_BAD_SESSION"
    assert parse_code("Downloads_hook_3.mp4") is None
    # folder
    assert parse_code("02.11.1cepđ", is_file=False).key == "2.11.1"
    assert parse_code("26.10.2CEPĐ", is_file=False).key == "26.10.2"
    assert parse_code("24..11.2cepđ", is_file=False).error == "HELD_BAD_CODE"
    assert parse_code("8.11.cepđ", is_file=False).error == "HELD_BAD_CODE"
    assert parse_code("5.10.4cepđ", is_file=False).error == "HELD_BAD_SESSION"
    assert parse_code("new cepd", is_file=False) is None


# ---------------- ghép clip - link ----------------
def f(name, i=None):
    return {"Name": name, "IsDir": False, "ID": i or name, "ModTime": "t", "Size": 10}


PAGE = {"drive_folder": "8.Chị Em Phối Đồ", "page_name": "Chị Em Phối Đồ", "page_id": "", "slots": [1, 2]}
LINK = {"url": "https://s.shopee.vn/AAA111", "product_name": "Áo len Cardigan"}


def run(done, links=None, page=PAGE):
    asked = []

    def get_link(code):
        asked.append(code)
        return (links or {}).get(code)
    res = match_page(page, 2, 12, done, get_link)
    assert "notes" not in res  # không còn cảnh báo dữ liệu Drive
    return {r["code"]: r for r in res["rows"]}, [], asked


def test_clip_with_link_ready_without_link_wait():
    rows, _, _ = run([f("2.12.1_hook.mp4"), f("2.12.2_hook.mp4"), f("1.12.1_hook.mp4")], {"2.12.1": LINK})
    r = rows["2.12.1"]
    assert r["status"] == "READY" and r["link"]["url"] == LINK["url"]
    assert r["doc"]["link_count"] == 1 and r["doc"]["sets"][0]["links"][0]["product_name"] == "Áo len Cardigan"
    assert rows["2.12.2"]["status"] == "WAIT_LINK" and "Nhập link" in rows["2.12.2"]["message"]


def test_link_without_clip_is_no_clip():
    rows, _, _ = run([f("2.12.1_hook.mp4")], {"2.12.2": LINK})
    assert rows["2.12.2"]["status"] == "NO_CLIP"
    assert rows["2.12.1"]["status"] == "WAIT_LINK"   # link tối không ghép vào clip sáng


def test_no_txt_files_needed_or_read():
    """Txt trên Drive (nếu còn sót) bị bỏ qua hoàn toàn: không ghép, không cảnh báo."""
    rows, notes, _ = run([f("2.12.1_hook.mp4"), f("2.12.1.txt"), f("links.txt")], {"2.12.1": LINK})
    assert rows["2.12.1"]["status"] == "READY" and notes == []


def test_duplicate_clips_held():
    rows, _, _ = run([f("2.12.1_hook.mp4"), f("2.12.1_hook 2.mp4")], {"2.12.1": LINK})
    assert rows["2.12.1"]["status"] == "HELD_DUPLICATE_CLIP" and len(rows["2.12.1"]["clips"]) == 2


def test_bad_codes_skipped():
    rows, _, _ = run([f("2.12.mp4"), f("2.12.4.mp4")])  # clip đặt tên sai mã: bỏ qua, không đăng
    assert rows["2.12.1"]["status"] == "NO_CLIP"


def test_bad_url_stays_waiting():
    rows, _, _ = run([f("2.12.1_hook.mp4")], {"2.12.1": {"url": "khong-phai-link", "product_name": ""}})
    assert rows["2.12.1"]["status"] == "WAIT_LINK"


def test_slots_only_morning():
    rows, _, asked = run([f("2.12.1_hook.mp4"), f("2.12.2_hook.mp4")], {"2.12.1": LINK}, {**PAGE, "slots": [1]})
    assert list(rows) == ["2.12.1"] and asked == ["2.12.1"]


def test_link_hash_changes_with_link():
    a = linkdoc.from_link("https://s.shopee.vn/A", "Áo")
    b = linkdoc.from_link("https://s.shopee.vn/B", "Áo")
    assert a.ok and b.ok and a.link_hash != b.link_hash


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            n += 1
            print("PASS", name)
    print(f"{n} test PASS")
