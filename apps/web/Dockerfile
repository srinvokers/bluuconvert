# OpenConvert web — Next.js 15 frontend.
# Build from the repo root:
#   docker build -f apps/web/Dockerfile -t openconvert-web .
FROM node:20-alpine

WORKDIR /app

COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci

COPY apps/web/ ./

# NEXT_PUBLIC_API_URL is baked into the client bundle at build time;
# it must be the URL the *browser* reaches the API at (default:
# http://localhost:8000, the published api port in docker-compose.yml).
ARG NEXT_PUBLIC_API_URL=http://localhost:8000
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL

RUN npm run build

ENV NODE_ENV=production
EXPOSE 3000
CMD ["npm", "start"]
