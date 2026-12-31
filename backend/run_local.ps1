# Start the backend on this PC against the LOCAL Docker database, never the production one in .env.
# Usage (from the backend folder):  .\run_local.ps1
# Needs Docker Desktop running. Environment variables set here beat the values in .env.

# Native tools (docker, psql) print notices on stderr; Windows PowerShell 5.1 would treat those as fatal under "Stop".
$ErrorActionPreference = "Continue"

# 1. Local Postgres (pgvector) and Redis containers: start them if they exist, create them if they don't.
function Start-LocalContainer($name, $runArgs) {
    $exists = docker ps -a --filter "name=^$name$" --format "{{.Names}}"
    if ($exists) { docker start $name | Out-Null } else { Invoke-Expression "docker run -d --name $name $runArgs" | Out-Null }
}
Start-LocalContainer "zhr-localtest-pg-1" "-e POSTGRES_USER=zhr -e POSTGRES_PASSWORD=zhr -e POSTGRES_DB=zhr -p 127.0.0.1:45432:5432 pgvector/pgvector:pg15"
Start-LocalContainer "zhr-localtest-redis-1" "-p 127.0.0.1:46379:6379 redis:7-alpine"

# 2. Point the app at them, and keep email and Stripe away from real services.
$env:HR_DATABASE_URL = "postgresql://zhr:zhr@127.0.0.1:45432/zhr"
$env:HR_REDIS_URL = "redis://127.0.0.1:46379/0"
$env:HR_STRIPE_SECRET_KEY = ""; $env:STRIPE_SECRET_KEY = ""          # no Stripe prices created from a local run
$env:HR_SMTP_HOST = "127.0.0.1"; $env:SMTP_HOST = "127.0.0.1"; $env:SMTP_PORT = "1"   # emails go nowhere

# 3. Wait for Postgres, bring the schema up to date, start the server.
for ($i = 0; $i -lt 30; $i++) {
    docker exec zhr-localtest-pg-1 pg_isready -U zhr -q 2>$null
    if ($LASTEXITCODE -eq 0) { break }
    Start-Sleep -Seconds 1
}
docker exec zhr-localtest-pg-1 psql -U zhr -d zhr -q -c "SET client_min_messages = warning; CREATE EXTENSION IF NOT EXISTS vector" 2>$null | Out-Null
.\.venv\Scripts\python -m alembic upgrade head
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
