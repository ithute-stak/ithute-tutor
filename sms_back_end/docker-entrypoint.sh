#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"

# Keep privileged schema credentials out of the application process.
(
if [ -n "${TUTOR_MIGRATION_DATABASE_URL:-}" ]; then
    export DATABASE_URL="$TUTOR_MIGRATION_DATABASE_URL"
fi
python -m alembic upgrade heads
python -m scripts.ensure_central_auth_schema
python -m scripts.ensure_academic_core_schema
python -m scripts.ensure_learning_exchange_schema
python -m scripts.ensure_student_transfer_schema
if [ -n "${TUTOR_RUNTIME_ROLE:-}" ]; then
    python -m scripts.grant_runtime
fi
)
unset TUTOR_MIGRATION_DATABASE_URL

if [ "$#" -eq 0 ]; then
    set -- python -m uvicorn main:app --host 0.0.0.0 --port "${PORT:-8000}"
fi
exec "$@"
