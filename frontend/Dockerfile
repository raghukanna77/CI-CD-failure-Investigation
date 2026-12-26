# syntax=docker/dockerfile:1.7
#
# Frontend image: build the Vite SPA with Node, then serve the static bundle
# with unprivileged nginx (uid 101, port 8080) which also reverse-proxies
# /api and /health to the API service for a same-origin deployment.

FROM node:26-alpine@sha256:5f34ae846dc28d3666d2929d94301a3cf79ca946c36f467525ee869dfb171e33 AS builder

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY . .

# Same-origin deployment leaves this empty; set it only when the API is served
# from a different origin (and update the CSP connect-src accordingly).
ARG VITE_API_BASE_URL=""
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}

RUN npm run build

FROM nginxinc/nginx-unprivileged:1.30.6-alpine@sha256:f5116ed4606f3eb015dd4a8e28cb9b351476dc0ad4bc6e9f93b19cec130cdf03 AS runtime

# The base image pins nginx and optional dynamic modules to an exact release
# digest. Remove modules this deployment does not load, unpin nginx in the APK world
# file, and apply the latest Alpine security updates at build time (CI scans
# the resulting image and fails on fixable HIGH/CRITICAL findings). The
# nginx-unprivileged config (pid/temp paths under /tmp) is preserved.
USER root
RUN apk del --no-cache \
        nginx-module-xslt \
        nginx-module-geoip \
        nginx-module-image-filter \
        nginx-module-njs \
    && sed -i 's/^nginx=.*/nginx/' /etc/apk/world \
    && apk upgrade --no-cache \
    && grep -q 'pid        /tmp/nginx.pid;' /etc/nginx/nginx.conf

COPY --from=builder /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf

USER 101

EXPOSE 8080

# nginx-unprivileged runs as uid 101 and listens on 8080.
CMD ["nginx", "-g", "daemon off;"]
