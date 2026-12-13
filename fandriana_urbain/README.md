# SIG-District Fandriana — WebSIG Sécurisé (Phases 0, 1 & 2)

Application opérationnelle de gestion territoriale par bâtiment et par ménage pour le **District de Fandriana** (`13 communes`, `302 Fokontany officiels`, `97 359 bâtiments` actifs dans PostgreSQL/PostGIS).

> Voir également la documentation complète à la racine du dépôt : [README principal](../README.md).

## Modules intégrés

- **Phase 0 (Socle PostGIS & Sécurité)** : PostgreSQL + PostGIS + Alembic, Argon2id, cookies `HttpOnly`, CSRF (`X-CSRF-Token`), RBAC territorial (`super_admin`, `chef_district`, `maire`, `chef_fokontany`, `agent_terrain`, `observateur`), masquage PII, journal immuable `audit_logs`, temps réel SSE, export QGIS `.gpkg`, sauvegarde chiffrée `AES-256-CBC`.
- **Phase 1 (Référentiel Fokontany & Bâti/Ménage)** : 302 Fokontany officiels (BNGRC/FTM/OCHA COD-AB) avec jointure spatiale `ST_Contains`, table relationnelle `households` (0..N ménages par bâtiment), pièces jointes hors racine web (`storage/attachments/`, contrôle magic-bytes <= 5 Mio), workflow non destructif (`archived_from` / `replaced_by_id`).
- **Phase 2 (4 Modules Métiers)** :
  1. Infrastructures & accessibilité spatiale PostGIS (`< 500 m` eau, `< 5 km` CSB, `< 2 km` EPP).
  2. Économie locale & fiscalité communale IFPB/IFT (restreinte Mairie/District).
  3. Projets PCD/PRD/PIC & arbitrage des zones déficitaires.
  4. Risques naturels & plan de contingence BNGRC (`13 070` bâtis >= 16°, bas-fonds inondables).

## Commandes usuelles

```bash
# Démarrer PostGIS local + API FastAPI (http://127.0.0.1:8085/)
.venv/bin/python fandriana_urbain/run_server.py

# Appliquer les migrations Alembic
cd fandriana_urbain && ../.venv/bin/alembic upgrade head

# Tests unitaires (sans base) puis suite complète avec PostGIS (35 tests)
cd fandriana_urbain && ../.venv/bin/pytest -m "not integration" -q
bash fandriana_urbain/scripts/prepare_test_db.sh && (cd fandriana_urbain && ../.venv/bin/pytest -q)

# Vérifier qu'une sauvegarde chiffrée est restaurable (base temporaire, nettoyage auto)
fandriana_urbain/scripts/test_backup_restore.sh

# Sauvegarde quotidienne chiffrée (AES-256-CBC PBKDF2)
fandriana_urbain/scripts/backup_postgis.sh
```
