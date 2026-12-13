"""수집 소스 어댑터.

각 소스는 다음 두 가지를 제공한다.
  * fetch_*()  : 네트워크에서 원문을 받아 정규화된 아이템 리스트를 돌려준다.
  * parse_*()  : 이미 받은 원문(JSON/HTML)을 파싱한다. (테스트·오프라인 빌드용)

정규화 아이템(dict) 스키마
------------------------------------------------------------
id           고유 ID (예: "devpost-31572", "ck-202602240031")
title        공고 제목
organization 주최/주관
category     config/site.json 의 categories 중 하나
type         해커톤 | 공모전 | 경진대회
source       devpost | contestkorea | manual
source_label 화면에 표시할 소스 이름
url          원문 링크
deadline     접수 마감일 (YYYY-MM-DD)
start_date   접수 시작일 (YYYY-MM-DD, 없으면 None)
region       장소 (예: Online, 서울) — 없으면 빈 문자열
prize        상금/시상 (표시용 문자열)
tags         태그 리스트
audience     응모 대상 (예: "대학생, 대학원생") — 없으면 빈 문자열
fetched_at   수집 시각 (KST ISO8601)

모든 파서는 "사이트 구조가 조금 달라져도 전체 빌드를 죽이지 않는다"는 원칙으로
작성한다. 개별 항목 파싱 실패는 건너뛰고 로그만 남긴다.
"""

from __future__ import annotations

import logging
import re
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

log = logging.getLogger(__name__)

KST = timezone(timedelta(hours=9))
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 AutoCurationStarter/1.0"
)

DEVPOST_API = "https://devpost.com/api/hackathons"
CONTESTKOREA_BASE = "https://www.contestkorea.com"
CONTESTKOREA_LIST = f"{CONTESTKOREA_BASE}/sub/list.php"
# 콘테스트코리아 '학문•과학•IT' 분류 코드
CONTESTKOREA_IT_CODE = "030310001"

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


# ---------------------------------------------------------------------------
# 공통 유틸
# ---------------------------------------------------------------------------
def now_kst() -> datetime:
    return datetime.now(KST)


def today_kst() -> date:
    return now_kst().date()


def _clean(text) -> str:
    if text is None:
        return ""
    text = re.sub(r"<[^>]+>", " ", str(text))
    text = text.replace("\xa0", " ").replace("&nbsp;", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def make_item(**kwargs) -> dict:
    item = {
        "id": "",
        "title": "",
        "organization": "",
        "category": "기타",
        "type": "공모전",
        "source": "",
        "source_label": "",
        "url": "",
        "deadline": None,
        "start_date": None,
        "region": "",
        "prize": "",
        "tags": [],
        "audience": "",
        "fetched_at": now_kst().isoformat(timespec="seconds"),
    }
    item.update({k: v for k, v in kwargs.items() if v is not None})
    item["title"] = _clean(item["title"])
    item["organization"] = _clean(item["organization"])
    item["prize"] = _clean(item["prize"])
    item["audience"] = _clean(item["audience"])
    return item


def _session() -> requests.Session:
    s = requests.Session()
    s.headers.update(
        {
            "User-Agent": UA,
            "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
        }
    )
    return s


def http_get(session: requests.Session, url: str, params=None, timeout: int = 25, retries: int = 2):
    """짧은 재시도가 붙은 GET. 실패하면 예외를 그대로 올려 소스 단위로 처리하게 한다."""
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            resp = session.get(url, params=params, timeout=timeout)
            resp.raise_for_status()
            return resp
        except Exception as exc:  # noqa: BLE001 - 어떤 네트워크 오류든 재시도 가치가 있다
            last_error = exc
            if attempt < retries:
                wait = 2 * (attempt + 1)
                log.warning("요청 실패(%s) %s초 후 재시도: %s", url, wait, exc)
                time.sleep(wait)
    assert last_error is not None
    raise last_error


# ---------------------------------------------------------------------------
# 분류 · 필터 · 중복 제거
# ---------------------------------------------------------------------------
def classify(title: str, extra_texts, category_rules) -> str:
    """제목/태그/주최 텍스트를 카테고리 규칙에 순서대로 대조한다."""
    haystack = " ".join([title, *[str(t) for t in extra_texts if t]]).lower()
    for rule in category_rules:
        keywords = rule.get("keywords") or []
        if any(k.lower() in haystack for k in keywords):
            return rule["name"]
    return category_rules[-1]["name"] if category_rules else "기타"


def infer_type(title: str, extra_texts=()) -> str:
    haystack = " ".join([title, *[str(t) for t in extra_texts if t]]).lower()
    if "해커톤" in haystack or "hackathon" in haystack:
        return "해커톤"
    if any(k in haystack for k in ("경진대회", "대회", "competition", "challenge", "contest")):
        return "경진대회"
    return "공모전"


def passes_filter(item: dict, filters: dict, today: date | None = None) -> bool:
    """마감 지난 항목·관심 키워드에 안 맞는 항목을 걸러낸다."""
    today = today or today_kst()
    deadline = item.get("deadline")
    if not deadline:
        return False
    try:
        due = date.fromisoformat(deadline)
    except ValueError:
        return False

    grace = int(filters.get("grace_days", 0) or 0)
    if due < today - timedelta(days=grace):
        return False

    max_days = filters.get("max_days_ahead")
    if max_days and (due - today).days > int(max_days):
        return False

    haystack = " ".join(
        [item.get("title", ""), " ".join(item.get("tags", [])), item.get("organization", "")]
    ).lower()

    include = [k.lower() for k in filters.get("include_keywords", [])]
    if include and not any(k in haystack for k in include):
        return False

    exclude = [k.lower() for k in filters.get("exclude_keywords", [])]
    if any(k in haystack for k in exclude):
        return False

    return True


def normalize_title(title: str) -> str:
    text = re.sub(r"<[^>]+>", " ", title or "")
    text = re.sub(r"[^0-9a-z가-힣]+", "", text.lower())
    return text


def dedupe(items) -> list[dict]:
    """수동 등록 > 국내 공모전 > 해외 순으로 우선해 중복을 제거한다."""
    priority = {"manual": 0, "contestkorea": 1, "devpost": 2}
    ordered = sorted(items, key=lambda i: (priority.get(i.get("source"), 9), i.get("deadline") or "9999-12-31"))

    seen_ids: set[str] = set()
    seen_titles: set[str] = set()
    result: list[dict] = []
    for item in ordered:
        key = normalize_title(item.get("title", ""))
        if item.get("id") in seen_ids:
            continue
        if key and key in seen_titles:
            continue
        seen_ids.add(item.get("id"))
        if key:
            seen_titles.add(key)
        result.append(item)
    return result


# ---------------------------------------------------------------------------
# 소스 1: Devpost (해외 해커톤, 공식 JSON API)
# ---------------------------------------------------------------------------
_DATE_LEFT = re.compile(r"^([A-Za-z]{3})\.?\s+(\d{1,2})(?:,\s*(\d{4}))?$")
_DATE_RIGHT = re.compile(r"^(?:([A-Za-z]{3})\.?\s+)?(\d{1,2})(?:,\s*(\d{4}))?$")


def parse_devpost_period(text: str, today: date | None = None) -> tuple[date | None, date | None]:
    """Devpost 의 submission_period_dates 문자열을 (시작일, 마감일)로 바꾼다.

    지원 형식 예:
      "Oct 27 - Dec 22, 2026"
      "Nov 11, 2026 - Jan 11, 2027"
      "Dec 01 - 31, 2026"
    """
    today = today or today_kst()
    if not text:
        return None, None
    raw = _clean(text)
    if "-" not in raw:
        return None, None
    left_raw, right_raw = [p.strip() for p in raw.split("-", 1)]

    left = _DATE_LEFT.match(left_raw)
    if not left:
        return None, None
    l_month = MONTHS.get(left.group(1).lower())
    l_day = int(left.group(2))
    l_year = int(left.group(3)) if left.group(3) else None

    right = _DATE_RIGHT.match(right_raw)
    if not right:
        return None, None
    r_month = MONTHS.get(right.group(1).lower()) if right.group(1) else l_month
    r_day = int(right.group(2))
    r_year = int(right.group(3)) if right.group(3) else None

    if r_month is None:
        return None, None

    if l_year is None and r_year is None:
        r_year = today.year
        l_year = r_year - 1 if l_month > r_month else r_year
    elif l_year is None:
        l_year = r_year - 1 if l_month > r_month else r_year
    elif r_year is None:
        r_year = l_year + 1 if r_month < l_month else l_year

    try:
        start = date(l_year, l_month, l_day)
        end = date(r_year, r_month, r_day)
    except ValueError:
        return None, None
    return start, end


def _devpost_prize(raw) -> str:
    """'$<span data-currency-value>120,000</span>' 같은 원시 마크업을 '상금 $120,000' 로 정리한다."""
    if not raw:
        return ""
    text = _clean(raw)
    match = re.search(r"([$€£¥₩])\s*([\d,\.]+)", text)
    if match:
        amount = match.group(2).strip(".,")
        if not amount or amount.strip("0,") == "":
            return ""
        return f"상금 {match.group(1)}{amount}"
    if text in ("", "$", "상금"):
        return ""
    return f"상금 {text}"


def parse_devpost(payload: dict, category_rules=None) -> list[dict]:
    category_rules = category_rules or []
    items: list[dict] = []
    for hack in payload.get("hackathons", []) or []:
        try:
            if hack.get("open_state") not in ("open", None):
                continue
            start, end = parse_devpost_period(hack.get("submission_period_dates", ""))
            if not end:
                continue
            themes = [t.get("name", "") for t in (hack.get("themes") or []) if t.get("name")]
            title = hack.get("title") or ""
            prize = _devpost_prize(hack.get("prize_amount", ""))
            items.append(
                make_item(
                    id=f"devpost-{hack.get('id')}",
                    title=title,
                    organization=hack.get("organization_name") or "Devpost",
                    category=classify(title, themes, category_rules),
                    type="해커톤",
                    source="devpost",
                    source_label="Devpost",
                    url=hack.get("url") or "",
                    deadline=end.isoformat(),
                    start_date=start.isoformat() if start else None,
                    region=_clean((hack.get("displayed_location") or {}).get("location", "")),
                    prize=prize,
                    tags=themes,
                )
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("Devpost 항목 파싱 실패: %s (%s)", hack.get("title"), exc)
    return items


def fetch_devpost(pages: int = 3, pause: float = 1.2, category_rules=None) -> list[dict]:
    session = _session()
    items: list[dict] = []
    for page in range(1, max(1, pages) + 1):
        resp = http_get(session, DEVPOST_API, params={"page": page, "status": "open"})
        payload = resp.json()
        batch = parse_devpost(payload, category_rules=category_rules)
        items.extend(batch)
        log.info("Devpost %d페이지: %d건", page, len(batch))
        if len(payload.get("hackathons", [])) < 9:
            break
        time.sleep(pause)
    return items


# ---------------------------------------------------------------------------
# 소스 2: 콘테스트코리아 (국내 공모전, 검색 결과 HTML)
# ---------------------------------------------------------------------------
_PERIOD_FULL = re.compile(
    r"(\d{4})\.(\d{1,2})\.(\d{1,2})\s*[~\-–]\s*(\d{4})\.(\d{1,2})\.(\d{1,2})"
)
_PERIOD_SHORT = re.compile(r"(\d{1,2})\.(\d{1,2})\s*[~\-–]\s*(\d{1,2})\.(\d{1,2})")


def parse_contestkorea_period(text: str, today: date | None = None) -> tuple[date | None, date | None]:
    """'접수 12.01~01.05' 같은 접수 기간 문자열을 (시작일, 마감일)로 바꾼다."""
    today = today or today_kst()
    if not text:
        return None, None
    raw = _clean(text)
    full = _PERIOD_FULL.search(raw)
    if full:
        try:
            start = date(int(full.group(1)), int(full.group(2)), int(full.group(3)))
            end = date(int(full.group(4)), int(full.group(5)), int(full.group(6)))
            return start, end
        except ValueError:
            return None, None

    short = _PERIOD_SHORT.search(raw)
    if not short:
        return None, None
    sm, sd, em, ed = (int(short.group(i)) for i in range(1, 5))
    try:
        start = date(today.year, sm, sd)
        # 60일 이상 과거면 내년 공고로 본다 (연말·연초 공고 처리)
        if start < today - timedelta(days=60):
            start = date(today.year + 1, sm, sd)
        elif start > today + timedelta(days=300):
            start = date(today.year - 1, sm, sd)
        end = date(start.year, em, ed)
        if end < start:
            end = date(start.year + 1, em, ed)
    except ValueError:
        return None, None
    return start, end


def parse_contestkorea(html_text: str, category_rules=None, today: date | None = None) -> list[dict]:
    category_rules = category_rules or []
    today = today or today_kst()
    soup = BeautifulSoup(html_text, "html.parser")
    items: list[dict] = []
    seen: set[str] = set()

    for li in soup.select("div.list_style_2 li"):
        try:
            link = li.find("a", href=re.compile(r"str_no=(\d+)"))
            if not link:
                continue
            title_el = li.select_one("span.txt")
            if not title_el:
                continue
            title = _clean(title_el.get_text(" ", strip=True))
            if not title or len(title) < 4:
                continue

            href = link.get("href", "")
            m = re.search(r"str_no=(\d+)", href)
            if not m:
                continue
            ext_id = m.group(1)
            if ext_id in seen:
                continue
            seen.add(ext_id)

            category_text = _clean((li.select_one("span.category") or {}).get_text(" ", strip=True)) \
                if li.select_one("span.category") else ""

            period_el = li.select_one("div.date-detail span.step-1")
            period_text = period_el.get_text(" ", strip=True) if period_el else ""
            start, end = parse_contestkorea_period(period_text, today=today)
            if not end:
                log.debug("기간 파싱 실패로 건너뜀: %s (%s)", title, period_text)
                continue

            host_el = li.select_one("ul.host li.icon_1")
            host = _clean(host_el.get_text(" ", strip=True)) if host_el else ""
            host = re.sub(r"^주최\s*[.·:]?\s*", "", host)

            target_el = li.select_one("ul.host li.icon_2")
            target = _clean(target_el.get_text(" ", strip=True)) if target_el else ""
            target = re.sub(r"^대상\s*[.·:]?\s*", "", target)
            target = re.sub(r"\s*,\s*", ", ", target)

            prize_el = li.select_one("ul.host li.icon_3")
            prize = _clean(prize_el.get_text(" ", strip=True)) if prize_el else ""
            prize = re.sub(r"^(시상|상금|상격)\s*[.·:]?\s*", "", prize)

            url = urljoin(CONTESTKOREA_LIST, href)

            items.append(
                make_item(
                    id=f"ck-{ext_id}",
                    title=title,
                    organization=host or "콘테스트코리아",
                    category=classify(title, [category_text, host], category_rules),
                    type=infer_type(title, [category_text]),
                    source="contestkorea",
                    source_label="콘테스트코리아",
                    url=url,
                    deadline=end.isoformat(),
                    start_date=start.isoformat() if start else None,
                    region="",
                    prize=prize,
                    tags=[category_text] if category_text else [],
                    audience=target,
                )
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("콘테스트코리아 항목 파싱 실패: %s", exc)
    return items


def fetch_contestkorea(queries, pages: int = 1, pause: float = 1.5, category_rules=None) -> list[dict]:
    session = _session()
    collected: dict[str, dict] = {}
    for query in queries:
        for page in range(1, max(1, pages) + 1):
            params = {
                "int_gbn": 1,
                "Txt_bcode": CONTESTKOREA_IT_CODE,
                "Txt_key": "all",
                "Txt_word": query,
                "page": page,
            }
            resp = http_get(session, CONTESTKOREA_LIST, params=params)
            resp.encoding = resp.encoding or "utf-8"
            if resp.encoding.lower() in ("iso-8859-1", "ascii"):
                resp.encoding = "utf-8"
            batch = parse_contestkorea(resp.text, category_rules=category_rules)
            for item in batch:
                collected[item["id"]] = item
            log.info("콘테스트코리아 '%s' %d페이지: %d건", query, page, len(batch))
            time.sleep(pause)
    return list(collected.values())


# ---------------------------------------------------------------------------
# 소스 3: 직접 입력한 수동 항목
# ---------------------------------------------------------------------------
def load_manual(path, category_rules=None) -> list[dict]:
    import json
    from pathlib import Path

    path = Path(path)
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        log.error("수동 항목 파일을 읽지 못했습니다(%s): %s", path, exc)
        return []

    raw_items = payload.get("items", payload if isinstance(payload, list) else [])
    items: list[dict] = []
    for idx, raw in enumerate(raw_items):
        title = (raw.get("title") or "").strip()
        url = (raw.get("url") or "").strip()
        deadline = (raw.get("deadline") or "").strip()
        if not title or not url or not deadline:
            log.warning("수동 항목 %d번째: title/url/deadline 이 모두 있어야 합니다. 건너뜁니다.", idx + 1)
            continue
        try:
            date.fromisoformat(deadline)
        except ValueError:
            log.warning("수동 항목 '%s': deadline 형식이 YYYY-MM-DD 가 아닙니다. 건너뜁니다.", title)
            continue
        items.append(
            make_item(
                id=raw.get("id") or f"manual-{idx + 1}",
                title=title,
                organization=raw.get("organization", ""),
                category=raw.get("category") or classify(title, [raw.get("tags", [])], category_rules or []),
                type=raw.get("type") or infer_type(title, raw.get("tags", [])),
                source="manual",
                source_label="직접 등록",
                url=url,
                deadline=deadline,
                start_date=raw.get("start_date"),
                region=raw.get("region", ""),
                prize=raw.get("prize", ""),
                tags=raw.get("tags", []) or [],
                audience=raw.get("audience", ""),
            )
        )
    return items
