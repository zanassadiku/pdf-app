FROM node:20-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run typecheck && npm test && npm run build

FROM nginxinc/nginx-unprivileged:1.27-alpine
USER root
RUN mkdir -p /upload && chown 101:101 /upload
USER 101
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY security.inc /etc/nginx/snippets/security.inc
COPY --from=build /app/dist /usr/share/nginx/html
