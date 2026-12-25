# OpenDataLens — Developer Setup & Contribution Guide

This guide provides instructions for setting up the OpenDataLens development environment, running backend and frontend services locally, executing test suites, and contributing code.

---

## 1. Prerequisites

Before starting, ensure your local workstation meets the following requirements:

| Tool | Supported Versions | Verification Command |
| :--- | :--- | :--- |
| **Python** | 3.10, 3.11, 3.12, 3.13 | `python --version` |
| **Node.js** | 18.x, 20.x, 22.x (LTS) | `node --version` |
| **npm** | 9.x, 10.x | `npm --version` |
| **Git** | 2.30+ | `git --version` |

---

## 2. Repository Setup

```bash
# Clone the repository
git clone https://github.com/deepakpradhan1021/OpenDataLens.git
cd OpenDataLens
```

---

## 3. Backend Environment Setup (FastAPI & Python)

The backend service is located at `backend/` with core machine learning logic in `core/`.

### 3.1. Create and Activate Virtual Environment

```bash
# Windows (Command Prompt or PowerShell)
python -m venv .venv
.venv\Scripts\activate

# macOS / Linux
python3 -m venv .venv
source .venv/bin/activate
```

### 3.2. Install Backend Dependencies

```bash
# Install core runtime dependencies
pip install -r backend/requirements.txt

# Install test dependencies
pip install pytest pytest-asyncio httpx
```

### 3.3. Configure Backend Environment Variables

Create a `.env` file in the repository root (or copy from `.env.example`):

```bash
# .env (Repository Root)
ENVIRONMENT=development
ALLOWED_ORIGINS=http://localhost:3000,http://127.0.0.1:3000
PORT=8000
OPENDATALENS_ADMIN_KEY=your_local_dev_admin_key_32_chars_min
# Generate 32+ random bytes locally via: python -c "import secrets; print(secrets.token_hex(32))"
OPENDATALENS_SECRET_KEY=
```

*Note: In `ENVIRONMENT=development`, local browser origins (`http://localhost:3000`) are automatically allowed by the CORS middleware.*

---

## 4. Frontend Environment Setup (Next.js 16)

The frontend is a Next.js 16 App Router application (React 19 + ESLint 9 flat config `eslint.config.mjs`) inside the `frontend/` directory.

### 4.1. Install Frontend Dependencies

```bash
cd frontend
npm install
```

### 4.2. Configure Frontend Environment Variables

Create `frontend/.env.local`:

```bash
# frontend/.env.local
NEXT_PUBLIC_API_URL=http://localhost:8000/api
```

---

## 5. Running the Application Locally

You will need two terminal windows: one for the backend and one for the frontend.

### Terminal 1: Backend Service
```bash
# Ensure .venv is activated
cd OpenDataLens
python backend/run_server.py
```
- API Base URL: `http://localhost:8000/api`
- Interactive Swagger Documentation: `http://localhost:8000/docs`
- Health Endpoint: `http://localhost:8000/api/health`

### Terminal 2: Frontend Service
```bash
cd OpenDataLens/frontend
npm run dev
```
- Web Application: `http://localhost:3000`

---

## 6. Running Tests & Quality Checks

OpenDataLens maintains automated test coverage across both Python backend and TypeScript frontend layers.

### 6.1. Backend Pytest Suite (290 Tests)
Run from the repository root with `.venv` activated:
```bash
python -m pytest tests/ -q
```

To run a specific test domain or the repeatable isolated DR drill:
```bash
# Session isolation and security
python -m pytest tests/test_session_isolation.py -v

# Leak-free cross validation and scalers
python -m pytest tests/test_cross_validation.py -v

# Storage durability, backup signing, and transactional rollback
python -m pytest tests/test_phase7_5_storage_and_recovery.py tests/test_phase7_5_2_closure_and_drills.py -v

# Non-destructive 10-step isolated recovery drill
python scripts/recovery_drill.py
```

### 6.2. Frontend Playwright Suites (68 Local Chromium Tests across 8 Suites + 11 Mobile Chrome Tests)
Run from the `frontend/` directory:
```bash
cd frontend

# Run all 8 local Chromium suites (68 tests)
npx playwright test tests/onboarding-and-help.spec.ts tests/header-navigation.spec.ts tests/offline-consistency.spec.ts tests/e2e.spec.ts tests/admin-monitoring.spec.ts tests/disaster-recovery.spec.ts tests/phase8-ux.spec.ts tests/phase9-full-journey.spec.ts --project=chromium

# Run Disaster Recovery & Phase 9 suites on Mobile Chrome (11 tests)
npx playwright test tests/disaster-recovery.spec.ts tests/phase9-full-journey.spec.ts --project=mobile-chrome
```

### 6.3. Static Code Analysis & Build Verification
```bash
cd frontend

# Run ESLint (Next.js Core Web Vitals)
npm run lint

# Run TypeScript Typecheck
npx tsc --noEmit

# Run Next.js Production Build
npm run build
```

---

## 7. Common Development Issues & Solutions

### 1. `Disallowed CORS origin`
- **Cause:** Backend started with `ENVIRONMENT=production` while frontend runs on `http://localhost:3000`.
- **Solution:** Set `ENVIRONMENT=development` in your shell or `.env` before running `python backend/run_server.py`.

### 2. `net::ERR_CONNECTION_REFUSED`
- **Cause:** Frontend attempted to call `http://localhost:8000/api` before the backend service was launched.
- **Solution:** Start the FastAPI service in a separate terminal via `python backend/run_server.py`.

### 3. Playwright module not found when running node commands
- **Cause:** Running `node -e` outside `frontend/`.
- **Solution:** Execute test commands from `OpenDataLens/frontend` where `node_modules` resides.

---

## 8. Contribution Guidelines

1. **Branching:** Create feature branches off `main` (`feature/your-feature-name` or `fix/your-bug-fix`).
2. **Quality Gates:** Before submitting a Pull Request:
   - Ensure all 290 Pytest backend tests pass.
   - Ensure all Playwright tests pass.
   - Ensure `npm run lint` reports 0 warnings and 0 errors.
   - Ensure `npx tsc --noEmit` and `npm run build` succeed cleanly.
3. **Dependency Maintenance:** Pin major versions cleanly (`backend/requirements.txt`, `frontend/package.json`), review security advisories (`pip list --outdated`, `npm audit`), and verify tests after every runtime dependency update.
4. **Commit Messages:** Follow Conventional Commits (`feat: ...`, `fix: ...`, `docs: ...`, `test: ...`).
5. **Security & Privacy:** Never commit credentials, private tokens, or real user datasets.
