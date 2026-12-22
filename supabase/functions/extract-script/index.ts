/**
 * extract-script — 에이텐츠(AI X Contents) 스터디 1기 · 대본·기획본 추출기 (reels-script-hub) Edge Function
 *
 *   POST /functions/v1/extract-script            (action 별 라우팅)
 *   GET  /functions/v1/extract-script?action=health
 *
 *   body: { action: "extract" | "breakdown" | "rewrite" | "usage" | "list" | "delete" | "health", ... }
 *   헤더:  Authorization: Bearer <카카오 로그인 Supabase JWT>
 *          x-invite-code: <초대코드>   (서버 env AITENTS_INVITE_CODE 와 비교)
 *
 *   인증: Supabase Auth(JWT) → user.id 기준으로 사용량/기록 저장 (초대코드 게이트는 보조).
 *   한도: 인스타 릴스 하루 INSTAGRAM_DAILY_LIMIT(기본 3, 최대 5) · 유튜브 YOUTUBE_DAILY_LIMIT(기본 5)
 *         · 직접 붙여넣기 MANUAL_DAILY_LIMIT(기본 10) — KST(UTC+9) 자정 리셋, reels_usage_daily 에 원자적 기록.
 *   캐시: 같은 source_url 이 이미 추출돼 있으면 외부 API 호출·한도 차감 없이 반환 (cached: true).
 *
 *   비밀 키는 전부 Deno.env.get(...) 로만 읽는다. 하드코딩 금지.
 *
 *   배포:
 *     npx supabase functions deploy extract-script --no-verify-jwt --project-ref bdppkxapsetbbjjpqmah
 *     npx supabase secrets set OPENAI_API_KEY=... APIFY_TOKEN=... AITENTS_INVITE_CODE=...
 */

const CORS: Record<string, string> = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type, x-invite-code",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Max-Age": "86400",
};

const BROWSER_UA =
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36";
const MAX_MEDIA_BYTES = 24 * 1024 * 1024; // Whisper 업로드 한도 25MB
const VERSION = "1.2.0";
const CATEGORIES = ["자기계발", "뷰티", "운동", "부업·수익화", "공예·예술", "트렌드", "기타"];
function normCategory(v: unknown): string {
  const s = String(v || "").trim();
  return CATEGORIES.includes(s) ? s : "기타";
}
function normContentType(v: unknown): "growth" | "conversion" {
  return String(v || "").toLowerCase() === "conversion" ? "conversion" : "growth";
}
function normViews(v: unknown): number | null {
  const n = Number(v);
  if (!Number.isFinite(n) || n <= 0) return null;
  return Math.min(Math.round(n), 9_000_000_000);
}

/* ───────────────────────── env ───────────────────────── */
function env(name: string, fallback = ""): string {
  try {
    const v = Deno.env.get(name);
    return (v === undefined || v === null ? fallback : String(v)).trim();
  } catch {
    return fallback;
  }
}
function getServiceKey(): string {
  const direct = env("SUPABASE_SERVICE_ROLE_KEY");
  if (direct) return direct;
  const raw = env("SUPABASE_SECRET_KEYS");
  if (!raw) return "";
  try {
    const parsed = JSON.parse(raw);
    if (parsed && typeof parsed === "object") {
      for (const k of Object.keys(parsed)) {
        const v = (parsed as Record<string, unknown>)[k];
        if (typeof v === "string" && v) return v;
        if (v && typeof v === "object" && typeof (v as Record<string, unknown>).value === "string") return String((v as Record<string, unknown>).value);
      }
    }
  } catch { /* ignore */ }
  return raw.startsWith("sb_") ? raw : "";
}
function hasDb(): boolean { return !!env("SUPABASE_URL") && !!getServiceKey(); }
function igLimit(): number { return clampInt(env("INSTAGRAM_DAILY_LIMIT", "3"), 1, 5, 3); }
function ytLimit(): number { return clampInt(env("YOUTUBE_DAILY_LIMIT", "5"), 1, 20, 5); }
function manualLimit(): number { return clampInt(env("MANUAL_DAILY_LIMIT", "10"), 1, 50, 10); }
function clampInt(raw: string, min: number, max: number, fallback: number): number {
  const n = parseInt(raw, 10);
  if (!Number.isFinite(n)) return fallback;
  return Math.max(min, Math.min(max, n));
}
function platformLimit(platform: string): number {
  if (platform === "instagram") return igLimit();
  if (platform === "youtube") return ytLimit();
  return manualLimit();
}
const PLATFORM_LABEL: Record<string, string> = { instagram: "인스타 릴스", youtube: "유튜브", manual: "직접 붙여넣기" };

/* ───────────────────────── 공통 ───────────────────────── */
class HttpError extends Error {
  status: number; code: string; hint?: string;
  constructor(status: number, code: string, message: string, hint?: string) {
    super(message); this.status = status; this.code = code; this.hint = hint;
  }
}
function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { ...CORS, "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" },
  });
}
function pad2(n: number): string { return n < 10 ? "0" + n : String(n); }
function fmtTime(sec: number): string {
  const s = Math.max(0, Math.round(Number(sec) || 0));
  return pad2(Math.floor(s / 60)) + ":" + pad2(s % 60);
}
/** KST(UTC+9) 기준 오늘 날짜 YYYY-MM-DD */
function kstDate(d = new Date()): string {
  const k = new Date(d.getTime() + 9 * 3600 * 1000);
  return `${k.getUTCFullYear()}-${pad2(k.getUTCMonth() + 1)}-${pad2(k.getUTCDate())}`;
}
/** KST 다음 날 00:00 의 UTC ISO 시각 */
function nextResetIso(dateStr: string): string {
  const start = new Date(`${dateStr}T00:00:00+09:00`).getTime();
  return new Date(start + 24 * 3600 * 1000).toISOString();
}

/* ───────────────────────── DB (PostgREST · service_role) ───────────────────────── */
function sbBase(): string {
  const b = env("SUPABASE_URL");
  if (!b) throw new HttpError(500, "NO_SUPABASE", "SUPABASE_URL 이 없어요.");
  return b;
}
function sbHeaders(extra: Record<string, string> = {}): Record<string, string> {
  const k = getServiceKey();
  if (!k) throw new HttpError(500, "NO_SERVICE_KEY", "SUPABASE_SERVICE_ROLE_KEY 가 없어요. Supabase 프로젝트 env를 확인해 주세요.");
  return { apikey: k, Authorization: `Bearer ${k}`, "Content-Type": "application/json", ...extra };
}
async function sbFetch(path: string, init: RequestInit = {}): Promise<{ ok: boolean; status: number; data: any }> {
  const res = await fetch(`${sbBase()}/rest/v1/${path}`, {
    ...init,
    headers: { ...sbHeaders(), ...((init.headers as Record<string, string>) || {}) },
  });
  const text = await res.text();
  let data: any = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  return { ok: res.ok, status: res.status, data };
}

type User = { id: string; email: string; name: string; token: string };

async function requireUser(req: Request): Promise<User> {
  const auth = req.headers.get("authorization") || "";
  const token = auth.toLowerCase().startsWith("bearer ") ? auth.slice(7).trim() : "";
  if (!token) throw new HttpError(401, "AUTH_REQUIRED", "카카오 로그인이 필요해요. 로그인 후 다시 시도해 주세요.");
  const key = getServiceKey() || env("SUPABASE_ANON_KEY");
  let res: Response;
  try {
    res = await fetch(`${sbBase()}/auth/v1/user`, { headers: { apikey: key, Authorization: `Bearer ${token}` } });
  } catch {
    throw new HttpError(502, "AUTH_UNREACHABLE", "로그인 서버에 연결하지 못했어요. 잠시 뒤 다시 시도해 주세요.");
  }
  if (!res.ok) throw new HttpError(401, "AUTH_REQUIRED", "로그인이 만료됐어요. 다시 카카오 로그인해 주세요.");
  const u: any = await res.json().catch(() => null);
  if (!u || !u.id) throw new HttpError(401, "AUTH_REQUIRED", "로그인 정보를 확인할 수 없어요.");
  const meta = u.user_metadata || {};
  const email = String(u.email || meta.email || "");
  const name = String(meta.name || meta.full_name || meta.nickname || meta.preferred_username || (email ? email.split("@")[0] : "") || "카카오 사용자");
  return { id: String(u.id), email, name, token };
}

/* ───────────────────────── 사용량 ───────────────────────── */
async function getUsageRow(userId: string, date: string, platform: string): Promise<number> {
  if (!hasDb()) return 0;
  const r = await sbFetch(`reels_usage_daily?select=count&user_id=eq.${encodeURIComponent(userId)}&usage_date=eq.${date}&platform=eq.${platform}&limit=1`);
  if (!r.ok || !Array.isArray(r.data) || !r.data.length) return 0;
  return Number(r.data[0].count) || 0;
}
async function getUsageSummary(userId: string) {
  const date = kstDate();
  const [ig, yt, mn] = await Promise.all([
    getUsageRow(userId, date, "instagram"),
    getUsageRow(userId, date, "youtube"),
    getUsageRow(userId, date, "manual"),
  ]);
  return {
    date,
    resets_at: nextResetIso(date),
    reset_label: "매일 00:00 (KST)",
    limits: { instagram: igLimit(), youtube: ytLimit(), manual: manualLimit() },
    usage: { instagram: ig, youtube: yt, manual: mn },
  };
}
/** 원자적 차감: reels_usage_daily 를 count < limit 일 때만 +1 (RPC) */
async function consumeUsage(userId: string, date: string, platform: string, limit: number): Promise<{ allowed: boolean; used: number }> {
  if (!hasDb()) return { allowed: true, used: 0 };
  const r = await fetch(`${sbBase()}/rest/v1/rpc/reels_consume_usage`, {
    method: "POST",
    headers: sbHeaders(),
    body: JSON.stringify({ p_user_id: userId, p_usage_date: date, p_platform: platform, p_limit: limit }),
  });
  const data: any = await r.json().catch(() => null);
  const row = Array.isArray(data) ? data[0] : data;
  if (!r.ok || !row) {
    throw new HttpError(500, "USAGE_RPC", "사용량 기록에 실패했어요. supabase_setup.sql을 실행했는지 확인해 주세요.");
  }
  return { allowed: !!row.allowed, used: Number(row.used) || 0 };
}
async function refundUsage(userId: string, date: string, platform: string): Promise<void> {
  if (!hasDb()) return;
  try {
    await fetch(`${sbBase()}/rest/v1/rpc/reels_refund_usage`, {
      method: "POST",
      headers: sbHeaders(),
      body: JSON.stringify({ p_user_id: userId, p_usage_date: date, p_platform: platform }),
    });
  } catch { /* ignore */ }
}
function limitError(platform: string, limit: number): HttpError {
  const label = PLATFORM_LABEL[platform] || "오늘";
  return new HttpError(
    429, "DAILY_LIMIT",
    `오늘 ${label} 한도(${limit}건)를 다 썼어요. 내일 00:00(KST)에 다시 열려요.`,
    `${label}는 하루 ${limit}건까지 뽑을 수 있어요. 같은 링크를 다시 뽑으면(캐시) 한도 차감 없이 열리고, ‘직접 대본 붙여넣기’도 계속 쓸 수 있어요.`,
  );
}

/* ───────────────────────── URL 판별 ───────────────────────── */
type UrlInfo = { platform: "instagram" | "youtube"; id: string; kind: string; canonical: string };

function detectUrl(input: string): UrlInfo | null {
  const raw = String(input || "").trim();
  if (!raw) return null;
  let u: URL;
  try { u = new URL(raw); } catch { return null; }
  const host = u.hostname.toLowerCase().replace(/^(www|m)\./, "");
  if (/(^|\.)instagram\.com$|(^|\.)instagr\.am$/.test(host)) {
    const m = u.pathname.match(/\/(reel|reels|p|tv)\/([A-Za-z0-9_-]{5,})/i);
    if (!m) return null;
    const kind = m[1].toLowerCase() === "p" ? "p" : "reel";
    const id = m[2];
    return { platform: "instagram", id, kind, canonical: `https://www.instagram.com/${kind}/${id}/` };
  }
  if (/(^|\.)youtube\.com$|(^|\.)youtu\.be$/.test(host)) {
    let id = "";
    if (host === "youtu.be") id = u.pathname.split("/").filter(Boolean)[0] || "";
    else if (u.searchParams.get("v")) id = u.searchParams.get("v") || "";
    else {
      const m = u.pathname.match(/\/(shorts|live|embed)\/([A-Za-z0-9_-]{6,})/);
      if (m) id = m[2];
    }
    if (!/^[A-Za-z0-9_-]{6,}$/.test(id)) return null;
    const kind = u.pathname.includes("/shorts/") ? "shorts" : "video";
    return { platform: "youtube", id, kind, canonical: `https://www.youtube.com/watch?v=${id}` };
  }
  return null;
}

/* ───────────────────────── 세그먼트 유틸 ───────────────────────── */
type Seg = { t: string; text: string; start: number; dur: number };

function splitSentences(text: string): string[] {
  let t = String(text || "").replace(/\r/g, "").replace(/[ \t]+/g, " ").trim();
  if (!t) return [];
  t = t.replace(/\[\d{1,2}:\d{2}(?::\d{2})?\]/g, " ");
  const out: string[] = [];
  for (const line of t.split(/\n+/)) {
    const l = line.trim();
    if (!l) continue;
    const parts = l.match(/[^.!?…。！？]+[.!?…。！？"'”’\)\]]*|[^.!?…。！？]+$/g) || [l];
    for (const p0 of parts) {
      const p = p0.replace(/\s+/g, " ").trim();
      if (p && p.replace(/[^\w가-힣]/g, "").length > 0) out.push(p);
    }
  }
  return out;
}
function estimateSegments(text: string): Seg[] {
  const sents = splitSentences(text);
  const out: Seg[] = [];
  let t = 0;
  for (const s of sents) {
    out.push({ t: fmtTime(t), text: s, start: t, dur: Math.max(1.6, s.length / 5.4) });
    t += Math.max(1.6, s.length / 5.4);
  }
  return out;
}
function parseSegmentsFromRaw(raw: string): Seg[] {
  const out: Seg[] = [];
  const lines = String(raw || "").split(/\n+/);
  const re = /^\[(\d{1,2}:\d{2})\]\s*(.+)$/;
  let found = false;
  for (const line of lines) {
    const m = line.trim().match(re);
    if (!m) continue;
    found = true;
    const [mm, ss] = m[1].split(":").map((x) => parseInt(x, 10));
    out.push({ t: m[1], text: m[2].trim(), start: mm * 60 + ss, dur: 0 });
  }
  return found ? out : [];
}

/* ───────────────────────── 레코드 정규화 ───────────────────────── */
function normalizeBreakdown(raw: any, fallbackType?: string) {
  const sec = (v: any) => {
    if (v == null) return { text: "", type: "", why: "" };
    if (typeof v === "string") return { text: v.trim(), type: "", why: "" };
    return { text: String(v.text || "").trim(), type: String(v.type || "").trim(), why: String(v.why || "").trim() };
  };
  const kw = Array.isArray(raw?.keywords) ? raw.keywords.map((k: any) => String(k || "").trim()).filter(Boolean).slice(0, 6) : [];
  const ct = String(raw?.content_type || "").toLowerCase() === "conversion" || String(raw?.content_type || "").toLowerCase() === "growth"
    ? String(raw.content_type).toLowerCase()
    : normContentType(fallbackType);
  // 구버전(body/trust만 있는 breakdown)도 안전하게: body가 남아 있으면 content type에 맞는 칸으로 옮긴다
  const legacyBody = sec(raw?.body);
  const problem = sec(raw?.problem);
  const twist = sec(raw?.twist);
  const trust = sec(raw?.trust);
  if (ct === "growth") {
    if (!problem.text && !twist.text && legacyBody.text) problem.text = legacyBody.text;
  } else {
    if (!trust.text && (legacyBody.text || problem.text || twist.text)) {
      trust.text = [legacyBody.text, problem.text, twist.text].filter(Boolean).join(" ");
    }
  }
  return {
    content_type: ct,
    hook: sec(raw?.hook), problem, twist, trust, cta: sec(raw?.cta),
    summary: String(raw?.summary || "").trim(), keywords: kw,
  };
}
function normalizeRecord(row: any) {
  const raw = String(row?.raw_script || "");
  const ct = normContentType(row?.content_type || row?.breakdown?.content_type);
  return {
    id: String(row?.id || ""),
    user_id: row?.user_id || null,
    user_email: row?.user_email || null,
    user_name: row?.user_name || null,
    platform: String(row?.platform || "other"),
    source_url: row?.source_url || "",
    title: row?.title || "",
    raw_script: raw,
    segments: parseSegmentsFromRaw(raw),
    breakdown: normalizeBreakdown(row?.breakdown, ct),
    category: normCategory(row?.category),
    content_type: ct,
    views_count: row?.views_count == null ? null : (Number(row.views_count) || 0),
    is_shared_archive: row?.is_shared_archive !== false,
    my_story: row?.my_story || "",
    hooks: Array.isArray(row?.hooks) ? row.hooks : [],
    cached_from: row?.cached_from || null,
    created_at: row?.created_at || new Date().toISOString(),
  };
}

/* ───────────────────────── OpenAI (Chat Completions) ───────────────────────── */
function parseJsonLoose(content: string): any {
  if (!content) return {};
  let s = content.trim();
  s = s.replace(/^```(?:json)?\s*/i, "").replace(/\s*```$/i, "").trim();
  try { return JSON.parse(s); } catch { /* fallthrough */ }
  const i = s.indexOf("{");
  const j = s.lastIndexOf("}");
  if (i >= 0 && j > i) {
    try { return JSON.parse(s.slice(i, j + 1)); } catch { /* ignore */ }
  }
  throw new HttpError(502, "AI_BAD_JSON", "AI 응답을 해석하지 못했어요. 다시 시도해 주세요.");
}
async function chatJSON(system: string, user: string): Promise<any> {
  const apiKey = env("OPENAI_API_KEY");
  if (!apiKey) throw new HttpError(503, "NO_OPENAI", "OPENAI_API_KEY 가 설정되지 않았어요.");
  const model = env("OPENAI_MODEL", "gpt-6-luna");
  const call = async (withFormat: boolean) => {
    const payload: Record<string, unknown> = {
      model,
      messages: [{ role: "system", content: system }, { role: "user", content: user }],
    };
    if (withFormat) payload.response_format = { type: "json_object" };
    const res = await fetch("https://api.openai.com/v1/chat/completions", {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${apiKey}` },
      body: JSON.stringify(payload),
    });
    const data: any = await res.json().catch(() => null);
    return { res, data };
  };
  let { res, data } = await call(true);
  if (!res.ok && res.status === 400 && /response_format|json_object/i.test(JSON.stringify(data || ""))) {
    ({ res, data } = await call(false));
  }
  if (!res.ok) {
    const msg = data?.error?.message || `OpenAI ${res.status}`;
    throw new HttpError(502, "AI_FAILED", `AI 분석에 실패했어요: ${String(msg).slice(0, 200)}`, "잠시 뒤 다시 시도해 주세요.");
  }
  const content = String(data?.choices?.[0]?.message?.content || "").trim();
  return parseJsonLoose(content);
}

function breakdownSystem(contentType: "growth" | "conversion"): string {
  const base = `너는 한국 숏폼(인스타 릴스·유튜브 쇼츠·유튜브 영상) 대본을 분석하는 전문가다.
반드시 아래 키의 JSON 객체만 출력한다. 설명 문장, 코드펜스 없이 JSON만.
공통: "hook" = 0~3초 첫 문장(원문 그대로, 필요하면 첫 1~2문장까지), "type" = 질문형|숫자형|고백형|손실 경고형|반전형|선언형|기타 중 하나, "why" = 이 훅이 왜 스크롤을 멈추게 하는지 한 문장. "summary" = 이 대본의 구조를 한 줄로. "keywords" = 대본 주제를 나타내는 한국어 검색 키워드 3~5개(2~12글자). "cta" = 마지막 CTA 문장을 원문 그대로(없으면 빈 문자열). 모든 섹션은 원문 문장을 최대한 그대로 보존하고 지어내지 않는다.`;
  if (contentType === "conversion") {
    return base + `
콘텐츠 목적: 구매 전환형(후·신·씨) — 3칸 구조다.
{
  "content_type": "conversion",
  "hook":  { "text": "...", "type": "...", "why": "..." },
  "trust": { "text": "신뢰·증거(경험·수치·사례·후기·본문 정보) 문장을 원문 그대로 이어 붙이기" },
  "cta":   { "text": "신청·댓글 CTA 문장(원문 그대로, 없으면 빈 문자열)" },
  "summary": "...",
  "keywords": ["..."]
}`;
  }
  return base + `
콘텐츠 목적: 조회수·성장형 — 4칸 구조다.
{
  "content_type": "growth",
  "hook":    { "text": "...", "type": "...", "why": "..." },
  "problem": { "text": "문제·공감(시청자 고민·공감 문장) 원문 그대로 이어 붙이기" },
  "twist":   { "text": "핵심 전개·반전(방법·전환·결과 문장) 원문 그대로 이어 붙이기. 없으면 빈 문자열" },
  "cta":     { "text": "저장·팔로우 CTA 문장(원문 그대로, 없으면 빈 문자열)" },
  "summary": "...",
  "keywords": ["..."]
}`;
}

async function aiBreakdown(script: string, title: string, platform: string, contentType: "growth" | "conversion") {
  const user = `제목: ${title || "(없음)"}\n플랫폼: ${platform}\n콘텐츠 목적: ${contentType === "conversion" ? "구매 전환형 (후·신·씨)" : "조회수·성장형"}\n\n대본:\n${script.slice(0, 12000)}`;
  const out = await chatJSON(breakdownSystem(contentType), user);
  const bd = normalizeBreakdown(out, contentType);
  bd.content_type = contentType;
  if (!bd.hook.text && script.trim()) bd.hook = { text: script.trim().split(/\n+/)[0].slice(0, 120), type: "기타", why: "" };
  return bd;
}

const REWRITE_SYSTEM = `너는 한국 숏폼 대본을 고치는 카피라이터다. 떡상 대본의 '초반 3초 훅 구조'만 남기고, 본문은 수강생의 '내 이야기 3줄'로 고정한다.
반드시 아래 키의 JSON 객체만 출력한다. 설명 문장, 코드펜스 없이 JSON만.
{
  "hooks": [
    { "style": "질문형|숫자형|고백형|손실 경고형|반전형", "text": "초반 3초에 말할 훅 1~2문장(32자 안팎)", "reason": "왜 통하는지 한 줄" }
  ],
  "body_fixed": "내 이야기 3줄을 자연스러운 1인칭 나레이션으로 다듬은 고정 본문(원문 본문 구조 유지, 3~5문장)",
  "full_draft": "1번 훅 + body_fixed + 마무리 CTA를 합친 완성 대본"
}
규칙:
- hooks 는 정확히 5개, style 은 서로 달라야 한다(질문형, 숫자형, 고백형, 손실 경고형, 반전형 각 1개).
- 훅은 모두 입으로 말했을 때 3초 안에 끝나야 한다. 과장·거짓 수치를 만들지 않는다.
- 수강생의 내 이야기(경험·결과·시청자 보상)와 키워드를 훅에 최소 1개씩 자연스럽게 녹인다.
- 'AI 같은 말투'(~해보세요, ~할 수 있습니다, ~하는 방법에 대해)를 쓰지 않는다. 구어체.
- full_draft 의 CTA는 원문 CTA가 있으면 그 의미를 살리고, 없으면 저장·댓글을 부르는 짧은 한 문장.`;

async function aiRewrite(args: { story: string[]; keywords: string[]; breakdown: any; rawScript: string; contentType?: string; category?: string }) {
  const bd = normalizeBreakdown(args.breakdown, args.contentType);
  const user = [
    `[콘텐츠 목적] ${bd.content_type === "conversion" ? "구매 전환형 (후킹 → 신뢰·증거 → 신청·댓글 CTA)" : "조회수·성장형 (훅 → 문제·공감 → 핵심 전개·반전 → 저장·팔로우 CTA)"}${args.category ? ` · [분야] ${args.category}` : ""}`,
    `[원문 훅] (${bd.hook.type || "유형 미상"}) ${bd.hook.text || "(없음)"}`, 
    `[원문 훅이 먹히는 이유] ${bd.hook.why || "(없음)"}`,
    `[원문 구조 요약] ${bd.summary || "(없음)"}`,
    `[원문 CTA] ${bd.cta.text || "(없음)"}`,
    `[원문 대본 참고용] ${args.rawScript.slice(0, 4000)}`,
    "",
    "[내 이야기 3줄]",
    `1. ${args.story[0] || ""}`,
    `2. ${args.story[1] || ""}`,
    `3. ${args.story[2] || ""}`,
    "",
    `[키워드] ${args.keywords.join(", ") || "(없음)"}`,
  ].join("\n");
  const out = await chatJSON(REWRITE_SYSTEM, user);
  const styles = ["질문형", "숫자형", "고백형", "손실 경고형", "반전형"];
  const hooks = (Array.isArray(out?.hooks) ? out.hooks : [])
    .map((h: any, i: number) => ({
      style: String(h?.style || styles[i] || "변주").trim(),
      text: String(h?.text || "").trim(),
      reason: String(h?.reason || "").trim(),
    }))
    .filter((h: any) => h.text)
    .slice(0, 5);
  if (!hooks.length) throw new HttpError(502, "AI_EMPTY", "AI가 훅을 만들지 못했어요. 다시 시도해 주세요.");
  return {
    hooks,
    body_fixed: String(out?.body_fixed || "").trim(),
    full_draft: String(out?.full_draft || "").trim(),
  };
}

/* ───────────────────────── YouTube ───────────────────────── */
async function youtubeTitle(id: string, canonical: string): Promise<string> {
  try {
    const r = await fetch(`https://www.youtube.com/oembed?url=${encodeURIComponent(canonical)}&format=json`, { headers: { "User-Agent": BROWSER_UA } });
    if (r.ok) {
      const d: any = await r.json();
      if (d?.title) return String(d.title).slice(0, 140);
    }
  } catch { /* ignore */ }
  return `유튜브 영상 ${id}`;
}

function decodeEntities(s: string): string {
  return s
    .replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"').replace(/&#0?39;|&apos;/g, "'")
    .replace(/&#x([0-9a-f]+);/gi, (_, h) => String.fromCodePoint(parseInt(h, 16)))
    .replace(/&#(\d+);/g, (_, d) => String.fromCodePoint(parseInt(d, 10)));
}

function mergeChunks(items: { start: number; dur: number; text: string }[]): Seg[] {
  const out: Seg[] = [];
  let cur: { start: number; end: number; text: string } | null = null;
  const flush = () => {
    if (!cur) return;
    const text = cur.text.replace(/\s+/g, " ").trim();
    if (text) out.push({ t: fmtTime(cur.start), text, start: cur.start, dur: Math.max(0.5, cur.end - cur.start) });
    cur = null;
  };
  for (const it of items) {
    const start = Number(it.start) || 0;
    const end = start + (Number(it.dur) || 0);
    const text = String(it.text || "").replace(/\n/g, " ");
    if (!text.trim()) continue;
    if (!cur) cur = { start, end, text };
    else if ((end - cur.start) <= 9000 && (cur.text.length + text.length) <= 100) { cur.text += " " + text; cur.end = end; }
    else { flush(); cur = { start, end, text }; }
    if (cur && /[.!?…]\s*$/.test(text.trim())) flush();
  }
  flush();
  return out.slice(0, 200);
}

function parseJson3(j: any): Seg[] {
  const events: any[] = Array.isArray(j?.events) ? j.events : [];
  const items: { start: number; dur: number; text: string }[] = [];
  for (const ev of events) {
    if (!ev || !Array.isArray(ev.segs)) continue;
    const text = ev.segs.map((s: any) => String(s?.utf8 || "")).join("").replace(/\n/g, " ");
    if (!text.trim()) continue;
    const start = (Number(ev.tStartMs) || 0) / 1000;
    const dur = (Number(ev.dDurationMs) || 0) / 1000;
    items.push({ start, dur, text });
  }
  return mergeChunks(items);
}

function parseTimedTextXml(xml: string): Seg[] {
  const items: { start: number; dur: number; text: string }[] = [];
  const re = /<text[^>]*\bstart="([\d.]+)"[^>]*\bdur="([\d.]+)"[^>]*>([\s\S]*?)<\/text>/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(xml)) !== null) {
    const text = decodeEntities(m[3].replace(/<[^>]+>/g, " ")).replace(/\s+/g, " ").trim();
    if (!text) continue;
    items.push({ start: Number(m[1]) || 0, dur: Number(m[2]) || 0, text });
  }
  return mergeChunks(items);
}

async function youtubeTimedText(id: string): Promise<{ segments: Seg[]; views: number | null } | null> {
  let html = "";
  try {
    const res = await fetch(`https://www.youtube.com/watch?v=${id}&hl=ko&gl=KR&has_verified=1&bpctr=9999999999`, {
      headers: { "User-Agent": BROWSER_UA, "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.6", Accept: "text/html,application/xhtml+xml" },
    });
    if (!res.ok) return null;
    html = await res.text();
  } catch { return null; }
  let views: number | null = null;
  const vm = html.match(/"viewCount"\s*:\s*"(\d+)"/);
  if (vm) views = Number(vm[1]) || null;
  const m = html.match(/"captionTracks"\s*:\s*(\[(?:[^\]\\]|\\.)*\])/);
  if (!m) return null;
  let tracks: any[] = [];
  try { tracks = JSON.parse(m[1]); } catch { return null; }
  if (!Array.isArray(tracks) || !tracks.length) return null;
  const pick =
    tracks.find((t) => /^ko(?:-|$)/i.test(String(t.languageCode || ""))) ||
    tracks.find((t) => /^ko/i.test(String(t.vssId || ""))) ||
    tracks.find((t) => t.kind === "asr") ||
    tracks[0];
  const base = String(pick?.baseUrl || "");
  if (!base) return null;
  // 1) json3
  try {
    const r3 = await fetch(base + "&fmt=json3", { headers: { "User-Agent": BROWSER_UA } });
    if (r3.ok) {
      const txt = await r3.text();
      if (txt && txt.trim().startsWith("{")) {
        const segs = parseJson3(JSON.parse(txt));
        if (segs.length) return { segments: segs, views };
      }
    }
  } catch { /* try xml */ }
  // 2) xml
  try {
    const rx = await fetch(base, { headers: { "User-Agent": BROWSER_UA } });
    if (rx.ok) {
      const segs = parseTimedTextXml(await rx.text());
      if (segs.length) return { segments: segs, views };
    }
  } catch { /* ignore */ }
  return null;
}

async function supadataTranscript(canonical: string): Promise<Seg[] | null> {
  const key = env("SUPADATA_API_KEY");
  if (!key) return null;
  try {
    const r = await fetch(`https://api.supadata.ai/v1/youtube/transcript?url=${encodeURIComponent(canonical)}&lang=ko&text=false`, { headers: { "x-api-key": key } });
    if (!r.ok) return null;
    const j: any = await r.json();
    const content = Array.isArray(j?.content) ? j.content : [];
    const items = content
      .map((c: any) => ({ start: (Number(c.offset) || 0) / 1000, dur: (Number(c.duration) || 0) / 1000, text: String(c.text || "") }))
      .filter((x: any) => x.text.trim());
    if (!items.length) return null;
    const segs = mergeChunks(items);
    return segs.length ? segs : null;
  } catch { return null; }
}

async function extractYouTube(info: UrlInfo): Promise<{ title: string; raw_script: string; segments: Seg[]; views: number | null }> {
  const title = await youtubeTitle(info.id, info.canonical);
  let segments: Seg[] | null = null;
  let views: number | null = null;
  try {
    const r = await youtubeTimedText(info.id);
    if (r) { segments = r.segments; views = r.views; }
  } catch { segments = null; }
  if ((!segments || !segments.length) && env("SUPADATA_API_KEY")) {
    try {
      const s = await supadataTranscript(info.canonical);
      if (s && s.length) segments = s;
    } catch { /* ignore */ }
  }
  if (!segments || !segments.length) {
    throw new HttpError(
      422, "NO_TRANSCRIPT",
      "유튜브에서 공개 자막을 가져오지 못했어요. 이 영상은 자막이 꺼져 있거나 YouTube가 서버 요청을 막은 경우예요.",
      "‘직접 대본 붙여넣기’ 탭에 자막을 붙여넣으면 똑같이 기획본을 만들어 드려요. (운영자: SUPADATA_API_KEY를 설정하면 자막 API로 대부분 해결돼요.)",
    );
  }
  const raw = segments.map((s) => `[${s.t}] ${s.text}`).join("\n");
  return { title, raw_script: raw, segments, views };
}

/* ───────────────────────── Instagram (Apify + Whisper) ───────────────────────── */
function apifyInstagramInput(info: UrlInfo) {
  const actor = env("APIFY_INSTAGRAM_ACTOR", "apify/instagram-scraper").replace("/", "~").replace("~", "/");
  if (actor === "apify/instagram-scraper") {
    return { directUrls: [info.canonical], resultsType: "posts", resultsLimit: 1, addParentData: false };
  }
  // 다른 액터(릴스 전용 등)로 바꿀 때를 위한 공통 필드
  return { directUrls: [info.canonical], urls: [info.canonical], resultsLimit: 1 };
}
async function apifyRun(info: UrlInfo, timeoutSecs = 150): Promise<any[]> {
  const token = env("APIFY_TOKEN");
  if (!token) {
    throw new HttpError(503, "NO_APIFY", "인스타 자동 추출이 아직 설정되지 않았어요(APIFY_TOKEN 미설정). 지금은 ‘직접 대본 붙여넣기’를 이용해 주세요.");
  }
  const actor = env("APIFY_INSTAGRAM_ACTOR", "apify/instagram-scraper").replace("/", "~");
  const url = `https://api.apify.com/v2/acts/${actor}/run-sync-get-dataset-items?token=${encodeURIComponent(token)}&timeout=${timeoutSecs}&format=json`;
  let res: Response;
  try {
    res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(apifyInstagramInput(info)),
    });
  } catch {
    throw new HttpError(502, "APIFY_UNREACHABLE", "인스타 영상 가져오기 서버(Apify)에 연결하지 못했어요. 잠시 뒤 다시 시도해 주세요.");
  }
  const text = await res.text();
  let data: any = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = null; }
  if (!res.ok) {
    const detail = data?.error?.message || (typeof data === "string" ? data : "") || `HTTP ${res.status}`;
    throw new HttpError(502, "APIFY_FAILED", `인스타 영상 가져오기 실패: ${String(detail).slice(0, 200)}`, "잠시 뒤 다시 시도하거나 ‘직접 대본 붙여넣기’를 이용해 주세요.");
  }
  if (Array.isArray(data)) return data;
  if (Array.isArray(data?.items)) return data.items;
  return [];
}

async function whisperTranscribe(buf: Uint8Array, mime: string, filename: string): Promise<{ text: string; segments: Seg[] }> {
  const apiKey = env("OPENAI_API_KEY");
  const model = env("OPENAI_TRANSCRIBE_MODEL", "whisper-1");
  const buildForm = (format: string) => {
    const fd = new FormData();
    fd.append("file", new Blob([new Uint8Array(buf)], { type: mime }), filename);
    fd.append("model", model);
    fd.append("language", "ko");
    fd.append("response_format", format);
    fd.append("prompt", "한국어 인스타그램 릴스 내레이션입니다. 숫자, 영어 약어, 고유명사를 정확하게 받아쓰세요.");
    return fd;
  };
  let res = await fetch("https://api.openai.com/v1/audio/transcriptions", {
    method: "POST",
    headers: { Authorization: `Bearer ${apiKey}` },
    body: buildForm("verbose_json"),
  });
  if (res.status === 400) {
    // 일부 신형 전사 모델은 verbose_json 을 지원하지 않음 → json 으로 재시도
    res = await fetch("https://api.openai.com/v1/audio/transcriptions", {
      method: "POST",
      headers: { Authorization: `Bearer ${apiKey}` },
      body: buildForm("json"),
    });
  }
  const data: any = await res.json().catch(() => ({}));
  if (!res.ok) {
    const msg = data?.error?.message || `Whisper ${res.status}`;
    throw new HttpError(502, "TRANSCRIBE_FAILED", `음성 전사에 실패했어요: ${String(msg).slice(0, 200)}`, "잠시 뒤 다시 시도해 주세요.");
  }
  const text = String(data?.text || "").trim();
  const segs: Seg[] = Array.isArray(data?.segments)
    ? data.segments
        .map((s: any) => {
          const start = Number(s.start) || 0;
          const dur = Math.max(0.5, (Number(s.end) || 0) - start);
          return { t: fmtTime(start), text: String(s.text || "").trim(), start, dur };
        })
        .filter((s: Seg) => s.text)
    : [];
  return { text, segments: segs.slice(0, 200) };
}

async function extractInstagram(info: UrlInfo): Promise<{ title: string; raw_script: string; segments: Seg[]; views: number | null }> {
  if (!env("APIFY_TOKEN")) {
    throw new HttpError(503, "NO_APIFY", "인스타 자동 추출이 아직 설정되지 않았어요(APIFY_TOKEN 미설정). 지금은 ‘직접 대본 붙여넣기’를 이용해 주세요.");
  }
  if (!env("OPENAI_API_KEY")) {
    throw new HttpError(503, "NO_OPENAI", "음성 전사 키(OPENAI_API_KEY)가 설정되지 않았어요.");
  }
  const items = await apifyRun(info);
  const item: any = items.find((x: any) => x && !x.error) || null;
  if (!item) {
    throw new HttpError(422, "NO_ITEM", "인스타에서 이 릴스를 가져오지 못했어요.", "비공개 계정이거나 게시물이 삭제됐을 수 있어요. 다른 릴스로 시도하거나 ‘직접 대본 붙여넣기’를 이용해 주세요.");
  }
  const caption = String(item.caption || item.text || item.edge_media_to_caption?.edges?.[0]?.node?.text || "");
  const videoUrl = String(
    item.videoUrl || item.video_url || item.downloadUrl || item.video?.url ||
    (typeof item.url === "string" && /\.mp4/.test(item.url) ? item.url : "") || "",
  );
  const title = (caption.split(/\n/)[0] || "").trim().slice(0, 100) || `인스타 릴스 ${info.id}`;
  const autoViews = normViews(item.videoPlayCount || item.videoViewCount || item.playCount || item.viewCount || item.video_view_count);
  if (!videoUrl) {
    throw new HttpError(422, "NO_MEDIA", "릴스 영상 주소를 찾지 못했어요.", "사진 게시물이거나 영상 주소가 만료됐을 수 있어요. 다른 릴스로 시도해 주세요.");
  }
  let vRes: Response;
  try {
    vRes = await fetch(videoUrl, { headers: { "User-Agent": BROWSER_UA, Accept: "*/*" } });
  } catch {
    throw new HttpError(502, "DOWNLOAD_FAILED", "릴스 영상 다운로드에 실패했어요. 다시 시도해 주세요.");
  }
  if (!vRes.ok) throw new HttpError(502, "DOWNLOAD_FAILED", `릴스 영상 다운로드 실패 (${vRes.status})`, "다시 시도해 주세요.");
  const len = Number(vRes.headers.get("content-length") || 0);
  if (len && len > MAX_MEDIA_BYTES) {
    throw new HttpError(413, "TOO_LARGE", "릴스 영상이 24MB를 넘어 음성 전사를 할 수 없어요(보통 3분 이상 영상).", "더 짧은 릴스를 쓰거나 ‘직접 대본 붙여넣기’를 이용해 주세요.");
  }
  const buf = new Uint8Array(await vRes.arrayBuffer());
  if (buf.byteLength > MAX_MEDIA_BYTES) {
    throw new HttpError(413, "TOO_LARGE", "릴스 영상이 24MB를 넘어 음성 전사를 할 수 없어요.", "더 짧은 릴스를 쓰거나 ‘직접 대본 붙여넣기’를 이용해 주세요.");
  }
  if (!buf.byteLength) throw new HttpError(502, "EMPTY_MEDIA", "빈 영상 응답이 왔어요. 다시 시도해 주세요.");

  const w = await whisperTranscribe(buf, "video/mp4", "reel.mp4");
  let segments = w.segments;
  let text = w.text;
  if (!segments.length && text) segments = estimateSegments(text);
  if (!text && segments.length) text = segments.map((s) => s.text).join(" ");
  if (!text.trim()) {
    throw new HttpError(422, "EMPTY_TRANSCRIPT", "이 릴스에서 음성(내레이션)을 찾지 못했어요. 음악만 있는 영상일 수 있어요.", "내레이션이 있는 릴스로 다시 시도해 주세요.");
  }
  const raw = segments.map((s) => `[${s.t}] ${s.text}`).join("\n");
  return { title, raw_script: raw, segments, views: autoViews };
}

/* ───────────────────────── 캐시 ───────────────────────── */
async function findCached(canonical: string, contentType: string): Promise<any | null> {
  if (!hasDb()) return null;
  // 같은 URL이라도 콘텐츠 목적(성장형/전환형)이 같은 결과만 캐시로 쓴다 (해부 구조가 다르므로)
  const r = await sbFetch(`reels_scripts?select=*&source_url=eq.${encodeURIComponent(canonical)}&content_type=eq.${contentType}&order=created_at.desc&limit=1`);
  if (r.ok && Array.isArray(r.data) && r.data.length) {
    const row = r.data[0];
    if (row && String(row.raw_script || "").trim()) return row;
  }
  return null;
}

/* ───────────────────────── action: extract ───────────────────────── */
async function handleExtract(user: User, body: any) {
  const rawUrl = String(body?.url || "").trim();
  const info = detectUrl(rawUrl);
  if (!info) throw new HttpError(400, "BAD_URL", "인스타 릴스나 유튜브(쇼츠·영상) 링크만 넣을 수 있어요.");
  if (!env("OPENAI_API_KEY")) throw new HttpError(503, "NO_OPENAI", "아직 AI 키(OPENAI_API_KEY)가 설정되지 않아 자동 추출을 쓸 수 없어요. 운영자에게 알려 주세요.");
  if (!hasDb()) throw new HttpError(503, "NO_DB", "서버 DB 설정이 아직 안 됐어요. 운영자에게 알려 주세요.");

  const contentType = normContentType(body?.content_type);
  const category = normCategory(body?.category);
  const reqViews = normViews(body?.views_count);

  // 1) 같은 URL·같은 목적 캐시 → 외부 API 호출·한도 차감 없이 반환
  const cached = await findCached(info.canonical, contentType);
  if (cached) {
    return { ok: true, cached: true, record: normalizeRecord(cached), quota: await getUsageSummary(user.id) };
  }

  // 2) 한도 사전 확인 (원자적 차감은 저장 직전 reels_consume_usage 로)
  const date = kstDate();
  const limit = platformLimit(info.platform);
  const usedNow = await getUsageRow(user.id, date, info.platform);
  if (usedNow >= limit) throw limitError(info.platform, limit);

  // 3) 원문 추출 (YouTube 자막 / Instagram Apify+Whisper)
  const src = info.platform === "youtube" ? await extractYouTube(info) : await extractInstagram(info);

  // 4) AI 구조 해부 (실패하면 한도 차감 없이 종료됨)
  const breakdown = await aiBreakdown(src.raw_script, src.title, info.platform, contentType);

  // 5) 원자적 사용량 차감 — 한도 넘으면 여기서 차단
  const c = await consumeUsage(user.id, date, info.platform, limit);
  if (!c.allowed) throw limitError(info.platform, limit);

  // 6) 저장 (실패하면 차감 환불)
  let saved: any = null;
  try {
    const row = {
      user_id: user.id,
      user_email: user.email || null,
      user_name: user.name || null,
      platform: info.platform,
      source_url: info.canonical,
      title: src.title || `유튜브 영상 ${info.id}`,
      raw_script: src.raw_script,
      breakdown,
      category,
      content_type: contentType,
      views_count: reqViews || src.views || null,
      is_shared_archive: true,
      my_story: null,
      hooks: [],
      cached_from: null,
    };
    const ins = await sbFetch("reels_scripts", { method: "POST", headers: { Prefer: "return=representation" }, body: JSON.stringify(row) });
    if (!ins.ok) throw new Error(`저장 실패 (${ins.status}) ${typeof ins.data === "string" ? ins.data : JSON.stringify(ins.data)}`);
    saved = Array.isArray(ins.data) ? ins.data[0] : ins.data;
  } catch (e) {
    await refundUsage(user.id, date, info.platform);
    throw new HttpError(500, "SAVE_FAILED", "결과를 저장하지 못했어요. supabase_setup.sql을 실행했는지 확인해 주세요. (" + String((e as Error).message).slice(0, 200) + ")");
  }
  const rec = normalizeRecord(saved);
  if (!rec.segments.length) rec.segments = src.segments;
  return { ok: true, cached: false, record: rec, quota: await getUsageSummary(user.id) };
}

/* ───────────────────────── action: breakdown (직접 붙여넣기) ───────────────────────── */
async function handleBreakdown(user: User, body: any) {
  const script = String(body?.script || "").trim();
  if (script.length < 20) throw new HttpError(400, "TOO_SHORT", "대본이 너무 짧아요. 20자 이상 붙여넣어 주세요.");
  if (script.length > 30000) throw new HttpError(400, "TOO_LONG", "대본이 너무 길어요(최대 30,000자). 핵심 부분만 잘라서 넣어 주세요.");
  if (!env("OPENAI_API_KEY")) throw new HttpError(503, "NO_OPENAI", "AI 키(OPENAI_API_KEY)가 설정되지 않아 서버 분해를 쓸 수 없어요.");
  if (!hasDb()) throw new HttpError(503, "NO_DB", "서버 DB 설정이 아직 안 됐어요. 운영자에게 알려 주세요.");

  const date = kstDate();
  const limit = platformLimit("manual");
  const usedNow = await getUsageRow(user.id, date, "manual");
  if (usedNow >= limit) throw limitError("manual", limit);

  const title = String(body?.title || "").trim().slice(0, 120) || "붙여넣은 대본";
  const contentType = normContentType(body?.content_type);
  const category = normCategory(body?.category);
  const reqViews = normViews(body?.views_count);
  const segments = estimateSegments(script);
  const raw = segments.map((s) => `[${s.t}] ${s.text}`).join("\n");
  const breakdown = await aiBreakdown(script, title, "manual", contentType);

  const c = await consumeUsage(user.id, date, "manual", limit);
  if (!c.allowed) throw limitError("manual", limit);

  let saved: any = null;
  try {
    const row = {
      user_id: user.id, user_email: user.email || null, user_name: user.name || null,
      platform: "manual", source_url: null, title,
      raw_script: raw, breakdown, category, content_type: contentType, views_count: reqViews,
      is_shared_archive: false, my_story: null, hooks: [], cached_from: null,
    };
    const ins = await sbFetch("reels_scripts", { method: "POST", headers: { Prefer: "return=representation" }, body: JSON.stringify(row) });
    if (!ins.ok) throw new Error(`저장 실패 (${ins.status}) ${typeof ins.data === "string" ? ins.data : JSON.stringify(ins.data)}`);
    saved = Array.isArray(ins.data) ? ins.data[0] : ins.data;
  } catch (e) {
    await refundUsage(user.id, date, "manual");
    throw new HttpError(500, "SAVE_FAILED", "결과를 저장하지 못했어요. supabase_setup.sql을 실행했는지 확인해 주세요. (" + String((e as Error).message).slice(0, 200) + ")");
  }
  const rec = normalizeRecord(saved);
  if (!rec.segments.length) rec.segments = segments;
  return { ok: true, cached: false, record: rec, quota: await getUsageSummary(user.id) };
}

/* ───────────────────────── action: rewrite (초반 3초 훅 5안) ───────────────────────── */
function isUuid(s: string): boolean { return /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(s); }

async function handleRewrite(user: User, body: any) {
  if (!env("OPENAI_API_KEY")) throw new HttpError(503, "NO_OPENAI", "AI 키가 없어 실시간 변주를 쓸 수 없어요.");
  const storyRaw = Array.isArray(body?.my_story) ? body.my_story : String(body?.my_story || "").split(/\n+/);
  const story = storyRaw.map((s: any) => String(s || "").trim()).filter(Boolean).slice(0, 6);
  if (!story.length) throw new HttpError(400, "NO_STORY", "내 이야기 3줄을 먼저 입력해 주세요.");
  const keywords = Array.isArray(body?.keywords) ? body.keywords.map((k: any) => String(k || "").trim()).filter(Boolean).slice(0, 8) : [];
  const bd = body?.breakdown || {};
  const rawScript = String(body?.raw_script || "").slice(0, 8000);
  const out = await aiRewrite({ story, keywords, breakdown: bd, rawScript, contentType: normContentType(body?.content_type || bd?.content_type), category: body?.category ? normCategory(body?.category) : undefined });

  // 내 레코드에만 훅 저장 (service_role 은 RLS 우회이므로 user_id 필터를 꼭 건다)
  const recordId = String(body?.record_id || "").trim();
  if (recordId && isUuid(recordId) && hasDb()) {
    try {
      await sbFetch(`reels_scripts?id=eq.${encodeURIComponent(recordId)}&user_id=eq.${encodeURIComponent(user.id)}`, {
        method: "PATCH",
        headers: { Prefer: "return=minimal" },
        body: JSON.stringify({ my_story: story.join("\n"), hooks: out.hooks }),
      });
    } catch { /* 저장 실패해도 결과는 돌려준다 */ }
  }
  return { ok: true, ...out };
}

/* ───────────────────────── action: usage / list / delete ───────────────────────── */
async function handleUsage(user: User) {
  return { ok: true, quota: await getUsageSummary(user.id) };
}
async function handleList(user: User) {
  if (!hasDb()) return { ok: true, records: [] };
  const r = await sbFetch(`reels_scripts?select=*&user_id=eq.${encodeURIComponent(user.id)}&order=created_at.desc&limit=200`);
  if (!r.ok) throw new HttpError(500, "LIST_FAILED", "서버 보관함을 불러오지 못했어요. supabase_setup.sql을 실행했는지 확인해 주세요.");
  const rows = Array.isArray(r.data) ? r.data : [];
  return { ok: true, records: rows.map(normalizeRecord) };
}
async function handleDelete(user: User, body: any) {
  const id = String(body?.id || "").trim();
  if (!isUuid(id)) throw new HttpError(400, "BAD_ID", "삭제할 레코드 id가 올바르지 않아요.");
  if (!hasDb()) return { ok: true };
  const r = await sbFetch(`reels_scripts?id=eq.${encodeURIComponent(id)}&user_id=eq.${encodeURIComponent(user.id)}`, { method: "DELETE", headers: { Prefer: "return=minimal" } });
  if (!r.ok) throw new HttpError(500, "DELETE_FAILED", "삭제하지 못했어요.");
  return { ok: true };
}

/* ───────────────────────── health ───────────────────────── */
function healthPayload() {
  const openai = !!env("OPENAI_API_KEY");
  const apify = !!env("APIFY_TOKEN");
  const db = hasDb();
  return {
    ok: true,
    live: true,
    service: "extract-script",
    version: VERSION,
    auth: "supabase-jwt(kakao)",
    fields: ["category", "content_type", "views_count", "is_shared_archive"],
    capabilities: {
      openai,
      instagram: openai && apify,
      youtube: openai,
      youtube_fallback: !!env("SUPADATA_API_KEY"),
      db,
    },
    model: env("OPENAI_MODEL", "gpt-6-luna"),
    transcribe_model: env("OPENAI_TRANSCRIBE_MODEL", "whisper-1"),
    limits: { instagram: igLimit(), youtube: ytLimit(), manual: manualLimit() },
    daily_reset: "00:00 KST",
    cache: "same source_url → cached:true (no quota deduction)",
  };
}

/* ───────────────────────── Deno.serve ───────────────────────── */
Deno.serve(async (req: Request) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: CORS });
  const url = new URL(req.url);
  try {
    if (req.method === "GET") {
      const action = url.searchParams.get("action") || "health";
      if (action === "health") return json(healthPayload());
      return json({ ok: false, error: "BAD_REQUEST", message: "GET은 ?action=health 만 지원해요." }, 400);
    }
    if (req.method !== "POST") return json({ ok: false, error: "METHOD", message: "POST만 받아요." }, 405);

    let body: any = {};
    try { body = await req.json(); } catch { throw new HttpError(400, "BAD_JSON", "JSON 본문을 보내 주세요."); }
    const action = String(body?.action || "health");
    if (action === "health") return json(healthPayload());

    // 1) 로그인(JWT) → user
    const user = await requireUser(req);

    // 2) 초대코드(보조 게이트) — 서버 env AITENTS_INVITE_CODE 와 비교
    const code = String(req.headers.get("x-invite-code") || body?.invite_code || "").trim();
    const expected = env("AITENTS_INVITE_CODE", "AITENTS1");
    if (!code || code.toUpperCase() !== expected.toUpperCase()) {
      throw new HttpError(401, "INVITE_CODE", "초대코드가 서버와 달라요. 스터디 공지의 초대코드를 확인해 주세요. (설정 ⚙에서 변경)");
    }

    switch (action) {
      case "usage": return json(await handleUsage(user));
      case "extract": return json(await handleExtract(user, body));
      case "breakdown": return json(await handleBreakdown(user, body));
      case "rewrite": return json(await handleRewrite(user, body));
      case "list": return json(await handleList(user));
      case "delete": return json(await handleDelete(user, body));
      default: throw new HttpError(400, "BAD_ACTION", `알 수 없는 action: ${action}`);
    }
  } catch (e) {
    if (e instanceof HttpError) return json({ ok: false, error: e.code, message: e.message, hint: e.hint }, e.status);
    const msg = String((e as Error)?.message || e);
    console.error("[extract-script] unhandled", msg);
    return json({ ok: false, error: "SERVER_ERROR", message: "서버 오류가 났어요: " + msg.slice(0, 200) }, 500);
  }
});

/* 테스트용 export (Deno 테스트에서 import 가능) */
export { detectUrl, kstDate, nextResetIso, normalizeBreakdown, normalizeRecord, parseSegmentsFromRaw, splitSentences, estimateSegments, mergeChunks, parseJson3, parseTimedTextXml, clampInt, normCategory, normContentType, normViews };
