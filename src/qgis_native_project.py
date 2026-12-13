"""Projet QGIS natif (qgis.core) avec repli XML pour le relief 3D d'Ihorombe (extrait de 05_export_qgis_3d)."""

from __future__ import annotations

import importlib
from pathlib import Path

from config import PROCESSED_DIR


def write_native_qgis_project(
    gpkg_3d: Path,
    hypso_tif: Path,
    dem_strict: Path,
    hillshade_tif: Path,
    bounds: tuple[float, float, float, float],
) -> Path:
    """Génère ihorombe_relief.qgs compatible QGIS (via qgis.core si présent, sinon XML)."""
    qgs_path = PROCESSED_DIR / "ihorombe_relief.qgs"
    try:
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from qgis.PyQt.QtGui import QColor
        from qgis.core import (
            QgsApplication,
            QgsCoordinateReferenceSystem,
            QgsFillSymbol,
            QgsLineSymbol,
            QgsMarkerSymbol,
            QgsPalLayerSettings,
            QgsProject,
            QgsRasterDemTerrainProvider,
            QgsRasterLayer,
            QgsRectangle,
            QgsReferencedRectangle,
            QgsRuleBasedLabeling,
            QgsTextBufferSettings,
            QgsTextFormat,
            QgsVectorLayer,
            QgsVectorLayerSimpleLabeling,
        )

        QgsApplication.setPrefixPath("/usr", True)
        app = QgsApplication.instance()
        created_app = False
        if app is None:
            app = QgsApplication([], False)
            app.initQgis()
            created_app = True

        proj = QgsProject.instance()
        proj.clear()
        proj.setTitle("Cartographie du Relief — Région d'Ihorombe (Madagascar)")
        crs = QgsCoordinateReferenceSystem("EPSG:32738")
        proj.setCrs(crs)

        # Ajouter les couches de bas en haut dans l'ordre du rendu (ou haut en bas dans l'arbre)
        # Dans QgsProject.addMapLayer(..., True), les couches ajoutées en premier sont en haut de l'arbre.
        layers_to_add = []

        # 1. Localités 3D (avec étiquettes sur chefs-lieux/villes)
        lyr_places = QgsVectorLayer(f"{gpkg_3d}|layername=places_3d", "Localités (3D)", "ogr")
        if lyr_places.isValid():
            sym = QgsMarkerSymbol.createSimple(
                {"name": "circle", "color": "#18181B", "outline_color": "#FFFFFF", "size": "2.4"}
            )
            lyr_places.renderer().setSymbol(sym)
            pal = QgsPalLayerSettings()
            pal.fieldName = "name"
            fmt = QgsTextFormat()
            fmt.setSize(8.5)
            fmt.setColor(QColor("#18181B"))
            buf = QgsTextBufferSettings()
            buf.setEnabled(True)
            buf.setSize(1.0)
            buf.setColor(QColor("#FFFFFF"))
            fmt.setBuffer(buf)
            pal.setFormat(fmt)
            root_rule = QgsRuleBasedLabeling.Rule(QgsPalLayerSettings())
            city_rule = QgsRuleBasedLabeling.Rule(pal)
            city_rule.setFilterExpression("\"fclass\" IN ('city', 'town')")
            root_rule.appendChild(city_rule)
            lyr_places.setLabeling(QgsRuleBasedLabeling(root_rule))
            lyr_places.setLabelsEnabled(True)
            layers_to_add.append((lyr_places, True))

        # 2. Sommets 3D
        lyr_peaks = QgsVectorLayer(f"{gpkg_3d}|layername=peaks_3d", "Sommets (3D)", "ogr")
        if lyr_peaks.isValid():
            sym = QgsMarkerSymbol.createSimple(
                {"name": "triangle", "color": "#7C2D12", "outline_color": "#FFFFFF", "size": "2.4"}
            )
            lyr_peaks.renderer().setSymbol(sym)
            layers_to_add.append((lyr_peaks, False))

        # 3. Réseau routier 3D
        lyr_roads = QgsVectorLayer(f"{gpkg_3d}|layername=roads_3d", "Réseau routier (3D)", "ogr")
        if lyr_roads.isValid():
            sym = QgsLineSymbol.createSimple({"color": "#B91C1C", "width": "0.65"})
            lyr_roads.renderer().setSymbol(sym)
            layers_to_add.append((lyr_roads, True))

        # 4. Hydrographie 3D
        lyr_water = QgsVectorLayer(f"{gpkg_3d}|layername=waterways_3d", "Hydrographie (3D)", "ogr")
        if lyr_water.isValid():
            sym = QgsLineSymbol.createSimple({"color": "#1B6CA8", "width": "0.5"})
            lyr_water.renderer().setSymbol(sym)
            layers_to_add.append((lyr_water, True))

        # 5. Courbes de niveau 3D
        lyr_cont = QgsVectorLayer(f"{gpkg_3d}|layername=contours_3d", "Courbes de niveau 100 m (3D)", "ogr")
        if lyr_cont.isValid():
            sym = QgsLineSymbol.createSimple({"color": "#6B4F35", "width": "0.22"})
            sym.setOpacity(0.45)
            lyr_cont.renderer().setSymbol(sym)
            layers_to_add.append((lyr_cont, True))

        # 6. Districts 3D
        lyr_dist = QgsVectorLayer(f"{gpkg_3d}|layername=ihorombe_districts_3d", "Districts d'Ihorombe", "ogr")
        if lyr_dist.isValid():
            sym = QgsFillSymbol.createSimple(
                {"style": "no", "outline_color": "#3F3F46", "outline_width": "0.5", "outline_style": "dash"}
            )
            lyr_dist.renderer().setSymbol(sym)
            pal = QgsPalLayerSettings()
            pal.fieldName = "upper(\"NAME_3\")"
            pal.isExpression = True
            fmt = QgsTextFormat()
            fmt.setSize(9.5)
            fmt.setColor(QColor("#27272A"))
            buf = QgsTextBufferSettings()
            buf.setEnabled(True)
            buf.setSize(1.2)
            buf.setColor(QColor("#FFFFFF"))
            fmt.setBuffer(buf)
            pal.setFormat(fmt)
            lyr_dist.setLabeling(QgsVectorLayerSimpleLabeling(pal))
            lyr_dist.setLabelsEnabled(True)
            layers_to_add.append((lyr_dist, True))

        # 7. Limite régionale Ihorombe 3D
        lyr_reg = QgsVectorLayer(f"{gpkg_3d}|layername=ihorombe_region_3d", "Région d'Ihorombe", "ogr")
        if lyr_reg.isValid():
            sym = QgsFillSymbol.createSimple(
                {"style": "no", "outline_color": "#18181B", "outline_width": "1.0"}
            )
            lyr_reg.renderer().setSymbol(sym)
            layers_to_add.append((lyr_reg, True))

        # 8. Relief hypsométrique RGBA strict Ihorombe
        lyr_hypso = QgsRasterLayer(str(hypso_tif), "Relief hypsométrique Ihorombe")
        if lyr_hypso.isValid():
            layers_to_add.append((lyr_hypso, True))

        # 9. Ombrage du relief
        lyr_hs = QgsRasterLayer(str(hillshade_tif), "Ombrage du relief")
        if lyr_hs.isValid():
            layers_to_add.append((lyr_hs, False))

        # 10. MNT Copernicus 90 m (Terrain 3D) — activé comme surface d'élévation
        lyr_dem = QgsRasterLayer(str(dem_strict), "MNT Copernicus 90 m (Terrain 3D)")
        if lyr_dem.isValid():
            ep = lyr_dem.elevationProperties()
            ep.setEnabled(True)
            ep.setBandNumber(1)
            ep.setZScale(1.0)
            ep.setZOffset(0.0)
            layers_to_add.append((lyr_dem, False))

        root = proj.layerTreeRoot()
        for lyr, checked in layers_to_add:
            proj.addMapLayer(lyr, False)
            node = root.addLayer(lyr)
            node.setItemVisibilityChecked(checked)

        if lyr_dem.isValid():
            tp = QgsRasterDemTerrainProvider()
            tp.setLayer(lyr_dem)
            tp.setScale(1.0)
            tp.setOffset(0.0)
            proj.elevationProperties().setTerrainProvider(tp)

        minx, miny, maxx, maxy = bounds
        proj.viewSettings().setDefaultViewExtent(
            QgsReferencedRectangle(
                QgsRectangle(minx - 10000, miny - 10000, maxx + 10000, maxy + 10000),
                crs,
            )
        )
        proj.write(str(qgs_path))
        if created_app:
            app.exitQgis()
        print(f"[OK] Projet QGIS natif généré ({len(layers_to_add)} couches) : {qgs_path}")
        return qgs_path
    except Exception as err:
        print(f"[WARN] Génération via qgis.core indisponible ({err}), repli XML.")
        proc_mod = importlib.import_module("02_process_relief")
        proc_mod.write_qgis_compatible_project(
            PROCESSED_DIR / "ihorombe_relief.gpkg",
            dem_strict,
            hillshade_tif,
            bounds,
            hypso_tif_path=hypso_tif,
            gpkg_3d_path=gpkg_3d,
        )
        return qgs_path
