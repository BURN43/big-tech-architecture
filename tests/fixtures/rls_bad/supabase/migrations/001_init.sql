-- Fixture "bad": deliberately faulty
create table public.reports (id uuid primary key, tenant_id uuid not null, owner_id uuid, body text);
create table public.invoices (id uuid primary key, tenant_id uuid not null, amount int);
alter table public.invoices enable row level security;
create policy "all can read" on public.invoices for select to anon, authenticated using ( true );
create policy "owner update" on public.invoices for update to authenticated using ( auth.uid() = tenant_id );
create view public.invoice_totals as select tenant_id, sum(amount) from public.invoices group by tenant_id;
