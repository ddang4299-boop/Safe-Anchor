"""Giao diện sáng / tối của trang phụ huynh: nạp đúng thứ tự (không nháy trắng), đủ màu, đọc được chữ."""
import re
from pathlib import Path

import pytest

from tests.conftest import login, make_parent

DASH = Path(__file__).resolve().parent.parent / "dashboard"
CSS = (DASH / "static/css/safeanchor.css").read_text(encoding="utf-8")


def tokens(selector):
    """Các biến --tên: giá trị trong khối CSS đầu tiên của selector."""
    start = CSS.index(selector + " {")
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", CSS[start:CSS.index("}", start)]))


LIGHT, DARK = tokens(":root"), tokens('[data-theme="dark"]')


def contrast(a, b):
    """Tỉ lệ tương phản WCAG 2.1 giữa hai màu #RRGGBB."""
    def lum(c):
        v = [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_parent_pages_load_theme_before_css_and_have_one_toggle(client):
    _, cid = make_parent(client, "a@x.vn")
    pages = [client.get("/auth/login").text, client.get("/auth/register").text]
    csrf = login(client, "a@x.vn")
    pages += [client.get(u).text for u in ("/", "/family", "/children/new", "/huong-dan", f"/children/{cid}", "/children/99999")]
    for page in pages:
        # không defer/async + đứng trước tệp CSS => data-theme có trước lần vẽ đầu tiên, trang tối không nháy trắng
        tag = re.search(r'<script src="/static/js/theme\.js\?v=\d+"></script>', page)
        assert tag and tag.start() < page.index("/static/css/safeanchor.css")
        assert page.count("data-theme-toggle") == 1
    # trang của CON có bộ giao diện riêng: không dính chế độ tối của phụ huynh
    h = {"X-CSRF-Token": csrf, "HX-Request": "true"}
    link = re.search(r"/kid/[\w-]+", client.post(f"/children/{cid}/kid-link", headers=h).text).group(0)
    assert "theme.js" not in client.get(link).text


def test_dark_theme_redefines_every_colour():
    shared = {"--yellow"}   # vàng của trăng / nhãn: dùng chung cho cả hai bản
    colour = re.compile(r"#[0-9A-Fa-f]{3,8}\b|rgba?\(")
    missing = [k for k, v in LIGHT.items() if colour.search(v) and k not in DARK and k not in shared]
    assert not missing, missing
    assert not set(DARK) - set(LIGHT)   # gõ sai tên biến ở khối tối


@pytest.mark.parametrize("theme", [LIGHT, DARK], ids=["light", "dark"])
@pytest.mark.parametrize("ink", ["--ink", "--body", "--muted", "--faint", "--blue", "--blue-600", "--green", "--red", "--orange-ink", "--amber", "--pink"])
def test_text_is_readable_on_every_surface(ink, theme):
    for surface in ("--page", "--card", "--card-2", "--bg-hero", "--bg-grey", "--bg-sky"):
        assert contrast(theme[ink], theme[surface]) >= 4.5, (ink, surface)


def test_dark_buttons_are_readable():
    for fill in ("--fill", "--fill-2", "--red-fill", "--navy", "--ch-pill", "--ch-tip"):
        assert contrast("#FFFFFF", DARK[fill]) >= 4.5, fill


def test_chart_slices_have_a_colour_for_every_category():
    from server.routers.dashboard import CAT_ORDER
    for key in CAT_ORDER:   # app.js đọc --cat-<nhóm> để tô lát biểu đồ tròn
        assert f"--cat-{key}" in LIGHT and f"--cat-{key}" in DARK


def test_scroll_reveal_class_is_not_used_by_templates():
    """Lớp .await-in làm phần tử trong suốt tới khi cuộn tới: template mà dùng trùng tên thì nội dung mất hẳn."""
    assert ".await-in { opacity: 0; }" in CSS
    for f in (DASH / "templates").glob("*.html"):
        assert "await-in" not in f.read_text(encoding="utf-8"), f.name


def test_polling_never_disables_the_buttons_inside_it():
    """#requests mang lớp htmx-request mỗi 5 giây khi tự hỏi server: quy tắc trùm lên nút bên trong sẽ nuốt cú bấm "Đồng ý"."""
    css = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    for selector in re.findall(r"([^{}]+)\{", css):
        for part in re.split(r",(?![^(]*\))", selector):
            assert not re.match(r"\.htmx-request\s+\S", part.strip()), part
