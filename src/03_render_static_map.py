"""Étape 3 : Rendu cartographique haute résolution (PDF, SVG, PNG 300 DPI) sans QGIS.

Utilise GDAL/OGR, NumPy et PyCairo pour composer une carte topographique complète
de la région d'Ihorombe (Madagascar) :
- Teintes hypsométriques + ombrage multidirectionnel + atténuation hors région
- Courbes de niveau (100 m / 500 m), hydrographie, réseau routier, sommets, localités
- Graticule WGS84, barre d'échelle métrique, flèche nord, carton Madagascar, légende & stats
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import cairo
import numpy as np
from osgeo import gdal, ogr, osr

from config import OUTPUT_DIR, PROCESSED_DIR, ensure_directories

gdal.UseExceptions()
ogr.UseExceptions()

# Format A3 Paysage en points typographiques (1 pt = 1/72 pouce)
PAGE_W_PT = 1190.55  # 420 mm
PAGE_H_PT = 841.89   # 297 mm
PNG_DPI = 300.0

# Marges et zones de mise en page
MARGIN_PT = 28.0
PANEL_W_PT = 278.0
GAP_PT = 20.0
MAP_X0 = MARGIN_PT + 26.0  # Espace pour labels de latitude à gauche
MAP_Y0 = MARGIN_PT + 18.0  # Espace pour labels de longitude en haut
MAP_W = PAGE_W_PT - MAP_X0 - PANEL_W_PT - GAP_PT - MARGIN_PT
MAP_H = PAGE_H_PT - MAP_Y0 - MARGIN_PT - 18.0
PANEL_X0 = MAP_X0 + MAP_W + GAP_PT
PANEL_Y0 = MARGIN_PT

# Palette hypsométrique (altitude en mètres -> RGB 0..1)
HYPSO_STOPS = [
    (150.0, (0.34, 0.54, 0.35)),   # Vallées basses
    (400.0, (0.50, 0.67, 0.42)),   # Plaines & piémonts
    (650.0, (0.76, 0.78, 0.50)),   # Savane de transition
    (900.0, (0.90, 0.78, 0.52)),   # Plateau de l'Horombe / Isalo
    (1200.0, (0.82, 0.58, 0.36)),  # Escarpements
    (1550.0, (0.66, 0.39, 0.28)),  # Moyenne montagne
    (1950.0, (0.58, 0.44, 0.42)),  # Crêtes élevées
    (2400.0, (0.91, 0.89, 0.87)),  # Hauts sommets
]


def build_hypso_rgb(
    dem_arr: np.ndarray,
    hs_arr: np.ndarray,
    inside_mask: np.ndarray,
) -> np.ndarray:
    """Construit l'image BGRA uint8 (hypsométrie + ombrage + atténuation contextuelle)."""
    stops_z = np.array([s[0] for s in HYPSO_STOPS], dtype=np.float32)
    stops_rgb = np.array([s[1] for s in HYPSO_STOPS], dtype=np.float32)

    valid_dem = np.where(dem_arr > -9000.0, dem_arr, np.nan)
    z_clipped = np.clip(np.nan_to_num(valid_dem, nan=stops_z[0]), stops_z[0], stops_z[-1])

    rgb = np.zeros((dem_arr.shape[0], dem_arr.shape[1], 3), dtype=np.float32)
    for c in range(3):
        rgb[:, :, c] = np.interp(z_clipped, stops_z, stops_rgb[:, c])

    # Mélange hypsométrie + ombrage multidirectionnel
    hs_norm = np.clip(hs_arr.astype(np.float32) / 255.0, 0.0, 1.0)
    shade = 0.40 + 0.68 * hs_norm
    rgb_shaded = np.clip(rgb * shade[:, :, None], 0.0, 1.0)

    # Légère lumière spéculaire sur versants exposés
    highlight = np.clip((hs_norm - 0.72) * 0.45, 0.0, 0.14)
    rgb_shaded = np.clip(rgb_shaded + highlight[:, :, None], 0.0, 1.0)

    # Atténuation douce hors de la région Ihorombe (contexte lisible sans voler la vedette)
    outside = ~inside_mask
    bg_neutral = np.array([0.94, 0.94, 0.92], dtype=np.float32)
    rgb_shaded[outside] = rgb_shaded[outside] * 0.48 + bg_neutral * 0.52

    # Conversion Cairo Format.RGB24 / ARGB32 (little-endian : B, G, R, A)
    h, w = dem_arr.shape
    bgra = np.empty((h, w, 4), dtype=np.uint8)
    bgra[:, :, 0] = (rgb_shaded[:, :, 2] * 255).astype(np.uint8)  # B
    bgra[:, :, 1] = (rgb_shaded[:, :, 1] * 255).astype(np.uint8)  # G
    bgra[:, :, 2] = (rgb_shaded[:, :, 0] * 255).astype(np.uint8)  # R
    bgra[:, :, 3] = 255
    return bgra


def rasterize_region_mask(gpkg_path: Path, ref_ds: gdal.Dataset) -> np.ndarray:
    """Crée un masque booléen (True à l'intérieur d'Ihorombe) aligné sur le MNT."""
    mem_drv = gdal.GetDriverByName("MEM")
    mask_ds = mem_drv.Create("", ref_ds.RasterXSize, ref_ds.RasterYSize, 1, gdal.GDT_Byte)
    mask_ds.SetGeoTransform(ref_ds.GetGeoTransform())
    mask_ds.SetProjection(ref_ds.GetProjection())

    vec_ds = ogr.Open(str(gpkg_path))
    layer = vec_ds.GetLayerByName("ihorombe_region")
    gdal.RasterizeLayer(mask_ds, [1], layer, burn_values=[1])
    arr = mask_ds.GetRasterBand(1).ReadAsArray() > 0
    vec_ds = None
    mask_ds = None
    return arr


def fit_map_transform(
    dem_gt: tuple[float, float, float, float, float, float],
    dem_w: int,
    dem_h: int,
) -> tuple[float, float, float, float, float, float]:
    """Calcule la transformation monde (UTM m) -> canvas Cairo (points) centrée dans MAP_W x MAP_H."""
    world_xmin = dem_gt[0]
    world_ymax = dem_gt[3]
    world_xmax = world_xmin + dem_w * dem_gt[1]
    world_ymin = world_ymax + dem_h * dem_gt[5]

    world_w = world_xmax - world_xmin
    world_h = world_ymax - world_ymin

    scale = min(MAP_W / world_w, MAP_H / world_h)
    draw_w = world_w * scale
    draw_h = world_h * scale
    offset_x = MAP_X0 + (MAP_W - draw_w) / 2.0
    offset_y = MAP_Y0 + (MAP_H - draw_h) / 2.0

    return world_xmin, world_ymin, world_xmax, world_ymax, scale, offset_x, offset_y


def world_to_canvas(
    x: float,
    y: float,
    world_xmin: float,
    world_ymax: float,
    scale: float,
    offset_x: float,
    offset_y: float,
) -> tuple[float, float]:
    """Convertit des coordonnées UTM (mètres) en coordonnées Cairo (points)."""
    cx = offset_x + (x - world_xmin) * scale
    cy = offset_y + (world_ymax - y) * scale
    return cx, cy


def trace_ogr_geometry(
    ctx: cairo.Context,
    geom: ogr.Geometry,
    world_xmin: float,
    world_ymax: float,
    scale: float,
    offset_x: float,
    offset_y: float,
) -> None:
    """Trace une géométrie OGR (LineString, MultiLineString, Polygon, MultiPolygon) dans Cairo."""
    gtype = ogr.GT_Flatten(geom.GetGeometryType())

    if gtype == ogr.wkbLineString:
        pts = geom.GetPoints()
        if not pts or len(pts) < 2:
            return
        x0, y0 = world_to_canvas(pts[0][0], pts[0][1], world_xmin, world_ymax, scale, offset_x, offset_y)
        ctx.move_to(x0, y0)
        for px, py, *_ in pts[1:]:
            cx, cy = world_to_canvas(px, py, world_xmin, world_ymax, scale, offset_x, offset_y)
            ctx.line_to(cx, cy)

    elif gtype == ogr.wkbPolygon:
        for i in range(geom.GetGeometryCount()):
            ring = geom.GetGeometryRef(i)
            pts = ring.GetPoints()
            if not pts or len(pts) < 3:
                continue
            x0, y0 = world_to_canvas(pts[0][0], pts[0][1], world_xmin, world_ymax, scale, offset_x, offset_y)
            ctx.move_to(x0, y0)
            for px, py, *_ in pts[1:]:
                cx, cy = world_to_canvas(px, py, world_xmin, world_ymax, scale, offset_x, offset_y)
                ctx.line_to(cx, cy)
            ctx.close_path()

    elif gtype in (ogr.wkbMultiLineString, ogr.wkbMultiPolygon, ogr.wkbGeometryCollection):
        for i in range(geom.GetGeometryCount()):
            trace_ogr_geometry(
                ctx, geom.GetGeometryRef(i), world_xmin, world_ymax, scale, offset_x, offset_y
            )


def draw_halo_text(
    ctx: cairo.Context,
    x: float,
    y: float,
    text: str,
    font_size: float,
    bold: bool = False,
    italic: bool = False,
    color: tuple[float, float, float] = (0.15, 0.15, 0.16),
    halo_color: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 0.88),
    halo_width: float = 2.6,
    align: str = "left",
) -> tuple[float, float, float, float]:
    """Dessine un texte lisible avec halo blanc et retourne son rectangle englobant."""
    slant = cairo.FONT_SLANT_ITALIC if italic else cairo.FONT_SLANT_NORMAL
    weight = cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL
    ctx.select_font_face("Inter", slant, weight)
    ctx.set_font_size(font_size)
    ext = ctx.text_extents(text)

    tx = x
    if align == "center":
        tx = x - ext.width / 2.0 - ext.x_bearing
    elif align == "right":
        tx = x - ext.width - ext.x_bearing

    ty = y
    ctx.save()
    ctx.move_to(tx, ty)
    ctx.text_path(text)
    ctx.set_source_rgba(*halo_color)
    ctx.set_line_width(halo_width)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.stroke_preserve()
    ctx.set_source_rgb(*color)
    ctx.fill()
    ctx.restore()
    return (tx - 2, ty - ext.height - 2, tx + ext.width + 2, ty + 3)


def boxes_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    """Teste le chevauchement entre deux rectangles englobants."""
    return not (a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3])


def format_dms(val: float, is_lat: bool) -> str:
    """Formate une coordonnée décimale en degrés/minutes (ex. 22°30'S)."""
    hemi = ("N" if val >= 0 else "S") if is_lat else ("E" if val >= 0 else "O")
    aval = abs(val)
    deg = int(aval)
    minutes = int(round((aval - deg) * 60))
    if minutes == 60:
        deg += 1
        minutes = 0
    return f"{deg}°{minutes:02d}'{hemi}"


def draw_graticule(
    ctx: cairo.Context,
    frame: tuple[float, float, float, float],
    world_bounds: tuple[float, float, float, float],
    scale: float,
    offset_x: float,
    offset_y: float,
) -> None:
    """Trace les méridiens et parallèles WGS84 sur la bordure de carte."""
    fx0, fy0, fw, fh = frame
    w_xmin, w_ymin, w_xmax, w_ymax = world_bounds

    utm_srs = osr.SpatialReference()
    utm_srs.ImportFromEPSG(32738)
    wgs_srs = osr.SpatialReference()
    wgs_srs.ImportFromEPSG(4326)
    utm_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    wgs_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)

    to_wgs = osr.CoordinateTransformation(utm_srs, wgs_srs)
    to_utm = osr.CoordinateTransformation(wgs_srs, utm_srs)

    corners_wgs = [
        to_wgs.TransformPoint(w_xmin, w_ymin),
        to_wgs.TransformPoint(w_xmax, w_ymin),
        to_wgs.TransformPoint(w_xmin, w_ymax),
        to_wgs.TransformPoint(w_xmax, w_ymax),
    ]
    lon_min = min(p[0] for p in corners_wgs)
    lon_max = max(p[0] for p in corners_wgs)
    lat_min = min(p[1] for p in corners_wgs)
    lat_max = max(p[1] for p in corners_wgs)

    step = 0.5  # Tous les 30'
    lon_ticks = np.arange(math.floor(lon_min / step) * step, math.ceil(lon_max / step) * step + 0.01, step)
    lat_ticks = np.arange(math.floor(lat_min / step) * step, math.ceil(lat_max / step) * step + 0.01, step)

    ctx.save()
    ctx.rectangle(fx0, fy0, fw, fh)
    ctx.clip()

    ctx.set_source_rgba(0.18, 0.18, 0.22, 0.20)
    ctx.set_line_width(0.45)
    ctx.set_dash([2.5, 3.5])

    lon_label_positions: list[tuple[float, str]] = []
    for lon in lon_ticks:
        pts = []
        for lat in np.linspace(lat_min - 0.1, lat_max + 0.1, 20):
            ux, uy, _ = to_utm.TransformPoint(float(lon), float(lat))
            cx, cy = world_to_canvas(ux, uy, w_xmin, w_ymax, scale, offset_x, offset_y)
            pts.append((cx, cy))
        ctx.move_to(*pts[0])
        for px, py in pts[1:]:
            ctx.line_to(px, py)
        ctx.stroke()

        # Intersection avec bord supérieur (fy0)
        ux_top, uy_top, _ = to_utm.TransformPoint(float(lon), float((lat_min + lat_max) / 2))
        cx_top, _ = world_to_canvas(ux_top, uy_top, w_xmin, w_ymax, scale, offset_x, offset_y)
        if fx0 + 25 < cx_top < fx0 + fw - 25:
            lon_label_positions.append((cx_top, format_dms(float(lon), is_lat=False)))

    lat_label_positions: list[tuple[float, str]] = []
    for lat in lat_ticks:
        pts = []
        for lon in np.linspace(lon_min - 0.1, lon_max + 0.1, 20):
            ux, uy, _ = to_utm.TransformPoint(float(lon), float(lat))
            cx, cy = world_to_canvas(ux, uy, w_xmin, w_ymax, scale, offset_x, offset_y)
            pts.append((cx, cy))
        ctx.move_to(*pts[0])
        for px, py in pts[1:]:
            ctx.line_to(px, py)
        ctx.stroke()

        ux_mid, uy_mid, _ = to_utm.TransformPoint(float((lon_min + lon_max) / 2), float(lat))
        _, cy_mid = world_to_canvas(ux_mid, uy_mid, w_xmin, w_ymax, scale, offset_x, offset_y)
        if fy0 + 20 < cy_mid < fy0 + fh - 20:
            lat_label_positions.append((cy_mid, format_dms(float(lat), is_lat=True)))

    ctx.restore()

    # Étiquettes de coordonnées hors du cadre
    ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(7.2)
    ctx.set_source_rgb(0.32, 0.32, 0.36)

    for cx, label in lon_label_positions:
        ext = ctx.text_extents(label)
        ctx.move_to(cx - ext.width / 2, fy0 - 5)
        ctx.show_text(label)
        ctx.move_to(cx - ext.width / 2, fy0 + fh + 11)
        ctx.show_text(label)

    for cy, label in lat_label_positions:
        ctx.save()
        ctx.translate(fx0 - 6, cy)
        ctx.rotate(-math.pi / 2)
        ext = ctx.text_extents(label)
        ctx.move_to(-ext.width / 2, 0)
        ctx.show_text(label)
        ctx.restore()


def draw_locator_inset(
    ctx: cairo.Context,
    gpkg_path: Path,
    x: float,
    y: float,
    w: float,
    h: float,
) -> None:
    """Dessine le carton de localisation d'Ihorombe à Madagascar."""
    ctx.save()
    ctx.set_source_rgb(0.95, 0.96, 0.98)
    ctx.rectangle(x, y, w, h)
    ctx.fill()
    ctx.set_source_rgb(0.83, 0.83, 0.86)
    ctx.set_line_width(0.8)
    ctx.rectangle(x, y, w, h)
    ctx.stroke()

    ds = ogr.Open(str(gpkg_path))
    mdg_layer = ds.GetLayerByName("madagascar_regions")
    minx, maxx, miny, maxy = mdg_layer.GetExtent()
    pad = 8.0
    scale = min((w - 2 * pad) / (maxx - minx), (h - 2 * pad) / (maxy - miny))
    ox = x + (w - (maxx - minx) * scale) / 2.0
    oy = y + (h - (maxy - miny) * scale) / 2.0

    ctx.rectangle(x, y, w, h)
    ctx.clip()

    for feat in mdg_layer:
        name = str(feat.GetField("NAME_2") or "")
        is_target = name.lower() == "ihorombe"
        ctx.new_path()
        trace_ogr_geometry(ctx, feat.GetGeometryRef(), minx, maxy, scale, ox, oy)
        if is_target:
            ctx.set_source_rgb(0.73, 0.11, 0.11)
            ctx.fill_preserve()
            ctx.set_source_rgb(0.15, 0.15, 0.16)
            ctx.set_line_width(0.8)
            ctx.stroke()
        else:
            ctx.set_source_rgb(0.86, 0.86, 0.88)
            ctx.fill_preserve()
            ctx.set_source_rgb(0.68, 0.68, 0.72)
            ctx.set_line_width(0.35)
            ctx.stroke()

    ds = None
    ctx.restore()

    ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(6.8)
    ctx.set_source_rgb(0.15, 0.15, 0.16)
    ctx.move_to(x + 6, y + 12)
    ctx.show_text("LOCALISATION")


def draw_north_arrow(ctx: cairo.Context, cx: float, cy: float, size: float = 16.0) -> None:
    """Dessine une flèche Nord vectorielle sobre."""
    ctx.save()
    ctx.translate(cx, cy)
    # Moitié gauche sombre
    ctx.move_to(0, -size)
    ctx.line_to(-size * 0.42, size * 0.65)
    ctx.line_to(0, size * 0.30)
    ctx.close_path()
    ctx.set_source_rgb(0.15, 0.15, 0.16)
    ctx.fill()

    # Moitié droite claire bordée
    ctx.move_to(0, -size)
    ctx.line_to(size * 0.42, size * 0.65)
    ctx.line_to(0, size * 0.30)
    ctx.close_path()
    ctx.set_source_rgb(0.98, 0.98, 0.98)
    ctx.fill_preserve()
    ctx.set_source_rgb(0.15, 0.15, 0.16)
    ctx.set_line_width(0.9)
    ctx.stroke()

    ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(8.5)
    ctx.set_source_rgb(0.15, 0.15, 0.16)
    ext = ctx.text_extents("N")
    ctx.move_to(-ext.width / 2, -size - 4)
    ctx.show_text("N")
    ctx.restore()


def draw_scale_bar(
    ctx: cairo.Context,
    x: float,
    y: float,
    scale_pt_per_m: float,
) -> None:
    """Dessine une barre d'échelle métrique (0 - 20 - 40 km) + ratio 1 : N."""
    bar_km = 40.0
    bar_w_pt = bar_km * 1000.0 * scale_pt_per_m
    if bar_w_pt > 180.0:
        bar_km = 20.0
        bar_w_pt = bar_km * 1000.0 * scale_pt_per_m

    seg_count = 4
    seg_w = bar_w_pt / seg_count
    bar_h = 5.0

    # Échelle numérique approximative (1 pt = 0.000352778 m)
    ratio = int(round((1.0 / scale_pt_per_m) / 0.000352778, -3))

    ctx.save()
    ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(7.8)
    ctx.set_source_rgb(0.15, 0.15, 0.16)
    ctx.move_to(x, y - 5)
    ctx.show_text(f"Échelle 1 : {ratio:,}".replace(",", " "))

    for i in range(seg_count):
        sx = x + i * seg_w
        ctx.rectangle(sx, y, seg_w, bar_h)
        if i % 2 == 0:
            ctx.set_source_rgb(0.15, 0.15, 0.16)
        else:
            ctx.set_source_rgb(1.0, 1.0, 1.0)
        ctx.fill_preserve()
        ctx.set_source_rgb(0.15, 0.15, 0.16)
        ctx.set_line_width(0.7)
        ctx.stroke()

    ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(6.8)
    for i in (0, 2, 4):
        km_val = int(bar_km * i / seg_count)
        lbl = f"{km_val} km" if i == 4 else f"{km_val}"
        ext = ctx.text_extents(lbl)
        ctx.move_to(x + i * seg_w - ext.width / 2, y + bar_h + 9)
        ctx.show_text(lbl)
    ctx.restore()


def draw_panel(
    ctx: cairo.Context,
    gpkg_path: Path,
    stats: dict,
    scale_pt_per_m: float,
) -> None:
    """Dessine le panneau cartographique latéral (titre, carton, hypsométrie, légende, stats)."""
    px = PANEL_X0
    py = PANEL_Y0
    pw = PANEL_W_PT
    ph = PAGE_H_PT - 2 * MARGIN_PT

    # Fond du panneau
    ctx.set_source_rgb(1.0, 1.0, 1.0)
    ctx.rectangle(px, py, pw, ph)
    ctx.fill_preserve()
    ctx.set_source_rgb(0.89, 0.89, 0.91)
    ctx.set_line_width(1.0)
    ctx.stroke()

    pad = 14.0
    cur_y = py + 24.0

    # Titre principal
    ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(9.0)
    ctx.set_source_rgb(0.45, 0.45, 0.49)
    ctx.move_to(px + pad, cur_y)
    ctx.show_text("CARTE TOPOGRAPHIQUE DU RELIEF")
    cur_y += 20.0

    ctx.set_font_size(16.5)
    ctx.set_source_rgb(0.15, 0.15, 0.16)
    ctx.move_to(px + pad, cur_y)
    ctx.show_text("RÉGION D'IHOROMBE")
    cur_y += 14.0

    ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(9.5)
    ctx.set_source_rgb(0.32, 0.32, 0.36)
    ctx.move_to(px + pad, cur_y)
    ctx.show_text("Madagascar — Altimétrie, ombrage & réseau")
    cur_y += 12.0

    # Séparateur
    ctx.set_source_rgb(0.89, 0.89, 0.91)
    ctx.set_line_width(0.8)
    ctx.move_to(px + pad, cur_y)
    ctx.line_to(px + pw - pad, cur_y)
    ctx.stroke()
    cur_y += 12.0

    # Carton Madagascar + Résumé altimétrique côte à côte
    inset_w = 96.0
    inset_h = 146.0
    draw_locator_inset(ctx, gpkg_path, px + pad, cur_y, inset_w, inset_h)

    stat_x = px + pad + inset_w + 14.0
    stat_y = cur_y + 10.0
    ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(8.0)
    ctx.set_source_rgb(0.15, 0.15, 0.16)
    ctx.move_to(stat_x, stat_y)
    ctx.show_text("DONNÉES RÉGIONALES")
    stat_y += 14.0

    kpis = [
        ("Superficie", f"{stats['area_km2']:,.0f} km²".replace(",", " ")),
        ("Altitude min.", f"{stats['min_elev_m']} m"),
        ("Altitude max.", f"{stats['max_elev_m']} m"),
        ("Altitude moy.", f"{stats['mean_elev_m']} m"),
        ("Districts", f"{len(stats['districts'])}"),
    ]
    for label, val in kpis:
        ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        ctx.set_font_size(7.6)
        ctx.set_source_rgb(0.42, 0.42, 0.46)
        ctx.move_to(stat_x, stat_y)
        ctx.show_text(label)
        ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_source_rgb(0.15, 0.15, 0.16)
        ctx.move_to(stat_x, stat_y + 10.0)
        ctx.show_text(val)
        stat_y += 23.5

    cur_y += inset_h + 16.0

    # Légende hypsométrique (altitude)
    ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(8.2)
    ctx.set_source_rgb(0.15, 0.15, 0.16)
    ctx.move_to(px + pad, cur_y)
    ctx.show_text("HYPSOMÉTRIE (ALTITUDE EN MÈTRES)")
    cur_y += 8.0

    ramp_w = pw - 2 * pad
    ramp_h = 13.0
    pat = cairo.LinearGradient(px + pad, 0, px + pad + ramp_w, 0)
    z_min, z_max = HYPSO_STOPS[0][0], HYPSO_STOPS[-1][0]
    for z, (r, g, b) in HYPSO_STOPS:
        pat.add_color_stop_rgb((z - z_min) / (z_max - z_min), r, g, b)
    ctx.set_source(pat)
    ctx.rectangle(px + pad, cur_y, ramp_w, ramp_h)
    ctx.fill_preserve()
    ctx.set_source_rgb(0.72, 0.72, 0.76)
    ctx.set_line_width(0.6)
    ctx.stroke()

    ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(7.0)
    ctx.set_source_rgb(0.32, 0.32, 0.36)
    for z_lbl in (200, 650, 1100, 1600, 2200):
        t = (z_lbl - z_min) / (z_max - z_min)
        tx = px + pad + t * ramp_w
        s_lbl = str(z_lbl)
        ext = ctx.text_extents(s_lbl)
        ctx.move_to(tx - ext.width / 2, cur_y + ramp_h + 10.0)
        ctx.show_text(s_lbl)
    cur_y += ramp_h + 24.0

    # Légende vectorielle
    ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(8.2)
    ctx.set_source_rgb(0.15, 0.15, 0.16)
    ctx.move_to(px + pad, cur_y)
    ctx.show_text("LÉGENDE CARTOGRAPHIQUE")
    cur_y += 14.0

    legend_items = [
        ("region", "Limite de la région d'Ihorombe"),
        ("district", "Limite de district"),
        ("contour_major", "Courbe de niveau maîtresse (500 m)"),
        ("contour_minor", "Courbe de niveau (100 m)"),
        ("road_primary", "Route nationale / principale (RN7, RN27)"),
        ("road_secondary", "Route secondaire / tertiaire"),
        ("river", "Cours d'eau principal"),
        ("town", "Chef-lieu / Localité principale"),
        ("peak", "Sommet remarquable"),
    ]
    for kind, label in legend_items:
        sx = px + pad
        sy = cur_y - 3.5
        if kind == "region":
            ctx.set_source_rgb(0.10, 0.10, 0.12)
            ctx.set_line_width(2.0)
            ctx.move_to(sx, sy)
            ctx.line_to(sx + 24, sy)
            ctx.stroke()
        elif kind == "district":
            ctx.set_source_rgb(0.25, 0.25, 0.28)
            ctx.set_line_width(1.0)
            ctx.set_dash([4.0, 2.5])
            ctx.move_to(sx, sy)
            ctx.line_to(sx + 24, sy)
            ctx.stroke()
            ctx.set_dash([])
        elif kind == "contour_major":
            ctx.set_source_rgba(0.32, 0.22, 0.14, 0.85)
            ctx.set_line_width(1.0)
            ctx.move_to(sx, sy)
            ctx.line_to(sx + 24, sy)
            ctx.stroke()
        elif kind == "contour_minor":
            ctx.set_source_rgba(0.42, 0.31, 0.21, 0.55)
            ctx.set_line_width(0.55)
            ctx.move_to(sx, sy)
            ctx.line_to(sx + 24, sy)
            ctx.stroke()
        elif kind == "road_primary":
            ctx.set_source_rgb(0.73, 0.11, 0.11)
            ctx.set_line_width(1.7)
            ctx.move_to(sx, sy)
            ctx.line_to(sx + 24, sy)
            ctx.stroke()
        elif kind == "road_secondary":
            ctx.set_source_rgb(0.85, 0.47, 0.04)
            ctx.set_line_width(1.1)
            ctx.move_to(sx, sy)
            ctx.line_to(sx + 24, sy)
            ctx.stroke()
        elif kind == "river":
            ctx.set_source_rgb(0.11, 0.42, 0.66)
            ctx.set_line_width(1.3)
            ctx.move_to(sx, sy)
            ctx.line_to(sx + 24, sy)
            ctx.stroke()
        elif kind == "town":
            ctx.set_source_rgb(0.15, 0.15, 0.16)
            ctx.arc(sx + 12, sy, 3.3, 0, 2 * math.pi)
            ctx.fill()
            ctx.set_source_rgb(1, 1, 1)
            ctx.arc(sx + 12, sy, 1.4, 0, 2 * math.pi)
            ctx.fill()
        elif kind == "peak":
            ctx.move_to(sx + 12, sy - 4.0)
            ctx.line_to(sx + 16, sy + 3.0)
            ctx.line_to(sx + 8, sy + 3.0)
            ctx.close_path()
            ctx.set_source_rgb(0.32, 0.20, 0.14)
            ctx.fill()

        ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        ctx.set_font_size(7.8)
        ctx.set_source_rgb(0.22, 0.22, 0.25)
        ctx.move_to(sx + 32, cur_y)
        ctx.show_text(label)
        cur_y += 15.5

    cur_y += 8.0

    # Tableau par district
    ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(8.2)
    ctx.set_source_rgb(0.15, 0.15, 0.16)
    ctx.move_to(px + pad, cur_y)
    ctx.show_text("SYNTHÈSE PAR DISTRICT")
    cur_y += 12.0

    ctx.set_source_rgb(0.95, 0.95, 0.96)
    ctx.rectangle(px + pad, cur_y - 9, pw - 2 * pad, 14)
    ctx.fill()
    ctx.set_font_size(7.0)
    ctx.set_source_rgb(0.32, 0.32, 0.36)
    ctx.move_to(px + pad + 4, cur_y)
    ctx.show_text("District")
    ctx.move_to(px + pad + 82, cur_y)
    ctx.show_text("Surface")
    ctx.move_to(px + pad + 142, cur_y)
    ctx.show_text("Min - Max")
    ctx.move_to(px + pad + 206, cur_y)
    ctx.show_text("Moy.")
    cur_y += 13.0

    for d in stats["districts"]:
        ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(7.4)
        ctx.set_source_rgb(0.15, 0.15, 0.16)
        ctx.move_to(px + pad + 4, cur_y)
        ctx.show_text(d["name"])
        ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        ctx.move_to(px + pad + 82, cur_y)
        ctx.show_text(f"{d['area_km2']:,.0f} km²".replace(",", " "))
        ctx.move_to(px + pad + 142, cur_y)
        ctx.show_text(f"{d['min_elev_m']} - {d['max_elev_m']} m")
        ctx.move_to(px + pad + 206, cur_y)
        ctx.show_text(f"{d['mean_elev_m']} m")
        cur_y += 13.5

    # Échelle et Flèche Nord en bas du panneau
    scale_y = py + ph - 82.0
    ctx.set_source_rgb(0.89, 0.89, 0.91)
    ctx.set_line_width(0.8)
    ctx.move_to(px + pad, scale_y - 16.0)
    ctx.line_to(px + pw - pad, scale_y - 16.0)
    ctx.stroke()

    draw_scale_bar(ctx, px + pad, scale_y + 4.0, scale_pt_per_m)
    draw_north_arrow(ctx, px + pw - pad - 18.0, scale_y + 6.0, size=14.0)

    # Pied de page métadonnées
    ctx.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(6.7)
    ctx.set_source_rgb(0.45, 0.45, 0.49)
    meta_lines = [
        "CRS : WGS 84 / UTM Zone 38S (EPSG:32738) • Graticule : WGS 84",
        "MNT : Copernicus DEM GLO-90 (ESA) • Admin : GADM 4.1",
        "Vecteurs : OpenStreetMap / Geofabrik • Rendu : Python + GDAL + PyCairo",
    ]
    my = py + ph - 34.0
    for line in meta_lines:
        ctx.move_to(px + pad, my)
        ctx.show_text(line)
        my += 9.5


def render_map_to_context(
    ctx: cairo.Context,
    gpkg_path: Path,
    dem_path: Path,
    hs_path: Path,
    stats: dict,
) -> None:
    """Dessine l'ensemble de la planche cartographique dans un contexte Cairo."""
    # Fond global
    ctx.set_source_rgb(0.97, 0.97, 0.97)
    ctx.rectangle(0, 0, PAGE_W_PT, PAGE_H_PT)
    ctx.fill()

    dem_ds = gdal.Open(str(dem_path))
    hs_ds = gdal.Open(str(hs_path))
    dem_arr = dem_ds.GetRasterBand(1).ReadAsArray()
    hs_arr = hs_ds.GetRasterBand(1).ReadAsArray()
    dem_gt = dem_ds.GetGeoTransform()
    dem_w, dem_h = dem_ds.RasterXSize, dem_ds.RasterYSize

    inside_mask = rasterize_region_mask(gpkg_path, dem_ds)
    bgra = build_hypso_rgb(dem_arr, hs_arr, inside_mask)
    dem_ds = None
    hs_ds = None

    w_xmin, w_ymin, w_xmax, w_ymax, scale, ox, oy = fit_map_transform(dem_gt, dem_w, dem_h)
    draw_w = (w_xmax - w_xmin) * scale
    draw_h = (w_ymax - w_ymin) * scale
    frame = (ox, oy, draw_w, draw_h)

    # Image raster Cairo depuis NumPy BGRA
    stride = cairo.ImageSurface.format_stride_for_width(cairo.FORMAT_RGB24, dem_w)
    img_surf = cairo.ImageSurface.create_for_data(bgra, cairo.FORMAT_RGB24, dem_w, dem_h, stride)

    ctx.save()
    ctx.rectangle(*frame)
    ctx.clip()

    ctx.save()
    ctx.translate(ox, oy)
    ctx.scale(draw_w / dem_w, draw_h / dem_h)
    ctx.set_source_surface(img_surf, 0, 0)
    ctx.get_source().set_filter(cairo.FILTER_BILINEAR)
    ctx.paint()
    ctx.restore()

    # Couches vectorielles
    ds = ogr.Open(str(gpkg_path))

    # 1. Courbes de niveau
    contours = ds.GetLayerByName("contours")
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    for is_major, rgba, lw in (
        (0, (0.42, 0.31, 0.21, 0.30), 0.35),
        (1, (0.32, 0.21, 0.13, 0.58), 0.72),
    ):
        contours.SetAttributeFilter(f"is_major = {is_major}")
        ctx.new_path()
        for feat in contours:
            trace_ogr_geometry(ctx, feat.GetGeometryRef(), w_xmin, w_ymax, scale, ox, oy)
        ctx.set_source_rgba(*rgba)
        ctx.set_line_width(lw)
        ctx.stroke()
    contours.SetAttributeFilter(None)

    # 2. Plans d'eau et hydrographie
    water_bodies = ds.GetLayerByName("water_bodies")
    if water_bodies is not None:
        ctx.new_path()
        for feat in water_bodies:
            trace_ogr_geometry(ctx, feat.GetGeometryRef(), w_xmin, w_ymax, scale, ox, oy)
        ctx.set_source_rgba(0.45, 0.71, 0.87, 0.85)
        ctx.fill_preserve()
        ctx.set_source_rgb(0.11, 0.42, 0.66)
        ctx.set_line_width(0.4)
        ctx.stroke()

    waterways = ds.GetLayerByName("waterways")
    if waterways is not None:
        for ffilter, lw, alpha in (
            ("fclass = 'stream'", 0.55, 0.65),
            ("fclass IN ('river', 'canal')", 1.15, 0.90),
        ):
            waterways.SetAttributeFilter(ffilter)
            ctx.new_path()
            for feat in waterways:
                trace_ogr_geometry(ctx, feat.GetGeometryRef(), w_xmin, w_ymax, scale, ox, oy)
            ctx.set_source_rgba(0.10, 0.43, 0.68, alpha)
            ctx.set_line_width(lw)
            ctx.stroke()
        waterways.SetAttributeFilter(None)

    # 3. Réseau routier (casing blanc + axe coloré)
    roads = ds.GetLayerByName("roads")
    if roads is not None:
        for ffilter, casing_w, inner_w, color in (
            ("fclass IN ('secondary', 'secondary_link', 'tertiary')", 1.4, 0.85, (0.85, 0.47, 0.04)),
            ("fclass IN ('trunk', 'trunk_link', 'primary', 'primary_link')", 2.2, 1.35, (0.73, 0.11, 0.11)),
        ):
            roads.SetAttributeFilter(ffilter)
            ctx.new_path()
            for feat in roads:
                trace_ogr_geometry(ctx, feat.GetGeometryRef(), w_xmin, w_ymax, scale, ox, oy)
            ctx.set_source_rgba(1.0, 1.0, 1.0, 0.85)
            ctx.set_line_width(casing_w)
            ctx.stroke_preserve()
            ctx.set_source_rgb(*color)
            ctx.set_line_width(inner_w)
            ctx.stroke()
        roads.SetAttributeFilter(None)

    # 4. Limites des districts et région
    districts = ds.GetLayerByName("ihorombe_districts")
    ctx.new_path()
    for feat in districts:
        trace_ogr_geometry(ctx, feat.GetGeometryRef(), w_xmin, w_ymax, scale, ox, oy)
    ctx.set_source_rgba(0.18, 0.18, 0.21, 0.80)
    ctx.set_line_width(1.0)
    ctx.set_dash([5.0, 3.0])
    ctx.stroke()
    ctx.set_dash([])

    region = ds.GetLayerByName("ihorombe_region")
    ctx.new_path()
    for feat in region:
        trace_ogr_geometry(ctx, feat.GetGeometryRef(), w_xmin, w_ymax, scale, ox, oy)
    ctx.set_source_rgba(1.0, 1.0, 1.0, 0.65)
    ctx.set_line_width(3.6)
    ctx.stroke_preserve()
    ctx.set_source_rgb(0.10, 0.10, 0.12)
    ctx.set_line_width(1.9)
    ctx.stroke()

    # 5. Étiquettes & ponctuels (avec détection de collision)
    placed_boxes: list[tuple[float, float, float, float]] = []

    # Noms des districts au centre visuel
    districts.ResetReading()
    for feat in districts:
        dname = str(feat.GetField("NAME_3") or "").upper()
        centroid = feat.GetGeometryRef().PointOnSurface()
        cx, cy = world_to_canvas(centroid.GetX(), centroid.GetY(), w_xmin, w_ymax, scale, ox, oy)
        box = draw_halo_text(
            ctx,
            cx,
            cy,
            f"DISTRICT D'{dname}" if dname[0] in "AEIOUY" else f"DISTRICT DE {dname}",
            font_size=8.6,
            bold=True,
            color=(0.24, 0.24, 0.28),
            halo_width=3.2,
            align="center",
        )
        placed_boxes.append(box)

    # Chefs-lieux et localités
    places = ds.GetLayerByName("places")
    if places is not None:
        place_items = []
        for feat in places:
            name = str(feat.GetField("name") or "").strip()
            fclass = str(feat.GetField("fclass") or "")
            if not name:
                continue
            prio = {"city": 0, "town": 1, "village": 2, "suburb": 3}.get(fclass, 4)
            if name.lower() in ("ihosy", "ivohibe", "iakora"):
                prio = -1
            pt = feat.GetGeometryRef()
            place_items.append((prio, name, fclass, pt.GetX(), pt.GetY()))

        place_items.sort(key=lambda item: (item[0], item[1]))
        for prio, name, fclass, px_m, py_m in place_items:
            cx, cy = world_to_canvas(px_m, py_m, w_xmin, w_ymax, scale, ox, oy)
            if not (ox + 10 < cx < ox + draw_w - 10 and oy + 10 < cy < oy + draw_h - 10):
                continue

            is_chef_lieu = prio <= 1
            if is_chef_lieu:
                ctx.set_source_rgb(0.10, 0.10, 0.12)
                ctx.arc(cx, cy, 3.4, 0, 2 * math.pi)
                ctx.fill()
                ctx.set_source_rgb(1.0, 1.0, 1.0)
                ctx.arc(cx, cy, 1.4, 0, 2 * math.pi)
                ctx.fill()
                box = draw_halo_text(
                    ctx,
                    cx + 5.0,
                    cy + 2.5,
                    name,
                    font_size=8.5 if prio == -1 else 7.6,
                    bold=(prio == -1),
                    color=(0.10, 0.10, 0.12),
                )
                placed_boxes.append(box)
            else:
                # Éviter l'encombrement et le rognage au bord du cadre
                cand_box = (cx + 4, cy - 8, cx + 4 + len(name) * 4.4, cy + 3)
                if cand_box[2] > ox + draw_w - 4 or cand_box[0] < ox + 4:
                    continue
                if any(boxes_overlap(cand_box, b) for b in placed_boxes):
                    continue
                ctx.set_source_rgb(0.25, 0.25, 0.28)
                ctx.arc(cx, cy, 1.7, 0, 2 * math.pi)
                ctx.fill()
                box = draw_halo_text(
                    ctx,
                    cx + 3.8,
                    cy + 2.0,
                    name,
                    font_size=6.5,
                    color=(0.25, 0.25, 0.28),
                    halo_width=2.0,
                )
                placed_boxes.append(box)

    # Sommets remarquables
    peaks = ds.GetLayerByName("peaks")
    if peaks is not None:
        for feat in peaks:
            name = str(feat.GetField("name") or "").strip()
            if not name:
                continue
            pt = feat.GetGeometryRef()
            cx, cy = world_to_canvas(pt.GetX(), pt.GetY(), w_xmin, w_ymax, scale, ox, oy)
            if not (ox + 15 < cx < ox + draw_w - 15 and oy + 15 < cy < oy + draw_h - 15):
                continue
            cand_box = (cx + 5, cy - 8, cx + 5 + len(name) * 4.4, cy + 3)
            if cand_box[2] > ox + draw_w - 4 or cand_box[0] < ox + 4:
                continue
            if any(boxes_overlap(cand_box, b) for b in placed_boxes):
                continue

            ctx.move_to(cx, cy - 3.6)
            ctx.line_to(cx + 3.2, cy + 2.4)
            ctx.line_to(cx - 3.2, cy + 2.4)
            ctx.close_path()
            ctx.set_source_rgb(0.32, 0.20, 0.14)
            ctx.fill()

            box = draw_halo_text(
                ctx,
                cx + 4.5,
                cy + 2.0,
                name,
                font_size=6.6,
                italic=True,
                color=(0.32, 0.20, 0.14),
                halo_width=2.0,
            )
            placed_boxes.append(box)

    ds = None
    ctx.restore()  # Fin du clip carte

    # Graticule WGS84 + cadre net
    draw_graticule(ctx, frame, (w_xmin, w_ymin, w_xmax, w_ymax), scale, ox, oy)
    ctx.set_source_rgb(0.20, 0.20, 0.24)
    ctx.set_line_width(1.2)
    ctx.rectangle(*frame)
    ctx.stroke()

    # Panneau de légende et métadonnées à droite
    draw_panel(ctx, gpkg_path, stats, scale)


def main() -> None:
    ensure_directories()
    gpkg_path = PROCESSED_DIR / "ihorombe_relief.gpkg"
    dem_path = PROCESSED_DIR / "ihorombe_dem.tif"
    hs_path = PROCESSED_DIR / "ihorombe_hillshade.tif"
    stats_path = PROCESSED_DIR / "stats.json"
    stats = json.loads(stats_path.read_text(encoding="utf-8"))

    # 1. PDF vectoriel + raster
    pdf_path = OUTPUT_DIR / "ihorombe_relief.pdf"
    print(f"[RENDU] Génération PDF : {pdf_path}")
    pdf_surf = cairo.PDFSurface(str(pdf_path), PAGE_W_PT, PAGE_H_PT)
    pdf_ctx = cairo.Context(pdf_surf)
    render_map_to_context(pdf_ctx, gpkg_path, dem_path, hs_path, stats)
    pdf_surf.finish()

    # 2. SVG éditable
    svg_path = OUTPUT_DIR / "ihorombe_relief.svg"
    print(f"[RENDU] Génération SVG : {svg_path}")
    svg_surf = cairo.SVGSurface(str(svg_path), PAGE_W_PT, PAGE_H_PT)
    svg_ctx = cairo.Context(svg_surf)
    render_map_to_context(svg_ctx, gpkg_path, dem_path, hs_path, stats)
    svg_surf.finish()

    # 3. PNG haute résolution 300 DPI
    png_path = OUTPUT_DIR / "ihorombe_relief.png"
    scale_300 = PNG_DPI / 72.0
    px_w = int(round(PAGE_W_PT * scale_300))
    px_h = int(round(PAGE_H_PT * scale_300))
    print(f"[RENDU] Génération PNG {px_w}x{px_h} ({int(PNG_DPI)} DPI) : {png_path}")
    png_surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, px_w, px_h)
    png_ctx = cairo.Context(png_surf)
    png_ctx.scale(scale_300, scale_300)
    render_map_to_context(png_ctx, gpkg_path, dem_path, hs_path, stats)
    png_surf.write_to_png(str(png_path))

    print("[OK] Cartes statiques générées avec succès dans output/")


if __name__ == "__main__":
    main()
