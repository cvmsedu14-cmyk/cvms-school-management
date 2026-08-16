# CVMS School Management System

Production-oriented school administration application for Christian Vision Montessori School.

## Run locally

```powershell
$env:CVMS_SECRET = "replace-with-a-long-random-secret"
& "C:\Users\Admin\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" -m cvms.web
```

Open `http://127.0.0.1:8000`. The default host accepts connections from devices on the same local network; use this computer's IPv4 address in place of `127.0.0.1` on a phone. First-run data is seeded for the 2026/2027 academic year.

For local-only operation, start it with `$env:CVMS_HOST = "127.0.0.1"`. Do not expose the built-in development server to the public internet; deploy it behind HTTPS first.

Default administrator (change after first sign-in): `admin@cvms.school` / `ChangeMe!2026`

## Design

- SQLite is the local development database. The schema uses foreign keys, transactions, immutable payment receipts, and audit events. `cvms/db.py` is the single persistence boundary and can be replaced by a PostgreSQL adapter without changing API handlers.
- Passwords use `hashlib.scrypt`; login issues expiring, HMAC-signed HttpOnly cookies. Roles are `ADMIN`, `BURSAR`, `TEACHER`, and `CLERK`.
- Fee balance is calculated from posted fee charges less non-voided payments. It is never manually entered.
- Academic years are rows, not configuration, preserving all prior enrolments, charges, payments, results, and attendance.

## Quality checks

```powershell
& "C:\Users\Admin\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" -m unittest discover -s tests -v
& "C:\Users\Admin\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" -m compileall cvms
```

## Render deployment

This repository includes `render.yaml` and a Dockerfile for a Render web service. It creates a 1 GB persistent disk at `/var/data` for the SQLite database and securely generates `CVMS_SECRET`. A Render disk requires a paid service; without it, fee and learner data would be lost at restart. Connect the GitHub repository in Render and create the Blueprint from `render.yaml`.
