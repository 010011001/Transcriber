#!/usr/bin/env bash
# =============================================================================
# SoundInked — deep smoke test for scripts/backup_db.sh
#
# Proves the three properties the backup design rests on:
#   1. Re-running a slot OVERWRITES it — the file set never compounds.
#   2. Distinct slots produce distinct files, and the count stays bounded.
#   3. A FAILED dump leaves the existing slot byte-identical, and alerts.
#      This is the one that cannot be verified by watching it succeed, and
#      it is the whole reason the validation step exists.
# Then it restores the surviving backup and checks the row counts match live.
#
# SAFE ON PRODUCTION. It is read-only against the database, and it only ever
# writes slots named SMOKE-A / SMOKE-B — never a real weekday slot. Both are
# removed from disk and R2 at the end.
#
# Run:  ./scripts/smoke_backup.sh          (from the repo root on the app host)
# Exit: 0 = all passed, 1 = something failed
# =============================================================================
# APP_DIR is derived from this script's own location rather than hardcoded.
# It was "/opt/soundinked/app" until the 2026-09-02 move off EC2; a hardcoded
# path silently followed the app to a machine where it did not exist.
APP_DIR="${APP_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
BACKUP_DIR="${BACKUP_DIR:-${APP_DIR}/backups}"
SLOT_A="SMOKE-A"
SLOT_B="SMOKE-B"

cd "$APP_DIR" || { echo "cannot cd to $APP_DIR"; exit 1; }

PASSED=0; FAILED=0
ok()  { echo "     PASS  $1"; PASSED=$((PASSED+1)); }
bad() { echo "  ** FAIL  $1"; FAILED=$((FAILED+1)); }
# eq <label> <actual> <expected>
eq()  { if [ "$2" = "$3" ]; then ok "$1 ($2)"; else bad "$1 — expected '$3', got '$2'"; fi; }
ne()  { if [ "$2" != "$3" ]; then ok "$1"; else bad "$1 — both were '$2'"; fi; }

r2() {  # r2 <python-body>  — runs inside the api container, which already has
        # boto3 and the R2 credentials. </dev/null matters: without it the
        # container steals this script's stdin and eats the rest of the file.
    docker exec -i transcriber_api python -c "
import os, boto3
from botocore.config import Config
s3 = boto3.client('s3', endpoint_url=os.getenv('R2_ENDPOINT_URL'),
    aws_access_key_id=os.getenv('R2_ACCESS_KEY_ID'),
    aws_secret_access_key=os.getenv('R2_SECRET_ACCESS_KEY'),
    config=Config(signature_version='s3v4'), region_name='auto')
B = os.getenv('R2_BUCKET_NAME')
$1" < /dev/null 2>/dev/null
}

n_local() { find "$BACKUP_DIR" -name 'soundinked-*.sql.gz.enc' | wc -l; }
n_r2()    { r2 "print(len(s3.list_objects_v2(Bucket=B, Prefix='backups/').get('Contents', [])))"; }
etag()    { r2 "
try: print(s3.head_object(Bucket=B, Key='backups/$1')['ETag'].strip('\"'))
except Exception: print('MISSING')"; }
md5()     { md5sum "$BACKUP_DIR/soundinked-$1.sql.gz.enc" 2>/dev/null | cut -d' ' -f1; }

cleanup() {
    rm -f "$BACKUP_DIR/soundinked-${SLOT_A}.sql.gz.enc" "$BACKUP_DIR/soundinked-${SLOT_B}.sql.gz.enc"
    r2 "
for k in ['backups/soundinked-${SLOT_A}.sql.gz.enc','backups/soundinked-${SLOT_B}.sql.gz.enc']:
    try: s3.delete_object(Bucket=B, Key=k)
    except Exception: pass" >/dev/null
    docker rm -f pg_smoke_restore >/dev/null 2>&1
}
trap cleanup EXIT

echo "=================================================================="
echo " 1. Re-running the same slot OVERWRITES it"
echo "=================================================================="
BACKUP_SLOT="$SLOT_A" ./scripts/backup_db.sh >/dev/null 2>&1
m1=$(md5 "$SLOT_A"); e1=$(etag "soundinked-${SLOT_A}.sql.gz.enc"); n1=$(n_local); r1=$(n_r2)
sleep 1
BACKUP_SLOT="$SLOT_A" ./scripts/backup_db.sh >/dev/null 2>&1
m2=$(md5 "$SLOT_A"); e2=$(etag "soundinked-${SLOT_A}.sql.gz.enc"); n2=$(n_local); r2n=$(n_r2)

eq "local file count unchanged"                 "$n2"  "$n1"
eq "R2 object count unchanged"                  "$r2n" "$r1"
eq "exactly one file for that slot"             "$(find "$BACKUP_DIR" -name "soundinked-${SLOT_A}*" | wc -l)" "1"
ne "local content actually rewritten (md5)"     "$m1"  "$m2"
ne "R2 object actually replaced (ETag)"         "$e1"  "$e2"

echo
echo "=================================================================="
echo " 2. A different slot adds exactly one file"
echo "=================================================================="
b=$(n_local); rb=$(n_r2)
BACKUP_SLOT="$SLOT_B" ./scripts/backup_db.sh >/dev/null 2>&1
eq "local +1"  "$(n_local)" "$((b+1))"
eq "R2 +1"     "$(n_r2)"    "$((rb+1))"

echo
echo "=================================================================="
echo " 3. Re-running existing slots does NOT grow the set"
echo "=================================================================="
b=$(n_local); rb=$(n_r2)
BACKUP_SLOT="$SLOT_A" ./scripts/backup_db.sh >/dev/null 2>&1
BACKUP_SLOT="$SLOT_B" ./scripts/backup_db.sh >/dev/null 2>&1
eq "local count after 2 more runs" "$(n_local)" "$b"
eq "R2 count after 2 more runs"    "$(n_r2)"    "$rb"

echo
echo "=================================================================="
echo " 4. A FAILED dump must NOT overwrite a good slot"
echo "=================================================================="
good_md5=$(md5 "$SLOT_A")
good_size=$(stat -c%s "$BACKUP_DIR/soundinked-${SLOT_A}.sql.gz.enc")
nb=$(n_local)

BACKUP_SLOT="$SLOT_A" BACKUP_DB_URL="postgresql://nobody:nothing@127.0.0.1:1/none" \
    ./scripts/backup_db.sh > /tmp/smoke_fail.log 2>&1
rc=$?

[ "$rc" -ne 0 ] && ok "exited non-zero ($rc)" || bad "exited 0 on an unreachable database"
eq "surviving slot BYTE-IDENTICAL" "$(md5 "$SLOT_A")" "$good_md5"
eq "surviving slot same size"      "$(stat -c%s "$BACKUP_DIR/soundinked-${SLOT_A}.sql.gz.enc")" "$good_size"
eq "file count unchanged"          "$(n_local)" "$nb"
eq "no stray temp files"           "$(find "$BACKUP_DIR" -name '.tmp-*' | wc -l)" "0"
grep -q "FAILED" /tmp/smoke_fail.log && ok "logged a FAILED line" || bad "no FAILED line logged"
grep -q "telegram delivered" /tmp/smoke_fail.log && ok "alert reached Telegram" \
    || bad "alert did NOT reach Telegram"
rm -f /tmp/smoke_fail.log

echo
echo "=================================================================="
echo " 5. The surviving backup still RESTORES (pulled from R2)"
echo "=================================================================="
PASS=$(grep -m1 '^BACKUP_PASSPHRASE=' .env | cut -d= -f2- | tr -d '"'"'"' \r')
r2 "
o = s3.get_object(Bucket=B, Key='backups/soundinked-${SLOT_A}.sql.gz.enc')
open('/tmp/smoke_restore.enc','wb').write(o['Body'].read())
print('ok')" >/dev/null
docker cp transcriber_api:/tmp/smoke_restore.enc /tmp/smoke_restore.enc >/dev/null 2>&1
docker exec transcriber_api rm -f /tmp/smoke_restore.enc >/dev/null 2>&1

if [ -s /tmp/smoke_restore.enc ]; then
    ok "downloaded the object back from R2"
    docker rm -f pg_smoke_restore >/dev/null 2>&1
    docker run -d --name pg_smoke_restore -e POSTGRES_PASSWORD=x postgres:17-alpine >/dev/null
    until docker exec pg_smoke_restore pg_isready -U postgres >/dev/null 2>&1; do sleep 1; done
    openssl enc -d -aes-256-cbc -pbkdf2 -pass pass:"$PASS" -in /tmp/smoke_restore.enc \
      | gunzip \
      | docker exec -i pg_smoke_restore psql -U postgres -d postgres -v ON_ERROR_STOP=0 \
      >/dev/null 2>&1

    # Compare against the LIVE counts rather than hardcoded numbers, so this
    # keeps working as the data grows.
    for t in profiles transcriptions payments; do
        live=$(docker exec -i transcriber_api python -c "
from app.services.supabase_client import get_supabase_client
print(len(get_supabase_client().from_('$t').select('id').execute().data or []))" < /dev/null 2>/dev/null)
        got=$(docker exec pg_smoke_restore psql -U postgres -d postgres -tAc \
              "select count(*) from public.$t" 2>/dev/null | tr -d ' ')
        eq "restored $t matches live" "$got" "$live"
    done
    docker rm -f pg_smoke_restore >/dev/null 2>&1
else
    bad "could not download the object back from R2"
fi
rm -f /tmp/smoke_restore.enc

echo
echo "=================================================================="
echo " 6. Final state"
echo "=================================================================="
echo "     local slots : $(n_local)   ($(du -sh "$BACKUP_DIR" 2>/dev/null | cut -f1))"
echo "     R2 objects  : $(n_r2)"
find "$BACKUP_DIR" -name 'soundinked-*.sql.gz.enc' -printf '       %f\n' | sort

echo
echo "=================================================================="
printf " RESULT: %d passed, %d failed\n" "$PASSED" "$FAILED"
echo "=================================================================="
[ "$FAILED" -eq 0 ]
