"""Mẫu thao tác đăng Reel qua trình duyệt theo từng Page (16/12/2026).

Chủ shop bấm "Mở cửa sổ Facebook và thao tác mẫu": tool mở khung đăng Reel của Page bằng hồ sơ trình duyệt của via,
chủ shop TỰ làm 1 lần (Thêm video, dán caption có link Shopee chính, Tùy chỉnh, URL, Tên liên kết, Lưu, Tiếp, Đăng).
Tool chỉ GHI LẠI: mỗi bước là "bấm nút có chữ ..." / "nhập vào ô có nhãn ..." (chữ, nhãn, placeholder, vai trò) - không
ghi tọa độ, không ghi mật khẩu. Caption và link Shopee lưu thành chỗ trống {caption} / {main_link}: lần đăng sau dùng
caption + link của bài đó, không lưu link affiliate vào mẫu.

Khi đăng: tool làm lại ĐÚNG các bước đã ghi theo thứ tự (không thêm bước khác), mỗi bước chờ nút / ô hiện ra (không bấm
mù theo thời gian). Không thấy nút của bước nào thì dừng, chụp màn hình, báo bước đó.

Chế độ "Dừng ở bước caption": tool làm tới hết bước dán caption có link chính, đưa cửa sổ Facebook ra trước, báo
"Đã nhập xong caption - chờ bạn thao tác tiếp" và dừng. Chủ shop tự bấm Tùy chỉnh / đổi tên / Lưu, rồi bấm Tiếp trong
tool (tool bấm Tiếp + Đăng) hoặc Hủy (dừng bài đó). Ở chế độ này tool KHÔNG tự bấm Tùy chỉnh hay đổi tên.
"""
from __future__ import annotations

import json
import re
import threading
import time
from typing import Any, Callable

from . import config as cfg
from . import db
from .logs import log

KEY = "browser_tpl:{folder}"
URL_IN_TEXT = re.compile(r"https?://\S+", re.I)

# ---------------- ghi lại thao tác mẫu ----------------
RECORDER_JS = r"""
(() => {
  if (window.__rapRecOn) return; window.__rapRecOn = true;
  const T = s => (s || '').replace(/\s+/g, ' ').trim();
  const INTER = 'button,[role=button],a,[role=link],[role=menuitem],[role=option],[role=tab],[role=checkbox],[role=radio],' +
                '[role=switch],input,textarea,select,[contenteditable=true],label';
  function roleOf(el){
    const r = el.getAttribute('role'); if (r) return r;
    const t = el.tagName.toLowerCase();
    if (t === 'button') return 'button'; if (t === 'a') return 'link'; if (t === 'textarea') return 'textbox';
    if (t === 'input') { const ty = (el.type || 'text').toLowerCase();
      if (ty === 'button' || ty === 'submit') return 'button'; if (ty === 'checkbox') return 'checkbox';
      if (ty === 'radio') return 'radio'; if (ty === 'file') return 'file'; return 'textbox'; }
    if (el.isContentEditable) return 'textbox';
    return t;
  }
  function labelOf(el){
    const l = el.getAttribute('aria-label'); if (l) return T(l);
    const lb = el.getAttribute('aria-labelledby');
    if (lb) { const s = lb.split(/\s+/).map(i => document.getElementById(i)).filter(Boolean).map(x => x.innerText).join(' ');
      if (T(s)) return T(s); }
    if (el.labels && el.labels.length) return T(el.labels[0].innerText);
    return '';
  }
  function dlgOf(el){
    const d = el.closest('[role=dialog],[aria-modal=true]'); if (!d) return '';
    const h = d.querySelector('h1,h2,h3,[role=heading]');
    return (T(h ? h.innerText : (d.getAttribute('aria-label') || '')) || 'dialog').slice(0, 80);
  }
  function nearOf(el){   // chữ ghi cạnh ô (ô không có nhãn / placeholder): chữ của khối bao quanh ô
    let p = el.parentElement;
    for (let i = 0; p && i < 3; i++, p = p.parentElement) { const t = T(p.innerText); if (t) return t.slice(0, 60); }
    return '';
  }
  function desc(el){
    const role = roleOf(el), isText = role === 'textbox' || el.isContentEditable;
    const label = labelOf(el);
    return {role, label, tag: el.tagName.toLowerCase(), dialog: dlgOf(el), editable: !!el.isContentEditable,
            placeholder: T(el.getAttribute('placeholder') || el.getAttribute('aria-placeholder') || ''),
            text: isText ? '' : T(el.innerText || el.value || '').slice(0, 80), title: T(el.getAttribute('title') || ''),
            near: isText && !label && !el.getAttribute('placeholder') ? nearOf(el) : ''};
  }
  const send = (kind, el, extra) => { try { window.__rapRec(Object.assign({kind}, desc(el), extra || {})); } catch (e) {} };
  const last = new WeakMap();
  function flush(el){
    const ty = el ? (el.type || '').toLowerCase() : '';
    if (!el || ty === 'password' || ty === 'file') return;
    const v = el.isContentEditable ? el.innerText : el.value;
    if (v === last.get(el)) return; last.set(el, v);
    send('fill', el, {value: T(v).slice(0, 3000)});
  }
  const editOf = t => t && t.closest ? (t.closest('[contenteditable=true]') || t) : t;
  document.addEventListener('click', e => {
    const t = e.target; if (!(t instanceof Element)) return;
    const el = t.closest(INTER) || t;
    if (el.matches('input[type=password]')) return;
    send('click', el);
  }, true);
  document.addEventListener('change', e => {
    const el = e.target; if (!el || !el.tagName) return;
    if ((el.type || '').toLowerCase() === 'file') { send('upload', el, {n: el.files ? el.files.length : 0}); return; }
    if (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') flush(el);
  }, true);
  document.addEventListener('focusout', e => {
    const el = editOf(e.target);
    if (el && (el.isContentEditable || el.tagName === 'INPUT' || el.tagName === 'TEXTAREA')) flush(el);
  }, true);
  document.addEventListener('input', e => {
    const el = editOf(e.target); if (!el) return;
    clearTimeout(el.__rapT); el.__rapT = setTimeout(() => flush(el), 1500);
  }, true);
})();
"""

TEXT_ROLES = ("textbox", "searchbox", "combobox")


def _name(ev: dict[str, Any]) -> str:
    return str(ev.get("label") or ev.get("text") or ev.get("title") or "").strip()


def _same_target(a: dict[str, Any], b: dict[str, Any]) -> bool:
    keys = ("role", "label", "placeholder", "text", "dialog", "tag", "near")
    return all((a.get(k) or "") == (b.get(k) or "") for k in keys)


def compile_steps(events: list[dict[str, Any]], link_name: str) -> list[dict[str, Any]]:
    """Sự kiện thô (bấm / nhập / chọn file) -> các bước mẫu. Không giữ giá trị caption / link (thành chỗ trống)."""
    from . import browser_post as bp
    steps: list[dict[str, Any]] = []
    for ev in events:
        kind = ev.get("kind")
        base = {k: str(ev.get(k) or "")[:120] for k in ("role", "label", "placeholder", "text", "dialog", "tag", "title", "near")}
        base["editable"] = bool(ev.get("editable"))
        if kind == "click":
            if base["role"] in TEXT_ROLES or base["editable"] or base["role"] == "file":
                continue                     # bấm vào ô chữ chỉ để đặt con trỏ - bước nhập đã đủ
            if not _name(base):
                continue                     # bấm chỗ trống / không có chữ: không phải 1 bước
            st = {"kind": "click", **base}
            if bp.AI_RE.search(_name(base)) and base["role"] in ("switch", "checkbox"):
                st = {**dict(bp.AI_STEP)}        # bật công tắc "Thêm nhãn AI": bước bật (không bấm đảo công tắc)
            if steps and steps[-1]["kind"] == "click" and _same_target(steps[-1], st):
                continue
            steps.append(st)
        elif kind == "upload":
            prev = next((s for s in reversed(steps[-3:]) if s["kind"] == "click"), None)
            if prev is not None:
                prev["kind"] = "upload"      # bấm "Thêm video" -> Facebook mở hộp chọn file
            else:
                steps.append({"kind": "upload", **base})
        elif kind == "fill":
            value = str(ev.get("value") or "").strip()
            if not value or base["role"] == "file" or value.lower().startswith("c:\\fakepath"):
                continue                     # ô chọn file: đã là bước "chọn clip"
            if (base["editable"] or base["tag"] == "textarea") and not base["dialog"]:
                st = {"kind": "caption", **base, "value": "{caption}"}
            elif URL_IN_TEXT.fullmatch(value) or URL_IN_TEXT.match(value):
                st = {"kind": "fill", **base, "value": "{main_link}"}
            elif value == link_name:
                st = {"kind": "fill", **base, "value": "{link_name}"}
            else:
                st = {"kind": "fill", **base, "value": value[:80]}
            # nhập lại cùng ô: giữ lần cuối, đúng vị trí lần cuối
            steps = [s for s in steps if not (s["kind"] in ("fill", "caption") and _same_target(s, st))]
            steps.append(st)
    # hết ở bước Đăng (bấm thêm sau khi đăng - đóng thông báo ... - không thuộc mẫu)
    post_idx = max((i for i, s in enumerate(steps) if s["kind"] == "click" and bp.POST_RE.search(_name(s))), default=-1)
    if post_idx >= 0:
        steps = steps[:post_idx + 1]
        steps[post_idx]["submit"] = True
    return steps


def describe(st: dict[str, Any]) -> str:
    n = _name(st) or st.get("placeholder") or st.get("near") or st.get("role") or "?"
    where = f" (trong cửa sổ \"{st['dialog']}\")" if st.get("dialog") and st["dialog"] != "dialog" else ""
    if st["kind"] == "ai_label":
        return "Bật công tắc \"Thêm nhãn AI\" ở màn hình Chia sẻ"
    if st["kind"] == "upload":
        return f"Bấm \"{n}\" rồi chọn clip"
    if st["kind"] == "caption":
        return "Dán caption có link Shopee chính vào ô " + (f"\"{n}\"" if _name(st) or st.get("placeholder") else "Mô tả")
    if st["kind"] == "fill":
        v = {"{main_link}": "link Shopee chính", "{link_name}": "tên liên kết của Page"}.get(st["value"], f"\"{st['value']}\"")
        return f"Nhập {v} vào ô \"{n}\"{where}"
    return f"Bấm \"{n}\"{where}" + (" - bấm Đăng" if st.get("submit") else "")


def check(steps: list[dict[str, Any]]) -> list[str]:
    """Thiếu bước nào so với luồng chuẩn (để báo, không tự thêm)."""
    from . import browser_post as bp
    names = [_name(s) for s in steps]
    miss = []
    if not any(s["kind"] == "upload" for s in steps):
        miss.append("chọn clip (Thêm video)")
    if not any(s["kind"] == "caption" for s in steps):
        miss.append("dán caption")
    if not any(bp.CUSTOM_RE.search(n) for n in names):
        miss.append("bấm Tùy chỉnh")
    if not any(s.get("value") == "{main_link}" for s in steps):
        miss.append("nhập link Shopee chính vào ô URL")
    if not any(s["kind"] == "ai_label" for s in steps):
        miss.append("bật nhãn AI")
    if not any(s.get("submit") for s in steps):
        miss.append("bấm Đăng")
    return miss


def get(folder: str) -> dict[str, Any] | None:
    raw = db.get_state(KEY.format(folder=folder))
    if not raw:
        return None
    try:
        t = json.loads(raw)
    except Exception:
        return None
    if not t.get("steps"):
        return None
    steps = with_ai_step(t["steps"])
    if steps is not t["steps"]:      # mẫu cũ chưa có bước bật nhãn AI -> cập nhật luôn, không giữ mẫu thiếu bước
        t["steps"], t["upgraded_ai"] = steps, db.now_iso()
        db.set_state(KEY.format(folder=folder), json.dumps(t, ensure_ascii=False))
        log.info("BROWSER_TPL_ADD_AI_STEP folder=%s steps=%d", folder, len(steps))
    return t


def with_ai_step(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Mẫu có bước Đăng mà chưa có bước bật nhãn AI: thêm "Tiếp" (nếu sau Lưu chưa có) + "Bật nhãn AI" ngay trước Đăng.
    Trả về chính danh sách cũ nếu không cần đổi."""
    from . import browser_post as bp
    if any(x.get("kind") == "ai_label" for x in steps):
        return steps
    sub = next((i for i, x in enumerate(steps) if x.get("submit")), -1)
    if sub < 0:
        return steps
    save_i = max([i for i, x in enumerate(steps[:sub]) if x.get("kind") == "click" and bp.SAVE_RE.search(_name(x))],
                 default=-1)
    has_next = any(x.get("kind") == "click" and bp.NEXT_RE.search(_name(x)) for x in steps[save_i + 1:sub])
    add = ([] if has_next else [{**bp.AI_STEP, "kind": "click", "role": "button", "label": "", "text": "Tiếp"}])
    return steps[:sub] + add + [dict(bp.AI_STEP)] + steps[sub:]


def save(folder: str, steps: list[dict[str, Any]], via_id: str = "") -> dict[str, Any]:
    t = {"steps": steps, "saved_at": db.now_iso(), "via": via_id}
    db.set_state(KEY.format(folder=folder), json.dumps(t, ensure_ascii=False))
    return t


def delete(folder: str) -> None:
    db.set_state(KEY.format(folder=folder), "")


def summary(folder: str) -> dict[str, Any]:
    t = get(folder)
    if not t:
        return {"has": False}
    return {"has": True, "saved_at": t.get("saved_at", ""), "steps": [describe(s) for s in t["steps"]],
            "missing": check(t["steps"])}


# ---------- mẫu chung tự lưu từ lần chạy thành công đầu tiên (16/12/2026, chủ shop chốt) ----------
# Lần đăng qua trình duyệt đầu tiên thành công (tool tự tìm nút) được lưu làm mẫu CHUNG cho mọi Page: chỉ thứ tự
# các bước + chữ / nhãn của nút và ô. Caption / link / tên liên kết là chỗ trống - mỗi Page điền đúng của Page đó.
SHARED = "_shared"
REQUIRED = ("upload", "caption", "custom", "{main_link}", "{link_name}", "save", "ai_label", "submit")


def learned_ok(steps: list[dict[str, Any]]) -> bool:
    """Đủ các bước của 1 lần đăng hoàn chỉnh (tải clip, caption, Tùy chỉnh, URL, tên, Lưu, Đăng)."""
    from . import browser_post as bp
    have = set()
    for x in steps:
        n = _name(x)
        if x["kind"] in ("upload", "caption"):
            have.add(x["kind"])
        if x["kind"] == "click" and bp.CUSTOM_RE.search(n):
            have.add("custom")
        if x["kind"] == "click" and bp.SAVE_RE.search(n):
            have.add("save")
        if x["kind"] == "click" and bp.NEXT_RE.search(n):
            have.add("next")
        if x["kind"] == "ai_label":
            have.add("ai_label")
        if x.get("submit"):
            have.add("submit")
        if x["kind"] == "fill" and x.get("value") in ("{main_link}", "{link_name}"):
            have.add(x["value"])
    return all(k in have for k in REQUIRED)


def shared() -> dict[str, Any] | None:
    return get(SHARED)


def shared_usable() -> dict[str, Any] | None:
    t = shared()
    return t if t and not t.get("broken") else None


def save_shared(steps: list[dict[str, Any]], page_name: str, via_id: str = "") -> dict[str, Any]:
    t = {"steps": steps, "saved_at": db.now_iso(), "via": via_id, "page": page_name, "source": "first_success"}
    db.set_state(KEY.format(folder=SHARED), json.dumps(t, ensure_ascii=False))
    return t


def mark_broken(at: str, page_name: str) -> None:
    """Mẫu chung không chạy được (Facebook đổi giao diện): ghi bước hỏng; lần chạy thành công tiếp theo thay mẫu."""
    t = shared()
    if not t:
        return
    t["broken"] = {"at": at, "page": page_name, "time": db.now_iso()}
    db.set_state(KEY.format(folder=SHARED), json.dumps(t, ensure_ascii=False))


def shared_summary() -> dict[str, Any]:
    t = shared()
    if not t:
        return {"has": False}
    return {"has": True, "saved_at": t.get("saved_at", ""), "page": t.get("page", ""),
            "steps": [describe(x) for x in t["steps"]], "broken": t.get("broken") or None}


_rec: dict[str, dict[str, Any]] = {}


def record_status(folder: str) -> dict[str, Any]:
    st = _rec.get(folder) or {}
    link_name = str(cfg.load_settings().get("browser_link_name") or "Link giảm 20%")
    steps = compile_steps(list(st.get("events") or []), link_name)
    return {"open": bool(st.get("open")), "message": st.get("message", ""), "steps": [describe(s) for s in steps],
            "missing": check(steps) if steps else [], "template": summary(folder), "shared": shared_summary()}


def start_record(folder: str, page: dict[str, Any], via_id: str, wait_sec: float = 45) -> dict[str, Any]:
    """Mở khung đăng Reel của Page bằng hồ sơ của via, cửa sổ hiện, ghi lại thao tác của chủ shop."""
    from . import browser_post as bp
    if (_rec.get(folder) or {}).get("open"):
        return {"ok": True, "open": True, "message": "Cửa sổ thao tác mẫu đang mở."}
    if (bp._login.get(via_id) or {}).get("open"):
        return {"ok": False, "message": "Cửa sổ đăng nhập của via đang mở - đóng cửa sổ đó trước."}
    if not db.get_state(f"browser_login:{via_id}"):
        return {"ok": False, "message": "Via chưa đăng nhập Facebook trong tool - đăng nhập trước rồi mới thao tác mẫu."}
    if bp.playwright_factory is bp._playwright and not bp.available():
        return {"ok": False, "message": "Không mở được: " + bp.REASON[bp.NO_LIB] + "."}
    if not bp._lock(via_id).acquire(blocking=False):
        return {"ok": False, "message": "Via đang đăng bài / kiểm tra qua trình duyệt - chờ xong rồi mở lại."}
    st = _rec[folder] = {"open": True, "done": False, "save": False, "events": [], "message": "Đang mở trình duyệt..."}
    ready = threading.Event()
    res: dict[str, Any] = {}

    def on_event(_source: Any, ev: Any) -> None:
        if isinstance(ev, dict) and ev.get("kind") in ("click", "fill", "upload"):
            st["events"].append(ev)

    def run() -> None:
        try:
            with bp.playwright_factory() as pw:
                try:
                    ctx = bp._launch(pw, via_id, headless=False)
                except Exception as e:
                    res.update(ok=False, message="Không mở được trình duyệt: " + str(e).split(": ", 1)[-1][:300])
                    return
                try:
                    ctx.expose_binding("__rapRec", on_event)
                    ctx.add_init_script(RECORDER_JS)
                    pg = ctx.pages[0] if ctx.pages else ctx.new_page()
                    for extra in list(ctx.pages)[1:]:
                        try:
                            extra.close()
                        except Exception:
                            pass
                    _s = cfg.load_settings()
                    url = (str(_s.get("browser_reel_url") or bp.DEFAULT_URL).format(page_id=page.get("page_id") or "")
                           if _s.get("browser_entry", "facebook") == "business" else bp.FB_REEL_CREATE)
                    res.update(ok=True, open=True, message="Đã mở khung đăng Reel của Page - tự thao tác mẫu 1 lần trong "
                                                           "cửa sổ đó, tool đang ghi lại từng bước.")
                    st["message"] = ("Đang ghi thao tác mẫu (nếu cửa sổ chưa ở tư cách Page thì tự chuyển sang Page trước): Thêm video, dán caption có link Shopee chính, chờ Facebook "
                                     "hiện Tùy chỉnh bên trái, Tùy chỉnh, URL, Tên liên kết, Lưu, Tiếp, Đăng. Xong bấm "
                                     "\"Lưu mẫu\" trong tool.")
                    ready.set()
                    try:
                        pg.bring_to_front()
                        pg.goto(url, wait_until="commit", timeout=120000)
                    except Exception as e:
                        st["message"] = f"Facebook tải chậm ({type(e).__name__}) - cửa sổ vẫn mở, tải lại trang trong cửa sổ."
                    try:
                        pg.evaluate(RECORDER_JS)
                    except Exception:
                        pass
                    while not st.get("done"):
                        pages = list(ctx.pages)
                        if not pages:
                            break                         # chủ shop đóng cửa sổ
                        try:
                            pages[-1].wait_for_timeout(500)   # nhận sự kiện ghi từ trang
                        except Exception:
                            break
                finally:
                    try:
                        ctx.close()
                    except Exception:
                        pass
        except Exception as e:
            res.setdefault("ok", False)
            res.setdefault("message", f"Không mở được trình duyệt ({type(e).__name__}).")
            log.warning("BROWSER_TPL_REC_FAIL page=%s %s", folder, type(e).__name__)
        finally:
            st["open"] = False
            link_name = str(cfg.load_settings().get("browser_link_name") or "Link giảm 20%")
            steps = compile_steps(st["events"], link_name)
            if st.get("save") and steps:
                save(folder, steps, via_id)
                miss = check(steps)
                st["message"] = f"Đã lưu mẫu thao tác ({len(steps)} bước)." + (
                    " Mẫu còn thiếu: " + ", ".join(miss) + " - làm lại thao tác mẫu cho đủ." if miss else "")
                log.info("BROWSER_TPL_SAVED page=%s steps=%s missing=%s", folder, len(steps), len(miss))
            elif st.get("save"):
                st["message"] = "Chưa ghi được bước nào - mẫu cũ giữ nguyên."
            elif not res.get("ok", True):
                st["message"] = res.get("message", "")
            else:
                st["message"] = "Đã đóng cửa sổ thao tác mẫu, chưa lưu (mẫu cũ giữ nguyên)."
            bp._lock(via_id).release()
            ready.set()

    threading.Thread(target=run, name=f"fb-tpl-{folder}", daemon=True).start()
    ready.wait(wait_sec)
    if not res:
        return {"ok": True, "open": True, "message": "Đang mở trình duyệt (khởi động hơi lâu) - đợi cửa sổ Facebook hiện ra."}
    return dict(res)


def stop_record(folder: str, save_it: bool) -> dict[str, Any]:
    st = _rec.get(folder) or {}
    if not st.get("open"):
        return {"ok": False, "message": "Cửa sổ thao tác mẫu không mở."}
    st["save"] = save_it
    st["done"] = True
    for _ in range(100):
        if not st.get("open"):
            break
        time.sleep(0.2)
    return {"ok": True, **record_status(folder)}


# ---------------- làm lại mẫu khi đăng ----------------
def _exact(text: str) -> re.Pattern:
    return re.compile(r"^\s*" + re.escape(text).replace("\\ ", r"\s+") + r"\s*$", re.I)


def locate(pg: Any, st: dict[str, Any]) -> Any | None:
    """Tìm phần tử của 1 bước theo chữ / nhãn / placeholder / vai trò đã ghi (không theo tọa độ)."""
    from . import browser_post as bp
    scope = pg
    if st.get("dialog"):
        d = st["dialog"]
        dlg = bp._first_visible([lambda: pg.get_by_role("dialog").filter(has_text=d) if d != "dialog" else pg.get_by_role("dialog"),
                                 lambda: pg.locator("[aria-modal=true]")])
        if dlg is None:
            return None
        scope = dlg
    ways: list[Callable[[], Any]] = []
    lab, ph, txt, role = st.get("label") or "", st.get("placeholder") or "", st.get("text") or "", st.get("role") or ""
    if st["kind"] in ("fill", "caption"):
        if lab:
            ways += [lambda: scope.get_by_label(_exact(lab)), lambda: scope.get_by_role("textbox", name=_exact(lab))]
        if ph:
            ways += [lambda: scope.get_by_placeholder(_exact(ph))]
        near = st.get("near") or ""
        if near and not lab and not ph:    # ô không nhãn: ô nằm trong khối có đúng chữ đã ghi cạnh nó
            ways += [lambda: scope.locator("div,label", has_text=_exact(near)).locator(
                "input:not([type=hidden]):not([type=file]), textarea, [contenteditable=true]")]
        if st["kind"] == "caption" and not lab and not ph:
            ways += [lambda: bp._caption_box(pg)]
        if st.get("value") == "{main_link}":     # dự phòng: ô đầu tiên trong cửa sổ Thêm liên kết sản phẩm là ô URL
            ways += [lambda: bp._textboxes(scope)[0] if bp._textboxes(scope) else scope.locator("x-none")]
        if st.get("value") == "{link_name}":     # dự phòng: ô thứ 2 là ô Tên liên kết
            ways += [lambda: bp._textboxes(scope)[1] if len(bp._textboxes(scope)) > 1 else scope.locator("x-none")]
    elif bp.CUSTOM_RE.search(_name(st)):
        # Tùy chỉnh: chỉ nút Facebook hiện bên trái khung đăng sau khi nhận diện link - không lấy nút ở chỗ khác
        ways += [lambda: bp._custom_left(pg, bp._caption_box(pg))]
    else:
        aria = bool(role) and role not in ("div", "span", "label", "file", "img", "p", "i", "b", "strong")
        for n in [x for x in (lab, txt, st.get("title") or "") if x]:
            rx = _exact(n)
            if aria:      # phần tử đã ghi có vai trò (nút / liên kết ...): tìm đúng vai trò đó trước
                ways += [lambda rx=rx: scope.get_by_role(role, name=rx), lambda rx=rx: scope.get_by_label(rx),
                         lambda rx=rx: scope.get_by_text(rx)]
            else:         # phần tử chữ thường (span / div): tìm theo chữ trước, nút cùng chữ để sau
                ways += [lambda rx=rx: scope.get_by_text(rx), lambda rx=rx: scope.get_by_label(rx),
                         lambda rx=rx: scope.get_by_role("button", name=rx)]
    return bp._first_visible(ways)


def caption_index(steps: list[dict[str, Any]]) -> int:
    return next((i for i, s in enumerate(steps) if s["kind"] == "caption"), -1)
