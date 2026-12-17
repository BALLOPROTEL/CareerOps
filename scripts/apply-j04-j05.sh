#!/usr/bin/env bash
# Apply both migrations in one SQL transaction. Caller owns backup lock and preconditions.
set -euo pipefail
project=${1:-}
case "$project" in
  careerops) test "$EUID" = 0 ;;
  careerops-j02-ci) test "${GITHUB_ACTIONS:-}" = true ;;
  *) echo "Unsupported project" >&2; exit 2 ;;
esac
# Strip only the exact outer BEGIN/COMMIT lines. Fail if migration layout changes.
python3 - <<'PY' | docker compose -p "$project" exec -T postgres psql -X -v ON_ERROR_STOP=1 -U postgres -d careerops
from pathlib import Path
paths=["migrations/003_cv_documents.sql","migrations/004_simulation_ledger.sql"]
parts=[]
for path in paths:
    lines=Path(path).read_text().splitlines()
    if lines.count("BEGIN;")!=1 or lines.count("COMMIT;")!=1 or lines[-1]!="COMMIT;":
        raise SystemExit("Unexpected migration boundaries")
    parts.append("\n".join(line for line in lines if line not in {"BEGIN;","COMMIT;"}))
print("SET ROLE careerops_owner;\nBEGIN;")
print("\n".join(parts))
print("COMMIT;")
PY
