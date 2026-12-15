# syntax=docker/dockerfile:1
#
# One Dockerfile, two runnable targets:
#   api  FastAPI + the sample SQLite DB      (docker build --target api .)
#   web  nginx + SPA + pre-rendered pages    (docker build --target web .)
#
# Both use the checked-in sample (fixtures/sample.sql), so no private data or
# federal downloads are needed. docker-compose.yml wires them together.

# ---------- Python base: the package and its runtime deps ----------
FROM python:3.12-slim AS py
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY pyproject.toml ./
COPY school_safety_db ./school_safety_db
COPY sql ./sql
# Editable on purpose: the package finds sql/ and fixtures/ relative to its
# source tree, so it has to run from /app rather than from site-packages.
RUN pip install -e .

# ---------- Sample DB ----------
FROM py AS data
COPY fixtures ./fixtures
ENV DATABASE_URL=sqlite:////app/data/school_safety.db
RUN python -m school_safety_db seed-sample \
 && python -m school_safety_db migrate --check

# ---------- SPA build ----------
FROM node:20-alpine AS spa
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend ./
RUN npm run build

# ---------- Pre-rendered pages (same generators and order as deploy.sh) ----------
FROM data AS pages
COPY --from=spa /app/frontend/dist /site
RUN python -m school_safety_db generate-static-pages --out /site/schools \
 && python -m school_safety_db generate-geo-pages --out /site \
 && python -m school_safety_db generate-sitemap --out /site

# ---------- Target: api ----------
FROM py AS api
ENV DATABASE_URL=sqlite:////app/data/school_safety.db \
    APP_ENV=development CORS_ORIGINS=*
COPY --from=data /app/data ./data
RUN useradd --system --uid 10001 app && chown -R app /app/data
USER app
EXPOSE 8001
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8001/api/health').status==200 else 1)"
CMD ["python", "-m", "school_safety_db", "serve", "--host", "0.0.0.0", "--port", "8001", "--no-reload"]

# ---------- Target: web ----------
FROM nginx:1.27-alpine AS web
COPY docker/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=pages /site /usr/share/nginx/html
EXPOSE 80
