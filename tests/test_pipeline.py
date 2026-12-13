"""파이프라인 테스트.

실행:  pytest -q      (또는 python -m pytest -q)
네트워크를 쓰지 않는다. tests/fixtures/ 에 저장된 실제 응답으로 파싱·렌더 전 과정을 검증한다.
"""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import fetch_and_build  # noqa: E402
import render  # noqa: E402
import sources  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
CONFIG = json.loads((ROOT / "config" / "site.json").read_text(encoding="utf-8"))
RULES = CONFIG["categories"]
TODAY = date(2026, 12, 9)


# ---------------------------------------------------------------------------
# 날짜 파싱
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text, expected_end",
    [
        ("Oct 27 - Dec 22, 2026", date(2026, 12, 22)),
        ("Nov 11, 2026 - Jan 11, 2027", date(2027, 1, 11)),
        ("Dec 01 - 31, 2026", date(2026, 12, 31)),
        ("Dec 01 - 10, 2026", date(2026, 12, 10)),
    ],
)
def test_devpost_period_end(text, expected_end):
    start, end = sources.parse_devpost_period(text, today=TODAY)
    assert end == expected_end
    assert start is None or start <= end


def test_devpost_period_start_year_inferred():
    start, end = sources.parse_devpost_period("Dec 20 - Jan 05, 2027", today=TODAY)
    assert start == date(2026, 12, 20)
    assert end == date(2027, 1, 5)


def test_devpost_period_invalid():
    assert sources.parse_devpost_period("", today=TODAY) == (None, None)
    assert sources.parse_devpost_period("soon", today=TODAY) == (None, None)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("접수 12.01~01.05", (date(2026, 12, 1), date(2027, 1, 5))),
        ("접수 11.20 ~ 12.05", (date(2026, 11, 20), date(2026, 12, 5))),
        ("2026.11.01~2026.11.30", (date(2026, 11, 1), date(2026, 11, 30))),
        ("접수 01.05~02.10", (date(2027, 1, 5), date(2027, 2, 10))),
    ],
)
def test_contestkorea_period(text, expected):
    assert sources.parse_contestkorea_period(text, today=TODAY) == expected


def test_contestkorea_period_empty():
    assert sources.parse_contestkorea_period("", today=TODAY) == (None, None)
    assert sources.parse_contestkorea_period("상시 모집", today=TODAY) == (None, None)


# ---------------------------------------------------------------------------
# 소스 파싱
# ---------------------------------------------------------------------------
def test_devpost_fixture_parses():
    payload = json.loads((FIXTURES / "devpost_hackathons.json").read_text(encoding="utf-8"))
    items = sources.parse_devpost(payload, category_rules=RULES)
    assert len(items) >= 5
    ids = {item["id"] for item in items}
    assert len(ids) == len(items)
    for item in items:
        assert item["source"] == "devpost"
        assert item["title"]
        assert item["url"].startswith("https://")
        date.fromisoformat(item["deadline"])
        assert item["category"] in [c["name"] for c in RULES]


def test_devpost_prize_format():
    assert sources._devpost_prize("$<span data-currency-value>120,000</span>") == "상금 $120,000"
    assert sources._devpost_prize("$<span data-currency-value>0</span>") == ""
    assert sources._devpost_prize("") == ""


def test_devpost_skips_closed():
    payload = {
        "hackathons": [
            {
                "id": 1,
                "title": "Closed hack",
                "open_state": "closed",
                "url": "https://example.com",
                "submission_period_dates": "Oct 01 - Nov 01, 2026",
            }
        ]
    }
    assert sources.parse_devpost(payload, category_rules=RULES) == []


def test_contestkorea_fixture_parses():
    html = (FIXTURES / "contestkorea_list.html").read_text(encoding="utf-8")
    items = sources.parse_contestkorea(html, category_rules=RULES, today=TODAY)
    assert len(items) >= 6
    ids = {item["id"] for item in items}
    assert len(ids) == len(items)
    for item in items:
        assert item["source"] == "contestkorea"
        assert item["url"].startswith("https://www.contestkorea.com/sub/view.php")
        date.fromisoformat(item["deadline"])
        assert item["title"].strip()


# ---------------------------------------------------------------------------
# 분류 · 필터 · 중복
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "title, expected",
    [
        ("2026 생성형 AI 서비스 해커톤", "AI·ML"),
        ("빅데이터 분석 경진대회", "데이터"),
        ("정보보호 취약점 공모전", "보안"),
        ("모바일 앱 개발 공모전", "개발·앱"),
        ("인디 게임 공모전", "게임"),
        ("청년 창업 아이디어 공모전", "창업·아이디어"),
        ("가을 사진 공모전", "기타"),
    ],
)
def test_classify(title, expected):
    assert sources.classify(title, [], RULES) == expected


def test_filter_excludes_past_and_far_future():
    filters = CONFIG["filters"]
    past = {"title": "AI 해커톤", "deadline": "2026-12-08", "tags": [], "organization": ""}
    far = {"title": "AI 해커톤", "deadline": "2028-12-08", "tags": [], "organization": ""}
    ok = {"title": "AI 해커톤", "deadline": "2026-12-20", "tags": [], "organization": ""}
    assert not sources.passes_filter(past, filters, TODAY)
    assert not sources.passes_filter(far, filters, TODAY)
    assert sources.passes_filter(ok, filters, TODAY)


def test_filter_excludes_unrelated_topic():
    filters = CONFIG["filters"]
    item = {"title": "전통의례 논문 공모전", "deadline": "2026-12-31", "tags": [], "organization": ""}
    assert not sources.passes_filter(item, filters, TODAY)


def test_filter_keeps_korean_ai_item():
    filters = CONFIG["filters"]
    item = {"title": "한국인공지능올림피아드 2027", "deadline": "2027-01-20", "tags": [], "organization": ""}
    assert sources.passes_filter(item, filters, TODAY)


def test_dedupe_prefers_manual_then_korean():
    items = [
        {"id": "devpost-1", "title": "Dacon Monthly Hackathon", "source": "devpost", "deadline": "2026-12-20"},
        {"id": "ck-1", "title": "데이콘 월간 해커톤", "source": "contestkorea", "deadline": "2026-12-21"},
        {"id": "manual-1", "title": "Dacon Monthly Hackathon!", "source": "manual", "deadline": "2026-12-20"},
    ]
    result = sources.dedupe(items)
    assert len(result) == 2
    assert result[0]["source"] == "manual"


# ---------------------------------------------------------------------------
# 렌더링
# ---------------------------------------------------------------------------
def _sample_items():
    devpost = sources.parse_devpost(
        json.loads((FIXTURES / "devpost_hackathons.json").read_text(encoding="utf-8")),
        category_rules=RULES,
    )
    ck = sources.parse_contestkorea(
        (FIXTURES / "contestkorea_list.html").read_text(encoding="utf-8"),
        category_rules=RULES,
        today=TODAY,
    )
    merged = sources.dedupe(devpost + ck)
    return render.enrich(merged, today=TODAY)


def test_render_builds_all_files(tmp_path):
    items = _sample_items()
    assert items, "fixture 에서 항목이 나와야 합니다"
    result = render.build(
        items,
        CONFIG,
        out_dir=tmp_path,
        template_dir=ROOT / "templates",
        static_dir=ROOT / "static",
        stats={"sources": {}, "failed_sources": []},
        today=TODAY,
    )
    html = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert items[0]["title"][:10] in html
    ads_conf = CONFIG.get("ads") or {}
    ad_client = (ads_conf.get("adsense") or {}).get("client", "")
    if ads_conf.get("mode") == "live" and ad_client.startswith("ca-pub-"):
        # live 모드: 실제 애드센스 스니펫이 들어가고 placeholder 는 사라져야 한다
        assert f"adsbygoogle.js?client={ad_client}" in html
        assert "애드센스 광고 영역" not in html
    else:
        assert "애드센스 광고 영역" in html  # placeholder 모드
    assert "쿠팡파트너스" in html
    assert "{{" not in html  # 템플릿 미치환 변수 없음
    assert result["count"] == len(items)

    data = json.loads((tmp_path / "data.json").read_text(encoding="utf-8"))
    assert data["count"] == len(items)
    assert data["items"][0]["deadline"] <= data["items"][-1]["deadline"]

    ET.parse(tmp_path / "feed.xml")
    ET.parse(tmp_path / "sitemap.xml")
    assert (tmp_path / "style.css").exists()
    assert (tmp_path / "app.js").exists()
    assert (tmp_path / "robots.txt").exists()


def test_render_live_ads_mode_switches(tmp_path):
    config = json.loads(json.dumps(CONFIG))
    config["ads"]["mode"] = "live"
    config["ads"]["adsense"].update({"client": "ca-pub-1234567890123456", "slot_top": "111"})
    render.build(
        _sample_items(),
        config,
        out_dir=tmp_path,
        template_dir=ROOT / "templates",
        static_dir=ROOT / "static",
        today=TODAY,
    )
    html = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "adsbygoogle.js?client=ca-pub-1234567890123456" in html
    assert "data-ad-slot=\"111\"" in html
    assert (tmp_path / "ads.txt").read_text(encoding="utf-8").startswith("google.com, pub-1234567890123456")


# ---------------------------------------------------------------------------
# CLI 전체 흐름 (오프라인)
# ---------------------------------------------------------------------------
def test_cli_offline_end_to_end(tmp_path):
    code = fetch_and_build.main(["--offline", "--out", str(tmp_path), "--cache-dir", str(tmp_path / "cache")])
    assert code == 0
    html = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "<html" in html
    data = json.loads((tmp_path / "data.json").read_text(encoding="utf-8"))
    assert data["count"] > 0


def test_cli_strict_fails_on_source_error(tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("network down")

    monkeypatch.setattr(sources, "fetch_devpost", boom)
    code = fetch_and_build.main(
        ["--out", str(tmp_path), "--cache-dir", str(tmp_path / "cache"), "--strict"]
    )
    assert code == 1
