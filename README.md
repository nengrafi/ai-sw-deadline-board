# AI·SW 마감보드 — 데이터 큐레이션 자동화 스타터

매일 아침 자동으로 AI·소프트웨어 공모전·해커톤 공고를 모아 **마감 임박순 정적 웹페이지**로 만들어 주는 스타터입니다.
서버도, 데이터베이스도, 유료 호스팅도 쓰지 않습니다. **GitHub Actions(무료 실행) + GitHub Pages(무료 배포)** 만으로 돌아갑니다.

```
공모전·해커톤 사이트  ──▶  Python 수집·정리  ──▶  정적 HTML 생성  ──▶  GitHub Pages 배포
     (매일 1회)            (마감일 계산·분류)        (검색·필터·광고 슬롯)      (내 주소로 공개)
```

- 수집 소스: **Devpost**(해외 해커톤 공식 JSON API), **콘테스트코리아**(국내 AI·IT 공모전 검색 결과)
- 생성물: 마감 임박순 카드 목록, 카테고리 필터, 실시간 검색, 애드센스 슬롯 3개, 쿠팡파트너스 배너 슬롯, RSS, 사이트맵, `data.json`
- 검증 상태: `pytest` 30개 통과, 실시간 수집 64건 → 필터·중복 제거 후 33건 게시(2026-12-13 기준)

> ✅ **이 저장소는 실제로 배포되어 매일 돌아가고 있습니다.**
> 라이브 페이지: <https://nengrafi.github.io/ai-sw-deadline-board/>
> 매일 **07:00 KST** 에 GitHub Actions 가 자동으로 수집·빌드해 GitHub Pages 로 배포합니다.
> 아래 8절은 같은 구조를 다른 저장소에 새로 만들 때의 절차입니다.

---

## 1. 폴더 구조

```
auto-curation-starter/
├─ config/site.json              # 사이트 이름·필터·카테고리·광고 설정 (여기만 고치면 대부분 해결)
├─ scripts/
│  ├─ fetch_and_build.py         # 실행 진입점 (수집→정리→생성)
│  ├─ sources.py                 # 소스 어댑터 (Devpost / 콘테스트코리아 / 수동 등록)
│  └─ render.py                  # HTML·RSS·사이트맵 생성
├─ templates/index.html.j2       # 페이지 템플릿
├─ static/style.css, app.js      # 디자인·검색/필터 스크립트 (빌드 도구 없음)
├─ data/
│  ├─ manual_items.json          # 자동 수집이 놓친 공고를 직접 추가
│  └─ cache/                     # 마지막 성공 수집본 (실패 시 대체용)
├─ tests/
│  ├─ fixtures/                  # 실제 응답을 저장한 테스트용 원본
│  └─ test_pipeline.py
├─ public/                       # 생성 결과물 (이 폴더가 배포됨)
├─ Makefile
└─ .github/workflows/daily_update.yml
```

---

## 2. 5분 만에 로컬에서 돌려보기

```bash
cd auto-curation-starter

# 1) 의존성 설치 (requests, beautifulsoup4, jinja2, pytest)
make install          # = pip install -r requirements-dev.txt

# 2) 테스트 (네트워크 없이 동작)
make test             # 30 passed

# 3) 실제 사이트에서 수집해서 페이지 만들기
make build

# 4) 미리보기
make serve            # http://localhost:8000
```

네트워크가 없거나 사이트가 막혀 있을 때는 저장된 실제 응답으로 페이지를 만들어 볼 수 있습니다.

```bash
make offline          # tests/fixtures/ 로 public/ 생성 (수집 없음)
```

빌드 로그는 아래처럼 소스별 상태를 보여 줍니다.

```
■ AI·SW 마감보드 — 2026-12-09 03:18 KST
  devpost        ok        27건
  contestkorea   ok        36건
  manual         ok         0건
  ── 최종 33건 (7일 내 마감 11건)
  → /…/auto-curation-starter/public/index.html
```

---

## 3. 페이지에 들어 있는 기능

| 기능 | 설명 |
|---|---|
| 마감 임박순 정렬 | 남은 일수 기준. `D-DAY`, `D-3`(빨강) ~ `D-14`(노랑) 색상 구분 |
| 카테고리 필터 | AI·ML / 데이터 / 보안 / 개발·앱 / 게임 / 창업·아이디어 / 기타 (건수 표시) |
| 검색 | 제목·주최·태그 실시간 검색 (`/` 키로 검색창 포커스) |
| 유형 필터·정렬 | 해커톤 / 공모전 / 경진대회, 마감임박·여유순·이름순 |
| 다크 모드 | 시스템 설정 자동 + 우측 상단 토글(브라우저에 기억) |
| 광고 슬롯 | 상단·본문 중간·하단 애드센스 자리, 쿠팡파트너스 배너 자리 |
| 자동 제외 | 마감 지난 공고, 관심 키워드와 무관한 공고, `max_days_ahead` 초과 공고 |
| 부가 산출물 | `feed.xml`(RSS), `sitemap.xml`, `robots.txt`, `data.json`(재사용용), `ads.txt`(애드센스 연동 시) |
| 실패 대비 | 수집이 깨지면 `data/cache/` 의 마지막 성공본으로 페이지 생성 |

`data.json` 은 같은 데이터를 앱·미니앱·봇에서 다시 쓰고 싶을 때 그대로 불러 쓸 수 있는 형태입니다.

---

## 4. 수집 소스

| 소스 | 대상 | 방식 | 설정 키 |
|---|---|---|---|
| **Devpost** | 해외 해커톤(대부분 온라인, AI 주제 다수) | 공식 JSON API `devpost.com/api/hackathons?status=open` | `sources.devpost.pages` |
| **콘테스트코리아** | 국내 AI·IT 공모전·해커톤 | '학문•과학•IT' 분류에서 키워드 검색 결과 HTML 파싱 | `sources.contestkorea.queries` |
| **직접 등록** | 어디에도 안 잡히는 공고 | `data/manual_items.json` | — |

검색 키워드는 기본값 `["AI", "인공지능", "해커톤", "데이터"]` 입니다. `"보안"`, `"소프트웨어"`, `"앱"` 등을 추가하면 범위가 넓어집니다(요청 수가 늘어나므로 1일 1회·페이지 1~2 정도를 권장).

> **인턴 공고는 기본 소스에 없습니다.** 링커리어·원티드 등은 공개 API가 없거나 봇 접근을 차단해서, 안정적으로 자동 수집할 수 있는 경로를 확인하지 못했습니다. 인턴을 넣으려면 ① `data/manual_items.json` 에 직접 추가하거나 ② 아래 7절 방식으로 접근이 허용된 소스를 하나 더 붙이면 됩니다.

---

## 5. 설정 바꾸기 — `config/site.json`

| 키 | 의미 | 기본값 |
|---|---|---|
| `site.name` / `tagline` / `description` | 페이지 제목·소개 (검색 결과에도 노출) | AI·SW 마감보드 |
| `site.base_url` | 배포 주소. **배포 후 반드시 본인 주소로 변경** (canonical·sitemap·RSS에 사용) | `https://YOUR-GITHUB-ID.github.io/auto-curation-starter/` |
| `site.contact_email` / `github_url` | 푸터에 표시(비우면 숨김) | 빈 값 |
| `filters.max_days_ahead` | 며칠 뒤 마감까지 보여줄지 | 120 |
| `filters.grace_days` | 마감 지난 공고를 며칠 더 남길지 | 0 |
| `filters.include_keywords` | 이 중 하나라도 제목·태그·주최에 있어야 게시 | AI·SW 관련 40여 개 |
| `filters.exclude_keywords` | 이 단어가 있으면 제외 | 유치원, judges needed … |
| `categories` | 카테고리 이름과 분류 키워드(위에서부터 먼저 매칭) | 7개 |
| `sources.*` | 소스 on/off, 페이지 수, 검색어 | 위 표 참고 |
| `ads.mode` | `placeholder`(자리만 표시) / `live`(실제 광고) | placeholder |

카테고리를 바꾸려면 `categories` 배열의 `name`/`keywords`만 수정하면 됩니다. 페이지 칩과 필터가 자동으로 따라갑니다.

---

## 6. 공고 직접 추가하기 — `data/manual_items.json`

```json
{
  "items": [
    {
      "title": "2027 상반기 AI 서비스 기획 공모전",
      "organization": "주최기관명",
      "url": "https://공고-원문-주소",
      "deadline": "2027-01-31",
      "start_date": "2026-12-15",
      "category": "AI·ML",
      "type": "공모전",
      "audience": "대학생, 대학원생",
      "prize": "대상 500만원",
      "region": "온라인",
      "tags": ["AI", "서비스기획"]
    }
  ]
}
```

- 필수: `title`, `url`, `deadline`(YYYY-MM-DD). 셋 중 하나라도 없으면 건너뛰고 로그만 남깁니다.
- `category`/`type` 을 비우면 제목으로 자동 분류합니다.
- 수동 항목은 중복 제거에서 가장 우선합니다(같은 공고가 자동 수집에도 있으면 수동 항목이 채택됨).

---

## 7. 새 소스 추가하기

`scripts/sources.py` 에 함수 두 개만 추가하면 됩니다. (파싱 함수를 분리해 두면 테스트도 쉽습니다.)

```python
# 1) 원문을 받아 정규화된 아이템 리스트로 반환
def fetch_example(pages: int = 1, category_rules=None) -> list[dict]:
    session = _session()
    resp = http_get(session, "https://example.com/contests.json")
    return parse_example(resp.json(), category_rules=category_rules)

# 2) 파싱 (테스트에서 fixture 로 검증)
def parse_example(payload: dict, category_rules=None) -> list[dict]:
    items = []
    for row in payload.get("data", []):
        items.append(make_item(
            id=f"example-{row['id']}",
            title=row["name"],
            organization=row.get("host", ""),
            category=classify(row["name"], row.get("tags", []), category_rules or []),
            type=infer_type(row["name"]),
            source="example",
            source_label="예시사이트",
            url=row["link"],
            deadline=row["end_date"],     # YYYY-MM-DD 로 맞춰 주세요
        ))
    return items
```

그다음 `fetch_and_build.py` 의 `collect()` 에 블록을 하나 추가하고, `config/site.json` 의 `sources` 에 `"example": {"enabled": true}` 를 넣습니다.
새 사이트를 붙일 때는 **① robots.txt 허용 여부 ② 이용약관의 수집·재배포 조항 ③ 요청 간 지연(1초 이상)** 을 먼저 확인하세요.

---

## 8. GitHub에 올리고 무료로 배포하기

### 8-1. 저장소 만들기

```bash
cd auto-curation-starter
git init -b main
git add .
git commit -m "feat: AI·SW 마감보드 스타터"

# GitHub CLI 를 쓴다면 (계정 @nengrafi 기준 예시)
gh repo create ai-sw-deadline-board --public --source=. --remote=origin --push
```

CLI 가 없다면 GitHub 웹에서 빈 저장소를 만든 뒤:

```bash
git remote add origin https://github.com/<본인ID>/ai-sw-deadline-board.git
git push -u origin main
```

### 8-2. Pages 켜기

1. 저장소 → **Settings → Pages**
2. **Build and deployment → Source** 를 **GitHub Actions** 로 변경
3. 저장소 → **Actions** 탭 → `Daily curation build & deploy` → **Run workflow** 로 한 번 수동 실행
4. 1~2분 뒤 `https://<본인ID>.github.io/ai-sw-deadline-board/` 접속

### 8-3. 주소 반영

`config/site.json` 의 `site.base_url` 을 실제 주소로 바꾸고 커밋하면 canonical·sitemap·RSS 주소가 맞춰집니다.

```bash
git commit -am "chore: set base_url"
git push
```

### 8-4. 자동 실행 확인

- 스케줄: 매일 **07:00 KST**(`cron: "0 22 * * *"`). 바꾸려면 워크플로의 cron 을 수정합니다(UTC 기준).
- `push` 로도 한 번씩 다시 빌드되므로, 설정을 고치면 바로 반영됩니다.
- 저장소를 오래 방치하면 GitHub 이 스케줄 워크플로를 잠시 멈출 수 있습니다. Actions 탭에서 **Enable workflow** 로 다시 켜면 됩니다.

> `public/` 는 저장소에 커밋하지 않고, Actions 가 만든 결과물을 그대로 배포합니다. 저장소가 지저분해지지 않는 방식입니다.
> 만약 "Deploy from a branch" 방식으로 바꾸고 싶다면 폴더 이름을 `docs/` 로 바꾸고 Pages 설정에서 `main /docs` 를 선택하세요(GitHub Pages 는 루트 또는 `/docs` 만 지원).

---

## 9. 애드센스 붙이기

1. **사이트를 먼저 공개**합니다(8절). 심사는 공개된 URL 로만 진행됩니다.
2. [Google AdSense](https://www.google.com/adsense/) 가입 → 사이트 추가 → 소유 확인(ads.txt 또는 meta 태그).
3. `config/site.json` 수정:

```json
"ads": {
  "mode": "live",
  "adsense": {
    "client": "ca-pub-0000000000000000",
    "slot_top": "1234567890",
    "slot_mid": "1234567890",
    "slot_bottom": "1234567890"
  }
}
```

4. 빌드하면 `<head>` 에 광고 스크립트가, 본문 세 곳에 `<ins class="adsbygoogle">` 가 들어가고 `public/ads.txt` 가 자동 생성됩니다.
5. 슬롯 ID 를 비워 두면 그 자리는 자리표시자로 남습니다(원하는 위치만 켜도 됨).

**승인 현실 체크**: 자동 수집만으로 채운 페이지는 "독창적 콘텐츠 부족"으로 거절되기 쉽습니다. 승인 확률을 올리려면 ① 공고를 주제별로 묶은 짧은 해설 글 ② 내가 직접 쓴 선별 기준·후기 ③ 소개/문의 페이지를 함께 두는 편이 좋습니다. 승인까지 보통 수일~수주, 트래픽이 거의 없으면 수익은 사실상 0원입니다.

---

## 10. 쿠팡파트너스 붙이기

1. [쿠팡파트너스](https://partners.coupang.com/) 가입·승인 후 **배너/링크**를 발급받습니다.
2. 방법 A — 발급된 배너 HTML 을 그대로 붙이기:

```json
"ads": { "coupang": { "banner_html": "<발급받은 배너 script/iframe 코드>" } }
```

3. 방법 B — 링크 카드로 표시:

```json
"ads": { "coupang": {
  "link_url": "https://link.coupang.com/a/XXXXXX",
  "link_title": "AI 공부에 쓰는 장비 모음",
  "link_description": "노트북·모니터·도서 할인 특가"
} }
```

- 발급 링크에는 자동으로 `rel="sponsored noopener"` 가 붙습니다.
- 쿠팡파트너스는 **대가성 문구 표시가 의무**입니다. 기본 문구(`disclosure.affiliate`)가 푸터에 들어가 있으니 지우지 마세요.
- 광고와 콘텐츠가 구분되도록 배너에는 "제휴" 라벨이 표시됩니다.

---

## 11. 수익화 현실 체크

- **초기 트래픽 0** 입니다. 검색 유입이 붙기까지 보통 수개월, 그 전 수익은 0~몇백 원 수준으로 보는 게 현실적입니다.
- 이 파이프라인의 진짜 자산은 **매일 갱신되는 공고 데이터**입니다. 같은 데이터를 텔레그램 알림, 뉴스레터, 미니앱으로 재활용하면 방문자를 다시 부를 이유가 생깁니다.
- 애드센스는 승인 자체가 1차 관문, 쿠팡파트너스는 구매 전환이 있어야 수익이 납니다. 둘 다 "사이트가 쓸모 있어야" 성립합니다.
- 수집만 해서 붙여 놓은 페이지는 구글 검색에서 "가치 없는 콘텐츠"로 평가될 수 있습니다. **내가 직접 고른 이유·요약·큐레이션 기준**을 조금씩 얹는 것이 오래 가는 방법입니다.

---

## 12. 주제 바꾸기 (웹툰 / IT 특가 등)

이 스타터는 "마감이 있는 것"을 모으는 구조라 주제 교체가 쉽습니다.

| 하고 싶은 것 | 바꿀 것 |
|---|---|
| 웹툰 신작·랭킹 큐레이션 | `sources` 에 웹툰 플랫폼 소스 추가, `categories` 를 장르로, `filters` 를 마감 대신 랭킹 기준으로 |
| IT·전자기기 특가 | 가격 비교/쇼핑 API 소스 추가, 카드를 "가격·할인율" 중심으로 수정 (`deadline` → `sale_end`) |
| 보안 공모전만 | `sources.contestkorea.queries` 를 `["보안", "정보보호", "CTF"]` 로, `include_keywords` 축소 |

바꿀 때 손대는 곳은 `config/site.json` → `scripts/sources.py` → `templates/index.html.j2` 순서입니다. 렌더링·배포·광고 슬롯은 그대로 재사용됩니다.

---

## 13. 운영 & 문제 해결

| 증상 | 원인 / 해결 |
|---|---|
| Actions 가 빨간색 | Actions 로그의 마지막 20줄 확인. 대개 일시적 네트워크 오류 → **Re-run jobs** |
| 소스 하나가 계속 실패 | 해당 사이트가 HTML 구조를 바꿨을 수 있습니다. `scripts/sources.py` 의 `div.list_style_2 li`, `span.txt`, `div.date-detail span.step-1` 셀렉터를 실제 페이지와 대조해 수정 |
| 페이지가 비어 있음 | `filters.include_keywords` 가 너무 좁거나 `max_days_ahead` 가 작을 수 있습니다. `python scripts/fetch_and_build.py --dry-run` 으로 수집 결과를 먼저 확인 |
| 마감일이 이상함 | 연도 추론 로직(`parse_contestkorea_period`)은 오늘 날짜 기준 ±60일/300일 규칙을 씁니다. 연말·연초 공고가 어긋나면 테스트 fixture 를 추가해 규칙을 보정하세요 |
| 예전 데이터가 계속 보임 | `data/cache/*.json` 은 실패 시에만 쓰입니다. 강제로 비우려면 `rm -f data/cache/*.json` |
| 광고가 안 보임 | `ads.mode` 가 `live` 인지, `client`·`slot` 이 채워졌는지, 애드센스 승인 상태인지 확인(승인 전에는 코드가 있어도 빈 영역) |
| 스케줄이 멈춤 | 저장소 Actions 탭 → **Enable workflow** (장기 미사용 시 GitHub 이 자동 중지) |

**수집 예절**: 하루 1회, 요청 사이 1.2~1.5초 지연, 식별 가능한 User-Agent 를 쓰도록 만들어 두었습니다. 페이지 수를 늘릴 때는 상대 서버 부담을 고려하세요.

---

## 14. 저작권·약관·면책

- 이 보드는 **공고 제목·주최·마감일만 인용**하고 원문 링크를 표시합니다. 공고 본문을 복제하지 않습니다.
- 각 사이트의 `robots.txt` 와 이용약관을 확인하고, 재배포·상업적 이용이 제한된 사이트는 소스에서 빼세요.
- 마감일·자격 요건은 원문 공고가 기준입니다. 페이지에도 그렇게 안내하고 있지만, 사용자가 지원 직전 원문을 확인하는 흐름을 유지하세요.
- 광고·제휴 수익이 발생하면 대가성 문구를 반드시 유지해야 합니다(푸터 기본 포함).
- 이 코드는 있는 그대로 제공되는 예시이며, 특정 사이트 수집의 적법성을 보증하지 않습니다.

---

## 15. 다음 단계 아이디어

1. **텔레그램/디스코드 알림**: `data.json` 을 읽어 "D-3 이하 신규 공고"만 골라 보내면 구독형 채널이 됩니다.
2. **태그별 상세 페이지**: 카테고리마다 정적 페이지를 따로 생성(`/ai/`, `/security/`)하면 검색 유입이 늘어납니다.
3. **주간 뉴스레터**: 금요일 빌드에서 "다음 주 마감 Top 10"을 뽑아 메일로.
4. **미니앱 연동**: 같은 `data.json` 을 앱 화면에서 읽어 체크리스트로 쓰기(지원 완료 표시).
5. **품질 점수**: 마감 임박·상금 규모·주최 인지도로 정렬 가중치를 주면 "볼 만한 순"이 됩니다.

---

## 라이선스

개인·상업 프로젝트에 자유롭게 사용하세요. 외부에 공개할 때는 원하는 라이선스(MIT 등) 파일을 추가하면 됩니다.
