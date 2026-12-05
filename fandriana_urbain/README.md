# Système de Gestion Territoriale — District de Fandriana (Phase 0 : PostGIS + RBAC)

Plateforme WebSIG sécurisée de suivi **maison par maison** pour l'ensemble du **District de Fandriana (13 communes, 97 359 bâtiments)**.

## Architecture Phase 0

```text
fandriana_urbain/
├── run_server.py                     # Démarre PostGIS local, charge .env.local et lance FastAPI (127.0.0.1:8085)
├── alembic.ini & alembic/            # Migrations versionnées PostGIS (0001_phase0_postgis)
├── docker-compose.yml & .env.example # Déploiement conteneurisé PostGIS 16 + API
├── scripts/
│   ├── pg_local.sh                   # Cluster PostgreSQL + PostGIS local (127.0.0.1:5433, rôle sig_app)
│   └── backup_postgis.sh             # Sauvegarde quotidienne chiffrée AES-256-CBC (pg_dump + openssl)
├── pipeline/
│   ├── config.py                     # Configuration territoriale
│   ├── district_cli.py               # CLI unifié multi-districts (--district "Fandriana" / "Ihosy")
│   ├── 01_fetch_fandriana.py         # GADM 4, Copernicus DEM 30 m, Google Open Buildings v3, OSM
│   ├── 02_build_urban_db.py          # Calculs Z/pente 30 m + tuiles locales + SQLite initial
│   └── 03_migrate_sqlite_to_postgis.py # Migration non destructive -> PostGIS + comptes RBAC Argon2id
├── backend/
│   ├── security.py                   # Argon2id, sessions HttpOnly, CSRF, RBAC territorial, masquage PII
│   ├── pg_database.py                # Couche PostGIS paramétrée, qualité des données, audit immuable, export .gpkg
│   ├── schemas.py                    # Validation stricte Pydantic v2
│   ├── realtime.py                   # Hub SSE temps réel
│   └── app.py                        # API FastAPI sécurisée
├── frontend/                         # Interface WebSIG (connexion RBAC, badge "Estimé — À vérifier", audit)
└── tests/
    └── test_phase0_security_and_postgis.py # Suite d'intégration pytest contre PostGIS réel
```

## Utilisation

```bash
# 1. Démarrer l'application (lance PostgreSQL/PostGIS local + FastAPI sur 127.0.0.1:8085)
.venv/bin/python fandriana_urbain/run_server.py

# 2. Consulter les identifiants initiaux générés lors de la migration (fichier 0600 local)
cat fandriana_urbain/.initial_accounts.txt

# 3. Exécuter les tests d'intégration (PostGIS + RBAC + CSRF + Audit)
cd fandriana_urbain && ../.venv/bin/pytest -v tests/test_phase0_security_and_postgis.py

# 4. Lancer une sauvegarde chiffrée manuelle
fandriana_urbain/scripts/backup_postgis.sh
```
