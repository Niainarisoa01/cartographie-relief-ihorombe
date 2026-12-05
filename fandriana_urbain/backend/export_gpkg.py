"""Exports SIG GeoJSON et GeoPackage QGIS depuis PostGIS dans le respect du RBAC."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from osgeo import ogr, osr

ogr.UseExceptions()
osr.UseExceptions()

from db_pool import get_cursor, write_audit
from houses_repo import list_houses
from security import AuthUser


def export_houses_geojson(
    user: AuthUser,
    search: str | None = None,
    commune: str | None = None,
    fokontany: str | None = None,
    alert_level: str | None = None,
    usage_type: str | None = None,
    verification_status: str | None = None,
    bbox: tuple[float, float, float, float] | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    houses = list_houses(
        user,
        search=search,
        commune=commune,
        fokontany=fokontany,
        alert_level=alert_level,
        usage_type=usage_type,
        verification_status=verification_status,
        bbox=bbox,
        limit=limit,
    )
    features = []
    for h in houses:
        geom = h.pop("geometry")
        features.append({"type": "Feature", "id": h["id"], "properties": h, "geometry": geom})
    return {"type": "FeatureCollection", "features": features}


def export_houses_geopackage(
    user: AuthUser, out_gpkg: Path, commune: str | None = None, ip_address: str = ""
) -> Path:
    out_gpkg.parent.mkdir(parents=True, exist_ok=True)
    if out_gpkg.exists():
        out_gpkg.unlink()

    wgs = osr.SpatialReference()
    wgs.ImportFromEPSG(4326)
    utm = osr.SpatialReference()
    utm.ImportFromEPSG(32738)
    wgs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    utm.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    tx = osr.CoordinateTransformation(wgs, utm)

    drv = ogr.GetDriverByName("GPKG")
    ds = drv.CreateDataSource(str(out_gpkg))
    layer = ds.CreateLayer("maisons_fandriana", utm, ogr.wkbMultiPolygon)

    str_fields = (
        ("id", 24), ("plus_code", 24), ("name", 120), ("commune", 80), ("fokontany", 80),
        ("address", 160), ("usage_type", 32), ("building_condition", 32), ("water_status", 24),
        ("electricity_status", 24), ("sanitation_status", 24), ("tax_status", 24),
        ("alert_level", 24), ("data_source", 32), ("verification_status", 32),
        ("verified_by_username", 64), ("verified_at", 32), ("updated_at", 32),
    )
    for fname, width in str_fields:
        fd = ogr.FieldDefn(fname, ogr.OFTString)
        fd.SetWidth(width)
        layer.CreateField(fd)
    for num_field, ftype in (
        ("occupants", ogr.OFTInteger), ("levels", ogr.OFTInteger),
        ("area_m2", ogr.OFTReal), ("elevation_m", ogr.OFTReal),
        ("slope_deg", ogr.OFTReal), ("confidence", ogr.OFTReal),
        ("is_heuristic_default", ogr.OFTInteger),
    ):
        layer.CreateField(ogr.FieldDefn(num_field, ftype))

    houses = list_houses(user, commune=commune)
    for h in houses:
        geom = ogr.CreateGeometryFromJson(json.dumps(h["geometry"]))
        if geom is None:
            continue
        geom.Transform(tx)
        if ogr.GT_Flatten(geom.GetGeometryType()) == ogr.wkbPolygon:
            multi = ogr.Geometry(ogr.wkbMultiPolygon)
            multi.AddGeometry(geom)
            geom = multi

        feat = ogr.Feature(layer.GetLayerDefn())
        for fname, _ in str_fields:
            feat.SetField(fname, str(h.get(fname) or ""))
        feat.SetField("occupants", int(h["occupants"]))
        feat.SetField("levels", int(h["levels"]))
        feat.SetField("area_m2", float(h["area_m2"]))
        feat.SetField("elevation_m", float(h["elevation_m"]))
        feat.SetField("slope_deg", float(h["slope_deg"]))
        feat.SetField("confidence", float(h.get("confidence") or 1.0))
        feat.SetField("is_heuristic_default", 1 if h.get("is_heuristic_default") else 0)
        feat.SetGeometry(geom)
        layer.CreateFeature(feat)

    ds = None
    with get_cursor(commit=True) as cur:
        write_audit(cur, user, "EXPORT_GPKG", "houses", commune or "ALL", None, {"exported_count": len(houses)}, ip_address)
    return out_gpkg
