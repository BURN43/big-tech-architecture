-- Fixture "good"
create table public.reports (id uuid primary key, tenant_id uuid not null, owner_id uuid, body text);
alter table public.reports enable row level security;
revoke all on table public.reports from anon;
create index on public.reports (tenant_id);
create policy "tenant read" on public.reports for select to authenticated using ( (select auth.uid()) = owner_id );
create policy "tenant update" on public.reports for update to authenticated
  using ( (select auth.uid()) = owner_id ) with check ( (select auth.uid()) = owner_id );
create view public.report_totals with (security_invoker = true) as select tenant_id, count(*) from public.reports group by tenant_id;
