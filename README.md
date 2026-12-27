# 에이텐츠 스터디 · 대본·기획본 스튜디오 (`reels-script-hub`)

> **“이미 터진 시장 데이터에서 출발해, 내 이야기와 검증된 3초 훅으로 15분 만에 완성하는 에이텐츠 수강생 공용 스튜디오”**
> 인스타 릴스·유튜브(쇼츠·영상) 링크 하나로 **대본 → 구조 해부 기획본 → 내 이야기로 갈아 끼운 초반 3초 훅 5안 → 어사이드 임시저장 지시문**까지 뽑아 주는 수강생 전용 웹 스튜디오.
> 에이텐츠(AI X Contents) 스터디 1기 · 배포 주소: **https://achiever2520.github.io/reels-script-hub/**

---

## 0. 지금 상태 (2026-12-22)

| 구성 | 상태 |
| --- | --- |
| 프론트 `index.html` (단일 파일, v2.0.0) | ✅ 완성 · GitHub Pages 배포 (`main` + `gh-pages`) |
| Supabase 셋업 `supabase_setup.sql` | ⏳ **SQL Editor에서 1회 실행 필요** (아직 미실행 → 실행 전엔 로그인·체험 모두 **데모·수동 모드**로 동작) |
| Edge Function `extract-script` (v1.2.0) | ⏳ **배포·비밀값 설정 필요** (미배포 → 지금은 링크 자동 추출 대신 ‘직접 대본 붙여넣기 / 샘플 데모’만 동작) |
| 카카오 로그인(Supabase Auth) | ✅ 프로젝트에 `kakao` provider 활성 확인됨 · Redirect URL만 아래 체크 |
| 비밀 키 | ✅ 저장소 전체 0건 (프론트는 publishable key만, 나머지는 Edge Function `Deno.env.get(...)`) |
| 로컬 검증 | ✅ `verify.py` **225 / 225 PASS** (데스크톱 1280×800 · 모바일 390×844 · 실시간 모킹 · 첫 화면 가이드) · 라이브 포함 **232 / 232 PASS** · Edge Function `deno check` + 단위 테스트 19/19 |

> 지금 사이트를 열면 **로그인 게이트**(3컷 미리보기 + 카카오로 1초 시작 / 로그인 없이 체험 모드)가 뜨고, Edge Function이 배포되기 전까지 배지는 `데모·수동 모드`로 표시된다. 없는 결과를 지어내지 않고, 링크 추출을 누르면 “아직 자동 추출 서버가 연결되지 않았어요” 안내와 함께 **샘플 대본 / 직접 붙여넣기**를 제안한다.

---

## 1. 화면 구성

### 상단 탭
- **스튜디오** — 원스톱 4단계 레일 (기본 화면)
- **떡상 릴스 아카이브** — 수강생 공용 아카이브
- **보관함** — 내 기기 localStorage 기획본 (JSON 백업/가져오기, 검색·플랫폼 필터·삭제 확인 모달)
- **인스타 업로드 대시보드** 버튼 — 뮤즈 프롬프트 모달
- **관리자** 버튼 — 관리자(사은 님) 계정에만 노출

### 첫 화면 가이드 (왕초보 수강생용)
- **게이트 화면** — 헤드라인 `릴스 링크 하나만 넣으면, 대본과 기획본이 바로 나와요` + 3컷 미리보기(① 링크 붙여넣기 → ② 대본·후신씨 자동 해부 → ③ 내 이야기로 훅 5안 변주) + 하단 1줄 안내(`체험 모드로 먼저 둘러보거나, 카카오 로그인 → 초대코드(스터디 공지 확인)로 시작하세요.`). 데스크톱은 가로 3칸, 모바일은 세로 컴팩트 목록.
- **앱 첫 화면 「처음 오셨나요? 30초 사용법」 카드** — 4단계 레일과 1:1로 맞춘 카드 4장(① 내 이야기 / ② 키워드 검색 / ③ 링크 → 기획본 / ④ 임시저장, 클릭하면 해당 단계로 이동) · `▶ 바로 체험하기`(예시 이야기·키워드를 채우고 3단계 결과·훅 5안을 즉시 표시) · `접기` / `다시 안 보기` 토글(localStorage `rsh_guide_v1`: `open` | `folded` | `hidden`).
- **데모·체험 모드 배너** — `지금은 체험 모드라 샘플 데이터로 연습할 수 있어요. 상단 입력창에 예시 버튼을 눌러 바로 체험해 보세요!` (로그인 후 실시간 추출 모드에서는 숨김)
- **헤더 `? 가이드` 버튼** — 언제나 표시(모바일은 `?` 아이콘). 클릭하면 전체 단계별 사용법 모달: 시작하기(카카오 로그인·초대코드·체험 모드) · 4단계 · 하루 사용량 · 떡상 릴스 아카이브 · 보관함 · 인스타 업로드 대시보드(뮤즈) · `바로 체험하기` · (숨김/접힘 상태면) 가이드 카드 다시 보기/펼치기.
- **빈 화면·힌트** — 3단계 첫 결과 전 빈 화면 안내(`아직 뽑은 결과가 없어요` + `예시로 바로 체험하기`), 1단계·3단계 입력칸 아래 1줄 힌트.

### 원스톱 4단계 레일 (스튜디오)
| 단계 | 내용 |
| --- | --- |
| **1 · 주제 & 내 이야기** | 3줄 질문 가이드 ① 오늘 겪은 일·실수 1줄 ② 그때 든 진짜 속마음 1줄 ③ 독자에게 남기고 싶은 한 마디 1줄 · **분야별 작성 예시 칩**(자기계발/뷰티/운동/부업/공예·예술 → 클릭 시 예시 자동 입력 + 분야 선택) |
| **2 · 키워드 & 어사이드 검색 복붙** | 내 이야기 3줄에서 **검색 키워드 3~5개 추천 칩** · `어사이드에 바로 붙여넣을 인스타·유튜브 떡상 검색 프롬프트` 원클릭 복사 |
| **3 · 링크 입력 → 대본·구조 해부 + 초반 3초 훅 5안** | **콘텐츠 목적 토글 2종** · **분야 카테고리 태그 7종** · **조회수(선택 입력/자동 추출)** · 인스타 릴스·유튜브 링크 입력(또는 직접 대본 붙여넣기 / 샘플) → **A 원문 내레이션** · **B 구조 해부 기획본** · **C 내 이야기로 갈아 끼운 초반 3초 훅 5안 + 고정 본문 + 완성 대본** |
| **4 · 어사이드 임시저장 복붙** | 사용할 훅 선택 + 담을 채널(네이버 블로그 / 스레드 / 인스타 릴스) → **어사이드 임시저장 지시문** 원클릭 복사(발행은 사람이) |

**콘텐츠 목적 토글 2종**
- `조회수·성장형` — **훅(0~3초) / 문제·공감 / 핵심 전개·반전 / 저장·팔로우 CTA** (4칸)
- `구매 전환형 (후·신·씨)` — **후킹(0~3초) / 신뢰·증거 / 신청·댓글 CTA** (3칸)

**분야 카테고리 태그**: `자기계발` `뷰티` `운동` `부업·수익화` `공예·예술` `트렌드` `기타`

### 공용 떡상 릴스 아카이브 탭
- 수강생들이 찾고 추출한 릴스가 **분야별**로 계속 축적되는 아카이브 뷰 (`reels_archive_public` 뷰 · 로그인한 수강생 전체 열람)
- 분야 필터(`전체`/7종) · **`조회수 순` / `최신 순` 정렬** · 키워드 검색
- 카드의 **`이 훅으로 내 이야기 변주하기`** → 1·2단계에 입력해 둔 내 이야기·키워드를 그대로 두고 3단계로 연동해 초반 3초 훅 5안을 바로 생성 (내 이야기 3줄이 비어 있으면 1단계로 안내)
- 내 이야기(`my_story`) 같은 **개인 초안은 공용 아카이브에 노출되지 않는다** (아래 5장 RLS/뷰 참고)

### 인스타 업로드 대시보드 (뮤즈) 모달
- ① **뮤즈에게 입력할 완성 프롬프트** (날짜별·주간별 업로드 개수/조회수/요일·시간대 분포/상위 10개/주당 평균 추이 추적 대시보드 제작 지시문) + 원클릭 복사
- ② **뮤즈 대시보드 바로가기** — 관리자가 설정(⚙)에서 URL을 등록하면 바로가기 버튼이 열리고, 미설정 시 가짜 URL 대신 `관리자가 링크를 연결하면 여기서 바로 이동해요` 안내를 보여 준다.

### 운영 모드 (자동 판별)
- **실시간 추출 모드** — `GET .../functions/v1/extract-script?action=health` 가 살아 있고 + 카카오 로그인됨 → 초대코드 통과 후 실시간 추출
- **데모·수동 모드** — 서버 미연결(또는 체험 모드) → 링크 자동 추출은 정직하게 차단, **직접 대본 붙여넣기**는 로컬 규칙으로 4단 모두 동작(로컬 템플릿 훅 변주 포함)

---

## 2. 파일 구조

```
projects/reels-script-hub/
├── index.html                                    # 단일 HTML (CSS·JS 인라인, supabase-js CDN만 사용)
├── supabase_setup.sql                            # 테이블 3개 + 공용 아카이브 뷰 + RLS + 원자적 사용량 RPC
├── supabase/functions/extract-script/index.ts    # Deno Edge Function (v1.2.0)
├── verify.py                                     # Playwright 검증 (168 checks, 라이브 포함 175)
└── README.md
```

---

## 3. 배포 방법

### 3-1. GitHub Pages (프론트)

`https://github.com/achiever2520/reels-script-hub` 저장소(Public)에 `main`·`gh-pages` 두 브랜치로 같은 `index.html`이 올라가 있으면 바로 서비스된다.

```bash
git remote add origin https://github.com/achiever2520/reels-script-hub.git   # 없을 때만
git push -u origin main
git push -f origin main:gh-pages        # gh-pages 브랜치가 있으면 Pages 자동 활성화
```

- GitHub → Settings → Pages → Source: `gh-pages` / `/ (root)`
- 주소: **https://achiever2520.github.io/reels-script-hub/**
- 로컬 미리보기: `cd projects/reels-script-hub && python3 -m http.server 8770` → `http://localhost:8770/`

### 3-2. Supabase 셋업 (딱 한 번)

1. **SQL 실행** — Supabase Dashboard → SQL Editor → New query → `supabase_setup.sql` 전체 붙여넣기 → **Run**
   - `reels_scripts`, `reels_usage_daily`, `reels_admin_allowlist`, 뷰 `reels_archive_public`, RLS 정책, `reels_consume_usage` / `reels_refund_usage` RPC 생성
   - 기존 테이블(`hookpod_states`, `my_finance`, `memo_inbox` 등)은 건드리지 않음 (`CREATE TABLE IF NOT EXISTS`만)
2. **카카오 Redirect URL 등록 (필수 체크!)** — Supabase Dashboard → **Authentication → URL Configuration → Redirect URLs**에 아래 주소를 **추가**한다:

   - [ ] `https://achiever2520.github.io/reels-script-hub/`

   그리고 Authentication → Providers → **Kakao** 가 켜져 있는지 확인(이미 활성 상태 확인됨). Site URL이 다른 사이트라면 그대로 두고 Redirect URLs에 위 주소만 추가하면 된다.
   > 빠뜨리면 카카오 로그인 후 “redirect url이 허용되지 않음” 오류로 돌아온다.
3. **Edge Function 배포 (3줄)**

```bash
npx supabase login
npx supabase link --project-ref bdppkxapsetbbjjpqmah
npx supabase functions deploy extract-script --no-verify-jwt --project-ref bdppkxapsetbbjjpqmah
```

> `--no-verify-jwt`: 게이트웨이 JWT 검사는 끄고, **함수 안에서 직접** `Authorization: Bearer <카카오 로그인 JWT>`를 Supabase Auth(`/auth/v1/user`)로 검증한다(로그인 안 하면 401 `AUTH_REQUIRED`).

4. **비밀값(환경변수) 설정**

```bash
npx supabase secrets set \
  OPENAI_API_KEY=sk-... \
  APIFY_TOKEN=apify_api_... \
  AITENTS_INVITE_CODE=AITENTS1 \
  --project-ref bdppkxapsetbbjjpqmah
```

5. 배포 확인

```bash
curl -s "https://bdppkxapsetbbjjpqmah.supabase.co/functions/v1/extract-script?action=health" \
  -H "apikey: sb_publishable_LlQofBnccSfardEgnlTrPA_I3TK2415"
# → {"ok":true,"live":true,...,"capabilities":{"openai":true,"instagram":true,"youtube":true,"db":true},"model":"gpt-6-luna",...}
```

`capabilities`가 모두 `true`가 되면 사이트가 자동으로 **실시간 추출 모드**로 바뀐다(새로고침).

---

## 4. 환경변수 목록 (전부 `Deno.env.get` · 코드 하드코딩 0건)

| 변수 | 필수 | 기본값 | 설명 |
| --- | --- | --- | --- |
| `OPENAI_API_KEY` | ✅ | – | Whisper(음성 전사) + Chat Completions(구조 해부, 훅 5안) |
| `APIFY_TOKEN` | ✅ (인스타) | – | Apify Instagram Scraper 실행 (`run-sync-get-dataset-items`) |
| `AITENTS_INVITE_CODE` | ✅ | `AITENTS1` | 초대코드(서버 검증). 프론트 기본값과 같아야 함 — 프론트 설정(⚙)에서 변경 가능 |
| `OPENAI_MODEL` | – | `gpt-6-luna` | 구조 해부·훅 변주용 Chat 모델 (**`gpt-4o-mini`는 Deprecated** — 2026-12 기준 최신 저가 모델 `gpt-6-luna`, 입력 $0.10/1M · 출력 $0.50/1M) |
| `OPENAI_TRANSCRIBE_MODEL` | – | `whisper-1` | 음성 전사 모델 (verbose_json 미지원 모델이면 자동으로 json 재시도) |
| `APIFY_INSTAGRAM_ACTOR` | – | `apify/instagram-scraper` | 다른 릴스 스크래퍼로 바꿀 때 (`owner~actor` 형식) |
| `INSTAGRAM_DAILY_LIMIT` | – | `3` | **인스타 릴스 하루 한도** (1~5로 클램프 · 최대 5 안내) |
| `YOUTUBE_DAILY_LIMIT` | – | `5` | 유튜브 하루 한도 (1~20) |
| `MANUAL_DAILY_LIMIT` | – | `10` | 직접 붙여넣기 하루 한도 (1~50) |
| `SUPADATA_API_KEY` | – | – | 유튜브 공개 자막 추출 실패 시 대체 자막 API (선택) |
| `SUPABASE_URL` / `SUPABASE_SERVICE_ROLE_KEY` | 자동 | – | Supabase Edge Function 런타임이 자동 주입 (`SUPABASE_SECRET_KEYS`도 지원) |

### 비용 절감 로직 2가지 (Edge Function + SQL에 구현됨)
- **같은 URL 캐시** — `reels_scripts.source_url`(정규화 URL) + 같은 `content_type` 의 결과가 이미 있으면 **외부 API 호출·한도 차감 없이** 기존 결과 반환 (`cached: true`, 토스트 “캐시 · 오늘 한도 차감 없음”)
- **사용자별 일일 한도 (KST 자정 리셋)** — `reels_usage_daily(user_id, usage_date, platform, count)` 에 RPC `reels_consume_usage` 로 **원자적** 증가/차단(동시 요청에도 초과 없음). 인스타 릴스 기본 **하루 3건**(`INSTAGRAM_DAILY_LIMIT` 3~5 조정) · 유튜브 5건 · 직접 붙여넣기 10건. 날짜는 KST(`YYYY-MM-DD`) 기준이라 **매일 00:00(KST)** 에 자동 리셋. 저장 실패 시 `reels_refund_usage` 로 되돌림.
- 스튜디오 상단에 **오늘 사용량 게이지**(`인스타 릴스 오늘 1 / 3회 사용 · 내일 00:00(KST) 초기화`, 3칸 바) 표시. 한도 도달 시 경고색 + 추출 요청에 `429 DAILY_LIMIT` → 안내 모달.

---

## 5. 예상 비용 (50명 × 21일 × 하루 3개 = **3,150건** · 환율 1,400원 · 릴스 평균 1분 가정)

| 시나리오 (3,150건) | 예상 총액 | 1인당 3주 |
| --- | --- | --- |
| **전부 유튜브** (자막 무료 + AI 분석만) | **약 3,500원** ($2.5) | 약 70원 |
| **인스타 50% + 유튜브 50%** | **약 2.5~7만 원** | 약 500~1,400원 |
| **전부 인스타 (최악 · video-download 포함)** | **약 11~13.5만 원** ($80~96) | 약 2,200~2,700원 |

릴스 1건당 단가:
- LLM 구조 분석 + 훅 5안 (`gpt-6-luna` 급, 입력 $0.10 / 출력 $0.50 per 1M): 1건당 **약 0.5~1원** (3,150건 모두 돌려도 3,500원 수준)
- 음성 전사 (`whisper-1`, $0.006/분): 1분 릴스 = **약 8.4원** (3,150건 ≈ 2.6만 원)
- 인스타 영상 가져오기 (Apify `instagram-scraper`): 기본 메타 `$0.0026/건` + 실행비 `$0.001` ≈ 약 5원/건 · `video-download` 애드온 포함 시 `$0.015~0.02/건` ≈ 21~28원/건
- → 인스타 1건 최대 **약 30~38원**, 유튜브 1건 **약 1원**. 같은 링크 캐시·하루 3건 한도로 실제 총액은 위 표보다 낮게 나온다.
- *(참고: Apify 자체 `transcript` 애드온은 `$0.041~0.048/건`으로 Whisper 직접 호출보다 2배 이상 비싸서 쓰지 않는다.)*

---

## 6. DB 스키마 · RLS · 공용 아카이브

### `reels_scripts`
`id`, `user_id`, `user_email`, `user_name`, `platform`, `source_url`, `title`, `raw_script`, `breakdown` jsonb, `my_story`, `hooks` jsonb, **`category`**, **`content_type`** (`growth` | `conversion`), **`views_count`**, **`is_shared_archive`** (기본 `true` · 직접 붙여넣기는 `false`), `cached_from`, `created_at`

`breakdown` (콘텐츠 목적별):
- 성장형: `{ content_type:"growth", hook:{text,type,why}, problem:{text}, twist:{text}, cta:{text}, summary, keywords[] }`
- 전환형: `{ content_type:"conversion", hook:{…}, trust:{text}, cta:{text}, summary, keywords[] }`

### `reels_usage_daily`
`user_id`, `usage_date`(KST), `platform`(`instagram`|`youtube`|`manual`), `count`, `updated_at` — PK `(user_id, usage_date, platform)` · RPC `reels_consume_usage` / `reels_refund_usage` (service_role 전용)

### `reels_admin_allowlist`
`user_id`, `email`, `name`, `note`, `created_at` — 기본 관리자로 김사은 님의 확인된 카카오 계정(`42f37f5f-e4f2-4b91-9130-ba419aac4776` · `9764kim@naver.com`) 시드

### RLS 정책
| 테이블/뷰 | 정책 |
| --- | --- |
| `reels_scripts` | 본인 행만 `select/insert/update/delete`, 관리자(`reels_is_admin()`)는 전체 `select/delete` |
| **`reels_archive_public` (뷰)** | 로그인한 `authenticated` 전체가 `select` — `is_shared_archive = true` 행의 **메타·원문·breakdown·훅만** 노출. **`my_story`·`user_email` 등 개인 초안/개인정보는 뷰에 포함하지 않음**(본인/관리자만 base table에서 조회) |
| `reels_usage_daily` | 본인/관리자만 `select`, 쓰기는 `service_role`만 |
| `reels_admin_allowlist` | 정책 없음(anon/authenticated 권한 회수) → 관리자 함수(`security definer`)만 참조 |

> 행 단위 RLS만으로는 같은 행의 특정 컬럼(`my_story`)만 숨길 수 없어서, 공용 아카이브는 **컬럼을 뺀 뷰**(`reels_archive_public`, `security_barrier = true`)로 분리했다. 프론트는 아카이브 탭에서 이 뷰만 읽고, 보관함·개인 기획본은 base table(본인 RLS)에서 읽는다.

### 프론트의 Supabase REST 사용
- `POST /rest/v1/rpc/reels_is_admin` → 관리자 여부(헤더 `관리자` 버튼 노출 제어)
- `GET /rest/v1/reels_archive_public?...` → 공용 아카이브 (분야·조회수·정렬·검색은 클라이언트에서 200건 기준)
- `GET /rest/v1/reels_scripts?...` · `GET /rest/v1/reels_usage_daily?...` → 관리자 대시보드

---

## 7. 관리자 대시보드 (사은 님 전용)

- **진입 조건** — 프론트가 `reels_is_admin` RPC로 확인 → `true`일 때만 상단 `관리자` 버튼이 뜬다. DB 레벨에서도 RLS로 관리자만 전체 행 조회 가능.
- **기본 관리자** — `supabase_setup.sql` 이 확인된 카카오 계정을 시드:
  - `user_id 42f37f5f-e4f2-4b91-9130-ba419aac4776` · `9764kim@naver.com` · 이름 `김사은`
  - 다른 계정이면 설정(⚙) → **내 UID** 복사 후:
    ```sql
    insert into public.reels_admin_allowlist (user_id, name, note)
    values ('<내 UID>', '김사은', '추가 계정') on conflict do nothing;
    ```
- **화면 내용** — 기준일(KST) · **오늘 사용량 표**(사용자/이메일 · 인스타 x/3 · 유튜브 y/5 · 직접 z/10 · 합계) · **최근 추출 기록 표**(시각 · 사용자 · 플랫폼 · 분야 · 제목 · 링크)
- **CSV 다운로드** — `사용량 CSV`(`reels_usage_YYYY-MM-DD.csv`) · `추출 기록 CSV`(`reels_scripts_log_YYYY-MM-DD.csv`), UTF-8 BOM이라 엑셀에서 바로 열림.
- **뮤즈 대시보드 URL** — 관리자 설정(⚙)에서 저장(이 기기 localStorage) → `인스타 업로드 대시보드` 모달에 바로가기 버튼이 생긴다.

---

## 8. 보안 · 데이터 보존

- **비밀 키 0건**: 저장소에는 `SUPABASE_URL`과 publishable key(`sb_publishable_...`)만 있다. `OPENAI_API_KEY`·`APIFY_TOKEN`·service_role 키는 Edge Function의 `Deno.env.get(...)`로만 읽는다.
- **RLS**: `reels_scripts`·`reels_usage_daily`·`reels_admin_allowlist` 모두 RLS 켜짐. 프론트는 로그인 JWT로 **읽기만**(본인/관리자/공용 아카이브 뷰), 쓰기·한도 차감은 service_role(Edge Function)만.
- **localStorage 최우선**: 추출·분해·훅 결과는 항상 이 기기 `localStorage`에 먼저 저장(`rsh_library_v1`). 서버 동기화가 실패해도 로컬은 절대 지워지지 않는다. 손상된 JSON은 `rsh_library_corrupt_<ts>`로 보존 후 빈 목록 처리, 삭제/비우기 직전 `rsh_library_predelete_<ts>` / `rsh_library_prewipe_<ts>` 자동 백업, JSON 백업/가져오기 제공.
- **삭제 확인 모달** — 실수 삭제 방지(취소가 기본 포커스).

---

## 9. 한도·요금 동작 요약

| 항목 | 값 | 비고 |
| --- | --- | --- |
| 인스타 릴스 | 하루 **3건** (`INSTAGRAM_DAILY_LIMIT`, 최대 5) | KST 00:00 리셋 · 초과 시 429 + “내일 00:00(KST)에 다시 열려요” |
| 유튜브 | 하루 5건 (`YOUTUBE_DAILY_LIMIT`) | 같음 |
| 직접 붙여넣기 | 하루 10건 (`MANUAL_DAILY_LIMIT`) | 같음 |
| 같은 URL 캐시 | 한도 차감 없음 | `cached: true` (같은 `content_type` 기준) |
| 훅 5안 변주(`rewrite`) | 한도 차감 없음 | 기록에 `my_story`·`hooks` 만 PATCH (본인 레코드만) |

---

## 10. 트러블슈팅

| 증상 | 원인 / 해결 |
| --- | --- |
| 배지가 `데모·수동 모드` | Edge Function 미배포 → 3-2의 3번 배포 + `secrets set` 후 새로고침 |
| “초대코드가 서버와 달라요” | 서버 `AITENTS_INVITE_CODE` 와 프론트 설정(⚙) 초대코드를 같게 |
| 카카오 로그인 후 redirect 오류 | Supabase Authentication → URL Configuration → Redirect URLs에 `https://achiever2520.github.io/reels-script-hub/` 추가 |
| 아카이브가 비어 보임 | SQL 미실행(`reels_archive_public` 뷰 없음) → `supabase_setup.sql` 실행 · 로그인 필요 |
| 유튜브 “공개 자막을 가져오지 못했어요” | 자동자막이 꺼진 영상이거나 YouTube가 서버 IP를 막은 경우 → 직접 대본 붙여넣기, 또는 `SUPADATA_API_KEY` 설정 |
| 인스타 “APIFY_TOKEN 미설정 / NO_ITEM / NO_MEDIA” | `APIFY_TOKEN`·`APIFY_INSTAGRAM_ACTOR` 확인, 비공개 계정·사진 게시물은 불가 |
| “음성 전사를 할 수 없어요(24MB 초과)” | Whisper 25MB 제한 → 3분 이상 릴스는 직접 붙여넣기 |
| 관리자 버튼이 안 보임 | SQL의 `reels_admin_allowlist` 시드 확인 · 설정 ⚙의 내 UID로 insert |
| 관리자 표가 비어 있음 | `supabase_setup.sql` 실행 여부 확인(테이블 없으면 404) |

---

## 11. API 요약 (Edge Function `extract-script`)

| 호출 | 인증 | 설명 |
| --- | --- | --- |
| `GET ?action=health` | 없음 | `{ok, live, capabilities{openai,instagram,youtube,db}, model, limits}` |
| `POST {action:"extract", url, category, content_type, views_count}` | JWT + `x-invite-code` | 캐시(URL+content_type) → 한도 사전확인 → YouTube 자막(+조회수 파싱) / Instagram Apify+Whisper(+조회수) → AI 구조 해부 → 원자적 차감 → 저장(`is_shared_archive:true`). 응답 `{ok, cached, record, quota}` |
| `POST {action:"breakdown", script, title, category, content_type, views_count}` | JWT + `x-invite-code` | 직접 붙여넣기: 로컬 타임스탬프 추정 → AI 해부 → 저장(manual · `is_shared_archive:false`) |
| `POST {action:"rewrite", breakdown, raw_script, my_story[3], keywords[], record_id?, content_type, category}` | JWT + `x-invite-code` | 초반 3초 훅 5안 + 고정 본문 + 완성 대본. 본인 레코드에 `my_story`·`hooks` PATCH |
| `POST {action:"usage"}` | JWT + `x-invite-code` | `quota{date, resets_at, limits, usage}` |
| `POST {action:"list"}` | JWT + `x-invite-code` | 내 기록 최대 200건 (서버 보관함에서 불러오기) |
| `POST {action:"delete", id}` | JWT + `x-invite-code` | 내 레코드 1건 삭제 |

오류 형식: `{ ok:false, error:"DAILY_LIMIT" | "AUTH_REQUIRED" | "INVITE_CODE" | "NO_TRANSCRIPT" | ... , message, hint? }`

---

## 12. 검증 (`verify.py`)

```bash
LD_LIBRARY_PATH=/workspace/.libs/root/usr/lib/x86_64-linux-gnu \
  python3 projects/reels-script-hub/verify.py            # 로컬: 225/225 PASS
CI_LIVE=1 ... python3 projects/reels-script-hub/verify.py  # + 라이브 페이지 스모크(체험 모드)
```

- **S** 비밀키 스캔(OpenAI/Apify/sb_secret/JWT 실제 키 패턴 0건)
- **D (1280×800) / M (390×844)** 게이트 → 체험 → 1단계 예시 칩 → 2단계 키워드 추천·어사이드 프롬프트 → 3단계 목적 토글·분야 7종·조회수 → 샘플 4단(원문 7줄·성장형 4칸·훅 5안·고정 본문) → 4단계 임시저장 지시문·훅 선택 → 전환형 직접 붙여넣기(3칸) → 훅 5안 → 아카이브(분야·정렬·검색·변주) → 뮤즈 모달(프롬프트·미설정 안내) → 보관함(검색·필터·삭제 확인 모달·열기) → 새로고침 유지 → 가로 스크롤 0 → 콘솔 에러 0
- **G 첫 화면 가이드 (1280×800 · 390×844)** 게이트 헤드라인·3컷 미리보기·하단 안내 → 첫 진입 30초 사용법 카드 기본 펼침·4단계 카드 문구·체험 모드 배너 정확한 문구·헤더 `? 가이드`·바로 체험하기 버튼·빈 화면/힌트 → `접기`(folded 저장·새로고침 유지) → `? 가이드` 모달 전체 내용 → 모달에서 카드 펼치기 → `다시 안 보기`(hidden 저장·새로고침 유지) → 모달에서 카드 다시 보기 → `바로 체험하기`(예시 3줄·결과 4칸·훅 5안·레일 3단계·빈 화면 숨김) → 가이드 ① 카드 클릭 → 1단계 이동 → 가로 스크롤 0 · 콘솔 에러 0
- **L 실시간 모킹** 가짜 카카오 세션 + Edge Function/REST 모의: 초대코드 게이트 → 실시간 배지 → 게이지 1/3 → 링크 추출(성장형 4칸) → 2/3 → 같은 URL 캐시(차감 없음) → 3/3 → 429 한도 모달 → AI 훅 변주 → 공용 아카이브 3건 정렬/필터/검색/변주 → 관리자 표·CSV 2종 다운로드 → 뮤즈 URL 설정 → 로그아웃
- **R 라이브** `https://achiever2520.github.io/reels-script-hub/` 스모크 (게이트 · 체험 · 샘플 · 새로고침 유지 · 390 가로 스크롤 0)
- 스크린샷: `downloads/reels_script_hub_desktop.png`, `downloads/reels_script_hub_mobile.png`, `downloads/reels_script_hub_live.png`, 가이드 4장 — `downloads/reels_script_hub_guide_desktop_gate.png` · `reels_script_hub_guide_desktop_app.png` · `reels_script_hub_guide_mobile_gate.png` · `reels_script_hub_guide_mobile_app.png`
