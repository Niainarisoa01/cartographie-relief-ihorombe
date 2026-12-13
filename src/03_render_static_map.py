"""Étape 3 : Rendu cartographique haute résolution (PDF, SVG, PNG 300 DPI) sans QGIS.

Utilise GDAL/OGR, NumPy et PyCairo pour composer une carte topographique complète
de la région d'Ihorombe (Madagascar) :
- Teintes hypsométriques + ombrage multidirectionnel + atténuation hors région
- Courbes de niveau (100 m / 500 m), hydrographie, réseau routier, sommets, localités
- Graticule WGS84, barre d'échelle métrique, flèche nord, carton Madagascar, légende & stats"""

from __future__ import annotations

import json
import math
from pathlib import Path

import cairo
from osgeo import gdal, ogr

from config import OUTPUT_DIR, PROCESSED_DIR, ensure_directories
from map_layout import PAGE_H_PT, PAGE_W_PT, PNG_DPI
from map_cartography import boxes_overlap, build_hypso_rgb, draw_graticule, draw_halo_text, fit_map_transform, rasterize_region_mask, trace_ogr_geometry, world_to_canvas
from map_panel import draw_panel

gdal.UseExceptions()
ogr.UseExceptions()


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
