# AGENTS.md

Instrucciones para agentes de IA que trabajan en este repositorio (**Onside Stats** — backend Django/DRF + frontend React 19/Vite/TypeScript). Claude Code lee este archivo junto con `CLAUDE.md`; Gentle AI y otros agentes leen este archivo. **Mantén este archivo y `CLAUDE.md` en sync:** cualquier cambio en uno debe reflejarse en el otro.

Behavioral guidelines to reduce common LLM coding mistakes. Merge with project-specific instructions as needed.

**Tradeoff:** These guidelines bias toward caution over speed. For trivial tasks, use judgment.

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

Before implementing:
- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them - don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

## 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.

Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

When editing existing code:
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it - don't delete it.

When your changes create orphans:
- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.

The test: Every changed line should trace directly to the user's request.

### Comments and docstrings

- Keep docstrings short: 1-3 lines. State what the method does and, if not obvious, why.
- Only add a comment/docstring when the method is genuinely complex (non-obvious logic, tricky edge case, non-trivial "why"). Trivial methods need no docstring.
- Do not restate what the code already makes obvious. Do not add prose-length rationale blocks to code comments.

## 4. Goal-Driven Execution

**Define success criteria. Loop until verified.**

Transform tasks into verifiable goals:
- "Add validation" → "Write tests for invalid inputs, then make them pass"
- "Fix the bug" → "Write a test that reproduces it, then make it pass"
- "Refactor X" → "Ensure tests pass before and after"

For multi-step tasks, state a brief plan:
```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]
```

Strong success criteria let you loop independently. Weak criteria ("make it work") require constant clarification.

---

**These guidelines are working if:** fewer unnecessary changes in diffs, fewer rewrites due to overcomplication, and clarifying questions come before implementation rather than after mistakes.

## Comandos del proyecto

### Backend (Django / DRF) — trabajar desde `backend/`

- **Tests (canónico, lo que corre CI)**: `python manage.py test predictions`
- **Nota**: `pytest` está en `requirements-dev.txt` pero **no está configurado** (no hay `pytest.ini`/`pyproject.toml`/`setup.cfg` con `DJANGO_SETTINGS_MODULE`), así que un `pytest` a secas fallaría — usa siempre `manage.py test`.
- **Migraciones**: `python manage.py makemigrations` / `python manage.py migrate` (el script `dev.ps1` aplica migraciones antes de arrancar)
- **Servidor de desarrollo**: `python manage.py runserver` (o `dev.ps1`, que además levanta el frontend)
- **Python del venv local (Windows)**: `../futbol_venv/Scripts/python.exe` (el venv vive fuera del repo, en `futbol_apuestas/`)

### Frontend (React 19 / Vite / TypeScript / Tailwind) — trabajar desde `frontend/`

- **Tests**: `npm run test` (Vitest + Testing Library)
- **Lint**: `npm run lint` (oxlint)
- **Build + typecheck**: `npm run build` (`tsc -b && vite build`)
- **Servidor de desarrollo**: `npm run dev`

### CI (referencia)

`.github/workflows/ci.yml` corre: backend `python manage.py test predictions` (Python 3.13) y frontend `npm run lint`, `npm run test`, `npm run build` (Node 22).

## Skills instaladas

Skills comunitarias para agentes, instaladas vía `npx skills add` (fuente en `.agents/skills/` — universal — con symlinks en `.claude/skills/` para Claude Code):

- **Backend / Django** — `django-patterns` (arquitectura + DRF + ORM), `django-security`, `django-tdd`, `python-testing-patterns` (pytest), `python-anti-patterns` (revisión)
- **Frontend / React** — `vercel-react-best-practices` (rendimiento Vercel), `typescript-advanced-types`, `javascript-testing-patterns` (Vitest/Testing Library), `typescript-react-reviewer` (revisión React 19 + TS)
- **Calidad transversal** — `code-review-and-quality` (revisión multi-eje), `frontend-ui-engineering` (UI accesible y de producción), `webapp-testing` (Playwright), `context7` (docs actualizadas de librerías)
- **Dominio** — `betting-analyst` (local, análisis de apuestas)

Todas se cargan bajo demanda por nombre con la herramienta `skill`. Para restaurarlas tras un clone fresco: `npx skills add <owner/repo> --skill <nombre> --yes` (el CLI genera `skills-lock.json`). **Precaución:** son skills comunitarias no auditadas que se ejecutan con permisos completos del agente — revisar antes de usar.
