"""Popup Cài đặt Page: khung rộng theo cửa sổ, thân cuộn dọc riêng, nút Lưu/Hủy cố định dưới cùng,
6 mục thu gọn được, mở sẵn mục đang cần sửa, giữ nguyên id các ô (Lưu vẫn gửi đủ trường)."""
import re
from pathlib import Path

H = Path("app/static/index.html").read_text(encoding="utf-8")
M = H[H.index('<div id="pageModal"'):H.index("<!-- ===== Hàng chờ Đăng")]


def test_1_layout_wide_scroll_body_fixed_footer():
    assert 'class="pmWrap"' in M and 'class="pmBox"' in M and 'class="pmBody"' in M and 'class="pmFoot"' in M
    css = H[H.index(".pmWrap{"):H.index("@media (max-width:560px){.pmWrap")]
    assert "inset:0" in css and "min(980px,100%)" in css and "max-height:100%" in css     # phủ cả màn hình, không tràn
    body = re.search(r"\.pmBody\{([^}]*)\}", css).group(1)
    assert "overflow-y:auto" in body and "overflow-x:hidden" in body and "min-height:0" in body
    assert "flex:none" in re.search(r"\.pmFoot\{([^}]*)\}", css).group(1)                 # chân không co, luôn thấy
    assert "overflow-wrap:anywhere" in css                                                  # chữ dài tự xuống dòng
    foot = M[M.index('class="pmFoot"'):]
    assert 'id="pmSave"' in foot and 'id="pmCancel"' in foot and 'id="pmDel"' in foot
    assert M.index('class="pmFoot"') > M.rindex("</details>")                               # nút nằm ngoài phần cuộn


def test_2_six_collapsible_sections_in_order():
    secs = re.findall(r'<details class="pmSec" data-sec="(\w+)"><summary>([^<]+)<', M)
    assert [s for s, _ in secs] == ["info", "slots", "token", "botcake", "comment", "browser"]
    assert [t.strip() for _, t in secs] == ["Thông tin Page", "Buổi đăng", "Token", "Botcake",
                                            "Trả lời bình luận", "Chế độ đăng"]
    assert not re.search(r'<details[^>]*\bopen\b', M)                                          # không mở cứng trong HTML


def test_3_ids_kept_and_save_payload_unchanged():
    for i in ["pmId", "pmS1", "pmS2", "pmBc", "pmBcAuto", "pmTokInfo", "pmBcKey", "pmBcSave", "pmBcCheck", "pmBcDel",
              "pmBuTok", "pmBuSave", "pmBuCheck", "pmBuDel", "pmCr", "pmCrInfo", "pmBr", "pmBrFail", "pmBrLogin", "pmBrSt"]:
        assert M.count(f'id="{i}"') == 1, i
    for f in ["page_id: $('#pmId').value", "slots,", "botcake_enabled: $('#pmBc').checked", "botcake_auto: $('#pmBcAuto').checked",
              "comment_reply: $('#pmCr').checked", "browser_cart: $('#pmBr').checked", "browser_banner_fail: $('#pmBrFail').value"]:
        assert f in H, f


def test_4_open_needed_sections_close_restores_page():
    js = H[H.index("function openPageModal"):H.index("function renderBcKey")]
    assert "d.open = need.includes(d.dataset.sec)" in js and 'data-sec="info"]\').open = true' in js
    assert "document.body.style.overflow = 'hidden'" in js
    assert "function pmClose(){ $('#pageModal').style.display = 'none'; document.body.style.overflow = '';" in H
    assert "$('#pageModal').style.display = 'none'" not in H.replace("function pmClose(){ $('#pageModal').style.display = 'none'", "")
    assert "e.key === 'Escape'" in H and "$('#pmCancel').onclick = $('#pmX').onclick = pmClose" in H
    chips = H[H.index("function pmChips"):H.index("function renderBcKey")]
    for sec in ["'info'", "'slots'", "'token'", "'botcake'"]:
        assert f"need.push({sec})" in chips
    assert "Via chưa đăng nhập Facebook" in H                                                 # trình duyệt chưa đăng nhập → mở mục đó


def test_5_two_post_modes_default_api():
    assert 'type="radio" name="pmPostMode" id="pmModeApi"' in M and 'type="radio" name="pmPostMode" id="pmBr"' in M
    assert "Chế độ 1 - Đăng qua API" in M and "Chế độ 2 - Đăng qua trình duyệt" in M
    assert "$('#pmModeApi').checked = p.browser_cart !== true" in H                       # mặc định chế độ 1
    assert "Page đang ở: " in H and "Chế độ 1 · API" in H and "Chế độ 2 · trình duyệt" in H   # hiện rõ chế độ
    assert "browser_cart: $('#pmBr').checked" in H                                       # chỉ đổi cờ chế độ, không xóa gì


if __name__ == "__main__":
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
            print("PASS", name)
    print(f"OK {n}/{n}")
