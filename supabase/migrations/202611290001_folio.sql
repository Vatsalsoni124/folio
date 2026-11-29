create table public.folio_records (
  owner uuid not null references auth.users(id) on delete cascade,
  kind text not null check (kind ~ '^[a-z_]{1,40}$'),
  id text not null check (length(id) between 1 and 128),
  data jsonb not null default '{}'::jsonb check (jsonb_typeof(data) = 'object'),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (owner, kind, id)
);

create index folio_records_owner_kind_time on public.folio_records (owner, kind, created_at desc);
alter table public.folio_records enable row level security;
grant select, insert, update, delete on public.folio_records to authenticated;
revoke all on public.folio_records from anon;

create policy folio_read_owned on public.folio_records for select to authenticated
  using ((select auth.uid()) = owner);
create policy folio_insert_owned on public.folio_records for insert to authenticated
  with check ((select auth.uid()) = owner);
create policy folio_update_owned on public.folio_records for update to authenticated
  using ((select auth.uid()) = owner and kind not in ('resumes','versions','analyses'))
  with check ((select auth.uid()) = owner and kind not in ('resumes','versions','analyses'));
create policy folio_delete_owned on public.folio_records for delete to authenticated
  using ((select auth.uid()) = owner);

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('resumes', 'resumes', false, 8388608, array[
  'application/pdf',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
]);

create policy folio_storage_read on storage.objects for select to authenticated
  using (bucket_id = 'resumes' and (storage.foldername(name))[1] = (select auth.uid())::text);
create policy folio_storage_insert on storage.objects for insert to authenticated
  with check (bucket_id = 'resumes' and (storage.foldername(name))[1] = (select auth.uid())::text);
create policy folio_storage_delete on storage.objects for delete to authenticated
  using (bucket_id = 'resumes' and (storage.foldername(name))[1] = (select auth.uid())::text);
