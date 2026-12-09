# BluuConvert Web

Next.js 14 frontend for the BluuConvert FastAPI backend (`http://localhost:8000` by default, override with `NEXT_PUBLIC_API_URL`).

## Run (Next.js)
```bash
npm install --no-audit --no-fund
npm run dev   # http://localhost:3000 ; /api/* is proxied to localhost:8000
npm run build && npm start
```

## Static fallback (no build step — verified runnable path)
`static/` is a complete single-page app. Serve it any way, e.g.:
```bash
python3 -m http.server 8080 --directory static
# or let the FastAPI backend serve it at /
```
It calls same-origin `/api/v1/...` when served from the backend (:8000), otherwise `http://localhost:8000`. Unsupported conversions surface the backend's real error (including 501).
