FROM node:22-slim AS build
WORKDIR /web
# Where the web server finds the API. Read when the site is built (for the /api proxy) and at run time.
ARG API_URL=http://api:8000
ENV API_URL=$API_URL NEXT_TELEMETRY_DISABLED=1
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ .
RUN npx next build

FROM node:22-slim
WORKDIR /web
ARG API_URL=http://api:8000
ENV NODE_ENV=production API_URL=$API_URL NEXT_TELEMETRY_DISABLED=1
COPY --from=build /web/.next ./.next
COPY --from=build /web/node_modules ./node_modules
COPY --from=build /web/package.json ./package.json
COPY --from=build /web/next.config.ts ./next.config.ts
EXPOSE 3000
CMD ["npx", "next", "start", "-p", "3000"]
