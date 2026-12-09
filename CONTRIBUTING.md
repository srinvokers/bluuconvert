# Contributing to BluuConvert

Thank you for considering a contribution. This guide covers how to set
up the project, run the checks, and open a pull request.

## Ways to contribute

- Fix a bug or close an issue.
- Add a conversion or a format pair (with tests and a docs update).
- Improve the UI, the docs, or the tests.
- Report a problem: open an issue with steps to reproduce, the file
  type involved, and what you expected.

## Development setup

The production setup is Docker; local development uses a Python venv
plus Node.

```bash
git clone https://github.com/srinvokers/bluuconvert.git
cd bluuconvert
```

### Docker (production stack)

```bash
cp .env.example .env   # optional; defaults work
docker compose up --build -d
# API: http://localhost:8000, Web: http://localhost:3000
```

### Local API

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r apps/api/requirements.txt
uvicorn apps.api.main:app --reload --port 8000
```

OCR needs Tesseract (`tesseract-ocr`, `tesseract-ocr-eng`,
`tesseract-ocr-ind`); Office to PDF needs LibreOffice.

### Local web

```bash
cd apps/web
npm install
npm run dev        # http://localhost:3000
```

## Checks before you open a PR

```bash
pytest -v                    # from the repo root; 198 tests
cd apps/web && npx tsc --noEmit && npm run build
```

Please also verify the change end to end where it matters (for
example, run one real conversion through the API after touching a
converter, or rebuild the web container after touching the frontend).

## Pull-request workflow

1. Open an issue first for anything larger than a small fix, so the
   approach can be agreed on before you write the code.
2. Work on a branch off `main` (for example `fix/ocr-timeout` or
   `feature/heic-input`).
3. Keep the change small and focused: one concern per pull request.
4. Add or update tests for behaviour changes, and update the docs
   (`docs/`, `README.md`) when behaviour or limits change.
5. Never commit secrets (`.env`, credentials, tokens). Never claim a
   test passed without running it.
6. Fill in the pull-request template: what changed, why, and how it
   was verified.

Maintainers review every pull request. Be ready for review comments;
a requested change is part of the process, not a rejection.

## Code style

- Python: follow the existing style in the file you touch; keep
  functions small and add a test for new behaviour.
- TypeScript/React: strict types, no unused imports, accessible
  markup (labels, focus styles, `aria` where the component needs it).
- No new paid or proprietary dependencies: this project stays free
  and open source.

## Security

If you find a security issue, please do not open a public issue with
exploit details. Open an issue with a minimal description and the
maintainers will follow up.
