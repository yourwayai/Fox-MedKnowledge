# Contributing to Fox-MedKnowledge

Thank you for contributing to **Fox-MedKnowledge**!

## Scope & Safety Boundaries

- Fox-MedKnowledge is an **educational and research learning workspace**, not a clinical decision support system. Do not introduce features that present diagnosis, prescribing, or treatment recommendations.
- Never commit copyrighted textbooks, paywalled papers, confidential data, or real API keys.
- Test fixtures in `examples/sample-documents/` and `backend/tests/` must use openly licensed or synthetic content only.
- Disclose any new third-party dependency, model weight, or dataset along with its license.

## Development Workflow

1. Fork or branch from `main` (e.g., `feat/pdf-upload`, `fix/citation-scroll`).
2. Keep changes focused and add/update unit or integration tests.
3. Run checks before opening a PR:
   - Frontend (`apps/web`): `npm test && npm run build`
   - Backend (`backend`): `pytest` (and `ruff check .` if installed)
4. Update documentation (`docs/`, API contracts, `.env.example`) when changing configuration or interfaces.

## Commit Style

Follow Conventional Commits where practical: `feat:`, `fix:`, `docs:`, `chore:`, `test:`, `refactor:`.

## Third-Party Attribution

The frontend in `apps/web/` originates from [yourwayai/fox](https://github.com/yourwayai/fox) (MIT License). Keep `NOTICE` and `THIRD_PARTY_LICENSES/fox-MIT.txt` intact.
