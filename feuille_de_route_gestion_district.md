# Audit de l'Existant & Feuille de Route Stratégique — Plateforme de Gestion Territoriale et Administrative des Districts de Madagascar

> [!IMPORTANT]
> Ce document présente une analyse factuelle de l'état actuel du dépôt `/home/niaina/CONTRIBUTION_2026/CARTOGRAPHIE` et définit une trajectoire réaliste en 5 phases pour transformer les fondations existantes en un **Système d'Information Territoriale et Administrative de District** exploitable en conditions réelles par les autorités locales (District, Communes, *Fokontany*).

---

## 1. Évaluation Approfondie de l'Existant

Le projet actuel regroupe **deux pôles complémentaires** totalisant `6 688` lignes de code applicatif/pipeline :

### 1.1 Inventaire des Composants et Données Actuels

| Pôle | Répertoire / Fichiers clés | Capacités réalisées | Données réelles mobilisées |
| :--- | :--- | :--- | :--- |
| **Pôle 1 : Chaîne Cartographique & 3D (Ihorombe)** | `src/01_fetch_data.py` à `05_export_qgis_3d.py`, `src/serve_web.py`, `web/` | Pipeline 100 % programmatique (Python + GDAL/OGR + NumPy + PyCairo) ; rendus A3 haute résolution (`PDF`, `SVG`, `PNG 300 DPI`) ; visualiseur Web 2D/3D 100 % local (`MapLibre GL JS` + tuiles Terrarium locales) ; exports QGIS 3D (`GeoPackage 3D`, `.2dm`, `.obj`, `.stl`, `.qgs` natif). | GADM 4.1 (`Ihorombe` + `3` districts), `12` tuiles Copernicus DEM 90 m (`26 113,5 km²`, `185–2 615 m`), OSM Overpass (`1 518` routes, `1 733` cours d'eau, `591` localités, `583` sommets). |
| **Pôle 2 : WebSIG Temps Réel par Maison (District de Fandriana)** | `fandriana_urbain/pipeline/`, `fandriana_urbain/backend/`, `fandriana_urbain/frontend/`, `run_server.py` | API **FastAPI + Pydantic v2** ; base **SQLite WAL** avec index spatial `(lon, lat)` ; diffusion temps réel **SSE** (`/api/stream`) ; chargement dynamique par fenêtre carte (`bbox`, `~147 ms` pour `2 775` polygones) ; coloration thématique (6 critères) ; fiche maison éditable ; journal d'événements ; export QGIS à la volée (`/api/export/gpkg`). | GADM 4.1 niveau 4 (**`13` communes** de Fandriana), Copernicus DEM **30 m** (`268` tuiles locales), **Google Open Buildings v3** (`97 359` bâtiments détectés sur `21f`, `13 070` vigilances pente ≥ 16°), OSM (`2 229` routes, `530` cours d'eau, `419` points d'intérêt). |

### 1.2 Forces Architecturales à Préserver et Valoriser

1. **Zéro dépendance propriétaire & souveraineté locale** : toute la cartographie 2D/3D et le WebSIG fonctionnent localement (librairies vendored, tuiles raster/MNT locales, CSP stricte `'self'`), condition vitale dans les districts ruraux de Madagascar où la connectivité est intermittente.
2. **Interopérabilité SIG native** : utilisation systématique des standards OGC (`EPSG:32738` WGS 84 / UTM Zone 38S, GeoPackage `.gpkg`, GeoJSON `EPSG:4326`, GeoTIFF, SLD, `.qgs`), permettant aux géomaticiens d'ouvrir ou contrôler les données dans QGIS à tout moment.
3. **Amorçage massif par télédétection ouverte** : le couplage **Google Open Buildings v3 + Copernicus DEM 30 m + OSM** a permis de constituer un référentiel initial de `97 359` bâtis géolocalisés avec altitude et pente sur tout un district sans attendre des années de levés manuels.
4. **Sécurité de base saine dans le prototype** : requêtes SQLite paramétrées (aucune concaténation SQL), validation Pydantic v2 stricte, manipulation DOM sans `innerHTML` (prévention XSS), en-têtes CSP/`X-Frame-Options`/`nosniff`.

### 1.3 Insuffisances et Lacunes Critiques Identifiées

> [!WARNING]
> Pour passer d'un socle technique avancé à un **outil administratif officiel utilisable par un District et ses Communes**, 8 lacunes structurelles doivent être résolues.

| Domaine | Constat actuel dans le code | Impact en situation réelle d'administration |
| :--- | :--- | :--- |
| **1. Sécurité, Comptes & RBAC** | Aucune authentification dans `fandriana_urbain/backend/app.py`. Tout client accédant à `/api/houses` peut lire et modifier n'importe quelle maison. | Impossible à déployer en réseau communal ou inter-services : risque de modification non autorisée et fuite de données personnelles (`owner_name`, `phone`). |
| **2. Traçabilité & Audit** | `house_events` enregistre les incidents déclarés, mais `PATCH /api/houses/{id}` écrase les champs sans enregistrer l'auteur, l'ancienne valeur ni la nouvelle valeur. | Absence d'imputabilité administrative lors des mises à jour fiscales (`IFPB`), foncières ou démographiques. |
| **3. Qualité & Provenance des Données** | Dans `02_build_urban_db.py`, `occupants=4`, `water_status`, `electricity_status`, `tax_status` sont initialisés par heuristique, sans marqueur distinguant une donnée estimée d'une donnée vérifiée sur le terrain. | Risque majeur de confusion entre **estimations initiales** et **données officielles certifiées** pour la prise de décision. |
| **4. Découpage Fokontany approximatif** | `fokontany` est actuellement attribué par plus proche voisin sur les nœuds `place` OSM (`419` points). Les polygones officiels de *Fokontany* sont absents. | Affectation imprécise des maisons en limite de *Fokontany* ; statistiques par *Fokontany* non opposables administrativement. |
| **5. Modèle de Données Mono-Table** | Une seule table `houses` mélange bâtiment physique, ménage occupant, fiscalité et réseaux. | À Madagascar, un bâtiment abrite souvent **plusieurs ménages** (*karinem-pokontany*), et un même ménage peut occuper plusieurs parcelles ou changer sans détruire le bâti. |
| **6. Scalabilité Base & Rendu Carte** | SQLite avec `BETWEEN` sur `(lon, lat)` et GeoJSON dynamique fonctionne jusqu'à ~6 000 polygones par vue, mais plafonne si on veut afficher des indicateurs sur tout un district ou une région multi-districts. | Besoin de **PostgreSQL + PostGIS** et de **tuiles vectorielles (MVT)** pour servir des centaines de milliers d'entités à 60 FPS et supporter la concurrence multi-agents. |
| **7. Modules Métiers Absents** | Absence de gestion des **projets de développement (PCD/PRD)**, des **infrastructures publiques** (CSB, EPP/CEG, pistes, barrages), de la **démographie détaillée**, et des **rapports PDF/Excel officiels**. | Couvre l'habitat et les incidents, mais pas encore le pilotage complet du développement territorial du District. |
| **8. Collecte Terrain & Exploitation** | Pas de mode hors-ligne (PWA) pour les agents dans les communes enclavées ; pas de suite de tests `pytest` ; pas de sauvegarde automatisée ni de migrations de schéma (`Alembic`). | Fragilité en exploitation rurale et risque lors des évolutions futures de la base de données. |

---

## 2. Vision Cible : Système Intégré de Gestion de District (SIG-District)

L'ambition est de bâtir une plateforme unifiée, modulaire et multi-districts (**Fandriana comme district pilote**, extensible à Ihorombe et aux 119 districts de Madagascar) structurée autour de **8 modules métiers** reliés au même socle spatial :

```mermaid
flowchart TD
    subgraph Collecte["Canaux d'Acquisition & Terrain"]
        C1["Agents Terrain (PWA Hors-Ligne)"]
        C2["Mairies / Guichets (Web App)"]
        C3["Géomaticiens (QGIS Desktop <-> PostGIS)"]
        C4["Pipelines Ouverts (DEM, Open Buildings, OSM)"]
    end

    subgraph Core["Plateforme Centrale (API Modulaire + Sécurité)"]
        AUTH["Auth, RBAC & Journal d'Audit Immuable"]
        MOD1["1. Socle Territorial (District / Commune / Fokontany)"]
        MOD2["2. Bâti, Habitat & Urbanisme"]
        MOD3["3. Ménages & Démographie"]
        MOD4["4. Infrastructures, Réseaux & Équipements"]
        MOD5["5. Économie Locale & Fiscalité (IFPB/Patentes)"]
        MOD6["6. Projets de Développement (PCD / Suivi Chantiers)"]
        MOD7["7. Alertes, Risques Naturels & Crises (SSE)"]
        MOD8["8. Décisionnel, Statistiques & Rapports PDF/Excel"]
    end

    subgraph Data["Couche Données & Diffusion"]
        PG[("PostgreSQL 16 + PostGIS 3.4")]
        MVT["Serveur de Tuiles Vectorielles (Martin / pg_tileserv)"]
        BAK["Sauvegardes Chiffrées & Exports GPKG"]
    end

    Collecte --> AUTH
    AUTH --> Core
    Core --> PG
    PG --> MVT
    PG --> BAK
    MVT --> C2
```

### 2.1 Hiérarchie Territoriale et Modèle de Données Normalisé

Pour refléter fidèlement l'organisation administrative malgache :
1. **`territories` (Hiérarchie administrative)** : `Région` -> `District` -> `Commune` -> `Fokontany` (polygones officiels, code INSTAT/BNGRC, chef-lieu, population officielle).
2. **`buildings` (Entité physique permanente)** : `id_batiment` (`FDR-FKT01-00001`), géométrie `MultiPolygon(32738)`, source (`open_buildings`, `osm`, `levee_gps`), statut de vérification (`estime`, `verifie_terrain`), matériaux, niveaux, surface, altitude, pente, zone de risque.
3. **`households` (Ménages & Occupation — relation 1:N avec `buildings`)** : référence *karinem-pokontany*, chef de ménage, statut d'occupation (propriétaire, locataire, hébergé), effectif par tranche d'âge/sexe, vulnérabilité sociale, accès eau/électricité/assainissement.
4. **`infrastructures` (Équipements & Réseaux)** : écoles (EPP/CEG/Lycées, salles, élèves), formations sanitaires (CSB1/CSB2/CHRD), points d'eau (AEP, bornes fontaines, puits), marchés, pistes rurales (état carrossable / saison des pluies), périmètres irrigués.
5. **`economic_units` & `fiscal_records`** : commerces, ateliers, unités de transformation agricole, marchés, suivi des rôles IFPB/IFT et recettes communales (sans exposer d'informations nominatives aux profils non habilités).
6. **`development_projects` (Suivi du Développement)** : intitulé, secteur (eau, route, santé, éducation, agriculture), maître d'ouvrage, bailleur/budget (Fonds Propres, FDL, PTF), dates, taux d'avancement physique/financier, localisation sur carte.
7. **`incidents_alerts` & `audit_logs`** : signalements géolocalisés (pannes, dégâts cycloniques, érosion) et piste d'audit complète (`user_id`, `action`, `table_name`, `record_id`, `diff_before`, `diff_after`, `timestamp`).

### 2.2 Gouvernance, Rôles et Permissions (RBAC)

| Rôle | Périmètre d'accès | Droits principaux |
| :--- | :--- | :--- |
| **Administrateur Système** | Plateforme / Multi-districts | Gestion des comptes, rôles, sauvegardes, import des référentiels officiels. |
| **Chef de District / Préfet** | Tout le District (13 communes) | Lecture consolidée multi-communes, validation des rapports officiels, gestion des alertes de crise, suivi des projets structurants. |
| **Maire / Secrétaire Général** | Sa Commune uniquement | Validation des fiches de sa commune, suivi fiscal/économique, gestion des projets communaux et équipements, export QGIS. |
| **Chef Fokontany / Agent Terrain** | Son *Fokontany* uniquement | Recensement, vérification terrain, création/mise à jour des fiches maisons et ménages, déclaration d'incidents (avec traçabilité). |
| **Service Technique / Géomaticien** | District / Commune | Accès QGIS/PostGIS, gestion des couches physiques (MNT, risques, voirie, permis de construire). |
| **Observateur / Partenaire (PTF)** | Agrégats & Indicateurs | Consultation des statistiques anonymisées, taux de couverture et suivi de projets (aucun accès aux données nominatives/PII). |

---

## 3. Feuille de Route Détaillée par Phases

La mise en œuvre est découpée en **5 phases progressives**, garantissant qu'à l'issue de chaque phase, le système reste cohérent, testable et immédiatement utilisable.

```mermaid
flowchart LR
    P0["Phase 0: Fondations & Sécurité<br/>(Semaines 1-3)"] --> P1["Phase 1: Référentiel Officiel & Ménages<br/>(Semaines 4-6)"]
    P1 --> P2["Phase 2: Modules Métiers District<br/>(Semaines 7-11)"]
    P2 --> P3["Phase 3: Terrain Hors-Ligne & Perf MVT<br/>(Semaines 12-15)"]
    P3 --> P4["Phase 4: Décisionnel, Rapports & Multi-Districts<br/>(Semaines 16-19)"]
```

### Phase 0 — Consolidation, Sécurisation & Migration PostGIS (Priorité Critique)
*Objectif : Transformer le socle technique actuel en fondation sécurisée, traçable et multi-utilisateurs, sans perdre les données existantes.*

- **Architecture & Base de données** :
  - Migrer le stockage transactionnel de SQLite (`fandriana.db`) vers **PostgreSQL 16 + PostGIS 3.4** avec gestion des migrations par **Alembic** (tout en gardant un mode export/sync `.gpkg` pour QGIS).
  - Unifier le pipeline SIG (`src/` + `fandriana_urbain/pipeline/`) en un **CLI paramétrable** capable d'initialiser n'importe quel district de Madagascar (`--district "Fandriana"` ou `"Ihosy"`).
  - Ajouter les colonnes de **qualité et provenance des données** (`data_source`, `verification_status`: `non_verifie` / `verifie_terrain`, `verified_by`, `verified_at`) et **corriger le statut des données initiales** : ne plus afficher d'attributs heuristiques comme des faits vérifiés (marquer explicitement « Estimé — À vérifier » dans l'UI).
- **Sécurité & Traçabilité** :
  - Implémenter l'authentification sécurisée (mots de passe hachés Argon2id, cookies `HttpOnly; Secure; SameSite=Lax`, gestion de sessions avec expiration et révocation, protection CSRF).
  - Implémenter le moteur **RBAC territorial** (isolation stricte par `district_id` / `commune_id` / `fokontany_id`).
  - Créer la table immuable `audit_logs` sur chaque mutation (`POST`/`PATCH`/`DELETE`).
  - Mettre en place la suite de tests automatisés (`pytest`) et un script de sauvegarde quotidienne chiffrée (`pg_dump`).
- **Livrables attendus** : API sécurisée avec authentification et RBAC, schéma PostGIS versionné, données existantes (`97 359` bâtiments) migrées avec statut `non_verifie`, tests d'intégration passants.

### Phase 1 — Référentiel Territorial Officiel & Séparation Bâti / Ménage
*Objectif : Aligner le modèle spatial sur la réalité administrative malgache (Fokontany exacts et gestion des ménages par maison).*

- **Limites administratives fiables** :
  - Intégrer les **limites officielles des *Fokontany*** (import depuis jeux BNGRC / FTM / OCHA HDX ou outil d'édition géomatique dans QGIS/PostGIS) et recalculer par jointure spatiale PostGIS (`ST_Contains`) le rattachement exact de chaque bâtiment à son *Fokontany*.
- **Modèle relationnel Bâtiment <-> Ménages** :
  - Découpler la table `buildings` de la table `households` (1 bâtiment peut contenir `0..N` ménages, avec gestion des occupants, chef de ménage, vulnérabilité, accès eau/électricité/assainissement au niveau du ménage ou du bâtiment).
  - Ajouter la gestion sécurisée des **pièces jointes** (photos de façade, arrêtés/permis, croquis) stockées hors racine web avec vérification magic-bytes et taille bornée.
- **Workflow de validation terrain** :
  - Protocole de vérification sans suppression destructive : lorsqu'un agent corrige une géométrie ou fusionne un doublon Open Buildings, l'ancien identifiant est archivé (`archived_from`) pour préserver l'historique.
- **Livrables attendus** : Fiches *Fokontany* exactes, gestion multi-ménages par maison, workflow de validation terrain opérationnel.

### Phase 2 — Modules Métiers de Gestion de District
*Objectif : Couvrir l'ensemble des besoins administratifs, sociaux, économiques et de développement territorial.*

1. **Module Infrastructures & Services Publics** :
   - Inventaire géolocalisé des EPP/CEG/Lycées, CSB/CHRD, points d'eau, marchés, bâtiments publics, pistes rurales (état saisonnier) et ouvrages hydroagricoles.
   - Calcul automatique d'**indicateurs d'accessibilité spatiale** par *Fokontany* (ex. % de maisons situées à moins de 500 m d'un point d'eau ou à moins de 5 km d'un CSB).
2. **Module Économie Locale & Fiscalité Communale** :
   - Recensement des activités économiques (commerces, artisanat, marchés, collecte).
   - Suivi fiscal par bâtiment/parcelle (rôles IFPB/IFT, état de recouvrement, exonérations), strictement restreint aux profils habilités (Mairie/Trésor) avec masquage des PII dans les vues publiques.
3. **Module Projets de Développement & Investissements (PCD/PRD)** :
   - Enregistrement des projets du District et des Communes (localisation ponctuelle/linéaire/zonale, budget, bailleur, entreprise, jalons, taux d'avancement physique/financier, photos de chantier).
   - Carte des investissements croisée avec les zones déficitaires (aide à l'arbitrage budgétaire).
4. **Module Risques Naturels & Résilience** :
   - Croisement des maisons avec la pente 30 m (`13 070` déjà détectées à Fandriana), zones inondables/bas-fonds et couloirs d'érosion (lavaka) pour le plan de contingence communal (BNGRC).
- **Livrables attendus** : 4 nouveaux modules métiers intégrés à l'API et à l'interface cartographique, reliés au même identifiant territorial.

### Phase 3 — Performance Cartographique (Tuiles Vectorielles) & Collecte Terrain Hors-Ligne
*Objectif : Rendre l'outil fluide à grande échelle et utilisable sur le terrain sans couverture Internet permanente.*

- **Tuiles Vectorielles (MVT) natives depuis PostGIS** :
  - Déployer **Martin** ou **pg_tileserv** directement devant PostgreSQL/PostGIS pour streamer les `97 359+` bâtiments et les couches d'infrastructures en tuiles `.pbf` à 60 FPS dès les zooms intermédiaires (remplaçant le rechargement GeoJSON par `bbox`).
- **Application Terrain Hors-Ligne (PWA)** :
  - Interface mobile responsive (`Service Worker` + `IndexedDB`) permettant à un agent de télécharger le paquet de son *Fokontany* (tuiles relief + maisons du *Fokontany*), de travailler toute la journée sans réseau (vérification de maisons, ajout de photos, signalements), puis de synchroniser avec gestion des conflits à son retour au chef-lieu.
- **Temps réel consolidé** :
  - Remplacer le bus SSE en mémoire (`asyncio.Queue` mono-processus) par **PostgreSQL `LISTEN/NOTIFY`** ou **Redis Pub/Sub** afin de supporter plusieurs workers FastAPI simultanés.

### Phase 4 — Gouvernance Décisionnelle, Rapports Officiels & Déploiement Multi-Districts
*Objectif : Produire les livrables administratifs officiels et industrialiser le déploiement pour d'autres districts.*

- **Moteur de Rapports et Statistiques Officielles** :
  - Génération automatisée de **fiches monographiques PDF** (par *Fokontany*, par Commune, et pour le District entier), de **tableaux Excel/CSV** formatés, et de **cartes thématiques A3/A4 PDF** reprenant le moteur PyCairo déjà éprouvé sur Ihorombe.
- **Tableau de bord exécutif (Frontend structuré & accessible)** :
  - Refactorisation progressive du frontend vers une architecture modulaire typée (**Next.js App Router + TypeScript + Design System Standard Universel + i18n FR/MG**, bilingue **Français / Malgache** pour les agents locaux).
- **Industrialisation & Exploitation** :
  - Conteneurisation (`Docker Compose` : API, PostGIS, Martin, Reverse Proxy TLS), supervision, politique de sauvegardes 3-2-1, documentation d'exploitation et formation des administrateurs de district.

---

## 4. Dépendances Techniques et Ordre des Priorités

| Priorité | Chantier | Dépendances | Justification |
| :---: | :--- | :--- | :--- |
| **P0** | Migration PostgreSQL/PostGIS + Auth/RBAC + Audit + Marqueur de provenance des données | Aucune (socle immédiat) | Sans sécurité, traçabilité ni distinction *estimé vs vérifié*, aucune donnée administrative réelle ne doit être saisie. |
| **P1** | Intégration polygones Fokontany + Modèle Bâtiment/Ménage (1:N) | P0 (PostGIS + Alembic) | Structure indispensable pour coller aux *karinem-pokontany* et aux statistiques officielles. |
| **P2** | Modules Infrastructures, Projets (PCD) et Fiscalité/Économie | P0 + P1 | Apporte la valeur métier quotidienne aux Mairies et au District. |
| **P3** | Tuiles vectorielles (`Martin`) + Collecte terrain PWA hors-ligne | P0 + P1 | Indispensable pour le passage sur le terrain dans les communes rurales enclavées. |
| **P4** | Rapports PDF/Excel officiels + Interface bilingue FR/MG + Multi-districts | P1 + P2 | Transforme la base en outil de pilotage, de reddition de comptes et de réplication nationale. |

---

## 5. Respect des Données Existantes & Gouvernance Qualité

1. **Aucune destruction de données** : les `97 359` bâtiments de Fandriana (`fandriana.db`) et le pipeline relief d'Ihorombe (`data/processed/`) sont conservés intacts. La migration vers PostGIS s'effectue par script d'import non destructif avec vérification des comptes avant/après.
2. **Protection des données personnelles (Loi n° 2014-038)** : séparation stricte entre les couches publiques/techniques (relief, voirie, équipements publics) et les tables nominatives (ménages, contacts, fiscalité), accessibles uniquement sur authentification RBAC et journalisées.
3. **Architecture cohérente et incrémentale** : chaque nouveau module consomme le même référentiel `territories` (`District -> Commune -> Fokontany`) et le même identifiant `id_batiment`, évitant tout silo isolé.
