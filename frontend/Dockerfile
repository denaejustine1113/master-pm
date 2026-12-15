# syntax=docker/dockerfile:1.7
# Co-PM web UI: the built single-page app served by unprivileged nginx, which also proxies /api to the API.
# Build from the repository root:  docker compose build web
FROM node:22-alpine AS build
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json frontend/
RUN --mount=type=secret,id=ca,required=false \
    if [ -f /run/secrets/ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/ca; fi; \
    cd frontend && npm ci --no-audit --no-fund
COPY frontend/ frontend/
COPY docs/design/fixtures/ docs/design/fixtures/
RUN cd frontend && npm run build

# nginx-unprivileged runs as uid 101 and listens on 8080: no root in this container either.
FROM nginxinc/nginx-unprivileged:1.27-alpine
COPY deploy/nginx/default.conf.template /etc/nginx/templates/default.conf.template
COPY --chmod=755 deploy/nginx/15-copm-proxy.sh /docker-entrypoint.d/15-copm-proxy.sh
COPY --from=build /src/frontend/dist/ /usr/share/nginx/html/
ENV PM_MAX_UPLOAD_MB=200 API_UPSTREAM=api:8000 PM_TRUSTED_PROXIES= PM_BIND_ADDR=127.0.0.1
EXPOSE 8080
