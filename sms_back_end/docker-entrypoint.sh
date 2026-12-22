#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"

python -m alembic upgrade heads
python -m scripts.ensure_central_auth_schema
python -m scripts.ensure_academic_core_schema
python -m scripts.ensure_learning_exchange_schema
python -m scripts.ensure_student_transfer_schema

if [ "$#" -eq 0 ]; then
    set -- python -m uvicorn main:app --host 0.0.0.0 --port "${PORT:-8000}"
fi
exec "$@"
