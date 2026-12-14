# Hosted copy of the site (Fly.io). The database and uploads live on the
# volume mounted at /app/data; everything else is rebuilt on each deploy.
FROM node:22-alpine AS build
WORKDIR /app
ARG EMDASH_SITE_URL
ENV EMDASH_SITE_URL=$EMDASH_SITE_URL \
    DATABASE_PATH=/app/data/emdash.db \
    UPLOADS_DIR=/app/data/uploads
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN mkdir -p /app/data && npm run build

FROM node:22-alpine
WORKDIR /app
ARG EMDASH_SITE_URL
ENV NODE_ENV=production \
    EMDASH_SITE_URL=$EMDASH_SITE_URL \
    DATABASE_PATH=/app/data/emdash.db \
    UPLOADS_DIR=/app/data/uploads \
    HOST=0.0.0.0 \
    PORT=4321
COPY --from=build /app/node_modules ./node_modules
COPY --from=build /app/dist ./dist
COPY --from=build /app/package.json ./package.json
RUN mkdir -p /app/data
EXPOSE 4321
CMD ["node", "./dist/server/entry.mjs"]
