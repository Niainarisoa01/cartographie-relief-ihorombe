(function () {
  "use strict";

  const DISTRICT_CENTER = [47.43, -20.26];
  const DISTRICT_ZOOM = 10.6;
  const HOUSE_DETAIL_MIN_ZOOM = 13.0;
  const WRITE_ROLES = new Set([
    "super_admin",
    "chef_district",
    "maire",
    "chef_fokontany",
    "agent_terrain",
  ]);
  const AUDIT_ROLES = new Set(["super_admin", "chef_district", "maire"]);

  const COLOR_SCHEMES = {
    verification_status: {
      expr: [
        "match",
        ["get", "verification_status"],
        "verifie_terrain", "#15803D",
        "en_verification", "#D97706",
        "#71717A",
      ],
      legend: [
        ["#15803D", "Vérifié terrain (certifié)"],
        ["#D97706", "En cours de vérification"],
        ["#71717A", "Estimé — À vérifier sur le terrain"],
      ],
    },
    alert_level: {
      expr: ["match", ["get", "alert_level"], "alerte", "#B91C1C", "vigilance", "#D97706", "#15803D"],
      legend: [
        ["#15803D", "Normal (situation maîtrisée)"],
        ["#D97706", "Vigilance (pente ou suivi)"],
        ["#B91C1C", "Alerte active (intervention requise)"],
      ],
    },
    usage_type: {
      expr: [
        "match",
        ["get", "usage_type"],
        "habitation", "#3F3F46",
        "commerce", "#6D28D9",
        "equipement_public", "#1D4ED8",
        "mixte", "#0F766E",
        "en_construction", "#B45309",
        "#A1A1AA",
      ],
      legend: [
        ["#3F3F46", "Habitation"],
        ["#6D28D9", "Commerce"],
        ["#1D4ED8", "Équipement public"],
        ["#0F766E", "Usage mixte"],
        ["#B45309", "En construction"],
        ["#A1A1AA", "Vacant"],
      ],
    },
    water_status: {
      expr: ["match", ["get", "water_status"], "jirama", "#1D4ED8", "borne_puits", "#0EA5E9", "#B91C1C"],
      legend: [
        ["#1D4ED8", "Branchement JIRAMA"],
        ["#0EA5E9", "Borne fontaine / Puits"],
        ["#B91C1C", "Sans accès eau potable"],
      ],
    },
    electricity_status: {
      expr: ["match", ["get", "electricity_status"], "jirama", "#15803D", "solaire", "#D97706", "#71717A"],
      legend: [
        ["#15803D", "Réseau JIRAMA"],
        ["#D97706", "Installation solaire"],
        ["#71717A", "Sans électricité"],
      ],
    },
    building_condition: {
      expr: [
        "match",
        ["get", "building_condition"],
        "bon", "#15803D",
        "moyen", "#0EA5E9",
        "a_rehabiliter", "#D97706",
        "#B91C1C",
      ],
      legend: [
        ["#15803D", "Bon état"],
        ["#0EA5E9", "État moyen"],
        ["#D97706", "À réhabiliter"],
        ["#B91C1C", "Zone à risque (pente/sinistre)"],
      ],
    },
    tax_status: {
      expr: ["match", ["get", "tax_status"], "a_jour", "#15803D", "en_retard", "#B91C1C", "#6D28D9"],
      legend: [
        ["#15803D", "IFPB à jour"],
        ["#B91C1C", "IFPB en retard"],
        ["#6D28D9", "Exonéré (public)"],
      ],
    },
  };

  const state = {
    currentUser: null,
    map: null,
    sseSource: null,
    visibleHousesGeoJson: { type: "FeatureCollection", features: [] },
    fokontanyGeoJson: { type: "FeatureCollection", features: [] },
    fokontanyPtsGeoJson: { type: "FeatureCollection", features: [] },
    searchBoundaryGeoJson: { type: "FeatureCollection", features: [] },
    accessZonesGeoJson: null,
    infraGeoJson: { type: "FeatureCollection", features: [] },
    forestsGeoJson: { type: "FeatureCollection", features: [] },
    waterBodiesGeoJson: { type: "FeatureCollection", features: [] },
    projectsGeoJson: { type: "FeatureCollection", features: [] },
    hazardsGeoJson: { type: "FeatureCollection", features: [] },
    communeMarkers: [],
    communesStatsCache: [],
    selectedHouseId: null,
    createMode: false,
    correctGeomHouseId: null,
    pendingCreateCoords: null,
    viewportTimer: null,
    searchTimer: null,
    activeHouseSearch: "",
  };

  const dom = {
    loginOverlay: document.getElementById("loginOverlay"),
    loginForm: document.getElementById("loginForm"),
    loginError: document.getElementById("loginError"),
    auditOverlay: document.getElementById("auditOverlay"),
    auditList: document.getElementById("auditList"),
    openAuditBtn: document.getElementById("openAuditBtn"),
    userBar: document.getElementById("userBar"),
    userDisplay: document.getElementById("userDisplay"),
    userRoleBadge: document.getElementById("userRoleBadge"),
    logoutBtn: document.getElementById("logoutBtn"),
    drawer: document.getElementById("houseDrawer"),
    drawerTitle: document.getElementById("drawerTitle"),
    drawerSubtitle: document.getElementById("drawerSubtitle"),
    houseQualityBanner: document.getElementById("houseQualityBanner"),
    houseMetaBox: document.getElementById("houseMetaBox"),
    houseHistory: document.getElementById("houseHistory"),
    eventSection: document.getElementById("eventSection"),
    liveFeed: document.getElementById("liveFeed"),
    legendList: document.getElementById("legendList"),
    colorMode: document.getElementById("colorMode"),
    searchInput: document.getElementById("searchInput"),
    filterCommune: document.getElementById("filterCommune"),
    filterFokontany: document.getElementById("filterFokontany"),
    filterAlert: document.getElementById("filterAlert"),
    addHouseModeBtn: document.getElementById("addHouseModeBtn"),
    addBanner: document.getElementById("addBanner"),
    liveDot: document.getElementById("liveDot"),
    liveText: document.getElementById("liveText"),
    toastEl: document.getElementById("toast"),
  };

  window.SigApp = {
    DISTRICT_CENTER,
    DISTRICT_ZOOM,
    HOUSE_DETAIL_MIN_ZOOM,
    WRITE_ROLES,
    AUDIT_ROLES,
    COLOR_SCHEMES,
    state,
    dom,
  };
})();
