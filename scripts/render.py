"""정적 페이지 렌더링.

수집한 아이템 목록과 config 를 받아 public/ 아래에 배포 가능한 파일을 만든다.
  index.html, style.css, app.js, data.json, feed.xml, sitemap.xml, robots.txt, ads.txt
"""

from __future__ import annotations

import json
import shutil
from datetime import date, datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup

KST_WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]


def _dday_meta(deadline: str, today: date) -> dict:
    due = date.fromisoformat(deadline)
    days = (due - today).days
    if days < 0:
        level, label = "past", "마감"
    elif days == 0:
        level, label = "hot", "D-DAY"
    elif days <= 3:
        level, label = "hot", f"D-{days}"
    elif days <= 7:
        level, label = "soon", f"D-{days}"
    elif days <= 14:
        level, label = "mid", f"D-{days}"
    else:
        level, label = "calm", f"D-{days}"
    return {
        "days": days,
        "level": level,
        "label": label,
        "date_label": f"{due.month}.{due.day:02d} ({KST_WEEKDAYS[due.weekday()]})",
        "iso": deadline,
    }


def enrich(items, today: date | None = None) -> list[dict]:
    today = today or date.today()
    enriched = []
    for item in items:
        entry = dict(item)
        entry["dday"] = _dday_meta(item["deadline"], today)
        entry["tags_text"] = " ".join(item.get("tags") or [])
        entry["search_blob"] = " ".join(
            [item.get("title", ""), item.get("organization", ""), " ".join(item.get("tags") or [])]
        ).lower()
        enriched.append(entry)
    enriched.sort(key=lambda i: (i["deadline"], i["title"]))
    return enriched


def _feed_xml(items, site, generated_at: datetime) -> str:
    base = (site.get("base_url") or "").rstrip("/")
    now_rfc = generated_at.strftime("%a, %d %b %Y %H:%M:%S +0900")
    entries = []
    for item in items[:50]:
        due = date.fromisoformat(item["deadline"])
        desc = " · ".join(
            part for part in [item.get("organization", ""), f"마감 {due.isoformat()}"] if part
        )
        entries.append(
            "    <item>\n"
            f"      <title>{_xml(item['title'])}</title>\n"
            f"      <link>{_xml(item['url'])}</link>\n"
            f"      <guid isPermaLink=\"false\">{_xml(item['id'])}</guid>\n"
            f"      <category>{_xml(item.get('category', ''))}</category>\n"
            f"      <description>{_xml(desc)}</description>\n"
            "    </item>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0">\n'
        "  <channel>\n"
        f"    <title>{_xml(site.get('name', ''))}</title>\n"
        f"    <link>{_xml(base)}/</link>\n"
        f"    <description>{_xml(site.get('description', ''))}</description>\n"
        "    <language>ko</language>\n"
        f"    <lastBuildDate>{now_rfc}</lastBuildDate>\n"
        + "\n".join(entries)
        + "\n  </channel>\n</rss>\n"
    )


def _xml(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def _adsense_html(config: dict, slot_key: str) -> str:
    ads = config.get("ads", {}) or {}
    ad = ads.get("adsense", {}) or {}
    if ads.get("mode") != "live" or not ad.get("client"):
        return ""
    slot = ad.get(slot_key) or ""
    if not slot:
        return ""
    return (
        f'<ins class="adsbygoogle" style="display:block" '
        f'data-ad-client="{_xml(ad["client"])}" data-ad-slot="{_xml(slot)}" '
        'data-ad-format="auto" data-full-width-responsive="true"></ins>'
    )


def build(items, config, out_dir, template_dir, static_dir, stats=None, today: date | None = None):
    out_dir = Path(out_dir)
    template_dir = Path(template_dir)
    static_dir = Path(static_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    today = today or date.today()
    generated_at = datetime.now().astimezone()
    items = enrich(items, today=today)
    site = config.get("site", {})
    categories = [c["name"] for c in config.get("categories", [])]
    present_categories = [c for c in categories if any(i["category"] == c for i in items)]
    category_counts = {
        c: sum(1 for i in items if i["category"] == c) for c in present_categories
    }
    type_counts = {}
    for item in items:
        type_counts[item["type"]] = type_counts.get(item["type"], 0) + 1

    source_counts = {}
    for item in items:
        source_counts[item["source_label"]] = source_counts.get(item["source_label"], 0) + 1

    soon_count = sum(1 for i in items if 0 <= i["dday"]["days"] <= 7)
    base = (site.get("base_url") or "").rstrip("/")

    schema = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": site.get("name", ""),
        "description": site.get("description", ""),
        "numberOfItems": len(items),
        "itemListElement": [
            {
                "@type": "ListItem",
                "position": idx + 1,
                "name": item["title"],
                "url": item["url"],
            }
            for idx, item in enumerate(items[:20])
        ],
    }

    env = Environment(
        loader=FileSystemLoader(str(template_dir)),
        autoescape=select_autoescape(["html", "xml"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    template = env.get_template("index.html.j2")

    html = template.render(
        site=site,
        items=items,
        categories=present_categories,
        category_counts=category_counts,
        type_counts=type_counts,
        source_counts=source_counts,
        total=len(items),
        soon_count=soon_count,
        generated_at=generated_at.strftime("%Y.%m.%d %H:%M"),
        generated_iso=generated_at.isoformat(timespec="seconds"),
        ads=config.get("ads", {}),
        adsense=(config.get("ads", {}).get("adsense") or {}),
        coupang=(config.get("ads", {}).get("coupang") or {}),
        ad_top=Markup(_adsense_html(config, "slot_top")),
        ad_mid=Markup(_adsense_html(config, "slot_mid")),
        ad_bottom=Markup(_adsense_html(config, "slot_bottom")),
        disclosure=config.get("disclosure", {}),
        stats=stats or {},
        schema_json=Markup(json.dumps(schema, ensure_ascii=False)),
        base_url=base,
        year=generated_at.year,
    )
    (out_dir / "index.html").write_text(html, encoding="utf-8")

    for asset in ("style.css", "app.js"):
        src = static_dir / asset
        if src.exists():
            shutil.copyfile(src, out_dir / asset)

    (out_dir / "data.json").write_text(
        json.dumps(
            {
                "generated_at": generated_at.isoformat(timespec="seconds"),
                "site": site,
                "count": len(items),
                "items": [
                    {k: v for k, v in item.items() if k not in ("search_blob",)}
                    for item in items
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    (out_dir / "feed.xml").write_text(_feed_xml(items, site, generated_at), encoding="utf-8")

    urls = [f"{base}/"] if base else ["/"]
    sitemap = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(
            f"  <url><loc>{_xml(u)}</loc><lastmod>{today.isoformat()}</lastmod></url>" for u in urls
        )
        + "\n</urlset>\n"
    )
    (out_dir / "sitemap.xml").write_text(sitemap, encoding="utf-8")

    robots = "User-agent: *\nAllow: /\n"
    if base:
        robots += f"Sitemap: {base}/sitemap.xml\n"
    (out_dir / "robots.txt").write_text(robots, encoding="utf-8")

    ad_client = (config.get("ads", {}).get("adsense") or {}).get("client", "")
    if config.get("ads", {}).get("mode") == "live" and ad_client.startswith("ca-pub-"):
        pub = ad_client.replace("ca-", "")
        (out_dir / "ads.txt").write_text(
            f"google.com, {pub}, DIRECT, f08c47fec0942fa0\n", encoding="utf-8"
        )
    else:
        stale = out_dir / "ads.txt"
        if stale.exists():
            stale.unlink()

    (out_dir / ".nojekyll").write_text("", encoding="utf-8")

    return {
        "index": out_dir / "index.html",
        "count": len(items),
        "soon": soon_count,
    }
