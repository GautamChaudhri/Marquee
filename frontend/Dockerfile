# syntax=docker/dockerfile:1
#
# The web app's image: the built SvelteKit server under Node, nothing else.
#
#   build    npm ci and `npm run build` (the API types are generated from openapi.json)
#   runtime  the build output and the production dependencies, run as the image's `node` user
#
# No address is read at build time: the server reads MARQUEE_API_URL, ORIGIN, HOST, PORT,
# and BODY_SIZE_LIMIT from its environment when it starts. It holds no key: sign-in asks the
# API for a session, so neither the image nor the container holds a secret.
#
#   docker build -t marquee:web frontend

# Node 26, the version in .node-version, on Debian 13, by tag and digest: the registry's
# manifest list for that tag (docker buildx imagetools inspect <tag>, 2026-11-27). To move
# it, put the new tag's digest here and rebuild.
ARG NODE_IMAGE=node:26.13.1-trixie-slim@sha256:abe7e5a82b61a8ef67b315b85497c9e65173387ccf2f4a029248184b8e020be5

# ── build ───────────────────────────────────────────────────────────────────
FROM ${NODE_IMAGE} AS build
WORKDIR /app
COPY package.json package-lock.json .npmrc ./
# `prepare` generates the API types from openapi.json, which is not here yet; the build
# below generates them itself (`prebuild`).
RUN --mount=type=cache,target=/root/.npm npm ci --ignore-scripts --no-audit --no-fund
COPY . .
RUN npm run build

# ── runtime ─────────────────────────────────────────────────────────────────
FROM ${NODE_IMAGE} AS runtime
ENV NODE_ENV=production
WORKDIR /app
COPY package.json package-lock.json .npmrc ./
RUN --mount=type=cache,target=/root/.npm npm ci --omit=dev --ignore-scripts --no-audit --no-fund
COPY --from=build /app/build ./build
USER node
EXPOSE 3000
CMD ["node", "build"]
