# syntax=docker/dockerfile:1
# Next.js web server (standalone output). FILINGCHECK_API_URL and FILINGCHECK_API_KEY are read
# at run time on the server; nothing secret is built into the image.
FROM node:22-slim AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
ENV NEXT_TELEMETRY_DISABLED=1
RUN npm run build

FROM node:22-slim
WORKDIR /web
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000
COPY --from=build --chown=node /web/.next/standalone ./
COPY --from=build --chown=node /web/.next/static ./.next/static
COPY --from=build --chown=node /web/public ./public
# the "node" user, by number so k8s runAsNonRoot can verify it
USER 1000
EXPOSE 3000
CMD ["node", "server.js"]
