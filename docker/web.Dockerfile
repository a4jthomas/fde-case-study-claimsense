# ClaimSense console (Next.js). Build from the repo root:  docker build -f docker/web.Dockerfile -t claimsense-web .
FROM node:20-alpine

ENV NEXT_TELEMETRY_DISABLED=1 \
    NODE_ENV=production

WORKDIR /app

COPY platform/web/package.json platform/web/package-lock.json ./
RUN npm ci

COPY platform/web/ ./
RUN npm run build

EXPOSE 3100

CMD ["npm", "run", "start"]
