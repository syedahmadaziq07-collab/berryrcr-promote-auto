#!/usr/bin/env bash
# Only run in the disposable PostgreSQL instance in the CI job.
set -euo pipefail
: "${SCHEDULER_CI_DB:?Isolated CI database required}"
test "$SCHEDULER_CI_DB" = "scheduler_ci"
test "${PGHOST:-}" = "127.0.0.1"
test "${PGDATABASE:-}" = "$SCHEDULER_CI_DB"
psql -v ON_ERROR_STOP=1 <<'SQL'
CREATE ROLE anon NOLOGIN;
CREATE ROLE authenticated NOLOGIN;
CREATE ROLE service_role NOLOGIN BYPASSRLS;
CREATE TABLE public.bot_users(id bigint PRIMARY KEY);
INSERT INTO public.bot_users VALUES (101),(102);
SQL
psql -v ON_ERROR_STOP=1 -f diagnostics/approved_channel_schema_review.sql
psql -v ON_ERROR_STOP=1 <<'SQL'
DO $$
BEGIN
  IF has_table_privilege('anon','public.approved_channel_posts','SELECT')
     OR has_table_privilege('authenticated','public.approved_channel_posts','INSERT')
     OR has_function_privilege('authenticated','public.claim_approved_channel_post(uuid)','EXECUTE')
     OR has_function_privilege('anon','public.claim_approved_channel_post(uuid)','EXECUTE') THEN
    RAISE EXCEPTION 'Public access unexpectedly granted';
  END IF;
END $$;
SET ROLE service_role;
INSERT INTO public.approved_channel_posts(id,owner_id,channel_id,body,scheduled_at)
VALUES ('00000000-0000-4000-8000-000000000001',101,-10001,'Test fixture',now()-interval '1 minute');
DO $$
BEGIN
  BEGIN
    INSERT INTO public.approved_channel_posts(id,owner_id,channel_id,body,scheduled_at)
    VALUES ('00000000-0000-4000-8000-000000000002',101,-10001,'Duplicate fixture',now());
    RAISE EXCEPTION 'Duplicate outstanding job accepted';
  EXCEPTION WHEN unique_violation THEN NULL;
  END;
  UPDATE public.approved_channel_posts SET state='cancelled'
    WHERE id='00000000-0000-4000-8000-000000000001' AND owner_id=102 AND state='pending';
  IF FOUND THEN RAISE EXCEPTION 'Wrong owner cancelled job'; END IF;
END $$;
INSERT INTO public.approved_channel_posts(id,owner_id,channel_id,body,scheduled_at)
VALUES ('00000000-0000-4000-8000-000000000003',102,-10002,'Future fixture',now()+interval '1 hour');
DO $$
BEGIN
 IF EXISTS(SELECT 1 FROM public.claim_approved_channel_post('00000000-0000-4000-8000-000000000003')) THEN
 RAISE EXCEPTION 'Future job claimed'; END IF;
END $$;
SQL
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
for i in 1 2; do
  psql -qAt -v ON_ERROR_STOP=1 -c "SET ROLE service_role; SELECT count(*) FROM public.claim_approved_channel_post('00000000-0000-4000-8000-000000000001');" > "$tmp/$i" &
done
wait
test "$(cat "$tmp/1" "$tmp/2" | sort | tr '\n' ' ')" = "0 1 "
psql -v ON_ERROR_STOP=1 <<'SQL'
SET ROLE service_role;
DO $$
BEGIN
 UPDATE public.approved_channel_posts SET state='cancelled'
 WHERE id='00000000-0000-4000-8000-000000000001' AND owner_id=101 AND state='pending';
 IF FOUND THEN RAISE EXCEPTION 'Claimed job cancelled'; END IF;
 UPDATE public.approved_channel_posts SET state='cancelled'
 WHERE id='00000000-0000-4000-8000-000000000003' AND owner_id=102 AND state='pending';
 IF NOT FOUND THEN RAISE EXCEPTION 'Pending job not cancelled'; END IF;
 IF EXISTS(SELECT 1 FROM public.claim_approved_channel_post('00000000-0000-4000-8000-000000000003')) THEN
 RAISE EXCEPTION 'Cancelled job claimed'; END IF;
END $$;
SQL
echo 'PASS: isolated PostgreSQL privileges, one outstanding job, owner-scoped cancel, future-job rejection, concurrent claim, and cancel-after-claim rejection.'
