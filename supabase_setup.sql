-- ═══════════════════════════════════════════════════════════════════════════
-- reels-script-hub · Supabase 셋업 v2 (에이텐츠(AI X Contents) 스터디 1기)
--
--   * 기존 테이블(hookpod_states, my_finance, memo_inbox 등)은 절대 건드리지 않습니다.
--   * `CREATE TABLE IF NOT EXISTS` / `CREATE OR REPLACE` / `DROP POLICY IF EXISTS` 로만 작성 →
--     여러 번 실행해도 안전합니다. (v1으로 이미 실행했다면 이 파일을 다시 실행하면 됩니다)
--   * 실행 위치: Supabase Dashboard → SQL Editor → New query → 전체 붙여넣기 → Run
--
--   테이블 / 뷰
--     1) reels_admin_allowlist  — 관리자(사은 님) 이메일/UID 허용 목록
--     2) reels_scripts          — 추출 결과 저장 (원문 · 구조 breakdown · 내 이야기 · 훅 · 분야/목적/조회수)
--     3) reels_usage_daily      — 사용자 · KST 날짜 · 플랫폼별 사용량 (원자적 증가/차단)
--     4) reels_archive_public   — 공용 ‘떡상 릴스 아카이브’ 뷰
--                                 (is_shared_archive = true 행의 메타·원문·breakdown·훅만 노출,
--                                  my_story 같은 개인 초안은 제외 → 본인/관리자만 조회)
--
--   RLS
--     · reels_scripts          : 본인 행만 select/insert/update/delete, 관리자는 전체 select/delete
--     · reels_archive_public   : 로그인한 수강생(authenticated) 전체가 select — 공용 아카이브 전용
--     · reels_usage_daily      : 본인/관리자만 select, 쓰기는 service_role(Edge Function)만
--     · reels_admin_allowlist  : 관리자만 select (anon/authenticated 정책 없음)
--   프론트엔드는 publishable(anon) 키 + 로그인 JWT 로 읽기만 하고,
--   쓰기 · 한도 차감은 Edge Function(service_role)이 담당합니다.
-- ═══════════════════════════════════════════════════════════════════════════

-- ───────────────────────────────────────────────────────────────────────────
-- 0) 관리자 허용 목록 + 판별 함수
-- ───────────────────────────────────────────────────────────────────────────
create table if not exists public.reels_admin_allowlist (
  id         uuid primary key default gen_random_uuid(),
  user_id    uuid,            -- Supabase auth.users.id (선택)
  email      text,            -- 이메일 (소문자 비교, 선택)
  name       text,
  note       text,
  created_at timestamptz not null default now()
);

create unique index if not exists reels_admin_allowlist_user_uidx
  on public.reels_admin_allowlist (user_id) where user_id is not null;
create unique index if not exists reels_admin_allowlist_email_uidx
  on public.reels_admin_allowlist (lower(email)) where email is not null;

alter table public.reels_admin_allowlist enable row level security;
revoke all on public.reels_admin_allowlist from anon, authenticated;

-- 호출자(auth.uid() / JWT email)가 관리자 목록에 있는지
create or replace function public.reels_is_admin()
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1
    from public.reels_admin_allowlist a
    where a.user_id = auth.uid()
       or (
         a.email is not null
         and lower(a.email) = lower(coalesce(
           nullif(auth.jwt() ->> 'email', ''),
           nullif(auth.jwt() -> 'user_metadata' ->> 'email', ''),
           ''
         ))
       )
  );
$$;
revoke all on function public.reels_is_admin() from public;
grant execute on function public.reels_is_admin() to authenticated;

-- 기본 관리자: 김사은 님의 확인된 카카오(Supabase Auth) 계정
--   · UID 42f37f5f-e4f2-4b91-9130-ba419aac4776 / 9764kim@naver.com (2026-12-07 카카오 로그인)
insert into public.reels_admin_allowlist (user_id, email, name, note) values
  ('42f37f5f-e4f2-4b91-9130-ba419aac4776', '9764kim@naver.com', '김사은', '대표 계정 · 카카오 로그인 (2026-12-22 확인)')
on conflict do nothing;

-- (참고) 나중에 다른 관리자를 추가할 때:
--   insert into public.reels_admin_allowlist (user_id, name, note)
--   values ('<auth.users.id>', '이름', '메모') on conflict do nothing;
--   또는 이메일로: insert into public.reels_admin_allowlist (email, name) values ('someone@example.com', '이름') on conflict do nothing;

-- ───────────────────────────────────────────────────────────────────────────
-- 1) 추출 결과 저장 테이블
-- ───────────────────────────────────────────────────────────────────────────
create table if not exists public.reels_scripts (
  id                uuid primary key default gen_random_uuid(),
  user_id           uuid references auth.users(id) on delete set null,
  user_email        text,
  user_name         text,
  platform          text not null default 'other' check (platform in ('instagram', 'youtube', 'manual', 'other')),
  source_url        text,                                   -- 캐시 키 (정규화 URL). 직접 붙여넣기는 null
  title             text,
  raw_script        text not null default '',               -- "[mm:ss] 문장" 줄바꿈 타임스탬프 스크립트
  breakdown         jsonb not null default '{}'::jsonb,     -- { content_type, hook:{text,type,why}, problem:{text}, twist:{text}, trust:{text}, cta:{text}, summary, keywords[] }
  my_story          text,                                   -- 내 이야기 3줄 (개인 초안 → 공용 아카이브 뷰에서 제외)
  hooks             jsonb not null default '[]'::jsonb,     -- [{style, text, reason} × 5]
  category          text not null default '기타',           -- 자기계발 | 뷰티 | 운동 | 부업·수익화 | 공예·예술 | 트렌드 | 기타
  content_type      text not null default 'growth' check (content_type in ('growth', 'conversion')),
  views_count       integer,                                -- 조회수 (선택 입력 · 자동 추출)
  is_shared_archive boolean not null default true,          -- 공용 떡상 릴스 아카이브에 공개할지 (직접 붙여넣기는 false)
  cached_from       uuid references public.reels_scripts(id) on delete set null, -- 캐시에서 복사해 저장한 원본(없으면 null)
  created_at        timestamptz not null default now()
);

-- 이전 버전 테이블이 있어도 안전하게 컬럼 보강 (v1 → v2)
alter table public.reels_scripts add column if not exists user_id           uuid;
alter table public.reels_scripts add column if not exists user_email        text;
alter table public.reels_scripts add column if not exists user_name         text;
alter table public.reels_scripts add column if not exists source_url        text;
alter table public.reels_scripts add column if not exists title             text;
alter table public.reels_scripts add column if not exists raw_script        text not null default '';
alter table public.reels_scripts add column if not exists breakdown         jsonb not null default '{}'::jsonb;
alter table public.reels_scripts add column if not exists my_story          text;
alter table public.reels_scripts add column if not exists hooks             jsonb not null default '[]'::jsonb;
alter table public.reels_scripts add column if not exists category          text not null default '기타';
alter table public.reels_scripts add column if not exists content_type      text not null default 'growth';
alter table public.reels_scripts add column if not exists views_count       integer;
alter table public.reels_scripts add column if not exists is_shared_archive boolean not null default true;
alter table public.reels_scripts add column if not exists cached_from       uuid;
alter table public.reels_scripts add column if not exists created_at        timestamptz not null default now();

create index if not exists reels_scripts_user_created_idx   on public.reels_scripts (user_id, created_at desc);
create index if not exists reels_scripts_source_url_idx     on public.reels_scripts (source_url);
create index if not exists reels_scripts_created_idx        on public.reels_scripts (created_at desc);
create index if not exists reels_scripts_archive_idx        on public.reels_scripts (is_shared_archive, category, created_at desc);
create index if not exists reels_scripts_archive_views_idx  on public.reels_scripts (is_shared_archive, views_count desc);

alter table public.reels_scripts enable row level security;

drop policy if exists "reels_scripts select own or admin" on public.reels_scripts;
create policy "reels_scripts select own or admin" on public.reels_scripts
  for select to authenticated
  using (user_id = auth.uid() or public.reels_is_admin());

drop policy if exists "reels_scripts insert own" on public.reels_scripts;
create policy "reels_scripts insert own" on public.reels_scripts
  for insert to authenticated
  with check (user_id = auth.uid());

drop policy if exists "reels_scripts update own or admin" on public.reels_scripts;
create policy "reels_scripts update own or admin" on public.reels_scripts
  for update to authenticated
  using (user_id = auth.uid() or public.reels_is_admin())
  with check (user_id = auth.uid());

drop policy if exists "reels_scripts delete own or admin" on public.reels_scripts;
create policy "reels_scripts delete own or admin" on public.reels_scripts
  for delete to authenticated
  using (user_id = auth.uid() or public.reels_is_admin());

revoke all on public.reels_scripts from anon;
grant select, insert, update, delete on public.reels_scripts to authenticated;
grant all on public.reels_scripts to service_role;

-- ───────────────────────────────────────────────────────────────────────────
-- 2) 공용 ‘떡상 릴스 아카이브’ 뷰
--    · 로그인한 수강생 전원이 is_shared_archive = true 인 릴스의
--      메타(분야·목적·조회수·작성자 이름·날짜) · 원문 · 구조 breakdown · 훅만 볼 수 있다.
--    · my_story(개인 초안) · user_email · hooks 외 개인 필드는 뷰에 넣지 않는다.
--    · 뷰는 소유자(postgres) 권한으로 base table 을 읽되, is_shared_archive=true 행만 노출한다.
-- ───────────────────────────────────────────────────────────────────────────
create or replace view public.reels_archive_public
with (security_barrier = true) as
select
  id,
  user_id,
  user_name,
  platform,
  source_url,
  title,
  raw_script,
  breakdown,
  hooks,
  category,
  content_type,
  views_count,
  is_shared_archive,
  created_at
from public.reels_scripts
where is_shared_archive = true;

revoke all on public.reels_archive_public from anon, authenticated;
grant select on public.reels_archive_public to authenticated;
grant select on public.reels_archive_public to service_role;

-- ───────────────────────────────────────────────────────────────────────────
-- 3) 일일 사용량 (KST 날짜 · 플랫폼별) — Edge Function 이 RPC 로 원자적 증가/차단
-- ───────────────────────────────────────────────────────────────────────────
create table if not exists public.reels_usage_daily (
  user_id    uuid not null references auth.users(id) on delete cascade,
  usage_date date not null,                                  -- KST(UTC+9) 기준 날짜
  platform   text not null check (platform in ('instagram', 'youtube', 'manual')),
  count      int  not null default 0 check (count >= 0),
  updated_at timestamptz not null default now(),
  primary key (user_id, usage_date, platform)
);

create index if not exists reels_usage_daily_date_idx on public.reels_usage_daily (usage_date, platform);

alter table public.reels_usage_daily enable row level security;

drop policy if exists "reels_usage select own or admin" on public.reels_usage_daily;
create policy "reels_usage select own or admin" on public.reels_usage_daily
  for select to authenticated
  using (user_id = auth.uid() or public.reels_is_admin());

revoke all on public.reels_usage_daily from anon, authenticated;
grant select on public.reels_usage_daily to authenticated;   -- 본인/관리자 행만 (RLS)
grant all on public.reels_usage_daily to service_role;      -- Edge Function 쓰기

-- 원자적 차감: count < p_limit 일 때만 +1. (동시 요청에도 초과 없음)
-- 반환: { allowed: true, used: N } 또는 { allowed: false, used: 현재 count }
create or replace function public.reels_consume_usage(
  p_user_id    uuid,
  p_usage_date date,
  p_platform   text,
  p_limit      int
)
returns table (allowed boolean, used int)
language plpgsql
security definer
set search_path = public
as $$
declare
  v_count int;
begin
  if p_limit is null or p_limit <= 0 then
    return query select false, 0;
    return;
  end if;

  insert into public.reels_usage_daily (user_id, usage_date, platform, count, updated_at)
  values (p_user_id, p_usage_date, p_platform, 0, now())
  on conflict (user_id, usage_date, platform) do nothing;

  update public.reels_usage_daily u
     set count = u.count + 1, updated_at = now()
   where u.user_id = p_user_id
     and u.usage_date = p_usage_date
     and u.platform = p_platform
     and u.count < p_limit
  returning u.count into v_count;

  if v_count is null then
    select coalesce(max(u.count), 0) into v_count
      from public.reels_usage_daily u
     where u.user_id = p_user_id
       and u.usage_date = p_usage_date
       and u.platform = p_platform;
    return query select false, v_count;
    return;
  end if;

  return query select true, v_count;
end;
$$;

-- 저장 실패 시 차감 되돌리기
create or replace function public.reels_refund_usage(
  p_user_id    uuid,
  p_usage_date date,
  p_platform   text
)
returns void
language sql
security definer
set search_path = public
as $$
  update public.reels_usage_daily
     set count = greatest(count - 1, 0), updated_at = now()
   where user_id = p_user_id
     and usage_date = p_usage_date
     and platform = p_platform;
$$;

revoke all on function public.reels_consume_usage(uuid, date, text, int) from public, anon, authenticated;
revoke all on function public.reels_refund_usage(uuid, date, text) from public, anon, authenticated;
grant execute on function public.reels_consume_usage(uuid, date, text, int) to service_role;
grant execute on function public.reels_refund_usage(uuid, date, text) to service_role;

-- ───────────────────────────────────────────────────────────────────────────
-- 확인용 (선택) — 실행 후 아래 select 로 테이블·정책이 생겼는지 볼 수 있어요.
-- ───────────────────────────────────────────────────────────────────────────
-- select tablename, rowsecurity from pg_tables where schemaname = 'public' and tablename like 'reels_%';
-- select policyname, cmd, roles from pg_policies where tablename like 'reels_%' order by tablename, policyname;
-- select * from public.reels_admin_allowlist;
-- select id, user_name, category, content_type, views_count from public.reels_archive_public order by created_at desc limit 5;
