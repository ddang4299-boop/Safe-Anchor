"""Unit test lớp vỏ agent: IPC danh sách trắng, mẫu câu cá nhân hóa, logic hiển thị Tray, netguard,
watchdog Tray (không chế độ ẩn), backoff có jitter, bộ đo tỉ lệ chặn trên bộ 50 + 20 tên miền."""
import csv
import json
import random
from pathlib import Path

from agent.domain_rules import CategoryMap, DnsPolicyEngine, DomainSet
from agent.ipc import ALLOWED_OPS, IpcDispatcher
from agent.netguard import build_firewall_commands, complement_ranges
from agent.tray import messages_vi as M
from agent.tray import view_logic as V
from agent.winsys import TrayWatchdog
from agent.ws_client import backoff_delay

ROOT = Path(__file__).resolve().parent.parent


class FakeCore:
    def __init__(self):
        self.idle = None
        self.acked = False

    def report_idle(self, s):
        self.idle = s

    def ack_break(self):
        self.acked = True
        return True


class FakeRuntime:
    def __init__(self):
        self.core = FakeCore()
        self.requests = []

    def ipc_status(self, since):
        return {"phase": "active", "since": since}

    def ipc_request_more_time(self, minutes, reason):
        self.requests.append((minutes, reason))
        return {"sent": True}


# ------------------------------------------------------------------ IPC
def test_ipc_rejects_ops_outside_whitelist():
    d = IpcDispatcher(FakeRuntime())
    for op in ("disable_filter", "set_policy", "stop_service", "add_time", "unlock", "__class__"):
        assert d.handle({"op": op}) == {"ok": False, "error": "not_allowed"}
    assert "add_time" not in ALLOWED_OPS and "set_policy" not in ALLOWED_OPS


def test_ipc_validates_arguments():
    rt = FakeRuntime()
    d = IpcDispatcher(rt)
    assert d.handle({"op": "request_more_time", "args": {"minutes": 999}})["error"] == "bad_args"
    assert d.handle({"op": "request_more_time", "args": {"minutes": 15, "reason": "x" * 201}})["error"] == "bad_args"
    assert d.handle({"op": "request_more_time", "args": {"minutes": 30, "reason": "làm bài"}})["ok"]
    assert rt.requests == [(30, "làm bài")]
    assert d.handle({"op": "report_idle", "args": {"seconds": -5}})["error"] == "bad_args"
    assert d.handle({"op": "report_idle", "args": {"seconds": 400}})["ok"] and rt.core.idle == 400
    assert json.loads(d.handle_raw(b"\xff\xfe garbage"))["error"] == "bad_json"


# ------------------------------------------------------------------ mẫu câu
PROFILE = {"nickname": "Bin", "self_pronoun": "con", "guardian_call": "Mẹ", "age_mode": "choi"}


def test_message_templates_insert_names_and_capitalize():
    rnd = random.Random(1)
    t = M.render("request_approved", PROFILE, phut=15, loi_nhan="Nhớ nghỉ mắt nha", rnd=rnd)
    assert "Mẹ" in t and "Bin" in t and "Nhớ nghỉ mắt nha" in t
    t2 = M.render("warn_5", {**PROFILE, "nickname": "na"}, rnd=random.Random(0))
    assert t2[0].isupper()  # tên đứng đầu câu vẫn viết hoa


def test_no_forbidden_words_in_any_template():
    for situation, variants in M.MESSAGES.items():
        for _, text in variants:
            low = text.lower()
            assert not any(w in low for w in M.FORBIDDEN_WORDS), (situation, text)


def test_every_situation_has_variant_for_both_age_modes():
    for situation in M.MESSAGES:
        for mode in ("mam", "choi"):
            assert M.render(situation, {**PROFILE, "age_mode": mode})


# ------------------------------------------------------------------ logic hiển thị
def test_time_bar_color_thresholds():
    assert V.time_color(30 * 60) == V.MINT
    assert V.time_color(10 * 60) == V.SUN
    assert V.time_color(60) == V.CORAL
    assert V.time_mood(60) != V.time_mood(30 * 60)  # không chỉ dùng màu


def test_block_screen_answers_three_questions():
    st = {"phase": "locked", "lock_reason": "schedule", "next_allowed": "16:00", "profile": PROFILE}
    s = V.block_screen(st)
    assert s.what and s.why and s.next_steps and "16:00" in s.why
    g = V.block_screen({"phase": "grace", "lock_reason": "quota", "grace_left": 42, "profile": PROFILE})
    assert g.countdown == 42 and g.can_ack_break
    assert V.block_screen({"phase": "active", "profile": PROFILE}) is None


# ------------------------------------------------------------------ netguard & watchdog & backoff
def test_complement_ranges_excludes_upstreams():
    r = complement_ranges(["8.8.8.8", "1.1.1.1"])
    assert r == ["0.0.0.1-1.1.1.0", "1.1.1.2-8.8.8.7", "8.8.8.9-255.255.255.254"]
    cmds = [" ".join(c) for c in build_firewall_commands(["8.8.8.8"])]
    assert any("remoteport=853" in c for c in cmds)
    assert any("remoteport=53" in c and "8.8.8.9-" in c for c in cmds)


def test_default_upstreams_do_not_exempt_public_resolvers():
    """M3 lỗ 1: firewall phải chừa upstream; mặc định là resolver gia đình nên 1.1.1.1, 8.8.8.8 bị chặn."""
    from agent.config import AgentConfig
    ups = AgentConfig().upstreams
    assert "1.1.1.1" not in ups and "8.8.8.8" not in ups
    cmds = [" ".join(c) for c in build_firewall_commands(ups)]
    doh = next(c for c in cmds if "DoH-IP-443" in c and "remoteip=" in c)
    assert "1.1.1.1" in doh and "8.8.8.8" in doh
    dns53 = next(c for c in cmds if "DNS-53-UDP" in c and "remoteip=" in c)
    assert "1.0.0.4-1.1.1.2" in dns53 and "1.1.1.4-127.0.0.0" in dns53  # 1.1.1.1, 8.8.8.8 trong dải chặn


def test_tray_watchdog_relaunches_then_suspends():
    w = TrayWatchdog()
    w.contact(0)
    assert w.decide(10, True) == "ok"
    assert w.decide(100, True) == "launch"  # trẻ kill Tray => mở lại, KHÔNG dừng kiểm soát
    for i in range(TrayWatchdog.MAX_FAILS):
        w.launch_result(False, 100 + i)
    assert w.decide(200, True) == "suspend"  # không thể hiện biểu tượng => tự dừng (không chế độ ẩn)
    assert w.decide(200, False) == "ok"


def test_backoff_with_jitter_bounds():
    rnd = random.Random(7)
    delays = [backoff_delay(a, rnd) for a in range(10)]
    assert 0.5 <= delays[0] <= 1.0
    assert all(d <= 30 for d in delays) and delays[-1] >= 15


# ------------------------------------------------------------------ tỉ lệ chặn trên bộ dữ liệu đề
def test_block_rate_on_test_domains():
    cats = {r["domain"]: r["category"] for r in csv.DictReader(open(ROOT / "data/categories.csv", encoding="utf-8"))}
    engine = DnsPolicyEngine(categories=CategoryMap(cats), blocked_categories=frozenset({"social", "inappropriate"}))
    rows = list(csv.DictReader(open(ROOT / "data/test_domains.csv", encoding="utf-8")))
    should_block = [r["domain"] for r in rows if r["expected"] == "block"]
    edu = [r["domain"] for r in rows if r["group"] == "education"]
    blocked = sum(engine.decide(d).action == "block" for d in should_block)
    false_pos = [d for d in edu if engine.decide(d).action == "block"]
    assert len(should_block) == 50 and len(edu) == 20
    assert blocked / len(should_block) >= 0.95
    assert false_pos == []


def test_tray_view_logic_for_new_ui():
    # thanh thời gian đổi màu MƯỢT: Mint (>= 20 phút) -> Vàng nắng (10 phút) -> Cam ấm (0)
    assert V.smooth_time_color(30 * 60) == V.MINT
    assert V.smooth_time_color(10 * 60) == V.SUN
    assert V.smooth_time_color(0) == V.ORANGE
    assert V.smooth_time_color(15 * 60) not in (V.MINT, V.SUN, V.ORANGE)  # màu trung gian
    # chip lý do xin giờ: đúng xưng hô, không vượt giới hạn 200 ký tự của IPC
    rs = V.quick_reasons({"self_pronoun": "em"})
    assert len(rs) == 3 and rs[0].startswith("Em") and all(len(r) <= 200 for r in rs)
    # Bento "Hôm nay": học tập / giải trí (trò chơi + giải trí) / huy hiệu đúng giờ
    t = V.today_tiles({"used_sec": 3600, "quota_min": 90, "phase": "active"},
                      {"cats_today": {"education": 30, "games": 10, "entertainment": 5}})
    assert (t["study"], t["fun"], t["on_time"]) == (30, 15, True)
    assert not V.today_tiles({"used_sec": 100 * 60, "quota_min": 90}, None)["on_time"]
    # "Tạm nghỉ 2h": màn chặn báo trước giờ mở lại; hết giờ nghỉ có lời báo dịu dàng
    s = V.block_screen({"phase": "locked", "lock_reason": "parent", "lock_until": "16:30", "profile": {}})
    assert "16:30" in s.what
    assert V.toast_text({"kind": "break_over"}, {"nickname": "Bin", "guardian_call": "Mẹ"})


def test_mascot_lines_use_real_numbers_and_stay_kind():
    from datetime import datetime
    prof = {"nickname": "Bin", "self_pronoun": "con", "guardian_call": "Mẹ"}
    now = datetime(2026, 11, 20, 16, 5)
    tic = V.mascot_lines("tictac", prof, 23 * 60, "active", now=now)
    assert any("còn 23 phút" in s for s in tic["poke"]) and any("16:05" in s for s in tic["poke"])
    assert any("Còn 8 phút" in s for s in V.mascot_lines("tictac", prof, 8 * 60, "active")["poke"])
    assert all("tạm nghỉ" in s or "Ngủ ngon" in s for s in V.mascot_lines("tictac", prof, 0, "locked")["poke"])
    assert any("học 35 phút" in s for s in V.mascot_lines("sao", prof, study_min=35)["poke"])
    assert any("hỏi Mẹ" in s for s in V.mascot_lines("khien", prof)["poke"])
    allx = V.mascot_lines("khien", {}) | {"x": V.mascot_lines("sao", None)["poke"]}
    assert all("bạn" in s for s in allx["party"] + allx["hint"])   # thiếu hồ sơ => gọi "bạn", không lỗi
    # mascot không bao giờ nhắc chuyện bị chặn (trẻ không có cảm giác bị theo dõi)
    for k in ("tictac", "khien", "sao"):
        for pool in V.mascot_lines(k, prof, 5 * 60, "active", 10).values():
            assert all("chặn" not in s.lower() for s in pool)
    assert set(V.MOOD_TO_EXPR) >= {"happy", "encourage", "remind", "sleepy", "celebrate"}


def test_tray_mascot3d_atlas_and_interactions(monkeypatch, tmp_path):
    import math
    import os
    import pytest
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget
    from agent.tray import app as A
    from agent.tray import mascot3d as M3
    _qa = QApplication.instance() or QApplication([])  # noqa: F841
    # atlas render sẵn: đủ 3 nhân vật, siêu dữ liệu khớp ảnh
    for k in M3.KINDS:
        meta = json.loads((M3.ATLAS_DIR / f"{k}.json").read_text(encoding="utf-8"))
        assert meta["yaw_frames"] == 24 and set(meta["exprs"]) == {"joy", "blink", "sleepy", "wow", "love"}
        at = M3.Atlas.get(k)
        assert at is not None and len(at.frames) == 29 and 0 < at.head < at.feet < 1
    at = M3.Atlas.get("tictac")
    assert at.frame_index(0, "happy") == 0 and at.frame_index(0, "joy") == at.exprs["joy"]
    assert at.frame_index(math.pi, "joy") == 12            # quay lưng: khung xoay, không phải khung nét mặt
    assert at.frame_index(-math.pi / 12, "happy") == 23    # quay trái 15° = khung cuối
    # trong cửa sổ: chạm => nét mặt vui + bong bóng thoại dùng lời thoại thật; 5 chạm => nhảy múa
    host = QWidget()
    m = A.live_mascot("tictac", "happy", 128)
    assert isinstance(m, M3.Mascot3D)
    QVBoxLayout(host).addWidget(m)
    m.set_context(profile={"nickname": "Bin"}, remaining_sec=600 + 1, phase="active")
    events = []
    m.reacted.connect(events.append)
    m.poke()
    assert m._expr() == "joy" and m.bubble is not None
    pool = V.mascot_lines("tictac", {"nickname": "Bin"}, 601, "active")["poke"]
    assert m.bubble.text in pool or m.bubble.text.startswith("Bây giờ là")   # câu giờ có thể lệch phút khi chạy test
    for _ in range(4):
        m.poke()
    assert events == ["poke"] * 4 + ["party"]
    m.tickle()
    assert events[-1] == "tickle" and m._expr() == "love"
    m.set("sao", "celebrate")
    assert m.kind == "sao" and m._expr() == "love"         # nét mặt tạm thời vẫn giữ tới khi hết hạn
    # giảm chuyển động: không nhảy / không xoay, vẫn đổi nét mặt
    r = M3.Mascot3D("khien", "happy", 96, reduced=True)
    r.poke()
    for _ in range(20):
        r._step(1 / 60)
    assert r.jump_px == 0 and r.spinT < 0 and r._expr() == "joy"
    # thiếu ảnh atlas => Tray vẫn chạy với mascot SVG
    monkeypatch.setattr(M3, "ATLAS_DIR", tmp_path)
    monkeypatch.setattr(M3.Atlas, "_cache", {})
    assert isinstance(A.live_mascot("sao", "happy", 96), A.Mascot)


def test_child_app_view_helpers():
    from datetime import datetime
    prof = {"nickname": "Bin", "self_pronoun": "con", "guardian_call": "Mẹ"}
    assert V.greeting(prof, datetime(2026, 11, 20, 9, 0)) == "Chào Bin! Hôm nay là Thứ Sáu, 20/11"
    assert V.greeting(None, datetime(2026, 11, 22, 9, 0)).startswith("Chào bạn! Hôm nay là Chủ Nhật")
    # Tầng 1: MỘT thông điệp (còn bao lâu); thanh đo phần ĐÃ dùng trên hạn mức
    st = {"remaining_sec": 100 * 60, "used_sec": 20 * 60, "quota_min": 120, "phase": "active"}
    h = V.hero_time(st)
    assert (h["eyebrow"], h["big"], h["ratio_text"]) == ("CÒN LẠI HÔM NAY", "1 giờ 40 phút", "Đã dùng 20 / 120 phút")
    assert abs(h["ratio"] - 20 / 120) < 1e-9 and not h["low"] and not h["locked"]
    # khung giờ hết TRƯỚC hạn mức => nói rõ, để hai con số không "lệch" khó hiểu
    assert V.hero_time({**st, "remaining_sec": 30 * 60})["eyebrow"] == "CÒN LẠI TRONG KHUNG GIỜ NÀY"
    assert V.hero_time({**st, "remaining_sec": 9 * 60})["low"]
    lk = V.hero_time({**st, "phase": "locked", "remaining_sec": 0, "lock_until": "16:30"})
    assert lk["locked"] and lk["eyebrow"] == "TẠM NGHỈ ĐẾN 16:30" and not lk["low"]
    assert V.hero_time({"quota_min": 0})["ratio"] == 1.0                      # không chia cho 0
    # trạng thái yêu cầu: lấy yêu cầu MỚI NHẤT, dùng đúng tên gọi người giám hộ
    assert V.request_status({}, prof) is None
    assert V.request_status({"requests": [{"status": "denied"}, {"status": "approved"}]}, prof) == \
        ("approved", "✓ Mẹ đã đồng ý thêm giờ")
    assert V.request_status({"requests": [{"status": "pending"}]}, {})[1] == "Đã gửi — Ba Mẹ đang xem…"
    # Góc Học Tập: không ghi "không giới hạn" trơn (học vẫn tính vào giờ cả ngày)
    assert V.study_note(16) == "Không giới hạn riêng — Cố lên nhé!" and "Sao Nhỏ" in V.study_note(0)
    # Góc Giải Trí: có ngân sách => "đã dùng / giới hạn" + thanh; không có => chỉ số phút, không vẽ thanh
    f = V.fun_card({"budgets": {"games": {"used_min": 12.4, "limit_min": 45}}}, None)
    assert (f["big"], f["ratio"], f["note"]) == ("12 / 45 phút", 12 / 45, "Còn 33 phút trò chơi hôm nay")
    full = V.fun_card({"budgets": {"games": {"used_min": 45, "limit_min": 45}}}, None)
    assert full["ratio"] == 1.0 and full["note"].startswith("Hết giờ trò chơi")
    nob = V.fun_card({}, {"cats_today": {"games": 3, "entertainment": 4, "education": 50}})
    assert (nob["big"], nob["ratio"]) == ("7 phút", None)
    # kim "bây giờ": phút thật từ agent; bản agent cũ chỉ có ô 30 phút => giữa ô
    assert V.now_minute({"now_min": 14 * 60 + 21}) == 861 and V.now_minute({"now_slot": 4}) == 135
    assert V.now_minute({"now_min": 5000}) == 1439


def test_child_app_explore_and_audit_rows():
    today = {"top_apps": [{"name": "scratch.exe", "display": "Scratch 3", "minutes": 40},
                          {"name": "mspaint.exe", "minutes": 0}, {"name": ""}],
             "top_domains": [{"name": "example.org", "count": 8}, {"name": "school.example", "count": 2}]}
    r = V.explore_rows(today)
    assert [a["title"] for a in r["apps"]][0] == "Scratch 3" and len(r["apps"]) == 2   # bỏ dòng thiếu tên
    assert r["apps"][0]["ratio"] == 1.0 and r["apps"][1]["value"] == "dưới 1 phút"
    assert [d["value"] for d in r["domains"]] == ["8 lần ghé", "2 lần ghé"] and r["domains"][1]["ratio"] == 0.25
    assert r["domains"][0]["colors"] == V.avatar_colors("EXAMPLE.ORG")              # màu ổn định theo tên
    assert V.explore_rows(None) == {"apps": [], "domains": []}
    prof = {"nickname": "Bin", "guardian_call": "Mẹ"}
    chat = V.audit_chat([{"when": "hôm nay, 19:50", "lines": ["Mẹ đã đồng ý cho thêm 15 phút",
                                                               "Con đã xin thêm 15 phút"]},
                         {"when": "17/11, 08:02", "lines": ["Mẹ đã đổi chặn trang adult-sim-01.test-block.example"]}],
                        prof)
    assert chat[0] == {"stamp": "19:50 hôm nay", "text": "Mẹ đã đồng ý tặng thêm 15 phút cho Bin",
                       "who": "guardian", "kind": "gift", "initial": "M"}
    assert (chat[1]["who"], chat[1]["kind"], chat[1]["initial"]) == ("child", "ask", "B")
    assert chat[2]["stamp"] == "08:02 17/11" and chat[2]["kind"] == "edit"


def test_child_app_window_and_hud(monkeypatch):
    import os
    import pytest
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from agent.tray import app as A
    from agent.tray import ui_kit as K
    _qa = QApplication.instance() or QApplication([])  # noqa: F841
    monkeypatch.setattr(A, "reduced_motion", lambda: True)       # hoạt ảnh tức thì => kiểm tra đồng bộ
    w = A.MainWindow(A.Bridge(None, 0, demo=True), lambda: None)
    assert w.windowFlags() & A.Qt.FramelessWindowHint           # không còn thanh tiêu đề đen của hệ điều hành
    w._profile = A.DEMO_PROFILE
    w.update_today(A.demo_status(0))
    assert w.t_big.text().startswith("1 giờ 40 phút <span") and "00&nbsp;giây" in w.t_big.text()
    assert w.t_ratio.text() == "Đã dùng 20 / 120 phút"
    assert not w.t_req.isHidden() and "Mẹ đã đồng ý" in w.t_req.text()
    assert w.t_study.text() == "16 phút" and w.t_fun.text() == "0 / 45 phút"
    assert w.t_badge_icon.sparkle and w.t_medal is not None
    w.update_today(A.demo_status(0, request=""))
    assert w.t_req.isHidden()
    # điều hướng: 4 mục, đúng một mục được chọn; mở tab thì nạp dữ liệu thật của tab
    for i in range(4):
        w.go(i)
        assert w.stack.currentIndex() == i and w.nav_group.checkedId() == i
    w.go(1)
    assert w.e_apps.count() == 5 and w.e_doms.count() == 5
    assert all(isinstance(w.e_apps.itemAt(k).widget(), A.ExploreRow) for k in range(5))
    w.go(2)
    assert w.a_list.lay.count() == 4                               # mỗi dòng nhật ký = một bong bóng
    # mỗi thẻ được đúng MỘT "chủ bóng" vẽ bóng (không vẽ 2 lần, không bỏ sót)
    cards = w.findChildren(K.Card)
    assert cards and all(K._host_of(c) is not None for c in cards)
    # viên HUD: rê chuột => mở rộng và hiện 2 nút; rời chuột => thu lại
    pill = A.Pill()
    pill.update_status(A.demo_status(0))
    assert pill.label.text() == "1 giờ 40 phút" and pill.sub.text() == "00 giây"
    got = []
    pill.request.connect(lambda: got.append("req"))
    pill.enterEvent(None)
    assert pill.expanded() and pill.actions.isVisibleTo(pill)
    pill.req_btn.click()
    assert got == ["req"]
    pill._animate(0.0)
    assert not pill.expanded() and not pill.actions.isVisibleTo(pill)
    pill.update_status({**A.demo_status(0, "locked", 0), "lock_until": "16:30"})
    assert pill.sub.text() == "đến 16:30"


# ------------------------------------------------------------------ đồng hồ đếm ngược trên máy trẻ
def test_countdown_text_changes_every_second():
    assert V.split_remaining(5 * 3600 + 59) == ("5 giờ", "59 giây")
    assert V.split_remaining(99 * 60 + 42) == ("1 giờ 39 phút", "42 giây")      # làm tròn xuống, không nhảy lên 1 giờ 40
    assert V.split_remaining(59 * 60 + 5) == ("59 phút", "05 giây")
    assert V.split_remaining(42) == ("42 giây", "") and V.split_remaining(-3) == ("0 giây", "")
    st = {"phase": "active", "quota_min": 120, "used_sec": 1200}
    seen = [V.pill_time({**st, "remaining_sec": r}) for r in range(6000, 5880, -1)]
    assert len(set(seen)) == 120                                                 # mỗi giây một chữ khác => thấy nó chạy
    h = V.hero_time({**st, "remaining_sec": 5982})
    assert (h["big"], h["sec"]) == ("1 giờ 39 phút", "42 giây")


def test_countdown_explains_pause_and_grace():
    st = {"phase": "active", "quota_min": 120, "used_sec": 1200, "remaining_sec": 6000, "paused": True}
    assert V.pill_time(st) == ("1 giờ 40 phút", "tạm dừng") and "TẠM DỪNG" in V.hero_time(st)["eyebrow"]
    gr = {**st, "phase": "grace", "paused": False, "remaining_sec": 0, "grace_left": 37}
    assert V.pill_time(gr) == ("37 giây", "nữa là nghỉ")
    h = V.hero_time(gr)
    assert (h["big"], h["sec"], h["locked"], h["low"]) == ("37 giây", "", False, True)


def _qt(monkeypatch):
    import os
    import pytest
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from agent.tray import app as A
    monkeypatch.setattr(A, "reduced_motion", lambda: True)
    return QApplication.instance() or QApplication([]), A


def _spin(qa, cond, sec=5.0):
    import time
    end = time.monotonic() + sec
    while time.monotonic() < end and not cond():
        qa.processEvents()
        time.sleep(0.01)
    return cond()


class FakeBridge:
    """Agent giả: mỗi lần hỏi trừ một giây; `down` = agent không trả lời."""
    demo = False

    def __init__(self, base):
        self.base, self.n, self.down, self.today_gate = base, 0, False, None

    def status(self):
        if self.down:
            return None
        self.n += 1
        return {**self.base, "remaining_sec": 6000 - self.n}

    def call(self, op, **kw):
        if op == "get_today" and self.today_gate is not None:
            self.today_gate.wait(5)
        return {"ok": True, "today": {"cats_today": {"education": 7}}}


def test_countdown_keeps_running_while_onboarding_is_open(monkeypatch, tmp_path):
    """Lỗi cũ: cửa sổ giới thiệu chạy exec() ngay trong nhịp hẹn giờ => đồng hồ đứng im tới khi trẻ đóng nó."""
    qa, A = _qt(monkeypatch)
    monkeypatch.setattr(A.Path, "home", lambda: tmp_path)
    b = FakeBridge(A.demo_status(0))
    t = A.TrayApp(b, show_pill=False)
    try:
        assert t.onboarding.isVisible()
        first = t.pill.sub.text()
        assert _spin(qa, lambda: b.n >= 4) and t.onboarding.isVisible() and t.pill.sub.text() != first
        assert not (tmp_path / ".ogk_kids_onboarded").exists()
        t.onboarding.accept()
        assert (tmp_path / ".ogk_kids_onboarded").read_text() == "1"
    finally:
        t.timer.stop()
        t.idle_timer.stop()
        t.tray.hide()


def test_tray_never_blocks_on_server_and_admits_disconnect(monkeypatch, tmp_path):
    """get_today chờ server tới 8 giây: phải chạy ở luồng phụ. Mất agent: không để con số cũ đứng im."""
    import threading
    import time
    qa, A = _qt(monkeypatch)
    monkeypatch.setattr(A.Path, "home", lambda: tmp_path)
    (tmp_path / ".ogk_kids_onboarded").write_text("1")
    b = FakeBridge(A.demo_status(0))
    b.today_gate = threading.Event()
    t = A.TrayApp(b, show_pill=False)
    try:
        t0 = time.monotonic()
        t.open_main(1)
        t.poll()
        assert time.monotonic() - t0 < 2                             # server treo mà giao diện không treo theo
        b.today_gate.set()
        assert _spin(qa, lambda: t.main._today == {"cats_today": {"education": 7}})
        b.down = True
        t.poll()
        assert "giây" in t.main.t_big.text()                         # lỡ một nhịp: chưa báo gì
        t.poll()
        t.poll()
        assert t.pill.label.text() == "Đang kết nối…" and "giây" not in t.main.t_big.text()
        b.down = False
        t.poll()
        assert "giây" in t.main.t_big.text() and t.timer.interval() == t.POLL_MS
    finally:
        t.main.hide()
        t.timer.stop()
        t.idle_timer.stop()
        t.tray.hide()


def test_ipc_client_gives_up_fast_when_agent_is_down():
    """Windows mất ~2 giây mới báo cổng loopback đóng => giao diện đứng hình mỗi lần hỏi."""
    import socket
    import time
    import pytest
    from agent.ipc import IpcClient
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))                                    # giữ cổng nhưng không listen
        t0 = time.monotonic()
        with pytest.raises(OSError):
            IpcClient(None, s.getsockname()[1])._call_tcp({"op": "get_status"})
        assert time.monotonic() - t0 < 1


def test_demo_mode_counts_down(monkeypatch):
    import time
    _, A = _qt(monkeypatch)
    assert A.demo_status(0)["remaining_sec"] == 6000                  # ảnh chụp / test: đứng yên
    st = A.demo_status(time.monotonic() - 30)
    assert st["remaining_sec"] in (5969, 5970) and st["used_sec"] + st["remaining_sec"] == 7200


def test_bridge_restarts_numbering_when_agent_restarts(monkeypatch):
    """Agent khởi động lại => thông báo đếm lại từ 1; Tray giữ mốc cũ thì mất cảnh báo 10/5/1."""
    _, A = _qt(monkeypatch)

    class Agent:
        boot, notes = "a", [{"seq": n, "kind": "warn"} for n in range(1, 41)]

        def call(self, op, since=0):
            return {"ok": True, "status": {"boot": self.boot, "notifications": [n for n in self.notes if n["seq"] > since]}}
    b = A.Bridge(None, 0)
    b.client = ag = Agent()
    assert len(b.status()["notifications"]) == 40 and b.since == 40
    assert b.status()["notifications"] == []
    ag.boot, ag.notes = "b", [{"seq": 1, "kind": "grace"}]
    assert [n["kind"] for n in b.status()["notifications"]] == ["grace"] and b.since == 1
    assert b.status()["notifications"] == []                          # không hiện lại lần hai


# ------------------------------------------------------------------ cài đặt, khởi động, dừng
def test_config_written_by_powershell_51_has_bom(tmp_path):
    from agent.config import AgentConfig
    raw = json.dumps({"server_url": "https://10.0.0.5:8443", "enforce": True})
    (tmp_path / "config.json").write_text(raw, encoding="utf-8-sig")
    cfg = AgentConfig.load(tmp_path)
    assert cfg.server_url == "https://10.0.0.5:8443" and cfg.enforce is True


def test_tray_starts_by_path_from_any_directory(tmp_path):
    """Mục Run của Windows chạy từ System32, không phải thư mục dự án."""
    import subprocess
    import sys
    import pytest
    pytest.importorskip("PySide6")
    from agent.config import AgentConfig
    script = ROOT / "agent" / "tray" / "app.py"
    cmd = AgentConfig().resolved_tray_command()
    assert str(script) in cmd and " -m " not in cmd
    r = subprocess.run([sys.executable, str(script), "--help"], cwd=tmp_path, capture_output=True, timeout=60)
    assert r.returncode == 0, r.stderr.decode(errors="replace")
    ps1 = (ROOT / "agent" / "install.ps1").read_text(encoding="utf-8-sig")
    code = "\n".join(ln for ln in ps1.splitlines() if not ln.lstrip().startswith("#"))
    assert "agent\\tray\\app.py" in code and "-m agent.tray.app" not in code


def test_uninstall_undoes_everything_install_does():
    """Sót một món là máy vẫn hỏng: còn DNS 127.0.0.1 hoặc còn luật chặn cổng 53 đều mất mạng."""
    from agent import netguard
    ps1 = (ROOT / "agent" / "uninstall.ps1").read_text(encoding="utf-8-sig")
    code = "\n".join(ln for ln in ps1.splitlines() if not ln.lstrip().startswith("#"))
    for key, name, _, _ in netguard.BROWSER_POLICIES:
        assert f'@("{key}", "{name}")' in code
    rules = [a for c in netguard.build_firewall_commands(["1.1.1.3"]) for a in c if a.startswith("name=")]
    assert rules and all(r.startswith("name=OGK-") for r in rules)
    assert 'Get-NetFirewallRule -DisplayName "OGK-*"' in code and "Remove-NetFirewallRule" in code
    assert "-ResetServerAddresses" in code and '-Name "OGKKids"' in code
    # Cấm tự khởi động trước khi dừng, nếu không SCM bật lại dịch vụ sau 5 giây.
    assert 0 < code.index("start= disabled") < code.index("Stop-Process") < code.index("sc.exe delete OGKAgent")


def test_install_asks_first_and_rolls_back():
    """Bạn cùng nhóm cài nhầm lên máy đang dùng: máy khóa liên tục, không mở được từ dashboard."""
    ps1 = (ROOT / "agent" / "install.ps1").read_text(encoding="utf-8-sig")
    code = "\n".join(ln for ln in ps1.splitlines() if not ln.startswith("# "))
    first_change = code.index("New-Item -ItemType Directory")
    assert code.index("Read-Host") < first_change and code.index("Get-Service OGKAgent") < first_change
    # Kênh mở khóa phải thông TRƯỚC khi đổi DNS/firewall; hỏng thì tự gỡ.
    assert code.index("if (-not $wsOk) { throw") < code.index("Set-DnsClientServerAddress")
    assert "& $Uninstall" in code[code.index("} catch {"):]
    # Chuỗi install.ps1 tìm trong agent.log phải đúng là chuỗi agent ghi ra.
    assert "WebSocket lệnh khẩn đã kết nối" in code
    assert "WebSocket lệnh khẩn đã kết nối" in (ROOT / "agent" / "ws_client.py").read_text(encoding="utf-8")


def test_secrets_saved_by_admin_are_readable_by_service(tmp_path, monkeypatch):
    """Admin ghép đôi, SYSTEM đọc. Giả lập DPAPI: bí mật phạm vi tài khoản chỉ chính tài khoản đó mở được."""
    import asyncio
    from agent import run_agent, sync, winsys
    from agent.config import AgentConfig
    from agent.local_cache import LocalCache
    who = {"name": "admin"}

    def protect(data, machine=False):
        return f"{'*' if machine else who['name']}|{data.decode()}"

    def unprotect(token):
        owner, _, value = token.partition("|")
        if owner not in ("*", who["name"]):
            raise OSError("Key not valid for use in specified state")
        return value.encode()
    monkeypatch.setattr(winsys, "protect", protect)
    monkeypatch.setattr(winsys, "unprotect", unprotect)
    service_dir = tmp_path / "OGK"
    monkeypatch.setattr(run_agent, "default_data_dir", lambda service=False: service_dir if service else tmp_path / "dev")

    async def enroll(self, code):
        self._store_tokens({"access_token": "A", "refresh_token": "R"})
        return {"device_id": 1, "child_id": 1, "policy_alg": "ed25519"}

    async def call(self, *a, **k):
        class R:
            def json(self):
                return {}
        return R()
    monkeypatch.setattr(sync.ServerClient, "enroll", enroll)
    monkeypatch.setattr(sync.ServerClient, "call", call)

    def as_service(data_dir):
        who["name"] = "SYSTEM"
        cache = LocalCache(data_dir / "agent.db")
        client = sync.ServerClient(AgentConfig(data_dir=str(data_dir)), cache)
        ok = client.rewrap_secrets()
        asyncio.run(client.close())
        return ok, cache.get("refresh_token")

    assert run_agent.main(["--data-dir", str(service_dir), "enroll", "--code", "X"]) == 0
    assert as_service(service_dir) == (True, "SYSTEM|R")  # đọc được, và bọc lại để chỉ SYSTEM mở được
    who["name"] = "admin"
    assert run_agent.main(["--data-dir", str(tmp_path / "dev"), "enroll", "--code", "X"]) == 0
    assert as_service(tmp_path / "dev") == (False, "admin|R")  # chạy thử console vẫn giữ phạm vi tài khoản


def test_dpapi_machine_scope_flag(monkeypatch):
    import sys
    import pytest
    if sys.platform != "win32":
        pytest.skip("DPAPI chỉ có trên Windows")
    import win32crypt
    from agent import winsys
    flags, real = [], win32crypt.CryptProtectData
    monkeypatch.setattr(win32crypt, "CryptProtectData", lambda *a: (flags.append(a[5]), real(*a))[1])
    assert winsys.unprotect(winsys.protect(b"bi mat", machine=True)) == b"bi mat"
    assert winsys.unprotect(winsys.protect(b"bi mat")) == b"bi mat"
    assert flags == [0x4, 0]


def _runtime(tmp_path):
    from agent.config import AgentConfig
    from agent.runtime import AgentRuntime
    cfg = AgentConfig(data_dir=str(tmp_path), dns_enabled=False, ipc_tcp_port=0)
    return AgentRuntime(cfg, service_mode=False)


def test_agent_stops_promptly_and_saves_state(tmp_path, monkeypatch):
    """Lỗi cũ: ws_loop chờ tin nhắn mãi nên dịch vụ treo ở STOP_PENDING sau khi nhận lệnh dừng."""
    import asyncio
    import time
    from agent import runtime as R
    monkeypatch.setattr(R, "NamedPipeServer", _NoPipe)

    async def go():
        rt = _runtime(tmp_path)

        async def waits_forever(stop):
            await asyncio.Event().wait()
        monkeypatch.setattr(rt, "guard_loop", waits_forever)
        stop = asyncio.Event()
        task = asyncio.create_task(rt.run(stop))
        await asyncio.sleep(0.3)
        rt.cache.set("core_snapshot", None)
        t0 = time.monotonic()
        stop.set()
        await asyncio.wait_for(task, 10)
        return time.monotonic() - t0, rt.cache.get("core_snapshot")
    took, snap = asyncio.run(go())
    assert took < 5 and snap and snap["day"]


def test_agent_crash_in_one_loop_is_not_swallowed(tmp_path, monkeypatch):
    """Một vòng lặp chết phải làm cả tiến trình thoát với lỗi => Service Recovery khởi động lại."""
    import asyncio
    import pytest
    from agent import runtime as R
    monkeypatch.setattr(R, "NamedPipeServer", _NoPipe)

    async def go():
        rt = _runtime(tmp_path)

        async def dies(stop):
            raise RuntimeError("hỏng")
        monkeypatch.setattr(rt, "guard_loop", dies)
        await asyncio.wait_for(rt.run(asyncio.Event()), 10)
    with pytest.raises(RuntimeError, match="hỏng"):
        asyncio.run(go())


class _NoPipe:
    """Không mở \\\\.\\pipe\\ogk-agent thật: tên pipe cố định, đụng agent đang chạy trên máy."""

    def __init__(self, dispatcher):
        pass

    def start(self):
        pass

    stop = start


def test_blocked_app_screen_says_closed_only_when_it_was():
    """Chế độ thử (không enforce) không đóng ứng dụng => không được báo "đã đóng" trong khi cửa sổ vẫn mở."""
    st = {"phase": "active", "profile": {"nickname": "Bin", "age_mode": "mam"}}
    shut = V.block_screen(st, {"kind": "blocked_app", "app": "game.exe", "killed": True})
    shown = V.block_screen(st, {"kind": "blocked_app", "app": "game.exe", "killed": False})
    assert "đóng lại" in shut.what and "đóng" not in shown.what and "game.exe" in shown.what


def test_demo_closes_only_apps_listed_by_name_or_hash():
    from agent.config import AgentConfig
    from agent.runtime import may_close
    demo = AgentConfig(close_listed_apps=True)
    assert may_close(demo, "sha256") and may_close(demo, "name")
    assert not may_close(demo, "budget")                       # hết giờ trò chơi: demo chỉ báo, không đóng
    assert not may_close(AgentConfig(), "sha256")              # mặc định: không đóng gì
    assert may_close(AgentConfig(enforce=True), "budget")      # bản cài thật: đóng như cũ
