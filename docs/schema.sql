-- PostgreSQL/Supabase 扩容版（本地版用 SQLite，结构对应）
create extension if not exists pg_trgm;
create table categories(slug text primary key,name text,description text);
create table resources(id uuid primary key default gen_random_uuid(),name text not null,url text unique not null,
 resource_type text check(resource_type in('channel','group','bot','website','tool','project')),
 category text references categories(slug),language text default 'en',description text,tags text[] default '{}',
 permission_confirmed boolean default false,source_method text default 'owner_submission',
 status text default 'pending' check(status in('pending','approved','rejected','suspended')),
 submitted_by text,approved_by text,approved_at timestamptz,created_at timestamptz default now());
create table ad_campaigns(id uuid primary key default gen_random_uuid(),resource_id uuid references resources(id),
 advertiser text,placement text,keyword text,price numeric default 0,currency text default 'CNY',
 status text default 'active',starts_at timestamptz,ends_at timestamptz,impressions bigint default 0,clicks bigint default 0);
create table search_events(id bigserial primary key,query_hash text,result_count int,created_at timestamptz default now());
create table click_events(id bigserial primary key,resource_id uuid,campaign_id uuid,created_at timestamptz default now());
create table reports(id uuid primary key default gen_random_uuid(),resource_id uuid,reason text,status text default 'open');
-- 生产环境启用 RLS 且不开放 anon/authenticated 直连，仅可信后端访问。
