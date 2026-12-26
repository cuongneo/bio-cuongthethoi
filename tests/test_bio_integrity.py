# -*- coding: utf-8 -*-
"""Kiểm thử toàn vẹn cho bio.cuongthethoi.com (JSON-LD, 8 ngôn ngữ i18n, JS syntax, Git privacy)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
INDEX_HTML = ROOT / "index.html"
LLMS_TXT = ROOT / "llms.txt"
REQUIRED_LANGS = ("vi", "en", "ja", "ko", "zh", "fr", "de", "es")
EXPECTED_GIT_EMAIL = "93906211+cuongneo@users.noreply.github.com"


class BioHtmlChecker(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.i18n_keys: set[str] = set()
        self.anchor_depth = 0
        self.nested_anchors = 0
        self.ld_blocks: list[str] = []
        self.js_blocks: list[str] = []
        self._in_script = False
        self._script_type = ""
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if "data-i18n" in attr_map and attr_map["data-i18n"]:
            self.i18n_keys.add(attr_map["data-i18n"])
        if tag == "a":
            if self.anchor_depth > 0:
                self.nested_anchors += 1
            self.anchor_depth += 1
        elif tag == "script":
            self._in_script = True
            self._script_type = (attr_map.get("type") or "").lower()
            self._buf = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self.anchor_depth > 0:
            self.anchor_depth -= 1
        elif tag == "script" and self._in_script:
            content = "".join(self._buf)
            if self._script_type == "application/ld+json":
                self.ld_blocks.append(content)
            else:
                self.js_blocks.append(content)
            self._in_script = False
            self._script_type = ""
            self._buf = []

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self._buf.append(data)


def extract_i18n_via_node(js_code: str) -> dict[str, dict[str, str]]:
    m = re.search(r"var\s+I18N\s*=\s*(\{.*?\n\s*\});", js_code, flags=re.S)
    if not m:
        raise AssertionError("Không tìm thấy biến var I18N trong script inline!")
    probe = f"const I18N = {m.group(1)}; console.log(JSON.stringify(I18N));"
    res = subprocess.run(
        ["node", "-e", probe],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return json.loads(res.stdout)


def main() -> int:
    assert INDEX_HTML.exists(), "Thiếu index.html"
    assert LLMS_TXT.exists(), "Thiếu llms.txt"
    html_text = INDEX_HTML.read_text(encoding="utf-8")
    llms_text = LLMS_TXT.read_text(encoding="utf-8")

    parser = BioHtmlChecker()
    parser.feed(html_text)

    # 1. Nested anchor check
    assert parser.nested_anchors == 0, f"Phát hiện {parser.nested_anchors} thẻ <a> lồng nhau!"
    print(f"[PASS] HTML structure: {len(parser.i18n_keys)} data-i18n keys, 0 nested <a>")

    # 2. JSON-LD validation
    assert len(parser.ld_blocks) >= 1, "Thiếu khối JSON-LD!"
    ld_data = json.loads(parser.ld_blocks[0])
    graph = ld_data.get("@graph", [ld_data])
    types = {item.get("@type") for item in graph}
    for req in ("ProfilePage", "Person", "ItemList"):
        assert req in types, f"Thiếu Schema @type={req} (hiện có: {types})"

    person = next(x for x in graph if x.get("@type") == "Person")
    same_as = person.get("sameAs", [])
    for expected_url in (
        "https://www.cuongthethoi.com/",
        "https://design.cuongthethoi.com/",
        "https://github.com/cuongneo",
        "https://www.youtube.com/@cuongthethoi",
        "https://www.tiktok.com/@cuongthethoi2568",
        "https://buymeacoffee.com/cuongthethoi",
        "https://payhip.com/b/O6QuL",
        "https://www.reddit.com/user/NeoC2568/",
    ):
        assert expected_url in same_as, f"Thiếu URL sameAs: {expected_url}"

    item_list = next(x for x in graph if x.get("@type") == "ItemList")
    item_names = [e.get("item", e).get("name", "") for e in item_list.get("itemListElement", [])]
    joined_names = " | ".join(item_names)
    for req_name in ("KeepDriveNeo", "SweepNeo", "TickNeo", "FrameNeo", "NeoCVisual", "Hanoi Offline Insider Map"):
        assert req_name in joined_names, f"Thiếu mục trong ItemList JSON-LD: {req_name} ({joined_names})"
    print(f"[PASS] JSON-LD valid: types={sorted(types)}, sameAs={len(same_as)}, items={len(item_names)}")

    # 3. JS syntax check via node --check
    assert len(parser.js_blocks) >= 1, "Thiếu inline JS!"
    for idx, js in enumerate(parser.js_blocks):
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
            tf.write(js)
            tmp_path = Path(tf.name)
        try:
            res = subprocess.run(["node", "--check", str(tmp_path)], capture_output=True, text=True)
            assert res.returncode == 0, f"Lỗi cú pháp JS block #{idx}: {res.stderr}"
        finally:
            tmp_path.unlink(missing_ok=True)
    print(f"[PASS] JS syntax: {len(parser.js_blocks)} inline block(s) node --check OK")

    # 4. 8-language i18n coverage
    i18n_dict = extract_i18n_via_node("\n".join(parser.js_blocks))
    missing: list[str] = []
    for lang in REQUIRED_LANGS:
        assert lang in i18n_dict, f"Thiếu từ điển ngôn ngữ: {lang}"
        for key in sorted(parser.i18n_keys):
            val = str(i18n_dict[lang].get(key, "")).strip()
            if not val:
                missing.append(f"{lang}.{key}")
    assert not missing, f"Thiếu bản dịch data-i18n: {missing}"
    print(f"[PASS] i18n 8 languages: {len(parser.i18n_keys)}/{len(parser.i18n_keys)} keys x 8 langs = {len(parser.i18n_keys)*8} translations (0 missing)")

    # 5. Hanoi Offline Map v1.1 + Payhip + BMC links
    assert "https://payhip.com/b/O6QuL" in html_text, "Thiếu link Payhip Gói 2!"
    assert "https://buymeacoffee.com/cuongthethoi/e/616468" in html_text, "Thiếu link Buy Me a Coffee Shop Gói 2!"
    assert "v1.1" in html_text and "v1.1" in llms_text, "Thiếu đánh dấu phiên bản v1.1!"
    print("[PASS] Digital Product links: Payhip + BMC Shop + v1.1 verified")

    # 6. Git email privacy & no personal gmail/phone leak
    res_email = subprocess.run(
        ["git", "-C", str(ROOT), "config", "user.email"],
        capture_output=True,
        text=True,
        check=True,
    )
    actual_email = res_email.stdout.strip()
    assert actual_email == EXPECTED_GIT_EMAIL, f"Git user.email sai: {actual_email!r} (cần {EXPECTED_GIT_EMAIL!r})"
    for bad in ("neoc2568@gmail.com", "0968955518"):
        assert bad not in html_text, f"Phát hiện rò rỉ dữ liệu cá nhân trong index.html: {bad}"
        assert bad not in llms_text, f"Phát hiện rò rỉ dữ liệu cá nhân trong llms.txt: {bad}"
    print(f"[PASS] Privacy check: git user.email={actual_email}, 0 personal email/phone leaks")

    print("ALL BIO INTEGRITY TESTS PASSED!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
