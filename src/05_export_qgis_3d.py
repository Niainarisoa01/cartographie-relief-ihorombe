"""Étape 5 : Génération des fichiers 3D prêts à importer dans QGIS (100 % code, sans QGIS).

Produit dans data/processed/ et output/3d/ :
1. data/processed/ihorombe_relief_hypso_strict.tif : Raster RGBA hypsométrique+ombrage (drapage 3D QGIS)
2. data/processed/ihorombe_relief_3d.gpkg          : Couches vectorielles 3D (PointZ, LineStringZ, PolygonZ)
3. output/3d/ihorombe_relief_3d.2dm               : Maillage 3D natif QGIS (MDAL Mesh Layer, EPSG:32738)
4. output/3d/ihorombe_relief_3d.obj (+ .mtl/.png) : Modèle 3D texturé Wavefront OBJ (QGIS 3D / Blender)
5. output/3d/ihorombe_relief_3d.stl               : Modèle 3D binaire STL (impression 3D / CAO)
"""

from __future__ import annotations

import importlib
import json
import struct
from pathlib import Path

import numpy as np
from osgeo import gdal, ogr, osr
from PIL import Image

from config import OUTPUT_DIR, PROCESSED_DIR, ensure_directories

gdal.UseExceptions()
ogr.UseExceptions()

OUT_3D_DIR = OUTPUT_DIR / "3d"

HYPSO_STOPS = [
    (150.0, (0.34, 0.54, 0.35)),
    (400.0, (0.50, 0.67, 0.42)),
    (650.0, (0.76, 0.78, 0.50)),
    (900.0, (0.90, 0.78, 0.52)),
    (1200.0, (0.82, 0.58, 0.36)),
    (1550.0, (0.66, 0.39, 0.28)),
    (1950.0, (0.58, 0.44, 0.42)),
    (2400.0, (0.91, 0.89, 0.87)),
]


def load_dem_sampler(dem_path: Path):
    """Charge le MNT en mémoire et retourne une fonction d'échantillonnage Z(x, y)."""
    ds = gdal.Open(str(dem_path))
    arr = ds.GetRasterBand(1).ReadAsArray().astype(np.float32)
    gt = ds.GetGeoTransform()
    nodata = ds.GetRasterBand(1).GetNoDataValue()
    proj = ds.GetProjection()
    w, h = ds.RasterXSize, ds.RasterYSize
    ds = None

    x0, px_w, _, y0, _, px_h = gt

    def sample(x: float, y: float) -> float:
        col = int(round((x - x0) / px_w))
        row = int(round((y - y0) / px_h))
        if 0 <= col < w and 0 <= row < h:
            val = float(arr[row, col])
            if nodata is None or val != nodata:
                return round(val, 2)
        return 0.0

    return arr, gt, proj, w, h, nodata, sample


def export_strict_hypso_geotiff(gpkg_path: Path) -> Path:
    """Exporte un GeoTIFF RGBA hypsométrique+ombrage strictement découpé sur Ihorombe."""
    dem_strict = PROCESSED_DIR / "ihorombe_dem_strict.tif"
    hs_path = PROCESSED_DIR / "ihorombe_hillshade.tif"

    dem_ds = gdal.Open(str(dem_strict))
    gt = dem_ds.GetGeoTransform()
    w, h = dem_ds.RasterXSize, dem_ds.RasterYSize
    proj = dem_ds.GetProjection()
    xmin = gt[0]
    ymax = gt[3]
    xmax = xmin + w * gt[1]
    ymin = ymax + h * gt[5]

    hs_mem = gdal.Warp(
        "",
        str(hs_path),
        format="MEM",
        outputBounds=(xmin, ymin, xmax, ymax),
        width=w,
        height=h,
        resampleAlg="bilinear",
    )

    dem_arr = dem_ds.GetRasterBand(1).ReadAsArray().astype(np.float32)
    nodata = dem_ds.GetRasterBand(1).GetNoDataValue()
    hs_arr = hs_mem.GetRasterBand(1).ReadAsArray().astype(np.float32)
    dem_ds = None
    hs_mem = None

    valid = dem_arr > -9000.0 if nodata is not None else np.isfinite(dem_arr)
    stops_z = np.array([s[0] for s in HYPSO_STOPS], dtype=np.float32)
    stops_rgb = np.array([s[1] for s in HYPSO_STOPS], dtype=np.float32)
    z_clip = np.clip(np.where(valid, dem_arr, stops_z[0]), stops_z[0], stops_z[-1])

    rgb = np.zeros((h, w, 3), dtype=np.float32)
    for c in range(3):
        rgb[:, :, c] = np.interp(z_clip, stops_z, stops_rgb[:, c])

    hs_norm = np.clip(hs_arr / 255.0, 0.0, 1.0)
    shaded = np.clip(rgb * (0.40 + 0.68 * hs_norm)[:, :, None], 0.0, 1.0)
    highlight = np.clip((hs_norm - 0.72) * 0.45, 0.0, 0.14)
    shaded = np.clip(shaded + highlight[:, :, None], 0.0, 1.0)

    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[:, :, :3] = (shaded * 255).astype(np.uint8)
    rgba[:, :, 3] = np.where(valid, 255, 0)

    out_tif = PROCESSED_DIR / "ihorombe_relief_hypso_strict.tif"
    drv = gdal.GetDriverByName("GTiff")
    out_ds = drv.Create(str(out_tif), w, h, 4, gdal.GDT_Byte, options=["COMPRESS=LZW", "TILED=YES"])
    out_ds.SetGeoTransform(gt)
    out_ds.SetProjection(proj)
    for b in range(4):
        out_ds.GetRasterBand(b + 1).WriteArray(rgba[:, :, b])
    out_ds = None

    # Texture PNG pour le modèle OBJ
    tex_png = OUT_3D_DIR / "ihorombe_texture.png"
    Image.fromarray(rgba[:, :, :3], mode="RGB").save(tex_png, optimize=True)
    print(f"[3D] Raster hypsométrique strict QGIS : {out_tif}")
    return out_tif


def inject_z_into_geometry(geom: ogr.Geometry, z_func) -> ogr.Geometry:
    """Convertit récursivement une géométrie 2D en géométrie 3D (Z)."""
    gtype = ogr.GT_Flatten(geom.GetGeometryType())
    if gtype == ogr.wkbPoint:
        x, y = geom.GetX(), geom.GetY()
        pt = ogr.Geometry(ogr.wkbPoint25D)
        pt.AddPoint(x, y, z_func(x, y))
        return pt

    if gtype == ogr.wkbLineString:
        ls = ogr.Geometry(ogr.wkbLineString25D)
        for px, py, *_ in geom.GetPoints() or []:
            ls.AddPoint(px, py, z_func(px, py))
        return ls

    if gtype == ogr.wkbPolygon:
        poly = ogr.Geometry(ogr.wkbPolygon25D)
        for i in range(geom.GetGeometryCount()):
            ring_in = geom.GetGeometryRef(i)
            ring_out = ogr.Geometry(ogr.wkbLinearRing)
            for px, py, *_ in ring_in.GetPoints() or []:
                ring_out.AddPoint(px, py, z_func(px, py))
            poly.AddGeometry(ring_out)
        return poly

    if gtype in (ogr.wkbMultiLineString, ogr.wkbMultiPolygon, ogr.wkbMultiPoint):
        coll_type = ogr.GT_SetZ(gtype)
        coll = ogr.Geometry(coll_type)
        for i in range(geom.GetGeometryCount()):
            coll.AddGeometry(inject_z_into_geometry(geom.GetGeometryRef(i), z_func))
        return coll

    return geom.Clone()


def export_3d_geopackage(gpkg_src: Path, sample_z) -> Path:
    """Crée un GeoPackage contenant les couches vectorielles 3D (XYZ) strictes sur Ihorombe."""
    gpkg_3d = PROCESSED_DIR / "ihorombe_relief_3d.gpkg"
    if gpkg_3d.exists():
        gpkg_3d.unlink()

    src_ds = ogr.Open(str(gpkg_src))
    reg_feat = src_ds.GetLayerByName("ihorombe_region").GetNextFeature()
    region_geom = reg_feat.GetGeometryRef().Clone()
    if not region_geom.IsValid():
        region_geom = region_geom.MakeValid()

    drv = ogr.GetDriverByName("GPKG")
    dst_ds = drv.CreateDataSource(str(gpkg_3d))

    srs = osr.SpatialReference()
    srs.ImportFromEPSG(32738)

    layer_specs = [
        ("ihorombe_region", "ihorombe_region_3d", ogr.wkbMultiPolygon25D, False, None),
        ("ihorombe_districts", "ihorombe_districts_3d", ogr.wkbMultiPolygon25D, False, None),
        ("contours", "contours_3d", ogr.wkbMultiLineString25D, True, "elev"),
        ("roads", "roads_3d", ogr.wkbMultiLineString25D, True, None),
        ("waterways", "waterways_3d", ogr.wkbMultiLineString25D, True, None),
        ("places", "places_3d", ogr.wkbPoint25D, True, None),
        ("peaks", "peaks_3d", ogr.wkbPoint25D, True, None),
    ]

    for src_name, dst_name, target_type, do_clip, fixed_z_field in layer_specs:
        src_layer = src_ds.GetLayerByName(src_name)
        if src_layer is None:
            continue

        dst_layer = dst_ds.CreateLayer(dst_name, srs, target_type)
        src_defn = src_layer.GetLayerDefn()
        for i in range(src_defn.GetFieldCount()):
            dst_layer.CreateField(src_defn.GetFieldDefn(i))
        dst_layer.CreateField(ogr.FieldDefn("z_dem_m", ogr.OFTReal))

        count = 0
        for feat in src_layer:
            geom = feat.GetGeometryRef()
            if geom is None:
                continue
            if do_clip:
                if not geom.Intersects(region_geom):
                    continue
                geom = geom.Intersection(region_geom)
                if geom is None or geom.IsEmpty():
                    continue

            if fixed_z_field:
                const_z = float(feat.GetField("elev_m") or 0.0)
                geom_3d = inject_z_into_geometry(geom, lambda _x, _y, z=const_z: z)
                z_rep = const_z
            else:
                geom_3d = inject_z_into_geometry(geom, sample_z)
                cent = geom.Centroid() if geom.GetDimension() > 0 else geom
                z_rep = sample_z(cent.GetX(), cent.GetY())

            # Harmoniser LineString -> MultiLineString et Polygon -> MultiPolygon pour GPKG
            flat = ogr.GT_Flatten(geom_3d.GetGeometryType())
            if target_type == ogr.wkbMultiLineString25D and flat == ogr.wkbLineString:
                multi = ogr.Geometry(ogr.wkbMultiLineString25D)
                multi.AddGeometry(geom_3d)
                geom_3d = multi
            elif target_type == ogr.wkbMultiPolygon25D and flat == ogr.wkbPolygon:
                multi = ogr.Geometry(ogr.wkbMultiPolygon25D)
                multi.AddGeometry(geom_3d)
                geom_3d = multi

            out_feat = ogr.Feature(dst_layer.GetLayerDefn())
            for i in range(src_defn.GetFieldCount()):
                out_feat.SetField(i, feat.GetField(i))
            out_feat.SetField("z_dem_m", z_rep)
            out_feat.SetGeometry(geom_3d)
            dst_layer.CreateFeature(out_feat)
            count += 1

        print(f"[3D] Couche GeoPackage 3D -> {dst_name} ({count} entités)")

    dst_ds = None
    src_ds = None
    return gpkg_3d


def export_3d_meshes() -> None:
    """Construit un maillage 3D strict d'Ihorombe aux formats .2dm (QGIS Mesh), .obj et .stl."""
    dem_strict = PROCESSED_DIR / "ihorombe_dem_strict.tif"
    arr, gt, _proj, w, h, nodata, _ = load_dem_sampler(dem_strict)
    x0, px_w, _, y0, _, px_h = gt

    # Sous-échantillonnage régulier (pas de 5 pixels = 450 m) : rapide, fluide et détaillé
    step = 5
    sub_arr = arr[::step, ::step]
    sh, sw = sub_arr.shape
    valid = sub_arr > -9000.0 if nodata is not None else np.isfinite(sub_arr)

    # Indexation des nœuds valides
    node_ids = np.zeros((sh, sw), dtype=np.int32)
    valid_rows, valid_cols = np.where(valid)
    num_nodes = len(valid_rows)
    node_ids[valid_rows, valid_cols] = np.arange(1, num_nodes + 1, dtype=np.int32)

    xs_utm = x0 + (valid_cols * step + 0.5) * px_w
    ys_utm = y0 + (valid_rows * step + 0.5) * px_h
    zs_m = sub_arr[valid_rows, valid_cols].astype(np.float64)

    # Construction vectorisée des triangles
    v00 = node_ids[:-1, :-1]
    v01 = node_ids[:-1, 1:]
    v10 = node_ids[1:, :-1]
    v11 = node_ids[1:, 1:]

    m1 = (v00 > 0) & (v10 > 0) & (v01 > 0)
    m2 = (v01 > 0) & (v10 > 0) & (v11 > 0)

    t1 = np.stack([v00[m1], v10[m1], v01[m1]], axis=-1)
    t2 = np.stack([v01[m2], v10[m2], v11[m2]], axis=-1)
    triangles = np.vstack([t1, t2])
    num_tris = len(triangles)
    print(f"[3D] Maillage Ihorombe : {num_nodes} sommets, {num_tris} triangles")

    # 1. Format SMS .2dm (Couche de maillage 3D native QGIS MDAL en EPSG:32738)
    mesh_2dm = OUT_3D_DIR / "ihorombe_relief_3d.2dm"
    with mesh_2dm.open("w", encoding="ascii") as f:
        f.write("MESH2D\n")
        for idx, (x, y, z) in enumerate(zip(xs_utm, ys_utm, zs_m), start=1):
            f.write(f"ND {idx} {x:.2f} {y:.2f} {z:.2f}\n")
        for idx, (a, b, c) in enumerate(triangles, start=1):
            f.write(f"E3T {idx} {a} {b} {c} 1\n")
    print(f"[3D] Maillage QGIS MDAL (.2dm) : {mesh_2dm}")

    # 2. Format Wavefront .obj + .mtl texturé (centré avec coordonnées locales en mètres, Z x2.0 optionnel -> réel 1:1)
    cx = float(np.mean(xs_utm))
    cy = float(np.mean(ys_utm))
    z_exag = 2.0  # Exagération 2x pour un rendu visuel 3D lisible à l'échelle régionale

    mtl_path = OUT_3D_DIR / "ihorombe_relief_3d.mtl"
    mtl_path.write_text(
        "newmtl IhorombeTerrain\n"
        "Ka 1.000 1.000 1.000\n"
        "Kd 1.000 1.000 1.000\n"
        "Ks 0.050 0.050 0.050\n"
        "d 1.0\n"
        "illum 1\n"
        "map_Kd ihorombe_texture.png\n",
        encoding="ascii",
    )

    obj_path = OUT_3D_DIR / "ihorombe_relief_3d.obj"
    us = (valid_cols * step) / max(1, w - 1)
    vs = 1.0 - (valid_rows * step) / max(1, h - 1)

    with obj_path.open("w", encoding="ascii") as f:
        f.write("# Relief 3D Region Ihorombe (Madagascar) - Copernicus DEM 90m\n")
        f.write(f"# Origine EPSG:32738 : X={cx:.2f}, Y={cy:.2f} | Exageration Z={z_exag}x\n")
        f.write("mtllib ihorombe_relief_3d.mtl\n")
        f.write("o Ihorombe_Relief_3D\n")
        f.write("usemtl IhorombeTerrain\n")
        for x, y, z in zip(xs_utm - cx, ys_utm - cy, zs_m * z_exag):
            f.write(f"v {x:.2f} {y:.2f} {z:.2f}\n")
        for u, v in zip(us, vs):
            f.write(f"vt {u:.5f} {v:.5f}\n")
        for a, b, c in triangles:
            f.write(f"f {a}/{a} {b}/{b} {c}/{c}\n")
    print(f"[3D] Modèle Wavefront OBJ (.obj) : {obj_path}")

    # 3. Format STL binaire (coordonnées normalisées en mm pour aperçu / impression 3D)
    stl_path = OUT_3D_DIR / "ihorombe_relief_3d.stl"
    # Mise à l'échelle pour un modèle ~200 mm de large
    span = max(float(np.max(xs_utm) - np.min(xs_utm)), float(np.max(ys_utm) - np.min(ys_utm)))
    scale_mm = 200.0 / span
    vx = ((xs_utm - cx) * scale_mm).astype(np.float32)
    vy = ((ys_utm - cy) * scale_mm).astype(np.float32)
    vz = (zs_m * z_exag * scale_mm).astype(np.float32)
    verts = np.stack([vx, vy, vz], axis=-1)

    tri_idx = triangles - 1
    p0 = verts[tri_idx[:, 0]]
    p1 = verts[tri_idx[:, 1]]
    p2 = verts[tri_idx[:, 2]]
    normals = np.cross(p1 - p0, p2 - p0)
    norms = np.linalg.norm(normals, axis=-1, keepdims=True)
    normals = np.divide(normals, np.where(norms == 0, 1.0, norms)).astype(np.float32)

    with stl_path.open("wb") as f:
        header = b"Ihorombe Madagascar 3D Relief (Copernicus DEM)" + b" " * 34
        f.write(header[:80])
        f.write(struct.pack("<I", num_tris))
        for i in range(num_tris):
            f.write(normals[i].tobytes())
            f.write(p0[i].tobytes())
            f.write(p1[i].tobytes())
            f.write(p2[i].tobytes())
            f.write(b"\x00\x00")
    print(f"[3D] Modèle STL binaire (.stl) : {stl_path}")

    meta = {
        "crs": "EPSG:32738",
        "origin_utm": {"x": round(cx, 2), "y": round(cy, 2)},
        "obj_z_exaggeration": z_exag,
        "vertices": int(num_nodes),
        "triangles": int(num_tris),
        "grid_step_m": step * 90,
    }
    (OUT_3D_DIR / "metadata_3d.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")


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


def main() -> None:
    ensure_directories()
    OUT_3D_DIR.mkdir(parents=True, exist_ok=True)
    gpkg_src = PROCESSED_DIR / "ihorombe_relief.gpkg"
    dem_full = PROCESSED_DIR / "ihorombe_dem.tif"

    _, _, _, _, _, _, sample_z = load_dem_sampler(dem_full)
    hypso_tif = export_strict_hypso_geotiff(gpkg_src)
    gpkg_3d = export_3d_geopackage(gpkg_src, sample_z)
    export_3d_meshes()

    proc_mod = importlib.import_module("02_process_relief")
    bounds = proc_mod.get_layer_extent_utm(gpkg_src, "ihorombe_region")
    write_native_qgis_project(
        gpkg_3d,
        hypso_tif,
        PROCESSED_DIR / "ihorombe_dem_strict.tif",
        PROCESSED_DIR / "ihorombe_hillshade.tif",
        bounds,
    )


if __name__ == "__main__":
    main()
