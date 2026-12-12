# OStudy interface: built once, served by nginx, which also passes /api/ to the API.
FROM node:24-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY copy-pdf-worker.js ./
COPY public ./public
COPY src ./src
# Same address as the page: no CORS, nothing to change when the host name changes
ENV REACT_APP_API_URL=/api
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/build /usr/share/nginx/html
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=3s CMD wget -q -O /dev/null http://localhost/ || exit 1
