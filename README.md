# Chemical Store Incompatibility Guard

Deterministic, fail-closed chemical storage safety verification prototype built with Python, FastAPI, Pydantic v2, SQLAlchemy 2.0 (SQLite dev / PostgreSQL-ready), and a vanilla HTML/CSS/JS dashboard.

## Run for Class Demo

```bash
uv sync
uv run chem-guard
```

- Dashboard: `http://127.0.0.1:8000`
- Swagger API Docs: `http://127.0.0.1:8000/docs`
- Run tests: `uv run pytest -v`
- Use PostgreSQL later: set `CHEM_GUARD_DATABASE_URL`

## Demo Flow

1. Top bar shows `Facility: 0 Conflicts` on startup.
2. Click the preset buttons at the top:
   - `Nitric Acid -> Flammable (A1)` -> `BLOCK` (dual-hazard `OXIDIZER` + `FLAMMABLE`, suggests `CAB-E-S1`).
   - `Nitric Acid -> Acid/HCl (B1)` -> `BLOCK` (CAS override catches Aqua Regia).
   - `Bleach -> Base/Ammonia (C1)` -> `BLOCK` (chloramine gas).
   - `Sulfuric Acid -> Base (C1)` -> `BLOCK` (exothermic neutralization).
   - `Sodium Metal -> General/Water (F1)` -> `BLOCK` (hydrogen gas hazard, suggests `CAB-G-S1`).
   - `Sodium Cyanide -> Acid Room (B1)` -> `BLOCK` (`SAME_ROOM` HCN gas check).
   - `NaCl -> General/Water (F1)` -> `ALLOW` (control test).
   - `Mystery X -> General (F1)` -> `MANUAL_REVIEW` (fail-closed).
3. Test `7664-93-9` (valid) vs `7664-93-8` (invalid) in the CAS Check-Digit Tester.
4. Click `Store Here Safely`, check **Audit Ledger**, then click **Reset Demo**.

## Core Logic Summary

- `src/chem_guard/domain/cas.py`: Mod-10 check-digit check on CAS numbers (e.g. `7664-93-9`: `3*1 + 9*2 + 4*3 + 6*4 + 6*5 + 7*6 = 129`, `129 mod 10 = 9`).
- `src/chem_guard/domain/engine.py`: Canonical sorted pairs `(min, max)`, multi-group Cartesian check, CAS-to-CAS overrides (`BLOCK`, `CAUTION`, or `ALLOW` exemption), fail-closed policy, scope hierarchy (`SAME_BIN`, `SAME_SHELF`, `SAME_CABINET`, `SAME_ROOM`), and alternative zone scorer.
- `src/chem_guard/db/session.py` + `models.py`: Multi-tenant PostgreSQL-compatible schema with canonical `CHECK` constraints and transactional zone write locks (`SELECT ... FOR UPDATE` on Postgres, transactional update lock on SQLite).
- `src/chem_guard/services/`: Fail-closed resolver, atomic check-and-store, audit log writer, and facility conflict scanner.
- `frontend/`: High-contrast lab dashboard using safe DOM APIs (no `innerHTML`).

*Educational decision-support prototype grounded in NOAA CAMEO, OSHA, and GHS guidance — always confirm with official SDS and EHS officers.*
# Chemical_Incompatibility_Guard
# Chemical_Incompatibility_Guard
