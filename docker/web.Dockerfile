# ClaimSense console (Next.js). Build from the repo root:  docker build -f docker/web.Dockerfile -t claimsense-web .
FROM node:20-alpine

ENV NEXT_TELEMETRY_DISABLED=1

WORKDIR /app

COPY platform/web/package.json platform/web/package-lock.json ./
RUN npm ci

COPY platform/web/ ./
RUN npm run build

# Set after the install: with NODE_ENV=production npm skips the dev dependencies (TypeScript, Tailwind) the build needs.
ENV NODE_ENV=production

EXPOSE 3100

CMD ["npm", "run", "start"]
