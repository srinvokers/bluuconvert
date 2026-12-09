/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  async rewrites() {
    // Same-origin /api/* proxy to the API. In Docker the API lives in
    // the `api` service, not on the web container's localhost — set
    // API_INTERNAL_URL=http://api:8000 there (see docker-compose.yml).
    const apiBase = process.env.API_INTERNAL_URL || 'http://localhost:8000';
    return [{ source: '/api/:path*', destination: `${apiBase}/api/:path*` }];
  },
};
module.exports = nextConfig;
