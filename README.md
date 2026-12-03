# 안세영 × 요넥스 한정판 신상품·재입고 자동 추적 및 알림 시스템

컴퓨터를 꺼놔도 GitHub Actions가 **6시간마다** 요넥스 코리아 공식몰과 배드민턴 전문몰·네이버 블로그(배드민턴 매니아)·뉴스 피드를 감시해, **안세영 한정판 신상품 출시 또는 품절 → 재입고**가 포착되면 Telegram 봇으로 구매 바로가기 링크를 보내고 무료 정적 웹 대시보드(`docs/`)에 기록합니다.

## 우선순위별 수집 구조 (최근 30일 기준)
1. **1순위 (+30점)** — 요넥스 공식 인스타그램 (`apify/instagram-scraper` 공식 REST API 경유): 감시 계정·해시태그는 [instagram_targets.json](backend/config/instagram_targets.json)에서 관리, `APIFY_API_TOKEN` 설정 시 실수집(최대 10건·댓글 제외·60초 타임아웃), 미설정 시 테스트 샘플 JSON으로 파이프라인 검증
2. **2순위 (+20점)** — 요넥스 코리아 공식몰 (`yonexmall.com`): 검색 + 포착된 한정판 상품 상세 페이지 재고(`var runout`) 직접 확인
3. **3순위 (+20점, 2순위와 동일 가중치)** — 배드민턴매니아 공식몰 (`badmintonmania.co.kr`) + 네이버 블로그(`배드민턴 매니아` 검색) + Google 뉴스 RSS (`when:30d`)
4. **4순위 (+10점, 선택 백업)** — 네이버 쇼핑 API (`NAVER_CLIENT_ID/SECRET` 설정 시 자동 활성)

## 타겟 필터링 (Player Edition 3그룹 AND)
- ① 선수/에디션명 (`안세영`, `ASY`, `An Se Young`) **AND** ② 시리즈 (`아스트록스`, `ASTROX`) **AND** ③ 모델번호 (`77`)를 **모두 포함**한 최근 30일 이내 자료만 통과합니다.
- 선수명이 없는 일반 한정판(`ONLINE EXCLUSIVE` 등)은 자동 제외됩니다.

## 로컬 실행

```bash
cd asy-yonex-tracker
./run.sh --no-notify                # Mac(uv Python 자동 탐지): 단위 테스트 + 샘플 수집
# 또는 python3 환경에서 직접 실행:
python3 -m unittest discover -s backend/tests -t backend
python3 backend/scripts/run_monitor.py --no-notify
python3 -m http.server 8001 -d docs                  # http://localhost:8001
```

## GitHub 무료 배포 (Actions 6시간 크론 + GitHub Pages)
1. `asy-yonex-tracker/` 폴더를 새 GitHub 저장소로 push
2. **Settings → Pages**: Branch `main` / Folder `/docs`
3. **Settings → Actions → General → Workflow permissions**: `Read and write permissions`
4. **Settings → Secrets and variables → Actions**에 아래 키 추가:
   - `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` (텔레그램 `@BotFather`에서 무료 발급)
   - `APIFY_API_TOKEN` — 1순위 인스타그램(`apify/instagram-scraper` REST API) 실수집 활성화
   - (선택) `NAVER_CLIENT_ID`, `NAVER_CLIENT_SECRET` — 네이버 블로그·쇼핑 공식 API 활성화
5. **Actions** 탭에서 `An Se-young Yonex Limited Monitor` → `Run workflow` 수동 1회 실행 후 6시간마다 자동 동작
