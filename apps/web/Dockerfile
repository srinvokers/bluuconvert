# OpenConvert web — Next.js 15 frontend.
# Build from the repo root:
#   docker build -f apps/web/Dockerfile -t openconvert-web .
FROM node:20-alpine

WORKDIR /app

COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci

COPY apps/web/ ./

# NEXT_PUBLIC_API_URL is baked into the client bundle at build time.
# Leave it unset so the browser calls the API same-origin through the
# Next.js /api/* rewrite (see next.config.js). Baking
# http://localhost:8000 here would make the browser call *its own*
# localhost whenever the page is opened from another host.
ARG NEXT_PUBLIC_API_URL=
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL

# API_INTERNAL_URL is read by next.config.js rewrites() at BUILD time
# and baked into routes-manifest.json — it must be the api service
# address inside the compose network, not localhost (localhost inside
# this container is the web container itself).
ARG API_INTERNAL_URL=http://api:8000
ENV API_INTERNAL_URL=$API_INTERNAL_URL

RUN npm run build

ENV NODE_ENV=production
EXPOSE 3000
CMD ["npm", "start"]
