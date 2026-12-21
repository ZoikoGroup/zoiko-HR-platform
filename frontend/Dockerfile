# ---- build ----
FROM node:20-slim AS build

WORKDIR /app

COPY package.json package-lock.json ./
# puppeteer is a devDependency not referenced anywhere in src/ — its
# postinstall tries to download a Chrome binary, which fails in this image
# (no unzip, and node:20 doesn't meet its >=22.12 engine requirement).
# Skipping the download is puppeteer's own documented escape hatch; nothing
# in the actual frontend build needs it.
ENV PUPPETEER_SKIP_DOWNLOAD=true
RUN npm ci

COPY . .

# VITE_* vars are baked into the bundle at build time, not read at container
# start — pass the real backend URL via `--build-arg VITE_API_BASE_URL=...`
# (or bake a .env.production before building) so it isn't stuck at whatever
# default ships in the repo.
ARG VITE_API_BASE_URL
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}
# Optional error reporting (see .env.example). Leave VITE_SENTRY_DSN unset and
# no Sentry code is loaded in the browser.
ARG VITE_SENTRY_DSN
ARG VITE_SENTRY_ENVIRONMENT
ARG VITE_SENTRY_TRACES_SAMPLE_RATE
ARG VITE_APP_VERSION
ENV VITE_SENTRY_DSN=${VITE_SENTRY_DSN} \
    VITE_SENTRY_ENVIRONMENT=${VITE_SENTRY_ENVIRONMENT} \
    VITE_SENTRY_TRACES_SAMPLE_RATE=${VITE_SENTRY_TRACES_SAMPLE_RATE} \
    VITE_APP_VERSION=${VITE_APP_VERSION}

RUN npm run build

# ---- serve ----
FROM nginx:1.27-alpine

COPY nginx.conf.template /etc/nginx/templates/default.conf.template
# Security headers: one file shared with the production VM's nginx. Rendered by
# the image's envsubst step to /etc/nginx/conf.d/snippets/security-headers.conf
# (a subfolder, so nginx's `include conf.d/*.conf` does not load it at http level).
COPY nginx-security-headers.conf /etc/nginx/templates/snippets/security-headers.conf.template
# Works out API_ORIGIN (the CSP connect-src) from VITE_API_BASE_URL before the
# templates are rendered; `docker run -e API_ORIGIN=...` overrides it. The sed
# strips Windows line endings a checkout may have added.
COPY docker/15-api-origin.envsh /docker-entrypoint.d/15-api-origin.envsh
RUN sed -i 's/\r$//' /docker-entrypoint.d/15-api-origin.envsh && chmod +x /docker-entrypoint.d/15-api-origin.envsh
COPY --from=build /app/dist /usr/share/nginx/html

ARG VITE_API_BASE_URL
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}
ENV PORT=8080
EXPOSE 8080

# nginx:alpine's docker-entrypoint.sh already runs envsubst over
# /etc/nginx/templates/*.template into /etc/nginx/conf.d/ on start, so $PORT
# (Cloud Run injects this) and $API_ORIGIN reach the config without a custom
# entrypoint script. envsubst only replaces variables that are set, so nginx's
# own $uri is left alone.
