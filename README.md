# SIG-District Madagascar — Plateforme de Gestion Territoriale, Suivi par Maison & Cartographie du Relief

Plateforme WebSIG complète, sécurisée et **100 % automatisée par programmation** destinée à la gestion administrative, territoriale, démographique, fiscale et environnementale des districts de Madagascar.

Le dépôt réunit deux ensembles complémentaires :
1. **`fandriana_urbain/` (SIG-District WebSIG + PostGIS)** : application opérationnelle de suivi **bâtiment par bâtiment** et **ménage par ménage** pour l'ensemble du **District de Fandriana (13 communes, 302 Fokontany officiels, 97 359 bâtiments)**, extensible à tout district de Madagascar via CLI.
2. **`src/` & `web/` (Cartographie 2D/3D du Relief — Région d'Ihorombe)** : chaîne programmatique pure (GDAL/OGR, NumPy, PyCairo, MapLibre GL JS) produisant des planches A3 (PDF/SVG/PNG 300 DPI), des visualisations Web 2D/3D locales et des exports QGIS 3D standard (`.gpkg` XYZ, `.2dm`, `.obj`, `.stl`, `.tif`).

---

## Sommaire

1. [Chiffres clés et couverture territoriale](#1-chiffres-clés-et-couverture-territoriale)
2. [Architecture complète du dépôt](#2-architecture-complète-du-dépôt)
3. [Fonctionnalités réalisées par phase (Phases 0, 1 et 2)](#3-fonctionnalités-réalisées-par-phase-phases-0-1-et-2)
4. [Modèle de données PostgreSQL / PostGIS](#4-modèle-de-données-postgresql--postgis)
5. [Sécurité, authentification et RBAC territorial](#5-sécurité-authentification-et-rbac-territorial)
6. [Catalogue complet des endpoints API](#6-catalogue-complet-des-endpoints-api)
7. [Installation et démarrage rapide](#7-installation-et-démarrage-rapide)
8. [Pipeline SIG & CLI multi-districts](#8-pipeline-sig--cli-multi-districts)
9. [Interopérabilité QGIS, cartographie 3D et sauvegardes chiffrées](#9-interopérabilité-qgis-cartographie-3d-et-sauvegardes-chiffrées)
10. [Tests automatisés et qualité logicielle](#10-tests-automatisés-et-qualité-logicielle)

---

## 1. Chiffres clés et couverture territoriale

### District de Fandriana (Région Amoron'i Mania) — Données PostGIS actives

| Indicateur | Valeur vérifiée | Source / Méthode |
| :--- | :--- | :--- |
| **Communes couvertes** | `13` | GADM 4.1 + COD-AB OCHA |
| **Fokontany officiels (`is_official`)** | `302` (avec P-Code `MG22204...` et géométries `MultiPolygon`) | BNGRC / FTM / OCHA COD-AB (`mdg_admin4.geojson`) |
| **Bâtiments actifs suivis** | `97 359` | Google Open Buildings v3 + OpenStreetMap |
| **Rattachement spatial exact** | `95 365` par `ST_Contains` + `1 994` par plus proche bordure | Jointure spatiale PostGIS (`EPSG:4326` / `EPSG:32738`) |
| **Bâtiments en zone de pente >= 16°** | `13 070` (dont `760` critiques >= 25°) | MNT Copernicus DEM GLO-30 (`slope_deg`) |
| **Infrastructures & pistes seedées** | `97` (EPP/CEG/Lycées, CSB, points d'eau, pistes rurales) | OpenStreetMap + chefs-lieux communaux |
| **Activités économiques recensées** | `30` initiales (+ saisie terrain) | OpenStreetMap + terrain |
| **Zones d'aléas hydrologiques BNGRC** | `35` couloirs bas-fonds inondables (buffer 60 m UTM) | Hydrographie OSM + MNT |

#### Répartition des bâtiments et Fokontany par commune

| Commune | Bâtiments actifs | Fokontany officiels |
| :--- | ---: | ---: |
| Fandriana | 16 490 | 43 |
| Miarinavaratra | 13 591 | 41 |
| Sandrandahy | 10 987 | 38 |
| Tsarazaza | 10 732 | 35 |
| Mahazoarivo | 8 301 | 21 |
| Imito | 8 056 | 22 |
| Fiadanana | 6 764 | 28 |
| SahamadioFisakana | 6 756 | 27 |
| Ambohimahazo | 5 655 | 14 |
| Ankarinoro | 3 850 | 8 |
| Betsimisotra | 2 749 | 11 |
| Tatamalaza | 2 117 | 5 |
| Milamaina | 1 311 | 9 |
| **Total District** | **97 359** | **302** |

### Région d'Ihorombe — Chaîne Relief 2D/3D (`src/`)

- **Superficie** : `26 113,5 km²` (Copernicus DEM GLO-90, `EPSG:32738`)
- **Altitude** : min. `185 m` | max. `2 615 m` | moyenne `822 m` (médiane `794 m`)
- **Districts** : **Ihosy** (`17 173,5 km²`), **Iakora** (`4 648,9 km²`), **Ivohibe** (`4 291,4 km²`)

---

## 2. Architecture complète du dépôt

```text
CARTOGRAPHIE/
├── README.md                                  # Documentation générale de la plateforme
├── requirements.txt                           # Dépendances Python épinglées (GDAL, FastAPI, Alembic, Argon2...)
├── .gitignore                                 # Exclusions strictes secrets, PGDATA, backups, storage/, rasters
├── feuille_de_route_gestion_district.md       # Analyse stratégique et feuille de route multi-phases
├── run_all.py                                 # Pipeline complet cartographie relief Ihorombe (étapes 1 à 5)
│
├── src/                                       # Chaîne cartographique relief 2D/3D (Ihorombe)
│   ├── config.py
│   ├── 01_fetch_data.py                       # GADM 4.1, Copernicus DEM 90 m, OSM Overpass, MapLibre
│   ├── 02_process_relief.py                   # MNT, ombrage, pentes, courbes, GeoPackage, SLD, .qgs
│   ├── 03_render_static_map.py                # Planche A3 300 DPI (PDF, SVG, PNG) via PyCairo
│   ├── 04_export_web_and_styles.py            # Tuiles relief locales et MNT 3D (100 % hors-ligne)
│   ├── 05_export_qgis_3d.py                   # Exports 3D QGIS (.gpkg XYZ, .2dm MDAL, .obj, .stl, .tif)
│   └── serve_web.py                           # Serveur HTTP local sécurisé (127.0.0.1:8765)
├── web/                                       # Visualiseur Web 2D/3D Ihorombe (hors-ligne)
├── data/ & output/                            # Données traitées et sorties A3/3D (dont artefacts .gpkg/.tif ignorés)
│
└── fandriana_urbain/                          # Plateforme WebSIG Sécurisée de Gestion de District
    ├── run_server.py                          # Lance PostgreSQL/PostGIS local, charge .env.local, démarre Uvicorn (8085)
    ├── alembic.ini                            # Configuration Alembic
    ├── pytest.ini                             # Configuration pytest (-p no:anyio)
    ├── docker-compose.yml & .env.example      # Stack PostGIS 16 + API prête pour déploiement conteneurisé
    ├── alembic/versions/
    │   ├── 0001_phase0_postgis_schema.py      # Socle PostGIS, RBAC, sessions, qualité, audit immuable
    │   ├── 0002_phase1_fokontany_households.py# Fiches Fokontany, households, house_attachments, lifecycle non destructif
    │   └── 0003_phase2_business_modules.py    # Infrastructures, économie, fiscalité, projets PCD/PRD, aléas BNGRC
    ├── scripts/
    │   ├── pg_local.sh                        # Cluster PostgreSQL + PostGIS local (127.0.0.1:5433, sig_app)
    │   └── backup_postgis.sh                  # Sauvegarde quotidienne chiffrée AES-256-CBC PBKDF2 (pg_dump + openssl)
    ├── pipeline/
    │   ├── config.py                          # Configuration territoriale Fandriana
    │   ├── district_cli.py                    # CLI unifié multi-districts (--district "Fandriana" / "Ihosy")
    │   ├── 01_fetch_fandriana.py              # GADM, Copernicus DEM 30 m, Google Open Buildings v3, OSM
    │   ├── 02_build_urban_db.py               # Calculs Z/pente 30 m + tuiles locales + SQLite initial
    │   ├── 03_migrate_sqlite_to_postgis.py    # Migration non destructive SQLite -> PostGIS + comptes initiaux Argon2id
    │   ├── 04_import_fokontany.py             # Import officiel BNGRC/FTM/COD-AB + jointure spatiale ST_Contains
    │   ├── 05_seed_phase2_data.py             # Initialisation OSM/hydro/MNT des 4 modules métiers Phase 2
    │   ├── 06_build_dem_tiles_3d.py           # Tuiles MNT 3D Terrarium RGB locales (zooms 10..13)
    │   └── 07_build_offline_sat.py            # Pack satellite Full-HD MBTiles hors-ligne (24 808 tuiles)
    ├── backend/
    │   ├── app.py                             # Point d'entrée FastAPI (lifespan, CSP stricte, montage routeurs)
    │   ├── security.py                        # Argon2id, cookies HttpOnly, CSRF, RBAC territorial, masquage PII
    │   ├── db_pool.py                         # Pool psycopg2 et journalisation immuable write_audit()
    │   ├── spatial_utils.py                   # Résolution territoriale PostGIS ST_Contains par coordonnée
    │   ├── deps.py                            # Dépendances FastAPI (get_current_user, verify_csrf, parse_bbox)
    │   ├── pg_database.py                     # Façade unifiée réexportant l'ensemble des dépôts
    │   ├── schemas.py & schemas_phase2.py     # Schémas Pydantic v2 stricts (Phases 0, 1, 2)
    │   ├── auth_repo.py                       # Authentification, sessions, utilisateurs, audit_logs
    │   ├── houses_repo.py                     # Bâti, événements temps réel, statistiques, filtres BBOX
    │   ├── fokontany_repo.py                  # Fiches officielles Fokontany et export GeoJSON simplifié
    │   ├── households_repo.py                 # Ménages 0..N, recalcul occupants, masquage PII
    │   ├── attachments_repo.py                # Stockage sécurisé hors racine web (magic-bytes, max 5 Mio)
    │   ├── lifecycle_repo.py                  # Correction géométrique (archived_from) & fusion doublons
    │   ├── infra_repo.py                      # Infrastructures, pistes saisonnières & accessibilité ST_DWithin
    │   ├── economy_fiscal_repo.py             # Activités économiques & rôles fiscaux IFPB/IFT restreints
    │   ├── projects_risks_repo.py             # Projets PCD/PRD, arbitrage déficitaire & risques BNGRC
    │   ├── export_gpkg.py                     # Export GeoJSON & GeoPackage QGIS (.gpkg, EPSG:32738)
    │   ├── realtime.py                        # Hub SSE (Server-Sent Events) temps réel
    │   ├── routes_auth.py                     # Routes /api/auth/*, /api/users, /api/audit-logs
    │   ├── routes_houses.py                   # Routes /api/houses*, /api/events, /api/stream, /api/export/*
    │   ├── routes_phase1.py                   # Routes /api/fokontany*, households, attachments, lifecycle
    │   ├── routes_phase2.py                   # Routes /api/infrastructures*, /api/accessibility, /api/economy/*, /api/fiscal/*, /api/projects*, /api/risks/*
    │   └── routes_tiles.py                    # Serveur tuiles satellite locales MBTiles (/api/tiles/sat/* + overzoom)
    ├── frontend/
    │   ├── index.html                         # Interface WebSIG complète (aucun JS/CSS inline)
    │   ├── theme-init.js                      # Initialisation thème clair/sombre/système
    │   ├── app.js                             # Contrôleur principal WebSIG & écouteurs d'événements
    │   ├── styles/                            # Design System Standard Universel (tokens.css, layout.css, components.css)
    │   ├── js/                                # Modules frontaux (config.js, ui.js, map_style.js, map.js, map_labels.js, map_tools.js, households.js, fokontany.js, phase2_infra.js, phase2_gov.js)
    │   └── vendor/                            # MapLibre GL JS hébergé localement (100 % offline)
    ├── storage/attachments/                   # Pièces jointes terrain hors racine web (gitignored)
    └── tests/
        ├── test_phase0_security_and_postgis.py
        ├── test_phase1_fokontany_households_workflow.py
        └── test_phase2_business_modules.py
```

---

## 3. Fonctionnalités réalisées par phase (Phases 0, 1 et 2)

### Phase 0 — Consolidation, Sécurisation & Migration PostGIS
- **Migration transactionnelle SQLite -> PostgreSQL + PostGIS** (`sig_district`) avec schéma versionné sous Alembic.
- **Provenance & fiabilité des données** : chaque bâtiment possède `data_source`, `verification_status` (`non_verifie`, `en_verification`, `verifie_terrain`), `is_heuristic_default`, `verified_by`, `verified_at`. Les 97 359 bâtiments importés sont marqués explicitement **« Estimé — À vérifier sur le terrain »** dans l'interface WebSIG.
- **Traçabilité immuable** : toute mutation (`CREATE`, `UPDATE`, `ARCHIVE`, `EVENT`, `CORRECT_GEOMETRY`, `MERGE_DUPLICATE`, `UPLOAD_ATTACHMENT`, `UPSERT_FISCAL`, `EXPORT_GPKG`) alimente la table `audit_logs`, protégée au niveau PostgreSQL par le trigger `trg_audit_logs_immutable` interdisant `UPDATE` et `DELETE`.
- **Temps réel & QGIS** : diffusion SSE (`/api/stream`) et export GeoPackage synchronisable dans QGIS (`/api/export/gpkg`).

### Phase 1 — Référentiel Territorial Officiel & Séparation Bâti / Ménage
- **Limites officielles des Fokontany** : intégration des 302 Fokontany officiels (P-Codes + géométries) et jointure spatiale PostGIS recalculant l'affectation exacte des 97 359 bâtiments.
- **Découplage Bâtiment <-> Ménages (0..N)** : un bâtiment (`houses` / vue `buildings`) héberge 0 à N ménages (`households`), avec suivi du chef de ménage, téléphone, occupants, enfants `< 5 ans`, seniors `>= 65 ans`, vulnérabilité, accès eau/électricité/assainissement et statut d'occupation. Le total des occupants du bâtiment est recalculé automatiquement.
- **Pièces jointes sécurisées hors racine web** : dépôt de photos de façade, arrêtés/permis et croquis dans `fandriana_urbain/storage/attachments/`, validé par **magic-bytes réels** (`JPEG`, `PNG`, `WebP`, `PDF`), taille limitée à **5 Mio** et noms UUID aléatoires sur disque.
- **Workflow de validation terrain non destructif** :
  - *Correction géométrique* : archive l'ancien bâtiment (`lifecycle_status = 'archive'`, `replaced_by_id = nouveau_id`), crée le bâtiment corrigé certifié avec `archived_from = ancien_id` et transfère ménages et pièces jointes.
  - *Fusion de doublons Open Buildings* : passe les doublons en `lifecycle_status = 'fusionne'`, renumérote/rattache leurs ménages et pièces jointes sur le bâtiment cible et préserve les identifiants fusionnés dans `archived_from`.

### Phase 2 — Modules Métiers de Gestion de District
1. **Infrastructures & Services Publics** : inventaire géolocalisé (EPP, CEG, Lycées, CSB, CHRD, points d'eau, marchés, bâtiments publics, pistes rurales saisonnières, ouvrages hydroagricoles) et calcul dynamique PostGIS UTM (`ST_DWithin`) par Fokontany des taux d'accès à `< 500 m` d'un point d'eau, `< 5 km` d'un CSB/CHRD et `< 2 km` d'une école.
2. **Économie Locale & Fiscalité Communale** : recensement des activités économiques (commerces, artisanat, marchés, collecte agricole, transport) + gestion des rôles fiscaux **IFPB / IFT** par bâtiment avec calcul du taux de recouvrement, mise à jour synchronisée de `houses.tax_status` et cloisonnement strict aux profils habilités.
3. **Projets de Développement & Investissements (PCD/PRD/PIC)** : portefeuille de projets (localisation, bailleur, entreprise, budgets engagés/décaissés, avancement physique/financier, jalons) et tableau d'**arbitrage budgétaire** classant les Fokontany prioritaires selon le croisement déficits eau / pente >= 16° / alertes / absence de projet actif.
4. **Risques Naturels & Résilience (Plan de contingence BNGRC)** : croisement des bâtiments avec la pente MNT 30 m (`13 070` bâtis >= 16°, `760` >= 25°), les zones inondables de bas-fonds (`hazard_zones`) et les zones d'érosion/lavaka pour produire la synthèse communale de contingence.

---

## 4. Modèle de données PostgreSQL / PostGIS

| Table / Vue | Rôle principal | Relations & géométries |
| :--- | :--- | :--- |
| `districts` | Districts administratifs | `GEOMETRY(MultiPolygon, 4326)` |
| `communes` | 13 communes du district | FK `district_id`, `GEOMETRY(MultiPolygon, 4326)` |
| `fokontany` | 302 Fokontany officiels COD-AB | FK `commune_id`, `pcode`, `is_official`, `GEOMETRY(MultiPolygon, 4326)` |
| `users` & `user_sessions` | Comptes RBAC et sessions actives | Hashes Argon2id, tokens SHA-256, `csrf_token`, TTL |
| `houses` (et vue `buildings`) | Registre géolocalisé du bâti | FK `district_id`, `commune_id`, `fokontany_id`, `geom` (4326), `geom_utm` (32738), `lifecycle_status`, `archived_from`, `replaced_by_id` |
| `households` | Ménages rattachés (0..N par maison) | FK `house_id`, vulnérabilité, accès eau/élec/assainissement |
| `house_attachments` | Métadonnées des pièces jointes | FK `house_id`, SHA-256, taille <= 5 Mio, stockage hors webroot |
| `house_events` | Journal des événements terrain temps réel | FK `house_id`, gravité et synchronisation alerte bâtiment |
| `infrastructures` | Équipements publics & pistes rurales | `geom` / `geom_utm` (`Geometry` : point ou ligne), état saisonnier |
| `economic_activities` | Tissus économiques locaux | FK `district_id`, `commune_id`, `fokontany_id`, `house_id` |
| `fiscal_rolls` | Rôles fiscaux IFPB/IFT annuels | FK `house_id`, unicité `(house_id, tax_year, tax_type)` |
| `development_projects` & `project_milestones` | Portefeuille PCD/PRD/PIC et jalons | Localisation, budgets Ar, avancements physique/financier |
| `hazard_zones` | Aléas BNGRC (inondation, lavaka, pente) | `geom` / `geom_utm` (index GIST) |
| `audit_logs` | Journal immuable de traçabilité | Trigger SQL `prevent_audit_logs_mutation()` |

---

## 5. Sécurité, authentification et RBAC territorial

- **Hachage des mots de passe** : **Argon2id** (`argon2-cffi`).
- **Sessions & Cookies** : identifiant de session aléatoire 256 bits stocké sous forme de condensat **SHA-256** en base ; cookie `HttpOnly; SameSite=Lax` (préfixe `__Host-sig_session` + `Secure` activé dès `COOKIE_SECURE=true` en HTTPS). Expiration 12 h par défaut et révocation immédiate à la déconnexion.
- **Protection CSRF** : double vérification par en-tête obligatoire `X-CSRF-Token` comparé en temps constant (`secrets.compare_digest`) sur toutes les requêtes `POST`, `PATCH` et `DELETE`.
- **Anti brute-force** : limitation des échecs de connexion par adresse IP (`15` échecs / 60 s -> `HTTP 429`).
- **En-têtes HTTP de sécurité** : `Content-Security-Policy` stricte (`default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; frame-ancestors 'none'`), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store` sur `/api/`. Aucun `innerHTML`, script ou style en ligne dans le frontend.
- **Matrice RBAC territoriale** :

| Rôle | Périmètre visible | Écriture bâti/ménages/infra | Fiscalité IFPB/IFT | Audit & Utilisateurs | PII propriétaires/ménages |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `super_admin` | Tous districts | Oui | Oui | Oui | En clair |
| `chef_district` | Son district | Oui | Oui | Oui | En clair |
| `maire` | Sa commune | Oui | Oui (sa commune) | Audit oui | En clair |
| `chef_fokontany` | Son Fokontany | Oui (son Fokontany) | Refusé (`403`) | Refusé (`403`) | En clair |
| `agent_terrain` | Son Fokontany / Commune | Oui (son périmètre) | Refusé (`403`) | Refusé (`403`) | En clair |
| `observateur` | Son district (lecture seule) | Refusé (`403`) | Refusé (`403`) | Refusé (`403`) | **Masquées (`***`)** |

---

## 6. Catalogue complet des endpoints API

### Santé, Authentification & Audit
- `GET /api/health` — État du service FastAPI + PostGIS
- `POST /api/auth/login` — Connexion Argon2id et émission cookie HttpOnly + jeton CSRF
- `POST /api/auth/logout` — Révocation de session en base (CSRF requis)
- `GET /api/auth/me` — Profil connecté et jeton CSRF
- `GET /api/users` / `POST /api/users` — Gestion des utilisateurs (rôles admin)
- `GET /api/audit-logs` — Consultation du journal immuable (`super_admin`, `chef_district`, `maire`)

### Bâti, Temps réel & Exports SIG (Phase 0)
- `GET /api/stats` — KPIs globaux et par commune/Fokontany
- `GET /api/houses` & `GET /api/houses.geojson` — Filtrage spatial (`bbox`), recherche, alertes, vérification
- `GET /api/houses/{house_id}` — Fiche détaillée + historique événements
- `POST /api/houses` / `PATCH /api/houses/{house_id}` — Création et mise à jour / certification terrain
- `POST /api/houses/{house_id}/events` / `GET /api/events` — Événements temps réel
- `GET /api/stream` — Flux SSE temps réel
- `GET /api/export/geojson` & `GET /api/export/gpkg` — Exports GeoJSON et GeoPackage QGIS (`EPSG:32738`)

### Fokontany, Ménages, Pièces jointes & Validation terrain (Phase 1)
- `GET /api/fokontany` / `GET /api/fokontany.geojson` / `GET /api/fokontany/{id}` / `PATCH /api/fokontany/{id}`
- `GET /api/houses/{house_id}/households` / `POST /api/houses/{house_id}/households`
- `PATCH /api/households/{household_id}` / `DELETE /api/households/{household_id}` (archivage logique)
- `GET /api/houses/{house_id}/attachments` / `POST /api/houses/{house_id}/attachments`
- `GET /api/attachments/{attachment_id}/file` / `DELETE /api/attachments/{attachment_id}`
- `POST /api/houses/{house_id}/correct-geometry` — Recalage non destructif (`archived_from`)
- `POST /api/houses/{house_id}/merge` — Fusion non destructive de doublons (`replaced_by_id`)

### Modules Métiers de District (Phase 2)
- `GET /api/infrastructures` / `GET /api/infrastructures.geojson` / `POST /api/infrastructures` / `PATCH /api/infrastructures/{id}`
- `GET /api/accessibility` — Taux d'accès spatial (`< 500 m` eau, `< 5 km` CSB, `< 2 km` EPP) par Fokontany
- `GET /api/economy/activities` / `POST /api/economy/activities`
- `GET /api/fiscal/rolls` / `POST /api/fiscal/rolls` (cloisonné Mairie / District)
- `GET /api/projects` / `GET /api/projects.geojson` / `POST /api/projects` / `PATCH /api/projects/{id}`
- `POST /api/projects/{id}/milestones` / `GET /api/projects/arbitrage`
- `GET /api/risks/hazards` / `GET /api/risks/hazards.geojson` / `POST /api/risks/hazards`
- `GET /api/risks/contingency` — Plan de contingence communal BNGRC (pentes >= 16°, >= 25°, bas-fonds)

---

## 7. Installation et démarrage rapide

### Prérequis système
- **Python 3.12+** (testé sous Python 3.14) avec `python3-venv`
- **PostgreSQL 16+ / PostGIS 3.4+** (`pg_ctl`, `psql`, `pg_dump`) et **GDAL / OGR** (`python3-gdal`)
- **OpenSSL** (pour le chiffrement des sauvegardes `AES-256-CBC`)

### Démarrage de la plateforme WebSIG (`fandriana_urbain`)

```bash
# 1. Créer et activer l'environnement virtuel avec accès aux paquets système GDAL
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -r requirements.txt

# 2. Démarrer PostgreSQL/PostGIS local + FastAPI (http://127.0.0.1:8085/)
.venv/bin/python fandriana_urbain/run_server.py
```

Lors du premier démarrage :
- `scripts/pg_local.sh` initialise automatiquement le cluster PostgreSQL dans `fandriana_urbain/data/pgdata` (`127.0.0.1:5433`), génère `fandriana_urbain/.env.local` (droits `0600`), crée le rôle non-superuser `sig_app` et la base PostGIS `sig_district`.
- Les migrations Alembic s'appliquent via :
  ```bash
  cd fandriana_urbain && ../.venv/bin/alembic upgrade head
  ```
- Si des comptes initiaux ont été générés lors de la migration Phase 0, ils se trouvent localement dans `fandriana_urbain/.initial_accounts.txt` (fichier `0600` non versionné — **changer tous les mots de passe dès la première connexion**).

### Déploiement Docker (PostgreSQL 16 + PostGIS 3.4 + API)

```bash
cd fandriana_urbain
cp .env.example .env
# Renseigner PGPASSWORD, SESSION_SECRET et COOKIE_SECURE=true dans .env
docker compose up -d --build
# Migrations appliquées explicitement (jamais au démarrage implicite de l'API)
docker compose run --rm api alembic upgrade head
```

L'image API (`fandriana_urbain/Dockerfile`) repose sur `ghcr.io/osgeo/gdal:ubuntu-small-3.13.3` (GDAL aligné sur `requirements.txt`), s'exécute sous un utilisateur non root et expose un healthcheck `/api/health`. Le contexte de build est la **racine du dépôt** (pour partager `requirements.txt`) : `docker build -f fandriana_urbain/Dockerfile .`. Le fichier `.dockerignore` à la racine (lu par le builder classique comme par BuildKit) fonctionne en **liste blanche** : seuls `requirements.txt`, `backend/`, `alembic/`, `alembic.ini` et `frontend/` (hors tuiles générées) entrent dans le contexte ; secrets `.env.local`, base `pgdata`, sauvegardes, pièces jointes et données brutes en sont exclus par construction. Les données (base PostGIS, MBTiles satellite, tuiles MNT) ne sont pas incluses dans l'image.

---

## 8. Pipeline SIG & CLI multi-districts

### Initialiser ou réimporter les données Fandriana (Phases 0 à 2)

```bash
# 1. Téléchargement sources brutes Fandriana (GADM, Copernicus 30m, Open Buildings v3, OSM)
.venv/bin/python fandriana_urbain/pipeline/01_fetch_fandriana.py

# 2. Construction SQLite initiale, calcul MNT/pente 30 m & génération tuiles locales
.venv/bin/python fandriana_urbain/pipeline/02_build_urban_db.py

# 3. Migration non destructive -> PostGIS + création des comptes initiaux RBAC
.venv/bin/python fandriana_urbain/pipeline/03_migrate_sqlite_to_postgis.py

# 4. Import officiel des 302 Fokontany COD-AB + jointure spatiale ST_Contains
.venv/bin/python fandriana_urbain/pipeline/04_import_fokontany.py --district "Fandriana"

# 5. Initialisation des 4 modules métiers Phase 2 depuis OSM / hydrologie / MNT
.venv/bin/python fandriana_urbain/pipeline/05_seed_phase2_data.py

# 6. Tuiles MNT 3D Terrarium (100 % local) & pack satellite Full-HD hors-ligne (24 808 tuiles)
.venv/bin/python fandriana_urbain/pipeline/06_build_dem_tiles_3d.py
.venv/bin/python fandriana_urbain/pipeline/07_build_offline_sat.py
```

### CLI unifié multi-districts

```bash
# Inspecter n'importe quel district de Madagascar dans GADM 4.1 (ex. Fandriana ou Ihosy)
.venv/bin/python fandriana_urbain/pipeline/district_cli.py --district "Ihosy" --mode inspect

# Préparer les limites et tuiles S2 Open Buildings d'un district cible
.venv/bin/python fandriana_urbain/pipeline/district_cli.py --district "Ihosy" --mode prepare --output-dir ./tmp_ihosy
```

### Chaîne cartographique Relief 2D/3D Ihorombe (`src/`)

```bash
# Exécuter l'intégralité du pipeline relief (étapes 1 à 5 : MNT, planche A3, Web 3D, exports QGIS)
.venv/bin/python run_all.py

# Lancer le visualiseur Web 2D/3D Ihorombe hors-ligne (http://127.0.0.1:8765/)
.venv/bin/python src/serve_web.py
```

---

## 9. Interopérabilité QGIS, cartographie 3D et sauvegardes chiffrées

- **QGIS — Registre des maisons (`fandriana_urbain`)** :
  - Téléchargement direct authentifié depuis l'interface ou `/api/export/gpkg` générant un GeoPackage `EPSG:32738` (`maisons_fandriana`) avec provenance, statut de vérification, équipements et date de mise à jour.
- **QGIS 3D — Relief Ihorombe (`src/05_export_qgis_3d.py`)** :
  - Charger `data/processed/ihorombe_dem_strict.tif`, `data/processed/ihorombe_relief_3d.gpkg` (`PointZ`, `LineStringZ`, `PolygonZ`) ou `output/3d/ihorombe_relief_3d.2dm` (*Mesh Layer*), puis ouvrir **Vue > Nouvelle vue cartographique 3D** (`Ctrl+Alt+M`).
- **Sauvegarde quotidienne chiffrée (`pg_dump` + AES-256-CBC PBKDF2)** :
  ```bash
  fandriana_urbain/scripts/backup_postgis.sh
  ```
  Génère une archive chiffrée `.dump.enc` (`chmod 600`) dans `fandriana_urbain/backups/` avec rétention automatique (14 jours par défaut, configurable via `RETENTION_DAYS`).

  Pour déchiffrer et restaurer une sauvegarde :
  ```bash
  openssl enc -d -aes-256-cbc -pbkdf2 -iter 100000 -pass env:BACKUP_PASSPHRASE \
    -in fandriana_urbain/backups/sig_district_YYYYMMDDTHHMMSSZ.dump.enc -out restore.dump
  pg_restore -h 127.0.0.1 -p 5433 -U sig_app -d sig_district --clean --if-exists restore.dump
  ```

---

## 10. Tests automatisés et qualité logicielle

La suite comprend des **tests unitaires** (sans base ni réseau) et des **tests d'intégration** marqués `integration`, exécutés contre la base **PostgreSQL + PostGIS réelle** (données Fandriana complètes). Si PostGIS est injoignable, les tests d'intégration échouent avec un message explicite (jamais de saut silencieux).

```bash
# Tests unitaires seuls (rapides, utilisés en CI)
cd fandriana_urbain && ../.venv/bin/pytest -m "not integration" -q

# Suite complète : démarrer PostGIS, appliquer les migrations, lancer tous les tests
bash fandriana_urbain/scripts/pg_local.sh start
bash fandriana_urbain/scripts/prepare_test_db.sh
cd fandriana_urbain && ../.venv/bin/pytest -q

# Vérification de restauration d'une sauvegarde chiffrée (base temporaire, nettoyage automatique)
bash fandriana_urbain/scripts/test_backup_restore.sh

# Qualité
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/ruff check .
.venv/bin/python scripts/check_file_limits.py . --max 500
```

État vérifié le 13/12/2026 : **`35 passed`** (16 unitaires + 19 d'intégration). La CI GitHub (`.github/workflows/quality.yml`) exécute compilation, Ruff, tests unitaires, plafond de taille, `pip-audit`, validation `docker compose config` et construction de l'image API ; les tests d'intégration restent locaux (base de 97 359 bâtiments).

- **`tests/test_osm_overpass.py`** (16 tests unitaires) : JSON Overpass mal formé, réponse/flux trop volumineux, nombre d'éléments borné, coordonnées invalides (NaN, hors plage, booléens, chaînes), étiquettes tronquées, cache corrompu, rotation des miroirs et échec après N tentatives, non-régression de la conversion des tronçons routiers.

Tests d'intégration :
- **`tests/test_phase0_security_and_postgis.py`** (6 tests) : rejet non authentifié (`401`), Argon2id + révocation session + CSRF (`403`), intégrité des 97 359 bâtiments `non_verifie`, isolation RBAC territoriale & masquage PII, workflow de certification terrain + immutabilité SQL d'`audit_logs`, requêtes spatiales BBOX + export GeoPackage `.gpkg`.
- **`tests/test_phase1_fokontany_households_workflow.py`** (4 tests) : 302 Fokontany officiels & édition RBAC, gestion multi-ménages (`0..N`) + recalcul automatique `occupants` + masquage PII, rejet magic-bytes/taille et stockage hors racine web des pièces jointes, correction géométrique `archived_from` et fusion de doublons non destructive.
- **`tests/test_phase2_business_modules.py`** (4 tests) : inventaire infrastructures & calcul PostGIS `ST_DWithin` (`/api/accessibility`), activités économiques & cloisonnement fiscal IFPB/IFT (`403` pour rôles non habilités), projets PCD/PRD + arbitrage déficitaire + synthèse risques BNGRC (`13 070` bâtis >= 16°), lecteur satellite local MBTiles + overzoom hors-ligne.
