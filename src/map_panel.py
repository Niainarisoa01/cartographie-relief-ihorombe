"""Panneau latéral de la planche : titre, légende, statistiques et sources."""

from __future__ import annotations

import math
from pathlib import Path

import cairo

from map_layout import HYPSO_STOPS, MARGIN_PT, PAGE_H_PT, PANEL_W_PT, PANEL_X0, PANEL_Y0
from map_cartography import draw_locator_inset, draw_north_arrow, draw_scale_bar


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
