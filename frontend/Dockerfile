# syntax=docker/dockerfile:1.7

FROM node:22-alpine AS builder

WORKDIR /app/frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build

FROM nginxinc/nginx-unprivileged:alpine AS runtime

COPY proxy/nginx.conf /etc/nginx/nginx.conf
COPY proxy/security_headers.conf /etc/nginx/security_headers.conf
COPY --from=builder /app/frontend/dist /usr/share/nginx/html

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/healthz"]

# Invoke nginx directly to bypass /docker-entrypoint.d writes under read_only: true
CMD ["nginx", "-g", "daemon off;"]
