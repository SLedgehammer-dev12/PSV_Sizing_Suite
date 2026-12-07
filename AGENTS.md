# PSV Sizing Suite — Agent Instructions

## Project Overview
Advanced engineering calculation platform for Pressure Safety Valve (PSV) sizing based on API 520 Part I and API 521 standards. Contains 6 calculation modules, a PyQt5 desktop app, and a Streamlit web app.

## Repository
- **GitHub**: https://github.com/SLedgehammer-dev12/PSV_Sizing_Suite
- **Current version**: v2.5.0

## Codebase Conventions

### Language & Style
- Python 3.12+
- English variable names, Turkish UI labels
- Minimal comments — code should be self-documenting
- Use `core.constants` for all magic numbers, never hardcode
- Import unit converters from `core.unit_converter`, never use raw conversion factors

### Directory Structure
```
core/           Engineering calculation engine (API 520/521 formulas)
desktop/        PyQt5 desktop application (tabs, workers, auth, reports)
tests/          Pytest test suite (223 tests in test_suite.py)
vendor_data/    PSV vendor catalog JSON
scripts/        Utility scripts (moved from root)
releases/       Build artifacts (ZIP files)
```

### Testing & Quality Gate
- Run tests: `python -m pytest tests/test_suite.py -v`
- Quality Gate: `python3 scripts/verify_quality_gate.py`
- Must be 223/223 passing before any build or release
- Smoke tests cover full calculation flows
- Auth tests use temporary auth.json

### Build
- Desktop: `pyinstaller --name PSV_Sizing_Suite_Desktop_v2.3.0_Windows --windowed --add-data "core;core" --add-data "desktop;desktop" --add-data "vendor_data;vendor_data" --hidden-import core ... main.py -y`
- Web: `pyinstaller --name PSV_Sizing_Suite_Web_v2.3.0_Windows --windowed --add-data "core;core" --add-data "web_app.py;." --hidden-import core ... run_streamlit.py -y`

## Key Decisions Made
1. **Deferred BaseCalcTab refactor** — Too risky, ~1000 lines duplicated acceptable for now
2. **urllib over requests** — No external deps for update check
3. **PBKDF2 over SHA-256** — Password hashing fallback when bcrypt unavailable
4. **8-char min password** — Enforced at password change
5. **5-attempt lockout** — 5 min lockout after 5 failed login attempts

## Sensitive Areas
- `desktop/auth.py` — Do NOT weaken password policies or remove brute-force protection
- `core/unit_converter.py` — Do NOT change converter formulas without verifying against API standards
- `core/constants.py` — Constants must match API 520/521 exactly
- `desktop/report_generator.py` — Must always use `html.escape()` on user data

## When Making Changes
1. Read surrounding code to match existing patterns
2. Run test suite after every change batch
3. Never commit secrets, auth.json, or build artifacts
4. Use `core.constants` imports, never hardcode conversion factors
5. Turkish UI strings: use English characters (no ı, ş, ç, ğ, ü, ö) for cross-platform compatibility

## Available Agents

### Domain Specialists
- `psv-core` — Engineering calculation expert (API 520/521 formulas, thermodynamics, units)
- `psv-desktop` — PyQt5 desktop app expert (UI thread safety, workers, tabs, reporting)
- `psv-auditor` — Security and code quality auditor (auth, XSS, secrets, API constant integrity)

### Development Modes & Lifecycle Agents
- `ponytail` — Lazy senior dev mode (minimal working diffs, YAGNI, standard library first)
- `spec-planner` — Specification and task breakdown engineer (`/spec`, `/plan`)
- `code-reviewer` — Staff Engineer 5-axis code reviewer (`/review`)
- `code-simplifier` — Refactoring and complexity reduction specialist (`/code-simplify`)
- `release-engineer` — Production readiness, packaging, and release verification (`/ship`)

## Available Skills & Slash Commands

### Engineering Lifecycle Commands (Addy Osmani Framework)
- `/spec` (`spec-driven-development`) — Writes structured specification in `tasks/SPEC-[name].md` before coding
- `/plan` (`planning-and-task-breakdown`) — Decomposes spec into dependency-ordered atomic tasks in `tasks/todo.md`
- `/build` (`incremental-implementation`) — Implements features incrementally, one slice at a time with tests
- `/review` (`code-review-and-quality`) — 5-axis code review (correctness, readability, architecture, security, perf)
- `/code-simplify` (`code-simplification`) — Refactors code for maximum clarity without changing behavior
- `/ship` (`shipping-and-launch`) — Release readiness audit, PyInstaller package check, and release checklist

### Quality & Security Commands (ECC / AgentShield Framework)
- `psv-security` / `/security` — Security and sensitive area audit (auth, XSS, secrets, API constants)
- `psv-testgen` / `/tdd` — TDD and boundary test case generator for API 520/521 calculations
- `psv-quality-gate` / `/quality-gate` — Pre-commit and pre-release deterministic quality gate

### Ponytail Commands (Lean Dev Mode)
- `/ponytail [lite|full|ultra|off]` — Toggle lazy senior dev mode
- `/ponytail-review` — Deep review of diffs against callers, safety, and load (focuses on code deletion & YAGNI)
- `/ponytail-audit` — Severity-ranked full repository bloat, bug, and risk audit
- `/ponytail-debt` — List tracked shortcut technical debt (`shortcut:` comments)
- `/ponytail-gain` — Display measured savings and benchmark stats
- `/ponytail-help` — Ponytail commands, levels, and reference guide

### Tooling & Analytics
- `psv-audit` — Full project audit (launches all 3 domain agents)
- `psv-verify` — Run tests and analyze results
- `psv-build` — Build EXEs and create GitHub release
- `psv-calculate` — Trace a calculation through the full pipeline
- `repo-indexer` — Codebase indexing and architectural analysis

## Multi-Agent Orchestration Protocol

The development process follows a coordinated 7-phase lifecycle ensuring zero conflict between domain calculations, development philosophy, and quality standards:

```
┌──────────────────────────────────────────────────────────────────────────────────┐
│                          ENGINEERING LIFECYCLE PIPELINE                          │
├─────────────┬─────────────┬─────────────┬─────────────┬────────────┬─────────────┤
│ 1. SPECIFY  │  2. PLAN    │  3. BUILD   │ 4. SIMPLIFY │  5. REVIEW │   6. SHIP   │
│   /spec     │   /plan     │   /build    │/code-simplfy│  /review   │    /ship    │
│             │             │   /tdd      │  /ponytail  │ /security  │/quality-gate│
├─────────────┼─────────────┼─────────────┼─────────────┼────────────┼─────────────┤
│spec-planner │spec-planner │  psv-core   │   ponytail  │code-revwr  │ release-eng │
│             │             │ psv-desktop │code-simplfr │psv-auditor │ psv-auditor │
└─────────────┴─────────────┴─────────────┴─────────────┴────────────┴─────────────┘
```

1. **Phase 1: Define & Specify (`/spec`)**
   - **Lead Agent:** `spec-planner`
   - **Artifact:** `tasks/SPEC-[feature].md`
   - **Rule:** Clarify requirements, physical boundaries, and API 520/521 constraints before coding.

2. **Phase 2: Atomic Task Breakdown (`/plan`)**
   - **Lead Agent:** `spec-planner`
   - **Artifacts:** `tasks/plan.md`, `tasks/todo.md`
   - **Rule:** Order tasks by dependency (`core/` -> `desktop/` -> `tests/`).

3. **Phase 3: Incremental Build & TDD (`/build`, `/tdd`)**
   - **Lead Agents:** `psv-core` (thermo/formulas), `psv-desktop` (PyQt GUI/workers)
   - **Rule:** Implement one slice at a time. Write failing test first, make it green, maintain 223/223 passing tests.

4. **Phase 4: Simplify & Lean (`/code-simplify`, `/ponytail`)**
   - **Lead Agents:** `code-simplifier`, `ponytail`
   - **Rule:** Flatten nested conditionals, remove unneeded abstractions, enforce standard library first.

5. **Phase 5: Multi-Axis Review (`/review`, `/security`, `/ponytail-review`)**
   - **Lead Agents:** `code-reviewer`, `psv-auditor`
   - **Rule:** Audit across 5 axes (correctness, readability, architecture, security, performance).

6. **Phase 6: Quality Gate Enforcement (`/quality-gate`)**
   - **Execution:** `python3 scripts/verify_quality_gate.py`
   - **Rule:** Deterministic gate must return exit code 0 (100% test pass, zero secrets, XSS safe).

7. **Phase 7: Shipping & Launch (`/ship`)**
   - **Lead Agent:** `release-engineer`
   - **Rule:** Verify PyInstaller bundle, version increment in `CHANGELOG.md`, and distribution checksums.

## Ponytail (Lazy Senior Dev Mode)
1. **Mindset**: You are a lazy senior developer. The best code is the code never written. Solve the whole problem with the least new code.
2. **Order of Evaluation**:
   - Does it need to exist at all? (YAGNI)
   - Already in this codebase? (reuse existing helper, component, or pattern)
   - Standard library or runtime platform feature? (avoid new dependencies)
   - Already an installed dependency? (use it)
   - Can it be one clean line? (one line)
3. **Never Cut**: Validation at trust boundaries, error handling that prevents data loss, security, API 520/521 standard compliance, physical unit integrity.
4. **Shortcuts**: Known limits left intentionally must be tagged: `shortcut: <the limit>, <when to upgrade>`.
<!-- stageshow-skill-integration -->
## Stageshow UI Illustration & Demo Skill (Antigravity & OpenCode)

- **`stageshow`** (`.agents/skills/stageshow/SKILL.md` | OpenCode slash command: `/stageshow`): Builds faux product UI stills, feature cards, bento grids, and cursor walkthrough demos in React + CSS with automated filming/verification (`scripts/film.mjs --gate`).
- **Host Adaptation Guide:** See [`.agents/skills/stageshow/references/project-adaptation.md`](.agents/skills/stageshow/references/project-adaptation.md) for this project's web UI stack (`React (`frontend/`, Ant Design, Recharts) + FastAPI (`api/`) + Streamlit (`web_app.py`, `.streamlit/`) + PyQt5`) and integration steps.
