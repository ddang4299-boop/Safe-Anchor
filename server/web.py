"""
server/web.py — Phiên đăng nhập phía server, CSRF, Jinja2 cho web dashboard.

Yêu cầu đề: F5 (cookie HttpOnly; Secure; SameSite=Lax, hạn 12 giờ, đăng xuất hủy phiên phía
máy chủ, chống CSRF cho mọi thao tác ghi).

Cookie `ogk_session` chỉ chứa chuỗi ngẫu nhiên 256 bit. DB lưu SHA-256 của chuỗi đó => lộ DB
cũng không dùng lại được cookie. HttpOnly: JavaScript (kể cả mã XSS) không đọc được cookie.
SameSite=Lax: trình duyệt KHÔNG gửi cookie trong POST xuyên trang => lớp chống CSRF thứ nhất;
CSRF token (HMAC theo phiên) trong header X-CSRF-Token là lớp thứ hai.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .audit import CATEGORY_VI, when_text
from .config import DASHBOARD_DIR
from .context import AppContext, get_ctx
from .db import get_db
from .models import Guardian, Parent, WebSession
from .reports import app_display
from .security import csrf_token, random_token, sha256_hex, verify_csrf

COOKIE = "ogk_session"

templates = Jinja2Templates(directory=str(DASHBOARD_DIR / "templates"))


def _mins(m) -> str:
    m = int(m or 0)
    if m < 60:
        return f"{m} phút"
    h, r = divmod(m, 60)
    return f"{h} giờ" + (f" {r} phút" if r else "")


def _hm(m) -> str:
    """Dạng gọn cho nhãn cuối thanh / thẻ số liệu: 45p, 2h, 4h 20p."""
    m = int(m or 0)
    if m < 60:
        return f"{m}p"
    h, r = divmod(m, 60)
    return f"{h}h" + (f" {r:02d}p" if r else "")


def _hhmm(ts, offset=420) -> str:
    return datetime.fromtimestamp(ts, timezone(timedelta(minutes=offset))).strftime("%H:%M %d/%m") if ts else ""


# Nhãn nhóm nội dung cho PHỤ HUYNH (trùng cách gọi trong tài liệu hướng dẫn, Hình 7);
# trẻ dùng CATEGORY_VI (cat_vi) — lời nhẹ hơn, ví dụ "Chưa phù hợp lứa tuổi".
CATEGORY_PARENT = {"education": "Giáo dục", "entertainment": "Giải trí", "social": "Mạng xã hội",
                   "games": "Trò chơi", "inappropriate": "Không phù hợp lứa tuổi", "uncategorized": "Chưa phân loại"}

def _span(sec: float) -> str:
    sec = abs(int(sec))
    h, m = divmod(sec // 60, 60)
    return f"{h} giờ" + (f" {m} phút" if m else "") if h else f"{max(m, 1)} phút"


def alert_text(kind: str, detail_json: str | None = None) -> str:
    """Cảnh báo toàn vẹn bằng lời cho phụ huynh (mã kỹ thuật vẫn hiện kèm, chữ nhỏ)."""
    try:
        d = json.loads(detail_json or "{}")
    except ValueError:
        d = {}
    if kind == "clock_jump":
        delta = float(d.get("delta_sec") or 0)
        if not delta:
            return "Đồng hồ máy bị chỉnh tay"
        return f"Đồng hồ máy bị chỉnh {'lùi' if delta < 0 else 'tới'} {_span(delta)} — giờ dùng máy vẫn đếm đúng"
    return {"policy_rejected": "Máy nhận một chính sách sai chữ ký số — agent đã từ chối",
            "policy_cache_tampered": "Tệp chính sách lưu trên máy bị sửa — agent đã bỏ qua",
            "dns_changed": "Cài đặt DNS của máy bị đổi",
            "dns_udp_restarted": "Bộ lọc DNS vừa tự khởi động lại",
            "tray_unavailable": "Ứng dụng SafeAnchor Kids không chạy trên máy của con"}.get(kind, kind)


templates.env.filters.update(mins=_mins, hm=_hm, when=when_text, cat_vi=lambda c: CATEGORY_VI.get(c, c), hhmm=_hhmm,
                             cat_label=lambda c: CATEGORY_PARENT.get(c, c), app_name=app_display,
                             alert_text=alert_text)


def asset(path: str) -> str:
    """URL tệp tĩnh kèm ?v=<thời điểm sửa>: sửa CSS/JS là đổi URL, trình duyệt không dùng bản cũ trong cache."""
    try:
        v = int((DASHBOARD_DIR / "static" / path).stat().st_mtime)
    except OSError:
        return f"/static/{path}"
    return f"/static/{path}?v={v}"


templates.env.globals["asset"] = asset


class LoginRequired(Exception):
    pass


@dataclass
class WebCtx:
    parent: Parent
    session: WebSession
    csrf: str
    actor_label: str  # tên người giám hộ đang thao tác, dùng cho audit "Mẹ đã đổi..."
    guardians: list


def create_session(db: Session, ctx: AppContext, parent: Parent, ip: str) -> str:
    raw = random_token(32)
    now = time.time()
    g = db.scalar(select(Guardian).where(Guardian.parent_id == parent.id).order_by(Guardian.id).limit(1))
    db.add(WebSession(id_hash=sha256_hex(raw), parent_id=parent.id, guardian_id=g.id if g else None,
                      created_at=now, expires_at=now + ctx.settings.session_hours * 3600, ip=ip))
    db.commit()
    return raw


def set_session_cookie(resp, raw: str, ctx: AppContext) -> None:
    resp.set_cookie(COOKIE, raw, max_age=ctx.settings.session_hours * 3600, httponly=True,
                    secure=ctx.settings.cookie_secure, samesite="lax", path="/")


def destroy_session(db: Session, raw: str | None) -> None:
    if raw:
        db.execute(delete(WebSession).where(WebSession.id_hash == sha256_hex(raw)))
        db.commit()


def current_web(request: Request, db: Session = Depends(get_db), ctx: AppContext = Depends(get_ctx)) -> WebCtx:
    raw = request.cookies.get(COOKIE)
    if not raw:
        raise LoginRequired()
    sess = db.get(WebSession, sha256_hex(raw))
    if sess is None or sess.expires_at < time.time():
        raise LoginRequired()
    parent = db.get(Parent, sess.parent_id)
    if parent is None:
        raise LoginRequired()
    guardians = list(db.scalars(select(Guardian).where(Guardian.parent_id == parent.id).order_by(Guardian.id)))
    label = "Ba mẹ"
    for g in guardians:
        if g.id == sess.guardian_id:
            label = ctx.cipher.decrypt(g.call_name_enc, "guardians.call_name")
    return WebCtx(parent, sess, csrf_token(ctx.settings.secret, sess.id_hash), label, guardians)


async def form_with_csrf(request: Request, web: WebCtx, ctx: AppContext):
    """Đọc form và bắt buộc CSRF token (header X-CSRF-Token do HTMX gửi, hoặc trường ẩn csrf_token)."""
    form = await request.form()
    token = request.headers.get("x-csrf-token") or form.get("csrf_token")
    if not verify_csrf(ctx.settings.secret, web.session.id_hash, token):
        raise HTTPException(403, detail="CSRF token không hợp lệ")
    return form


def render(request: Request, name: str, ctx_dict: dict, status_code: int = 200):
    return templates.TemplateResponse(request, name, ctx_dict, status_code=status_code)
