"""reels-script-hub 검증 스크립트 (로컬 서버 + Playwright)

실행:
  LD_LIBRARY_PATH=/workspace/.libs/root/usr/lib/x86_64-linux-gnu \
    python3 projects/reels-script-hub/verify.py

검증 항목
  S. 비밀키 스캔 (OpenAI/Apify/service_role/sb_secret 실제 키 패턴 0건)
  D. 로컬 · 데모/체험 모드 (1280×800): 게이트 → 체험 → 1단계 예시 → 2단계 키워드 →
     3단계 목적 토글/분류/조회수 → 샘플 4단 결과 → 훅 5안 → 4단계 임시저장 지시문 →
     아카이브(분류·정렬·검색·변주) → 뮤즈 모달 → 보관함(검색/열기/삭제 확인 모달) →
     새로고침 후 데이터 유지 → 콘솔 에러 0 · 가로 스크롤 0
  M. 모바일 390×844: 같은 흐름 + 가로 스크롤 0 + 스크린샷
  L. 실시간 모드(가짜 카카오 세션 + Edge Function/REST 모킹): 초대코드 게이트 →
     실시간 추출 모드 배지 · 사용량 게이지(1/3) → 링크 추출(growth) → 3/3 한도 →
     같은 URL 캐시(한도 차감 없음) → 429 한도 모달 → 훅 5안 AI 변주 →
     아카이브(공용 뷰) → 관리자 대시보드(표·CSV 다운로드) → 뮤즈 URL 설정 → 로그아웃
  R. 라이브(CI_LIVE=1): https://achiever2520.github.io/reels-script-hub/ 스모크
  P. 스크린샷 저장: downloads/reels_script_hub_desktop.png · reels_script_hub_mobile.png
  G. 첫 화면 가이드 (게이트 3컷 미리보기 · 30초 사용법 카드 · 접기/다시 안 보기 localStorage ·
     ? 가이드 모달 · 바로 체험하기 · 빈 화면 안내/힌트) + 가이드 스크린샷 4장
"""
import functools
import http.server
import io
import json
import os
import re
import threading
import time
import traceback
import urllib.parse

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
DL = os.path.join(ROOT, "downloads")
os.makedirs(DL, exist_ok=True)
PORT = 8775
BASE = "http://127.0.0.1:%d/index.html" % PORT
LIVE_URL = "https://achiever2520.github.io/reels-script-hub/"

UID = "42f37f5f-e4f2-4b91-9130-ba419aac4776"
OTHER_UID = "68510963-ed48-4d2a-a04a-45f74ce7ff66"

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), str(detail)))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else (" | " + str(detail)[:500])))
    return bool(ok)


# ════════════════════════════════════════════════════════════════════════
# S. 비밀키 스캔
# ════════════════════════════════════════════════════════════════════════
def secret_scan():
    patterns = [
        ("openai_sk", re.compile(r"sk-[A-Za-z0-9_\-]{20,}")),
        ("apify_token", re.compile(r"apify_api_[A-Za-z0-9]{10,}")),
        ("sb_secret", re.compile(r"sb_secret_[A-Za-z0-9_\-]{10,}")),
        ("jwt", re.compile(r"eyJ[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{10,}")),
    ]
    hits = []
    files = 0
    for dp, _, fns in os.walk(HERE):
        if ".git" in dp.split(os.sep):
            continue
        for fn in fns:
            if not fn.endswith((".html", ".ts", ".sql", ".md", ".json", ".js", ".py")):
                continue
            if fn == "verify.py":
                continue
            files += 1
            p = os.path.join(dp, fn)
            txt = open(p, encoding="utf-8", errors="ignore").read()
            for name, rx in patterns:
                for m in rx.finditer(txt):
                    hits.append((os.path.relpath(p, HERE), name, m.group(0)[:8] + "…"))
    check("S1 비밀키 하드코딩 0건 (OPENAI/Apify/sb_secret/JWT)", len(hits) == 0, hits)
    # service_role 은 'env 이름'으로만 등장해야 한다 (값 없음)
    env_only = True
    for p in ["index.html", os.path.join("supabase", "functions", "extract-script", "index.ts")]:
        txt = open(os.path.join(HERE, p), encoding="utf-8").read()
        if "SUPABASE_SERVICE_ROLE_KEY" in txt and "Deno.env.get" not in txt:
            env_only = False
    check("S2 service_role 은 Edge Function 의 Deno.env.get 으로만 사용", env_only)
    html = open(os.path.join(HERE, "index.html"), encoding="utf-8").read()
    check("S3 프론트는 publishable key 만 사용", "sb_publishable_" in html and "service_role" not in html.lower())


# ════════════════════════════════════════════════════════════════════════
# 공통 스텁 / 모의 서버
# ════════════════════════════════════════════════════════════════════════
SUPA_STUB = """
window.__fakeSession = null; window.__bootSession = null;
window.__oauthCalled = 0;
window.supabase = {
  createClient: function () {
    function cur() { return window.__fakeSession || window.__bootSession || null; }
    return {
      auth: {
        getSession: function () { return Promise.resolve({ data: { session: cur() }, error: null }); },
        onAuthStateChange: function (cb) { window.__authCb = cb; return { data: { subscription: { unsubscribe: function () {} } } }; },
        signInWithOAuth: function () { window.__oauthCalled++; return Promise.resolve({ data: {}, error: null }); },
        signOut: function () { window.__fakeSession = null; window.__bootSession = null; return Promise.resolve({ error: null }); }
      }
    };
  }
};
"""

SESSION = {
    "access_token": "fake-access-token", "refresh_token": "fake-refresh", "expires_at": 4102444800,
    "user": {"id": UID, "email": "9764kim@naver.com", "aud": "authenticated",
             "user_metadata": {"name": "김사은", "avatar_url": ""}},
}

CORS = {
    "access-control-allow-origin": "*",
    "access-control-allow-headers": "*",
    "access-control-allow-methods": "GET,POST,OPTIONS",
}


class Mock:
    """Edge Function · REST 모의 상태."""

    def __init__(self, live=True):
        self.live = live
        self.ig_used = 1
        self.yt_used = 0
        self.mn_used = 0
        self.cache = {}
        self.calls = []
        self.records = []

    def quota(self):
        return {
            "date": "2026-12-22",
            "resets_at": "2026-12-22T15:00:00.000Z",
            "reset_label": "매일 00:00 (KST)",
            "limits": {"instagram": 3, "youtube": 5, "manual": 10},
            "usage": {"instagram": self.ig_used, "youtube": self.yt_used, "manual": self.mn_used},
        }


def bd_growth():
    return {
        "content_type": "growth",
        "hook": {"text": "릴스 훅, 3초 안에 안 잡으면 끝이에요.", "type": "손실 경고형", "why": "잃을 수 있다는 경고가 손실 회피 심리를 건드려요."},
        "problem": {"text": "저도 처음엔 대본을 30분씩 고민하다 결국 안 올렸어요.", "type": "", "why": ""},
        "twist": {"text": "그런데 첫 3초만 바꿨더니 조회수가 2배가 됐어요.", "type": "", "why": ""},
        "trust": {"text": "", "type": "", "why": ""},
        "cta": {"text": "저장해 두고 다음에 꺼내 보세요. 팔로우하면 훅 템플릿 보내 드려요.", "type": "", "why": ""},
        "summary": "훅(손실 경고형) → 문제·공감 1문장 → 핵심 전개·반전 1문장 → 저장·팔로우 CTA 1문장",
        "keywords": ["릴스 훅", "3초 훅", "조회수"],
    }


def bd_conversion():
    return {
        "content_type": "conversion",
        "hook": {"text": "퇴근 후 2시간, 이걸로 월 100만 원 더 벌었어요.", "type": "숫자형", "why": "숫자가 결과의 크기를 1초 만에 보여줘요."},
        "problem": {"text": "", "type": "", "why": ""},
        "twist": {"text": "", "type": "", "why": ""},
        "trust": {"text": "실제 수강생 후기 37건, 평균 3주 만에 첫 수익이 났어요.", "type": "", "why": ""},
        "cta": {"text": "지금 신청은 프로필 링크에서, 댓글에 ‘신청’ 남겨 주세요.", "type": "", "why": ""},
        "summary": "후킹(숫자형) → 신뢰·증거 1문장 → 신청·댓글 CTA 1문장",
        "keywords": ["부업", "수익화", "퇴근 후"],
    }


RAW_GROWTH = "[00:00] 릴스 훅, 3초 안에 안 잡으면 끝이에요.\n[00:02] 저도 처음엔 대본을 30분씩 고민하다 결국 안 올렸어요.\n[00:07] 그런데 첫 3초만 바꿨더니 조회수가 2배가 됐어요.\n[00:11] 저장해 두고 다음에 꺼내 보세요. 팔로우하면 훅 템플릿 보내 드려요."
RAW_CONV = "[00:00] 퇴근 후 2시간, 이걸로 월 100만 원 더 벌었어요.\n[00:04] 실제 수강생 후기 37건, 평균 3주 만에 첫 수익이 났어요.\n[00:09] 지금 신청은 프로필 링크에서, 댓글에 ‘신청’ 남겨 주세요."


def parse_actions(route, mock: Mock):
    """Edge Function 라우트 핸들러."""
    req = route.request
    hdrs = dict(CORS)
    hdrs["content-type"] = "application/json; charset=utf-8"
    if req.method == "OPTIONS":
        return route.fulfill(status=204, headers=CORS, body="")
    url = req.url
    if req.method == "GET" or "action=health" in url:
        if not mock.live:
            return route.fulfill(status=200, headers=hdrs, body=json.dumps({"ok": False, "live": False}))
        return route.fulfill(status=200, headers=hdrs, body=json.dumps({
            "ok": True, "live": True, "service": "extract-script", "version": "1.2.0",
            "capabilities": {"openai": True, "instagram": True, "youtube": True, "db": True},
            "model": "gpt-6-luna", "transcribe_model": "whisper-1",
            "limits": {"instagram": 3, "youtube": 5, "manual": 10}, "daily_reset": "00:00 KST",
        }))
    body = json.loads(req.post_data or "{}")
    action = body.get("action")
    mock.calls.append((action, body))
    auth = req.headers.get("authorization", "")
    inv = req.headers.get("x-invite-code", "")
    if action == "usage":
        return route.fulfill(status=200, headers=hdrs, body=json.dumps({"ok": True, "quota": mock.quota()}))
    if action == "extract":
        if not auth.startswith("Bearer fake-access") or inv != "AITENTS1":
            return route.fulfill(status=401, headers=hdrs, body=json.dumps({"ok": False, "error": "INVITE_CODE", "message": "초대코드가 서버와 달라요."}))
        url_in = body.get("url", "")
        ct = body.get("content_type", "growth")
        canonical = url_in.split("?")[0].rstrip("/") + "/"
        key = canonical + "|" + ct
        if key in mock.cache:
            return route.fulfill(status=200, headers=hdrs, body=json.dumps({"ok": True, "cached": True, "record": mock.cache[key], "quota": mock.quota()}))
        if mock.ig_used >= 3 and "instagram" in url_in:
            return route.fulfill(status=429, headers=hdrs, body=json.dumps({"ok": False, "error": "DAILY_LIMIT", "message": "오늘 인스타 릴스 한도(3건)를 다 썼어요. 내일 00:00(KST)에 다시 열려요."}))
        if "instagram" in url_in:
            mock.ig_used += 1
        else:
            mock.yt_used += 1
        rec = {
            "id": "11111111-2222-3333-4444-555555555555", "user_id": UID, "user_email": "9764kim@naver.com", "user_name": "김사은",
            "platform": "instagram" if "instagram" in url_in else "youtube",
            "source_url": canonical,
            "title": "릴스 훅 3초면 조회수 2배 (모의 추출)",
            "raw_script": RAW_CONV if ct == "conversion" else RAW_GROWTH,
            "segments": [],
            "breakdown": bd_conversion() if ct == "conversion" else bd_growth(),
            "category": body.get("category", "기타"), "content_type": ct,
            "views_count": body.get("views_count") or 123456, "is_shared_archive": True,
            "my_story": "", "hooks": [], "created_at": "2026-12-22T10:00:00.000Z",
        }
        mock.cache[key] = rec
        mock.records.append(rec)
        return route.fulfill(status=200, headers=hdrs, body=json.dumps({"ok": True, "cached": False, "record": rec, "quota": mock.quota()}))
    if action == "rewrite":
        story = body.get("my_story") or []
        kw = (body.get("keywords") or ["릴스 훅"])[0]
        hooks = [
            {"style": "질문형", "text": kw + ", 아직도 감으로만 하고 있어요?", "reason": "질문으로 내 얘기인가? 를 띄워요."},
            {"style": "숫자형", "text": "3주 만에 팔로워 0 → 8만, 이 숫자가 전부예요.", "reason": "숫자는 결과를 1초에 보여 줘요."},
            {"style": "고백형", "text": "솔직히 말할게요. " + (story[0] if story else ""), "reason": "1인칭 고백은 광고 티가 덜 나요."},
            {"style": "손실 경고형", "text": kw + " 이렇게 하면 시간만 버려요.", "reason": "손실 회피 심리를 건드려요."},
            {"style": "반전형", "text": "처음엔 안 된다고 생각했어요. 근데 " + (story[1] if len(story) > 1 else "") + ".", "reason": "반전이 궁금해 다음 문장을 봐요."},
        ]
        body_fixed = "\n".join([s.strip().rstrip(".") + "." for s in story if s.strip()])
        return route.fulfill(status=200, headers=hdrs, body=json.dumps({
            "ok": True, "hooks": hooks, "body_fixed": body_fixed,
            "full_draft": hooks[0]["text"] + "\n\n" + body_fixed + "\n\n저장해 두고 다음에 꺼내 보세요.",
        }))
    if action == "list":
        return route.fulfill(status=200, headers=hdrs, body=json.dumps({"ok": True, "records": []}))
    if action == "delete":
        return route.fulfill(status=200, headers=hdrs, body=json.dumps({"ok": True}))
    return route.fulfill(status=400, headers=hdrs, body=json.dumps({"ok": False, "error": "BAD_ACTION", "message": "unknown"}))


ARCHIVE_ROWS = [
    {"id": "aaaa1111-1111-1111-1111-111111111111", "user_id": OTHER_UID, "user_name": "김사은", "platform": "instagram",
     "source_url": "https://www.instagram.com/reel/ABC123xyz/", "title": "뷰티 — 쿠션 무너짐 3초 훅", "raw_script": RAW_CONV,
     "breakdown": bd_conversion(), "hooks": [], "category": "뷰티", "content_type": "conversion", "views_count": 320000,
     "created_at": "2026-12-21T09:00:00.000Z"},
    {"id": "bbbb2222-2222-2222-2222-222222222222", "user_id": UID, "user_name": "김사은", "platform": "youtube",
     "source_url": "https://www.youtube.com/watch?v=abcd1234", "title": "자기계발 — 대본 30분 고민 버리기", "raw_script": RAW_GROWTH,
     "breakdown": bd_growth(), "hooks": [], "category": "자기계발", "content_type": "growth", "views_count": 82000,
     "created_at": "2026-12-22T08:00:00.000Z"},
    {"id": "cccc3333-3333-3333-3333-333333333333", "user_id": OTHER_UID, "user_name": "이채원", "platform": "instagram",
     "source_url": "https://www.instagram.com/reel/DEF456uvw/", "title": "운동 — 헬스장 2주 만에 포기한 이유", "raw_script": RAW_GROWTH,
     "breakdown": bd_growth(), "hooks": [], "category": "운동", "content_type": "growth", "views_count": 12000,
     "created_at": "2026-12-20T12:00:00.000Z"},
]
ADMIN_ROWS = [
    {"id": "aaaa1111-1111-1111-1111-111111111111", "user_id": OTHER_UID, "user_email": "pie119@naver.com", "user_name": "김사은",
     "platform": "instagram", "source_url": "https://www.instagram.com/reel/ABC123xyz/", "title": "뷰티 — 쿠션 무너짐 3초 훅",
     "category": "뷰티", "content_type": "conversion", "views_count": 320000, "created_at": "2026-12-21T09:00:00.000Z", "cached_from": None},
    {"id": "bbbb2222-2222-2222-2222-222222222222", "user_id": UID, "user_email": "9764kim@naver.com", "user_name": "김사은",
     "platform": "youtube", "source_url": "https://www.youtube.com/watch?v=abcd1234", "title": "자기계발 — 대본 30분 고민 버리기",
     "category": "자기계발", "content_type": "growth", "views_count": 82000, "created_at": "2026-12-22T08:00:00.000Z", "cached_from": None},
]
USAGE_ROWS = [
    {"user_id": UID, "usage_date": "2026-12-22", "platform": "instagram", "count": 2},
    {"user_id": UID, "usage_date": "2026-12-22", "platform": "youtube", "count": 1},
    {"user_id": OTHER_UID, "usage_date": "2026-12-22", "platform": "instagram", "count": 3},
]


def rest_handler(route, mock: Mock):
    req = route.request
    hdrs = dict(CORS)
    hdrs["content-type"] = "application/json; charset=utf-8"
    if req.method == "OPTIONS":
        return route.fulfill(status=204, headers=CORS, body="")
    url = req.url
    if "/rest/v1/rpc/reels_is_admin" in url:
        return route.fulfill(status=200, headers=hdrs, body="true")
    if "/rest/v1/reels_archive_public" in url:
        return route.fulfill(status=200, headers=hdrs, body=json.dumps(ARCHIVE_ROWS))
    if "/rest/v1/reels_usage_daily" in url:
        return route.fulfill(status=200, headers=hdrs, body=json.dumps(USAGE_ROWS))
    if "/rest/v1/reels_scripts" in url:
        return route.fulfill(status=200, headers=hdrs, body=json.dumps(ADMIN_ROWS))
    return route.fulfill(status=200, headers=hdrs, body="[]")


class Ctx:
    """페이지 + 콘솔 수집기."""

    def __init__(self, page):
        self.page = page
        self.console = []
        self.pageerrors = []

        def on_console(m):
            if m.type == "error":
                self.console.append(m.text)

        page.on("console", on_console)
        page.on("pageerror", lambda e: self.pageerrors.append(str(e)))

    def errors(self):
        return [c for c in self.console if "Failed to load resource" not in c] + self.pageerrors


def overflow(page):
    return page.evaluate("() => ({sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth, bw: document.body.scrollWidth})")


def no_hscroll(page):
    m = overflow(page)
    return m["sw"] <= m["cw"] + 1 and m["bw"] <= m["cw"] + 1, m


def new_page(browser, w, h, live=False, mock=None, session=None):
    ctx = browser.new_context(viewport={"width": w, "height": h}, accept_downloads=True)
    page = ctx.new_page()
    page.add_init_script(SUPA_STUB)
    if session is not None:
        page.add_init_script("window.__bootSession = %s;" % json.dumps(session))
    # CDN 없이도 결정적으로: supabase 스크립트 요청은 스텁이 대신하므로 abort 하지 않고 그대로 둬도 되지만
    # 오프라인에서도 동일하게 돌도록 CDN 요청은 차단하고 window.supabase 스텁만 사용한다.
    page.route("**://cdn.jsdelivr.net/**", lambda r: r.abort())

    mk = mock or Mock(live=live)
    page.route("**/functions/v1/extract-script**", lambda r: parse_actions(r, mk))
    page.route("**/rest/v1/**", lambda r: rest_handler(r, mk))
    return ctx, page, mk


# ════════════════════════════════════════════════════════════════════════
# D. 데모/체험 모드 (데스크톱 + 모바일 공용 시나리오)
# ════════════════════════════════════════════════════════════════════════
def run_demo_flow(page, tag, shots=None):
    c = Ctx(page)
    page.goto(BASE, wait_until="domcontentloaded")
    page.wait_for_selector("#gateKakaoBtn", timeout=15000)
    check(tag + " 게이트: 카카오 로그인 버튼 표시", page.is_visible("#gateKakaoBtn"))
    check(tag + " 게이트: 체험 모드 버튼 표시", page.is_visible("#gateDemoBtn"))
    check(tag + " 게이트: 1초 컷 문구", "에이텐츠 스터디" in page.inner_text("#gateLogin") and "대본·기획본 스튜디오" in page.inner_text("#gateLogin"))

    page.click("#gateDemoBtn")
    page.wait_for_selector("#app:not([hidden])", timeout=8000)
    page.wait_for_timeout(500)
    check(tag + " 체험 진입 → 앱 표시", page.is_visible("#app") and not page.is_visible("#gate"))
    check(tag + " 모드 배지 = 데모·수동 모드", page.inner_text("#modeBadgeTxt").strip() == "데모·수동 모드", page.inner_text("#modeBadgeTxt"))
    check(tag + " 히어로 브랜드 한 줄 정의", "이미 터진 시장 데이터에서 출발해, 내 이야기와 검증된 3초 훅으로 15분 만에 완성하는 에이텐츠 수강생 공용 스튜디오" in page.inner_text(".hero-sub"))
    check(tag + " 상단 탭: 스튜디오 / 떡상 릴스 아카이브 / 보관함 / 인스타 업로드 대시보드",
          all(page.is_visible(s) for s in ['.nv[data-view="studio"]', '.nv[data-view="archive"]', '.nv[data-view="library"]', "#btnMuse"]))
    check(tag + " 관리자 버튼 숨김(게스트)", not page.is_visible("#btnAdmin"))

    # 레일
    rails = page.eval_on_selector_all(".rail-n", "els => els.map(e => e.innerText.replace(/\\s+/g,' '))")
    check(tag + " 4단계 레일 4개", len(rails) == 4 and "주제" in rails[0] and "키워드" in rails[1] and "링크" in rails[2] and "임시저장" in rails[3], rails)
    check(tag + " 레일 3번 라벨에 링크·기획본·훅 포함", "기획본" in rails[2] and "훅" in rails[2], rails[2])

    # 1단계
    q_labels = page.eval_on_selector_all("#step1 .q-lbl", "els => els.map(e => e.textContent)")
    check(tag + " 1단계 3줄 질문 가이드",
          any("오늘 겪은 일" in x for x in q_labels) and any("진짜 속마음" in x for x in q_labels) and any("독자에게 남기고 싶은" in x for x in q_labels), q_labels)
    ex = page.eval_on_selector_all("#exampleChips .ex-chip", "els => els.map(e => e.textContent)")
    check(tag + " 분야별 예시 칩 5개(자기계발/뷰티/운동/부업/공예·예술)", ex == ["자기계발", "뷰티", "운동", "부업", "공예·예술"], ex)
    page.click('#exampleChips [data-ex="1"]')  # 뷰티
    page.wait_for_timeout(200)
    check(tag + " 예시 칩 클릭 → 3줄 자동 입력", "쿠션" in page.input_value("#story0") and "순서" in page.input_value("#story1") and "바르는 순서" in page.input_value("#story2"))
    check(tag + " 예시 칩 클릭 → 분야 자동 선택(뷰티)", page.inner_text("#catChips .cat-chip.on").strip() == "뷰티")

    # 2단계
    kw_chips = page.eval_on_selector_all("#kwChips .kw-chip", "els => els.map(e => e.textContent)")
    check(tag + " 2단계 키워드 추천 칩 생성", len(kw_chips) >= 3, kw_chips)
    page.click('#kwChips .kw-chip >> nth=0')
    page.wait_for_timeout(150)
    check(tag + " 키워드 칩 클릭 → 입력칸 반영", (page.input_value("#kwInput") or "").strip() != "")
    page.click("#btnAside")
    page.wait_for_timeout(300)
    check(tag + " 어사이드 검색 프롬프트 복사 토스트", "어사이드" in page.inner_text("#toast"))

    # 3단계 옵션
    seg_txt = page.eval_on_selector_all("#typeToggle .seg-b", "els => els.map(e => e.innerText.replace(/\\s+/g,' '))")
    check(tag + " 콘텐츠 목적 토글 2종 + 4칸/3칸 문구",
          len(seg_txt) == 2 and "훅(0~3초) / 문제·공감 / 핵심 전개·반전 / 저장·팔로우 CTA" in seg_txt[0]
          and "후킹(0~3초) / 신뢰·증거 / 신청·댓글 CTA" in seg_txt[1], seg_txt)
    cats = page.eval_on_selector_all("#catChips .cat-chip", "els => els.map(e => e.textContent)")
    check(tag + " 분야 카테고리 7종", cats == ["자기계발", "뷰티", "운동", "부업·수익화", "공예·예술", "트렌드", "기타"], cats)
    check(tag + " 조회수 입력칸 존재", page.is_visible("#viewsInput"))

    # 샘플 4단
    page.click("#btnSample")
    page.wait_for_selector("#result:not([hidden])", timeout=8000)
    page.wait_for_timeout(700)
    lines = page.eval_on_selector_all("#scriptLines .line", "els => els.length")
    check(tag + " 샘플 → A 원문 스크립트(타임스탬프 문장 7줄)", lines == 7, lines)
    tags = page.eval_on_selector_all("#planBlocks .bb-tag", "els => els.map(e => e.textContent)")
    check(tag + " 샘플(성장형) → B 구조 4칸: 훅·0~3초 / 문제·공감 / 핵심 전개·반전 / 저장·팔로우 CTA",
          tags == ["훅 · 0~3초", "문제·공감", "핵심 전개·반전", "저장·팔로우 CTA"], tags)
    btxt = page.eval_on_selector_all("#planBlocks .bb-text", "els => els.map(e => e.textContent.trim())")
    check(tag + " 샘플 → 4칸 모두 실제 문장(빈칸 없음)", all(len(x) > 3 for x in btxt) and not any("찾지 못했" in x for x in btxt), btxt)
    hooks = page.eval_on_selector_all("#hookList .hook .hk-text", "els => els.map(e => e.textContent.trim())")
    styles = page.eval_on_selector_all("#hookList .hook .hk-style", "els => els.map(e => e.textContent.trim())")
    check(tag + " 샘플 → 초반 3초 훅 5안(5개 · 5개 유형)", len(hooks) == 5 and len(set(styles)) >= 4, (hooks, styles))
    check(tag + " 고정 본문에 내 이야기 3줄", "완성보다 업로드가 먼저" in page.inner_text("#fixedBody") or "릴스 대본을 30분씩" in page.inner_text("#fixedBody"))
    check(tag + " 보관함 자동 저장(1개)", page.inner_text("#navLibCount").strip() == "1", page.inner_text("#navLibCount"))
    check(tag + " 결과 메타: 성장형 · 자기계발 · 조회수 8.2만 표기",
          page.inner_text("#resType").strip() == "성장형" and page.inner_text("#resCat").strip() == "자기계발" and page.input_value("#viewsInput") == "82000")
    # 4단계
    p4 = page.inner_text("#step4Preview")
    check(tag + " 4단계 임시저장 지시문 자동 생성", "[어사이드 임시저장 요청" in p4 and "네이버 블로그" in p4 and "스레드" in p4 and "인스타 릴스" in p4 and "임시저장" in p4 and "발행은 절대 누르지 마" in p4)
    opts = page.eval_on_selector_all("#draftHookSel option", "els => els.length")
    check(tag + " 4단계 훅 선택 옵션 5개", opts == 5, opts)
    page.click("#btnDraftPrompt")
    page.wait_for_timeout(250)
    check(tag + " 임시저장 지시문 복사 토스트", "임시저장 지시문" in page.inner_text("#toast"))

    # 목적 토글 → 전환형 · 직접 붙여넣기 분해
    page.click('#typeToggle .seg-b[data-type="conversion"]')
    page.click('.tab[data-tab="paste"]')
    page.wait_for_timeout(150)
    conv_script = ("퇴근 후 2시간, 이걸로 월 100만 원 더 벌었어요. 실제 수강생 후기 37건, 평균 3주 만에 첫 수익이 났어요. "
                   "처음엔 나도 반신반의했는데, 직접 해보니 달라졌어요. 지금 신청은 프로필 링크에서, 댓글에 신청 남겨 주세요.")
    page.fill("#pasteTitle", "퇴근 후 2시간 부업 (변환형 테스트)")
    page.fill("#pasteScript", conv_script)
    page.click("#btnBreakdown")
    page.wait_for_timeout(700)
    tags2 = page.eval_on_selector_all("#planBlocks .bb-tag", "els => els.map(e => e.textContent)")
    check(tag + " 직접 붙여넣기(전환형) → B 구조 3칸: 후킹·0~3초 / 신뢰·증거 / 신청·댓글 CTA",
          tags2 == ["후킹 · 0~3초", "신뢰·증거", "신청·댓글 CTA"], tags2)
    check(tag + " 전환형 결과 배지 = 전환형", page.inner_text("#resType").strip() == "전환형")
    check(tag + " 새 레코드는 훅 힌트 표시(훅 아직 없음)", "아직 초반 3초 훅 5안이 없어요" in page.inner_text("#hookList"))
    # 훅 5안 만들기 버튼으로 생성
    page.click("#btnHooks")
    page.wait_for_timeout(500)
    hooks2 = page.eval_on_selector_all("#hookList .hook .hk-text", "els => els.map(e => e.textContent.trim())")
    check(tag + " ‘초반 3초 훅 5안 만들기’ → 5안 생성", len(hooks2) == 5, hooks2)
    check(tag + " 보관함 2개로 증가", page.inner_text("#navLibCount").strip() == "2", page.inner_text("#navLibCount"))

    # 아카이브 (데모 = 이 기기 보관함의 릴스 기록)
    page.click('.nv[data-view="archive"]')
    page.wait_for_timeout(600)
    check(tag + " 아카이브 뷰 열림", page.is_visible("#view-archive") and not page.is_visible("#view-studio"))
    acats = page.eval_on_selector_all("#arcCats .f-chip", "els => els.map(e => e.textContent)")
    check(tag + " 아카이브 분야 필터 8개(전체+7)",
          acats == ["전체", "자기계발", "뷰티", "운동", "부업·수익화", "공예·예술", "트렌드", "기타"], acats)
    check(tag + " 아카이브 정렬 2종(조회수 순/최신 순)", page.eval_on_selector_all("#arcSort .f-chip", "els => els.map(e => e.textContent)") == ["조회수 순", "최신 순"])
    cards = page.eval_on_selector_all("#arcGrid .acard", "els => els.length")
    check(tag + " 아카이브 카드 표시(데모 샘플 1개)", cards == 1, cards)
    card0 = page.inner_text("#arcGrid .acard >> nth=0")
    check(tag + " 아카이브 카드: 분야·조회수·변주 버튼", "자기계발" in card0 and "조회수 8.2만" in card0 and "이 훅으로 내 이야기 변주하기" in card0, card0[:120])
    page.fill("#arcSearch", "없는검색어xyz")
    page.wait_for_timeout(200)
    check(tag + " 아카이브 검색 → 결과 없음 안내", page.is_visible("#arcEmpty") and "조건에 맞는" in page.inner_text("#arcEmpty"))
    page.fill("#arcSearch", "")
    page.click('#arcCats [data-acat="뷰티"]')
    page.wait_for_timeout(200)
    check(tag + " 아카이브 분야 필터(뷰티) → 0개", page.is_visible("#arcEmpty"))
    page.click('#arcCats [data-acat="all"]')
    page.wait_for_timeout(200)
    page.click('#arcGrid .acard [data-act="vary"]')
    page.wait_for_timeout(700)
    check(tag + " 아카이브 ‘변주하기’ → 스튜디오 3단계로 이동", page.is_visible("#view-studio") and page.is_visible("#result"))
    check(tag + " 변주 후 훅 5안 유지/생성", page.eval_on_selector_all("#hookList .hook .hk-text", "els => els.length") == 5)

    # 뮤즈 모달
    page.click("#btnMuse")
    page.wait_for_selector("#musePrompt", timeout=5000)
    mp = page.inner_text("#musePrompt")
    check(tag + " 뮤즈 모달: 완성 프롬프트(날짜별·주간별·업로드 추적)", "인스타 업로드 대시보드 제작" in mp and "주간별" in mp and "날짜별" in mp and "조회수" in mp)
    check(tag + " 뮤즈 모달: URL 미설정 시 안내 문구(가짜 URL 없음)", page.is_visible("#museNoLink") and "관리자가 링크를 연결하면 여기서 바로 이동해요" in page.inner_text("#museNoLink") and page.locator("#museLink").count() == 0)
    page.click("#museCopy")
    page.wait_for_timeout(250)
    check(tag + " 뮤즈 프롬프트 복사 토스트", "프롬프트를 복사" in page.inner_text("#toast"))
    page.click("#museClose")
    page.wait_for_timeout(200)

    # 보관함
    page.click('.nv[data-view="library"]')
    page.wait_for_timeout(400)
    lcards = page.eval_on_selector_all("#libGrid .lcard", "els => els.length")
    check(tag + " 보관함 카드 2개", lcards == 2, lcards)
    page.fill("#libSearch", "부업")
    page.wait_for_timeout(200)
    check(tag + " 보관함 검색(부업) → 1개", page.eval_on_selector_all("#libGrid .lcard", "els => els.length") == 1)
    page.fill("#libSearch", "")
    page.click('#libFilters [data-f="instagram"]')
    page.wait_for_timeout(200)
    check(tag + " 보관함 플랫폼 필터(인스타) → 1개", page.eval_on_selector_all("#libGrid .lcard", "els => els.length") == 1)
    page.click('#libFilters [data-f="all"]')
    page.wait_for_timeout(150)
    # 삭제 확인 모달: 취소 → 유지, 삭제 → 감소
    page.click('#libGrid .lcard >> nth=0 >> [data-act="del"]')
    page.wait_for_selector("#mOk", timeout=4000)
    check(tag + " 삭제 확인 모달 표시", "삭제할까요" in page.inner_text("#modalCard"))
    page.click("#mCancel")
    page.wait_for_timeout(200)
    check(tag + " 삭제 취소 → 카드 유지(2개)", page.eval_on_selector_all("#libGrid .lcard", "els => els.length") == 2)
    page.click('#libGrid .lcard >> nth=0 >> [data-act="del"]')
    page.wait_for_selector("#mOk", timeout=4000)
    page.click("#mOk")
    page.wait_for_timeout(300)
    check(tag + " 삭제 확인 → 카드 1개로 감소", page.eval_on_selector_all("#libGrid .lcard", "els => els.length") == 1)
    # 열기
    page.click('#libGrid .lcard >> nth=0 >> [data-act="open"]')
    page.wait_for_timeout(500)
    check(tag + " 보관함 ‘열기’ → 스튜디오 결과 복원", page.is_visible("#view-studio") and page.is_visible("#result"))

    # 새로고침 후 데이터 유지 (guest 플래그 + 보관함)
    page.reload(wait_until="domcontentloaded")
    page.wait_for_selector("#app:not([hidden])", timeout=8000)
    page.wait_for_timeout(500)
    check(tag + " 새로고침 → 체험 모드 유지(게이트 없음)", page.is_visible("#app") and not page.is_visible("#gate"))
    check(tag + " 새로고침 → 보관함 데이터 유지(1개)", page.inner_text("#navLibCount").strip() == "1", page.inner_text("#navLibCount"))
    page.click('.nv[data-view="library"]')
    page.wait_for_timeout(300)
    check(tag + " 새로고침 후 보관함 카드 1개 표시", page.eval_on_selector_all("#libGrid .lcard", "els => els.length") == 1)

    # 가로 스크롤 0 (studio / archive / library)
    page.click('.nv[data-view="studio"]')
    page.wait_for_timeout(200)
    ok, m = no_hscroll(page)
    check(tag + " 가로 스크롤 0 (스튜디오)", ok, m)
    page.click('.nv[data-view="archive"]')
    page.wait_for_timeout(300)
    ok, m = no_hscroll(page)
    check(tag + " 가로 스크롤 0 (아카이브)", ok, m)
    page.click('.nv[data-view="library"]')
    page.wait_for_timeout(200)
    ok, m = no_hscroll(page)
    check(tag + " 가로 스크롤 0 (보관함)", ok, m)

    errs = c.errors()
    check(tag + " 콘솔 에러 0건", len(errs) == 0, errs)

    if shots:
        # 스크린샷용: 스튜디오 샘플 상태로 되돌리고 맨 위로
        page.click('.nv[data-view="studio"]')
        page.wait_for_timeout(200)
        page.evaluate("() => { try { window.__rsh.state.filter = 'all'; } catch(e){} }")
        page.click("#btnSample")
        page.wait_for_timeout(900)
        page.wait_for_timeout(3000)  # 토스트 사라진 뒤 깔끔한 스크린샷
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_timeout(300)
        page.screenshot(path=shots, full_page=True)
        check(tag + " 스크린샷 저장 " + os.path.basename(shots), os.path.exists(shots) and os.path.getsize(shots) > 50000, os.path.getsize(shots) if os.path.exists(shots) else 0)
    return c


# ════════════════════════════════════════════════════════════════════════
# G. 첫 화면 가이드 (게이트 3컷 · 30초 사용법 · ? 가이드 모달 · 바로 체험)
# ════════════════════════════════════════════════════════════════════════
def run_guide_flow(browser, name, w, h, shots):
    tag = "[G %s %d]" % (name, w)
    ctx, page, mk = new_page(browser, w, h, live=False)
    c = Ctx(page)
    gate_shot, app_shot = shots

    page.goto(BASE, wait_until="domcontentloaded")
    page.wait_for_selector("#gateKakaoBtn", timeout=15000)
    page.wait_for_timeout(400)

    # 게이트: 1초 정체성 + 3컷 미리보기
    gate_txt = page.inner_text("#gateLogin")
    check(tag + " 게이트 헤드라인: 릴스 링크 하나만 넣으면, 대본과 기획본이 바로 나와요",
          "릴스 링크 하나만 넣으면," in gate_txt and "대본과 기획본이 바로 나와요" in gate_txt)
    gs = page.eval_on_selector_all("#gateLogin .gs-card", "els => els.map(e => e.innerText.replace(/\\s+/g,' ').trim())")
    check(tag + " 게이트 3컷 미리보기 카드 3장(① 링크 붙여넣기 / ② 대본·후신씨 자동 해부 / ③ 내 이야기로 훅 5안 변주)",
          len(gs) == 3 and "링크 붙여넣기" in gs[0] and "인스타 릴스·유튜브 쇼츠" in gs[0]
          and "대본·후신씨 자동 해부" in gs[1] and "0~3초 훅·본문·신뢰·CTA" in gs[1]
          and "내 이야기로 훅 5안 변주" in gs[2] and "오늘 찍을 대본 완성" in gs[2], gs)
    check(tag + " 게이트 하단 1줄 안내(체험 모드 · 카카오 로그인 → 초대코드)",
          "체험 모드로 먼저 둘러보거나, 카카오 로그인 → 초대코드(스터디 공지 확인)로 시작하세요." in page.inner_text("#gateLogin .gate-note"))
    ok, m = no_hscroll(page)
    check(tag + " 게이트 가로 스크롤 0", ok, m)
    page.screenshot(path=gate_shot, full_page=False)
    check(tag + " 게이트 스크린샷 저장 " + os.path.basename(gate_shot), os.path.exists(gate_shot) and os.path.getsize(gate_shot) > 30000)

    # 체험 모드 진입 → 첫 화면 가이드 기본 펼침
    page.click("#gateDemoBtn")
    page.wait_for_selector("#app:not([hidden])", timeout=8000)
    page.wait_for_timeout(900)
    check(tag + " 첫 진입 → 30초 사용법 가이드 카드 표시(기본 펼침)",
          page.is_visible("#guideCard") and page.is_visible("#guideOpen") and not page.is_visible("#guideFoldedBar"))
    gtxt = page.inner_text("#guideCard")
    check(tag + " 가이드 제목: 처음 오셨나요? · 30초 사용법 · 이 순서대로만 누르면 돼요",
          "처음 오셨나요?" in gtxt and "30초 사용법" in gtxt and "이 순서대로만" in gtxt)
    gs2 = page.eval_on_selector_all("#guideSteps .gc-step", "els => els.map(e => e.innerText.replace(/\\s+/g,' ').trim())")
    check(tag + " 가이드 4단계 카드가 레일과 일치(① 내 이야기 / ② 키워드 검색 / ③ 링크 → 기획본 / ④ 임시저장)",
          len(gs2) == 4 and "① 내 이야기" in gs2[0] and "내 경험 3줄만 적기" in gs2[0] and "예시 채우기 버튼 클릭" in gs2[0]
          and "② 키워드 검색" in gs2[1] and "프롬프트 복사해서 어사이드에 붙여넣고 떡상 영상 찾기" in gs2[1]
          and "③ 링크 → 기획본" in gs2[2] and "후·신·씨" in gs2[2] and "훅 5개 변주" in gs2[2]
          and "④ 임시저장" in gs2[3] and "완성한 대본 복사해서 어사이드로 인스타 임시저장" in gs2[3], gs2)
    check(tag + " 체험 모드 배너 정확한 문구",
          page.is_visible("#guideDemoBanner") and page.inner_text("#guideDemoBanner").strip() == "지금은 체험 모드라 샘플 데이터로 연습할 수 있어요. 상단 입력창에 예시 버튼을 눌러 바로 체험해 보세요!",
          page.inner_text("#guideDemoBanner"))
    check(tag + " 헤더 ? 가이드 버튼 항상 표시",
          page.is_visible("#btnGuide") and "가이드" in (page.text_content("#btnGuide") or "") and (page.get_attribute("#btnGuide", "aria-label") or "") == "가이드 열기")
    check(tag + " 바로 체험하기 버튼 + 빈 화면 안내 + 입력 힌트",
          page.is_visible("#btnGuideTry") and page.is_visible("#step3Empty")
          and "뭘 넣을지 모르겠다면 위 예시 버튼부터 눌러 보세요" in page.inner_text("#step1")
          and "링크가 없어도 돼요" in page.inner_text("#step3"))
    ok, m = no_hscroll(page)
    check(tag + " 앱 첫 화면 가로 스크롤 0 (가이드 펼침)", ok, m)
    page.screenshot(path=app_shot, full_page=False)
    check(tag + " 앱 첫 화면 스크린샷 저장 " + os.path.basename(app_shot), os.path.exists(app_shot) and os.path.getsize(app_shot) > 30000)

    # 접기 → localStorage 저장 → 새로고침 유지 → ? 가이드 모달 → 카드 펼치기
    page.click("#btnGuideFold")
    page.wait_for_timeout(200)
    stored = page.evaluate("() => localStorage.getItem('rsh_guide_v1')")
    check(tag + " 접기 → 가이드 본문 숨김 + 접힌 바 표시 + localStorage 'folded'",
          not page.is_visible("#guideOpen") and page.is_visible("#guideFoldedBar") and stored == "folded", stored)
    page.reload(wait_until="domcontentloaded")
    page.wait_for_selector("#app:not([hidden])", timeout=8000)
    page.wait_for_timeout(700)
    check(tag + " 새로고침 후에도 접힌 상태 유지", not page.is_visible("#guideOpen") and page.is_visible("#guideFoldedBar"))
    page.click("#btnGuide")
    page.wait_for_selector("#modalCard .gm-steps", timeout=4000)
    mtxt = page.inner_text("#modalCard")
    check(tag + " ? 가이드 모달: 시작(카카오·초대코드·체험) + 4단계 + 하루 사용량 + 아카이브/뮤즈",
          "30초 사용법" in mtxt and "카카오 로그인" in mtxt and "초대코드" in mtxt and "체험 모드" in mtxt
          and "내 이야기" in mtxt and "키워드 검색" in mtxt and "링크 → 기획본" in mtxt and "임시저장" in mtxt
          and "하루 사용량" in mtxt and "인스타 릴스 3회" in mtxt and "떡상 릴스 아카이브" in mtxt and "뮤즈" in mtxt, mtxt[:200])
    check(tag + " 접힌 상태 모달에 ‘첫 화면 가이드 카드 펼치기’ 버튼",
          page.is_visible("#gmShowCard") and "펼치기" in page.inner_text("#gmShowCard"))
    page.click("#gmShowCard")
    page.wait_for_timeout(250)
    check(tag + " 모달에서 카드 펼치기 → 가이드 다시 펼침 + localStorage 'open'",
          page.is_visible("#guideOpen") and not page.is_visible("#guideFoldedBar") and page.evaluate("() => localStorage.getItem('rsh_guide_v1')") == "open")

    # 다시 안 보기 → localStorage 저장 → 새로고침 유지 → ? 가이드로 다시 보기
    page.click("#btnGuideHide")
    page.wait_for_timeout(200)
    check(tag + " 다시 안 보기 → 카드 숨김 + localStorage 'hidden'",
          not page.is_visible("#guideCard") and page.evaluate("() => localStorage.getItem('rsh_guide_v1')") == "hidden")
    page.reload(wait_until="domcontentloaded")
    page.wait_for_selector("#app:not([hidden])", timeout=8000)
    page.wait_for_timeout(700)
    check(tag + " 새로고침 후에도 카드 숨김 유지 · ? 가이드 버튼은 그대로",
          not page.is_visible("#guideCard") and page.is_visible("#btnGuide"))
    page.click("#btnGuide")
    page.wait_for_selector("#modalCard .gm-steps", timeout=4000)
    check(tag + " 숨긴 상태 모달에 ‘첫 화면 가이드 카드 다시 보기’ 버튼",
          page.is_visible("#gmShowCard") and "다시 보기" in page.inner_text("#gmShowCard"))
    page.click("#gmShowCard")
    page.wait_for_timeout(250)
    check(tag + " 모달에서 카드 다시 보기 → 가이드 카드 복귀", page.is_visible("#guideCard") and page.is_visible("#guideOpen"))

    # 바로 체험하기 → 예시 내 이야기 채워지고 결과·훅 5안 즉시 표시
    page.click("#btnGuideTry")
    page.wait_for_selector("#result:not([hidden])", timeout=8000)
    page.wait_for_timeout(700)
    check(tag + " 바로 체험하기 → 예시 3줄 자동 입력",
          "릴스 대본을 30분씩" in page.input_value("#story0") and "완성보다 업로드가 먼저" in page.input_value("#story2"))
    check(tag + " 바로 체험하기 → 결과 4칸 + 훅 5안 즉시 표시 + 빈 화면 안내 숨김",
          page.eval_on_selector_all("#planBlocks .bb", "e=>e.length") == 4
          and page.eval_on_selector_all("#hookList .hook", "e=>e.length") == 5
          and not page.is_visible("#step3Empty"))
    check(tag + " 바로 체험하기 → 레일 3단계 활성", page.get_attribute(".rail-n.on", "data-step") == "3")
    page.click('#guideSteps [data-guide-step="1"]')
    page.wait_for_timeout(500)
    check(tag + " 가이드 ① 카드 클릭 → 1단계로 이동", page.get_attribute(".rail-n.on", "data-step") == "1")
    ok, m = no_hscroll(page)
    check(tag + " 가로 스크롤 0 (가이드 상호작용 후)", ok, m)
    errs = c.errors()
    check(tag + " 콘솔 에러 0건", len(errs) == 0, errs)
    ctx.close()


# ════════════════════════════════════════════════════════════════════════
# L. 실시간 모드 (가짜 카카오 세션 + Edge Function/REST 모킹)
# ════════════════════════════════════════════════════════════════════════
def run_live_flow(browser):
    tag = "[L live-mock]"
    mock = Mock(live=True)
    ctx, page, mk = new_page(browser, 1280, 800, mock=mock, session=SESSION)
    c = Ctx(page)
    page.goto(BASE, wait_until="domcontentloaded")
    page.wait_for_selector("#gateInvite:not([hidden])", timeout=10000)
    check(tag + " 로그인 후 첫 입장 → 초대코드 단계 표시", page.is_visible("#gateInvite") and not page.is_visible("#gateLogin"))
    check(tag + " 초대코드 화면에 카카오 이름/이메일 표시", "김사은" in page.inner_text("#gateUserBox") and "9764kim@naver.com" in page.inner_text("#gateUserBox"))
    page.fill("#gateInviteInput", "WRONG")
    page.click("#gateInviteBtn")
    page.wait_for_timeout(200)
    check(tag + " 틀린 초대코드 → 오류 표시", page.is_visible("#gateInviteErr"))
    page.fill("#gateInviteInput", "aitents1")
    page.click("#gateInviteBtn")
    page.wait_for_selector("#app:not([hidden])", timeout=10000)
    page.wait_for_timeout(900)
    check(tag + " 올바른 초대코드 → 앱 입장", page.is_visible("#app"))
    check(tag + " 첫 진입 30초 사용법 가이드 표시 · 실시간 모드에선 체험 배너 숨김",
          page.is_visible("#guideCard") and page.is_visible("#guideOpen") and not page.is_visible("#guideDemoBanner"))
    check(tag + " 모드 배지 = 실시간 추출 모드", page.inner_text("#modeBadgeTxt").strip() == "실시간 추출 모드", page.inner_text("#modeBadgeTxt"))
    um = page.inner_text("#usageMain")
    check(tag + " 사용량 게이지: 인스타 릴스 오늘 1 / 3회 사용 · 내일 00:00(KST) 초기화",
          "인스타 릴스 오늘" in um and "1 / 3회" in um and "내일 00:00(KST) 초기화" in um, um)
    check(tag + " 게이지 칸 표시(1 / 3회)", page.inner_text("#usIg").strip() == "1 / 3회", page.inner_text("#usIg"))
    check(tag + " 관리자 버튼 표시(관리자 계정)", page.is_visible("#btnAdmin"))
    check(tag + " 사용자 칩 표시", page.is_visible("#userChip") and "김사은" in page.inner_text("#userName"))

    # 1·2단계 입력
    page.fill("#story0", "릴스 대본을 30분씩 고민하다 결국 안 올린 적이 많아요")
    page.fill("#story1", "완벽하게 만들려다 아무것도 못 올리는 게 제일 무서웠어요")
    page.fill("#story2", "완성보다 업로드가 먼저예요. 오늘 1개만 올려 봐요")
    page.fill("#kwInput", "릴스 훅, 대본 쓰기, SNS 성장")
    page.click('#catChips [data-cat="자기계발"]')
    page.fill("#viewsInput", "12만")

    # 실시간 링크 추출 (growth)
    page.fill("#urlInput", "https://www.instagram.com/reel/AbCdEf12345/")
    page.wait_for_timeout(150)
    check(tag + " URL 감지 표시", "인스타 릴스" in page.inner_text("#urlDetect") and "감지" in page.inner_text("#urlDetect"), page.inner_text("#urlDetect"))
    page.click("#btnExtract")
    page.wait_for_selector("#result:not([hidden])", timeout=10000)
    page.wait_for_timeout(800)
    check(tag + " 링크 추출 → 결과 표시", page.is_visible("#result") and "릴스 훅 3초면 조회수 2배" in page.inner_text("#resTitle"))
    check(tag + " 추출 결과: AI 분석 배지 · 분야 · 조회수(요청값 120000 우선)", page.inner_text("#resMode").strip() == "AI 분석" and page.inner_text("#resCat").strip() == "자기계발" and page.input_value("#viewsInput") in ("120000", "12만"))
    tags = page.eval_on_selector_all("#planBlocks .bb-tag", "els => els.map(e => e.textContent)")
    check(tag + " 실시간 추출(성장형) → 4칸 구조", tags == ["훅 · 0~3초", "문제·공감", "핵심 전개·반전", "저장·팔로우 CTA"], tags)
    check(tag + " 추출 후 게이지 2 / 3회", page.inner_text("#usIg").strip() == "2 / 3회", page.inner_text("#usIg"))
    extract_call = [x for x in mock.calls if x[0] == "extract"][-1][1]
    check(tag + " extract 요청에 category·content_type·views_count 포함", extract_call.get("category") == "자기계발" and extract_call.get("content_type") == "growth" and extract_call.get("views_count") == 120000, extract_call)

    # 같은 URL 캐시 → 한도 차감 없음
    page.click("#btnExtract")
    page.wait_for_timeout(700)
    check(tag + " 같은 URL 재추출 → 캐시 토스트(한도 차감 없음)", "캐시" in page.inner_text("#toast"), page.inner_text("#toast"))
    check(tag + " 캐시 후 게이지 그대로 2 / 3회", page.inner_text("#usIg").strip() == "2 / 3회")

    # 다른 URL → 3/3, 그다음 → 429 한도 모달
    page.fill("#urlInput", "https://www.instagram.com/reel/XyZ98765432/")
    page.click("#btnExtract")
    page.wait_for_timeout(700)
    check(tag + " 다른 URL 추출 → 게이지 3 / 3회 · 한도 도달 표시", page.inner_text("#usIg").strip() == "3 / 3회" and "한도 도달" in page.inner_text("#usageMain"), page.inner_text("#usageMain"))
    page.fill("#urlInput", "https://www.instagram.com/reel/QwErTy55555/")
    page.click("#btnExtract")
    page.wait_for_selector("#mOk, #mErrClose", timeout=6000)
    check(tag + " 한도 초과 → 429 안내 모달(내일 00:00 KST)", "오늘 한도를 다 썼어요" in page.inner_text("#modalCard") and "내일 00:00(KST)" in page.inner_text("#modalCard"), page.inner_text("#modalCard")[:120])
    page.click("#mErrClose")
    page.wait_for_timeout(200)

    # AI 훅 변주
    page.click("#btnHooks")
    page.wait_for_timeout(700)
    hk = page.eval_on_selector_all("#hookList .hook .hk-text", "els => els.map(e => e.textContent.trim())")
    note = page.inner_text("#hookModeNote")
    check(tag + " 훅 5안 AI 실시간 변주", len(hk) == 5 and "AI 실시간 변주" in note, (hk, note))
    check(tag + " rewrite 요청에 record_id·my_story·keywords", any(a == "rewrite" and b.get("record_id") == "11111111-2222-3333-4444-555555555555" and len(b.get("my_story") or []) == 3 for a, b in mock.calls))
    check(tag + " 4단계 지시문에 선택한 훅 반영", hk[0] in page.inner_text("#step4Preview"))
    page.select_option("#draftHookSel", "2")
    page.wait_for_timeout(200)
    check(tag + " 4단계 훅 선택 변경 → 지시문 갱신", hk[2] in page.inner_text("#step4Preview"))

    # 아카이브 (공용 뷰)
    page.click('.nv[data-view="archive"]')
    page.wait_for_timeout(700)
    arc_cards = page.eval_on_selector_all("#arcGrid .acard", "els => els.map(e => e.innerText.replace(/\\s+/g,' '))")
    check(tag + " 아카이브(공용 뷰) 3개 표시", len(arc_cards) == 3, len(arc_cards))
    check(tag + " 조회수 순 정렬(32만 → 8.2만 → 1.2만)", "32만" in arc_cards[0] and "8.2만" in arc_cards[1] and "1.2만" in arc_cards[2], [a[:40] for a in arc_cards])
    page.click('#arcSort [data-sort="recent"]')
    page.wait_for_timeout(200)
    arc_cards2 = page.eval_on_selector_all("#arcGrid .acard", "els => els.map(e => e.innerText.replace(/\\s+/g,' '))")
    check(tag + " 최신 순 정렬(대본 30분 고민 버리기 먼저)", "대본 30분 고민 버리기" in arc_cards2[0], arc_cards2[0][:50])
    page.click('#arcCats [data-acat="뷰티"]')
    page.wait_for_timeout(200)
    check(tag + " 아카이브 분야 필터(뷰티) → 1개", page.eval_on_selector_all("#arcGrid .acard", "els => els.length") == 1)
    page.fill("#arcSearch", "쿠션")
    page.wait_for_timeout(200)
    check(tag + " 아카이브 검색(쿠션) → 1개", page.eval_on_selector_all("#arcGrid .acard", "els => els.length") == 1)
    page.click('#arcGrid .acard [data-act="vary"]')
    page.wait_for_timeout(800)
    check(tag + " 아카이브 변주 → 스튜디오 · 3초 훅 5안 생성", page.is_visible("#view-studio") and page.eval_on_selector_all("#hookList .hook .hk-text", "els => els.length") == 5)
    check(tag + " 변주 시 내 이야기 3줄 유지", page.input_value("#story0").startswith("릴스 대본을 30분씩"))

    # 관리자 대시보드
    page.click("#btnAdmin")
    page.wait_for_selector("#view-admin:not([hidden])", timeout=6000)
    page.wait_for_timeout(900)
    usage_rows = page.eval_on_selector_all("#admUsageBody tr", "els => els.map(e => e.innerText.replace(/\\s+/g,' '))")
    check(tag + " 관리자: 오늘 사용량 표(2명)", len(usage_rows) == 2, usage_rows)
    check(tag + " 관리자: 사용량 행에 이름·이메일·한도 표시", any("김사은" in r and "9764kim@naver.com" in r and "2 / 3" in r for r in usage_rows), usage_rows)
    log_rows = page.eval_on_selector_all("#admLogBody tr", "els => els.map(e => e.innerText.replace(/\\s+/g,' '))")
    check(tag + " 관리자: 최근 추출 기록 표(2건) + 분야", len(log_rows) == 2 and any("뷰티" in r for r in log_rows), log_rows)
    with page.expect_download(timeout=8000) as dl1:
        page.click("#btnAdminCsvUsage")
    d1 = dl1.value
    check(tag + " 사용량 CSV 다운로드", "reels_usage_" in d1.suggested_filename and d1.suggested_filename.endswith(".csv"), d1.suggested_filename)
    csv1 = open(d1.path(), encoding="utf-8-sig").read()
    check(tag + " 사용량 CSV 헤더·행", "인스타 릴스" in csv1 and "김사은" in csv1 and len(csv1.splitlines()) >= 3)
    with page.expect_download(timeout=8000) as dl2:
        page.click("#btnAdminCsvLog")
    d2 = dl2.value
    csv2 = open(d2.path(), encoding="utf-8-sig").read()
    check(tag + " 추출 기록 CSV 다운로드 + 내용", d2.suggested_filename.startswith("reels_scripts_log_") and "뷰티" in csv2 and "https://www.instagram.com/reel/ABC123xyz/" in csv2, d2.suggested_filename)

    # 관리자 설정: 뮤즈 URL
    page.click("#btnSettings")
    page.wait_for_selector("#setMuseUrl", timeout=4000)
    page.fill("#setMuseUrl", "https://muse.example.com/upload-dashboard")
    page.click("#setSaveMuse")
    page.wait_for_timeout(300)
    page.click("#btnMuse")
    page.wait_for_selector("#museLink", timeout=4000)
    href = page.get_attribute("#museLink", "href")
    check(tag + " 관리자 뮤즈 URL 저장 → 모달 바로가기 링크", href == "https://muse.example.com/upload-dashboard", href)
    page.click("#museClose")
    page.wait_for_timeout(150)

    ok, m = no_hscroll(page)
    check(tag + " 가로 스크롤 0 (관리자 뷰)", ok, m)
    errs = c.errors()
    check(tag + " 콘솔 에러 0건", len(errs) == 0, errs)

    # 로그아웃 → 게이트로
    page.click("#btnSettings")
    page.wait_for_selector("#setLogout", timeout=4000)
    page.click("#setLogout")
    page.wait_for_timeout(600)
    check(tag + " 로그아웃 → 카카오 로그인 게이트", page.is_visible("#gateLogin") and not page.is_visible("#app"))
    ctx.close()


# ════════════════════════════════════════════════════════════════════════
# R. 라이브 (GitHub Pages) — CI_LIVE=1 일 때만
# ════════════════════════════════════════════════════════════════════════
def run_live_site(browser):
    tag = "[R 라이브]"
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    page = ctx.new_page()
    c = Ctx(page)
    page.goto(LIVE_URL, wait_until="domcontentloaded")
    page.wait_for_selector("#gateKakaoBtn", timeout=20000)
    page.wait_for_timeout(800)
    check(tag + " 게이트 표시 + 카카오 버튼", page.is_visible("#gateKakaoBtn") and page.is_visible("#gateDemoBtn"))
    page.click("#gateDemoBtn")
    page.wait_for_selector("#app:not([hidden])", timeout=10000)
    page.wait_for_timeout(2500)
    check(tag + " 체험 모드 진입 · 데모 배지", page.is_visible("#app") and page.inner_text("#modeBadgeTxt").strip() == "데모·수동 모드", page.inner_text("#modeBadgeTxt"))
    page.click("#btnSample")
    page.wait_for_selector("#result:not([hidden])", timeout=10000)
    page.wait_for_timeout(900)
    check(tag + " 샘플 → 4단 결과 + 훅 5안",
          page.eval_on_selector_all("#planBlocks .bb", "e=>e.length") == 4 and page.eval_on_selector_all("#hookList .hook", "e=>e.length") == 5)
    page.reload(wait_until="domcontentloaded")
    page.wait_for_selector("#app:not([hidden])", timeout=10000)
    page.wait_for_timeout(800)
    check(tag + " 새로고침 후 보관함 유지", page.inner_text("#navLibCount").strip() == "1", page.inner_text("#navLibCount"))
    ok, m = no_hscroll(page)
    check(tag + " 가로 스크롤 0 (라이브)", ok, m)
    errs = c.errors()
    js_errs = [e for e in errs if "Failed to load resource" not in e and "CORS policy" not in e and "net::ERR_FAILED" not in e]
    check(tag + " JS 콘솔 에러 0건", len(js_errs) == 0, js_errs)
    print("  (라이브 네트워크 로그 — Edge Function 미배포 시 예상됨):", [e[:110] for e in errs][:3])
    page.evaluate("() => window.scrollTo(0, 0)")
    page.screenshot(path=os.path.join(DL, "reels_script_hub_live.png"), full_page=True)
    ctx.close()
    # 모바일에서 라이브 가로 스크롤 0
    ctx2 = browser.new_context(viewport={"width": 390, "height": 844})
    p2 = ctx2.new_page()
    p2.goto(LIVE_URL, wait_until="domcontentloaded")
    p2.wait_for_selector("#gateKakaoBtn", timeout=20000)
    p2.click("#gateDemoBtn")
    p2.wait_for_selector("#app:not([hidden])", timeout=10000)
    p2.wait_for_timeout(2000)
    ok, m = no_hscroll(p2)
    check(tag + " 모바일(390) 가로 스크롤 0 (라이브)", ok, m)
    ctx2.close()


# ════════════════════════════════════════════════════════════════════════
# main
# ════════════════════════════════════════════════════════════════════════
def serve():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=HERE)

    class S(http.server.ThreadingHTTPServer):
        allow_reuse_address = True

    srv = S(("127.0.0.1", PORT), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def main():
    secret_scan()
    srv = serve()
    shutdown_log = http.server.SimpleHTTPRequestHandler.log_message
    http.server.SimpleHTTPRequestHandler.log_message = lambda *a, **k: None
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(args=["--disable-dev-shm-usage"])

            # ── 데스크톱 1280×800 (데모/체험) ──
            ctx, page, mk = new_page(b, 1280, 800, live=False)
            run_demo_flow(page, "[D 1280]", shots=os.path.join(DL, "reels_script_hub_desktop.png"))
            ctx.close()

            # ── 모바일 390×844 (데모/체험) ──
            ctx, page, mk = new_page(b, 390, 844, live=False)
            run_demo_flow(page, "[M 390]", shots=os.path.join(DL, "reels_script_hub_mobile.png"))
            # 모바일 레일 2열 배치 확인
            cols = page.evaluate("() => getComputedStyle(document.getElementById('rail')).gridTemplateColumns.split(' ').length")
            check("[M 390] 레일 2열 그리드", cols == 2, cols)
            ctx.close()

            # ── 실시간 모드 모킹 ──
            run_live_flow(b)

            # ── 첫 화면 가이드 (게이트 3컷 · 30초 사용법 · ? 가이드 모달 · 바로 체험) ──
            run_guide_flow(b, "desktop", 1280, 800, (
                os.path.join(DL, "reels_script_hub_guide_desktop_gate.png"),
                os.path.join(DL, "reels_script_hub_guide_desktop_app.png")))
            run_guide_flow(b, "mobile", 390, 844, (
                os.path.join(DL, "reels_script_hub_guide_mobile_gate.png"),
                os.path.join(DL, "reels_script_hub_guide_mobile_app.png")))

            # ── 라이브 사이트 ──
            if os.environ.get("CI_LIVE") == "1":
                run_live_site(b)

            b.close()
    except Exception:
        traceback.print_exc()
        check("검증 스크립트 예외 없음", False, traceback.format_exc()[-800:])
    finally:
        srv.shutdown()
        http.server.SimpleHTTPRequestHandler.log_message = shutdown_log

    passed = sum(1 for _, ok, _ in results if ok)
    failed = [(n, d) for n, ok, d in results if not ok]
    print("\n══════════════════════════════════════════")
    print("결과: %d / %d PASS" % (passed, len(results)))
    for n, d in failed:
        print("  FAIL:", n, "|", d[:300])
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
