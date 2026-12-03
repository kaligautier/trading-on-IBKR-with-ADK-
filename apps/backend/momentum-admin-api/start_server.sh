#!/bin/sh
set -eu
# Cloud Run sends SIGKILL 10 s after SIGTERM: finish requests and close the pool first.
exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port "${PORT:-8080}" --workers 1 --no-access-log --timeout-graceful-shutdown 8
