#!/usr/bin/env python3
"""수집 → 정리 → 정적 페이지 생성까지 한 번에 실행하는 진입점.

사용 예
-------
    python scripts/fetch_and_build.py                 # 실제 사이트에서 수집 후 public/ 생성
    python scripts/fetch_and_build.py --offline       # 네트워크 없이 fixtures 로 빌드 (테스트용)
    python scripts/fetch_and_build.py --out docs      # 출력 폴더 변경
    python scripts/fetch_and_build.py --strict        # 소스 하나라도 실패하면 종료코드 1

네트워크가 막혔거나 파싱이 깨져도 마지막 성공 캐시(data/cache/*.json)로 페이지를
만들기 때문에, 매일 도는 자동화에서 사이트가 통째로 비는 일을 줄인다.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import render  # noqa: E402
import sources  # noqa: E402

log = logging.getLogger("build")

DEFAULT_CONFIG = ROOT / "config" / "site.json"
DEFAULT_CACHE = ROOT / "data" / "cache"
DEFAULT_OUT = ROOT / "public"
DEFAULT_FIXTURES = ROOT / "tests" / "fixtures"
TEMPLATE_DIR = ROOT / "templates"
STATIC_DIR = ROOT / "static"
MANUAL_ITEMS = ROOT / "data" / "manual_items.json"


# ---------------------------------------------------------------------------
# 캐시
# ---------------------------------------------------------------------------
def cache_path(cache_dir: Path, source: str) -> Path:
    return cache_dir / f"{source}.json"


def save_cache(cache_dir: Path, source: str, items: list[dict]) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "fetched_at": sources.now_kst().isoformat(timespec="seconds"),
        "items": items,
    }
    cache_path(cache_dir, source).write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )


def load_cache(cache_dir: Path, source: str) -> tuple[list[dict], str]:
    path = cache_path(cache_dir, source)
    if not path.exists():
        return [], ""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload.get("items", []), payload.get("fetched_at", "")
    except (json.JSONDecodeError, OSError) as exc:
        log.warning("캐시를 읽지 못했습니다 %s: %s", path, exc)
        return [], ""


# ---------------------------------------------------------------------------
# 수집
# ---------------------------------------------------------------------------
def collect(config: dict, args, stats: dict) -> list[dict]:
    rules = config.get("categories", [])
    filters = config.get("filters", {})
    source_conf = config.get("sources", {})
    all_items: list[dict] = []
    cache_dir = Path(args.cache_dir)

    def record(name: str, status: str, count: int, error: str = "", fetched_at: str = ""):
        stats["sources"][name] = {
            "status": status,
            "count": count,
            "error": error,
            "fetched_at": fetched_at or sources.now_kst().isoformat(timespec="seconds"),
        }
        if status == "failed":
            stats["failed_sources"].append(name)

    def run_source(name: str, live_fetch, fixtures_parse):
        """라이브 수집 → 실패하면 캐시 → 그래도 없으면 실패 기록."""
        if args.offline:
            try:
                items = fixtures_parse()
                record(name, "fixture", len(items))
                log.info("[%s] fixture %d건", name, len(items))
                return items
            except Exception as exc:  # noqa: BLE001
                log.error("[%s] fixture 파싱 실패: %s", name, exc)
                record(name, "failed", 0, str(exc))
                return []

        try:
            items = live_fetch()
            save_cache(cache_dir, name, items)
            record(name, "ok", len(items))
            log.info("[%s] 수집 %d건", name, len(items))
            return items
        except Exception as exc:  # noqa: BLE001 - 소스 실패는 전체를 죽이지 않는다
            log.warning("[%s] 수집 실패: %s", name, exc)
            if args.no_cache:
                record(name, "failed", 0, str(exc))
                return []
            cached, fetched_at = load_cache(cache_dir, name)
            if cached:
                log.warning("[%s] 마지막 캐시(%s) %d건으로 대체합니다.", name, fetched_at, len(cached))
                record(name, "cached", len(cached), str(exc), fetched_at)
                return cached
            record(name, "failed", 0, str(exc))
            return []

    # 1) Devpost
    dev_conf = source_conf.get("devpost", {})
    if dev_conf.get("enabled", False):
        pages = args.devpost_pages or dev_conf.get("pages", 3)

        def fixture_devpost():
            payload = json.loads((Path(args.fixtures) / "devpost_hackathons.json").read_text(encoding="utf-8"))
            if "hackathons" not in payload and isinstance(payload, list):
                payload = {"hackathons": payload}
            return sources.parse_devpost(payload, category_rules=rules)

        all_items += run_source(
            "devpost",
            lambda: sources.fetch_devpost(pages=pages, category_rules=rules),
            fixture_devpost,
        )

    # 2) 콘테스트코리아
    ck_conf = source_conf.get("contestkorea", {})
    if ck_conf.get("enabled", False):
        queries = ck_conf.get("queries", ["AI"])
        pages = ck_conf.get("pages", 1)

        def fixture_ck(queries=queries):
            html = (Path(args.fixtures) / "contestkorea_list.html").read_text(encoding="utf-8")
            return sources.parse_contestkorea(html, category_rules=rules)

        all_items += run_source(
            "contestkorea",
            lambda: sources.fetch_contestkorea(queries=queries, pages=pages, category_rules=rules),
            fixture_ck,
        )

    # 3) 직접 등록한 항목
    manual = sources.load_manual(MANUAL_ITEMS, category_rules=rules)
    record("manual", "ok", len(manual))
    all_items += manual

    return all_items


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="AI·SW 공모전 마감보드 생성기")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="설정 파일 경로")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="출력 폴더 (기본: public)")
    parser.add_argument("--cache-dir", default=str(DEFAULT_CACHE), help="수집 캐시 폴더")
    parser.add_argument("--fixtures", default=str(DEFAULT_FIXTURES), help="오프라인 fixture 폴더")
    parser.add_argument("--offline", action="store_true", help="네트워크 없이 fixture 로 빌드")
    parser.add_argument("--no-cache", action="store_true", help="캐시 대체 사용 안 함")
    parser.add_argument("--devpost-pages", type=int, default=0, help="Devpost 수집 페이지 수 강제 지정")
    parser.add_argument("--strict", action="store_true", help="소스 실패 시 종료코드 1")
    parser.add_argument("--dry-run", action="store_true", help="수집만 하고 파일은 만들지 않음")
    parser.add_argument("-v", "--verbose", action="store_true", help="상세 로그")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(message)s",
    )

    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    stats = {"sources": {}, "failed_sources": []}
    today = sources.today_kst()

    items = collect(config, args, stats)

    filtered = [item for item in items if sources.passes_filter(item, config.get("filters", {}), today)]
    merged = sources.dedupe(filtered)
    merged = render.enrich(merged, today=today)

    log.info("수집 %d건 → 필터 후 %d건 → 중복 제거 %d건", len(items), len(filtered), len(merged))

    if args.dry_run:
        for item in merged:
            print(f"  {item['deadline']}  {item['category']:<8} {item['title'][:60]}  [{item['source_label']}]")
        return 0

    result = render.build(
        merged,
        config,
        out_dir=args.out,
        template_dir=TEMPLATE_DIR,
        static_dir=STATIC_DIR,
        stats=stats,
        today=today,
    )

    # 요약 출력 (GitHub Actions 로그에서 바로 확인 가능)
    print()
    print(f"■ {config.get('site', {}).get('name', 'build')} — {sources.now_kst().strftime('%Y-%m-%d %H:%M KST')}")
    for name, info in stats["sources"].items():
        line = f"  {name:<14} {info['status']:<8} {info['count']:>3}건"
        if info["error"]:
            line += f"  ({info['error'][:70]})"
        print(line)
    print(f"  ── 최종 {result['count']}건 (7일 내 마감 {result['soon']}건)")
    print(f"  → {result['index']}")
    print()

    if stats["failed_sources"]:
        print(f"⚠ 수집 실패 소스: {', '.join(stats['failed_sources'])}")
        if args.strict:
            return 1
    if not merged:
        print("⚠ 게시할 항목이 하나도 없습니다. 설정의 filters/include_keywords 를 확인하세요.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
