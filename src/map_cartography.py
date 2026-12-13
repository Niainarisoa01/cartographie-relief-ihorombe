"""Primitives cartographiques PyCairo : raster hypsométrique, géométries, textes, graticule, encart, flèche nord, échelle."""

from __future__ import annotations

import math
from pathlib import Path

import cairo
import numpy as np
from osgeo import gdal, ogr, osr

from map_layout import HYPSO_STOPS, MAP_H, MAP_W, MAP_X0, MAP_Y0


gdal.UseExceptions()
ogr.UseExceptions()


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
