"""Étape 2 : Traitement SIG du relief d'Ihorombe (GDAL/OGR + NumPy, sans QGIS).

Produit des sorties standards interopérables (GeoPackage, GeoTIFF, SLD, .qgs XML) :
- data/processed/ihorombe_dem.tif         (MNT Copernicus 90 m reprojeté EPSG:32738)
- data/processed/ihorombe_dem_strict.tif  (MNT découpé exactement à la région Ihorombe)
- data/processed/ihorombe_hillshade.tif   (Ombrage multidirectionnel 8 bits)
- data/processed/ihorombe_slope.tif       (Pente en degrés)
- data/processed/ihorombe_relief.gpkg     (Couches vectorielles + courbes de niveau)
- data/processed/stats.json               (Statistiques altimétriques globales et par district)
- data/processed/styles/*.sld             (Styles OGC SLD réimportables dans QGIS)
- data/processed/ihorombe_relief.qgs      (Projet XML compatible QGIS généré par code)
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from lxml import etree
from osgeo import gdal, ogr, osr

from config import (
    CONTOUR_INTERVAL_M,
    CONTOUR_MAJOR_M,
    CRS_UTM_38S,
    CRS_WGS84,
    DEM_PIXEL_SIZE_M,
    PROCESSED_DIR,
    RAW_DIR,
    STYLES_DIR,
    TARGET_REGION_NAME,
    ensure_directories,
)

gdal.UseExceptions()
ogr.UseExceptions()

MAP_BUFFER_M = 18_000.0  # 18 km de contexte autour de la région


def get_layer_extent_utm(gpkg_path: Path, layer_name: str) -> tuple[float, float, float, float]:
    """Retourne l'emprise (minx, miny, maxx, maxy) d'une couche en mètres UTM."""
    ds = ogr.Open(str(gpkg_path))
    layer = ds.GetLayerByName(layer_name)
    minx, maxx, miny, maxy = layer.GetExtent()
    ds = None
    return minx, miny, maxx, maxy


def import_gadm_layers(gpkg_path: Path) -> None:
    """Importe les limites administratives GADM dans le GeoPackage cible (EPSG:32738)."""
    adm2_path = RAW_DIR / "gadm" / "gadm41_MDG_2.json"
    adm3_path = RAW_DIR / "gadm" / "gadm41_MDG_3.json"

    if gpkg_path.exists():
        gpkg_path.unlink()

    print("[SIG] Import des régions de Madagascar...")
    gdal.VectorTranslate(
        str(gpkg_path),
        str(adm2_path),
        format="GPKG",
        layerName="madagascar_regions",
        dstSRS=CRS_UTM_38S,
        accessMode="overwrite",
    )

    print(f"[SIG] Extraction de la région {TARGET_REGION_NAME}...")
    gdal.VectorTranslate(
        str(gpkg_path),
        str(adm2_path),
        format="GPKG",
        layerName="ihorombe_region",
        where=f"NAME_2 = '{TARGET_REGION_NAME}'",
        dstSRS=CRS_UTM_38S,
        accessMode="append",
    )

    print(f"[SIG] Extraction des districts de {TARGET_REGION_NAME}...")
    gdal.VectorTranslate(
        str(gpkg_path),
        str(adm3_path),
        format="GPKG",
        layerName="ihorombe_districts",
        where=f"NAME_2 = '{TARGET_REGION_NAME}'",
        dstSRS=CRS_UTM_38S,
        accessMode="append",
    )


def build_dem_and_derivatives(
    gpkg_path: Path,
    map_bounds: tuple[float, float, float, float],
) -> tuple[Path, Path, Path, Path]:
    """Assemble, reprojette le MNT et génère ombrage, pente et MNT strict."""
    dem_tiles = sorted((RAW_DIR / "dem").glob("*.tif"))
    if not dem_tiles:
        raise RuntimeError("Aucune tuile MNT trouvée dans data/raw/dem.")

    vrt_path = PROCESSED_DIR / "dem_mosaic.vrt"
    gdal.BuildVRT(str(vrt_path), [str(t) for t in dem_tiles])

    dem_utm_path = PROCESSED_DIR / "ihorombe_dem.tif"
    print("[SIG] Reprojection et découpage MNT (EPSG:32738, 90 m)...")
    gdal.Warp(
        str(dem_utm_path),
        str(vrt_path),
        format="GTiff",
        dstSRS=CRS_UTM_38S,
        xRes=DEM_PIXEL_SIZE_M,
        yRes=DEM_PIXEL_SIZE_M,
        outputBounds=map_bounds,
        resampleAlg="bilinear",
        dstNodata=-9999.0,
        creationOptions=["COMPRESS=LZW", "TILED=YES"],
    )

    dem_strict_path = PROCESSED_DIR / "ihorombe_dem_strict.tif"
    print("[SIG] Découpage strict du MNT sur le polygone Ihorombe...")
    gdal.Warp(
        str(dem_strict_path),
        str(dem_utm_path),
        format="GTiff",
        cutlineDSName=str(gpkg_path),
        cutlineLayer="ihorombe_region",
        cropToCutline=True,
        dstNodata=-9999.0,
        creationOptions=["COMPRESS=LZW", "TILED=YES"],
    )

    # Ombrage multidirectionnel (315° principal, 270° ouest, 0° nord)
    print("[SIG] Calcul de l'ombrage multidirectionnel du relief...")
    hs_components = []
    for azimuth, weight in ((315.0, 0.55), (270.0, 0.25), (360.0, 0.20)):
        mem_ds = gdal.DEMProcessing(
            "",
            str(dem_utm_path),
            "hillshade",
            format="MEM",
            zFactor=1.6,
            azimuth=azimuth,
            altitude=40.0,
            computeEdges=True,
        )
        arr = mem_ds.GetRasterBand(1).ReadAsArray().astype(np.float32)
        hs_components.append(arr * weight)
        mem_ds = None

    hs_blend = np.clip(np.sum(hs_components, axis=0), 0, 255).astype(np.uint8)
    hillshade_path = PROCESSED_DIR / "ihorombe_hillshade.tif"
    ref_ds = gdal.Open(str(dem_utm_path))
    driver = gdal.GetDriverByName("GTiff")
    out_hs = driver.Create(
        str(hillshade_path),
        ref_ds.RasterXSize,
        ref_ds.RasterYSize,
        1,
        gdal.GDT_Byte,
        options=["COMPRESS=LZW", "TILED=YES"],
    )
    out_hs.SetGeoTransform(ref_ds.GetGeoTransform())
    out_hs.SetProjection(ref_ds.GetProjection())
    out_hs.GetRasterBand(1).WriteArray(hs_blend)
    out_hs = None
    ref_ds = None

    # Pente en degrés
    slope_path = PROCESSED_DIR / "ihorombe_slope.tif"
    print("[SIG] Calcul des pentes (degrés)...")
    gdal.DEMProcessing(
        str(slope_path),
        str(dem_utm_path),
        "slope",
        format="GTiff",
        computeEdges=True,
        creationOptions=["COMPRESS=LZW", "TILED=YES"],
    )

    return dem_utm_path, dem_strict_path, hillshade_path, slope_path


def generate_contours(dem_utm_path: Path, gpkg_path: Path) -> None:
    """Génère les courbes de niveau (100 m mineures, 500 m maîtresses) dans le GeoPackage."""
    print(f"[SIG] Génération des courbes de niveau ({int(CONTOUR_INTERVAL_M)} m)...")
    mem_drv = ogr.GetDriverByName("Memory")
    mem_ds = mem_drv.CreateDataSource("contours_mem")
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(32738)

    layer = mem_ds.CreateLayer("contours", srs, ogr.wkbLineString)
    layer.CreateField(ogr.FieldDefn("id", ogr.OFTInteger))
    layer.CreateField(ogr.FieldDefn("elev_m", ogr.OFTReal))
    layer.CreateField(ogr.FieldDefn("is_major", ogr.OFTInteger))

    dem_ds = gdal.Open(str(dem_utm_path))
    band = dem_ds.GetRasterBand(1)
    gdal.ContourGenerate(
        band,
        CONTOUR_INTERVAL_M,
        0.0,
        [],
        1,
        -9999.0,
        layer,
        0,
        1,
    )
    dem_ds = None

    # Marquer les courbes maîtresses (multiples de 500 m)
    layer.ResetReading()
    for feat in layer:
        elev = feat.GetField("elev_m")
        is_major = 1 if elev is not None and abs(elev % CONTOUR_MAJOR_M) < 1e-3 else 0
        feat.SetField("is_major", is_major)
        layer.SetFeature(feat)

    # Copier dans le GeoPackage
    gpkg_ds = ogr.Open(str(gpkg_path), 1)
    if gpkg_ds.GetLayerByName("contours") is not None:
        gpkg_ds.DeleteLayer("contours")
    gpkg_ds.CopyLayer(layer, "contours")
    gpkg_ds = None
    mem_ds = None


def clip_osm_layers(gpkg_path: Path, map_bounds: tuple[float, float, float, float]) -> None:
    """Découpe et reprojette les couches OpenStreetMap (GeoJSON Overpass) dans le GeoPackage."""
    osm_dir = RAW_DIR / "osm"
    minx, miny, maxx, maxy = map_bounds

    osm_files = [
        ("roads.geojson", "roads"),
        ("waterways.geojson", "waterways"),
        ("water_bodies.geojson", "water_bodies"),
        ("places.geojson", "places"),
        ("peaks.geojson", "peaks"),
        ("protected_areas.geojson", "protected_areas"),
    ]

    for fname, layer_name in osm_files:
        src_path = osm_dir / fname
        if not src_path.exists():
            print(f"[WARN] Fichier OSM manquant : {fname}")
            continue
        data = json.loads(src_path.read_text(encoding="utf-8"))
        if not data.get("features"):
            print(f"[INFO] Couche OSM vide ignorée : {layer_name}")
            continue
        print(f"[SIG] Découpage & reprojection OSM -> {layer_name}...")
        gdal.VectorTranslate(
            str(gpkg_path),
            str(src_path),
            format="GPKG",
            layerName=layer_name,
            srcSRS=CRS_WGS84,
            dstSRS=CRS_UTM_38S,
            spatFilter=map_bounds,
            spatSRS=CRS_UTM_38S,
            clipDst=map_bounds,
            accessMode="append",
        )


def compute_elevation_stats(gpkg_path: Path, dem_strict_path: Path) -> dict:
    """Calcule les statistiques altimétriques globales et par district."""
    ds = gdal.Open(str(dem_strict_path))
    arr = ds.GetRasterBand(1).ReadAsArray().astype(np.float64)
    nodata = ds.GetRasterBand(1).GetNoDataValue()
    ds = None

    valid = arr[arr != nodata]
    if valid.size == 0:
        raise RuntimeError("Aucun pixel valide dans le MNT découpé pour Ihorombe.")

    # Surface de la région et des districts
    gpkg_ds = ogr.Open(str(gpkg_path))
    reg_layer = gpkg_ds.GetLayerByName("ihorombe_region")
    reg_feat = reg_layer.GetNextFeature()
    region_area_km2 = reg_feat.GetGeometryRef().GetArea() / 1_000_000.0

    districts_stats = []
    dist_layer = gpkg_ds.GetLayerByName("ihorombe_districts")
    for feat in dist_layer:
        name = feat.GetField("NAME_3")
        geom = feat.GetGeometryRef()
        area_km2 = geom.GetArea() / 1_000_000.0

        # Découpage mémoire pour statistiques par district
        tmp_gpkg = PROCESSED_DIR / "_tmp_dist.gpkg"
        if tmp_gpkg.exists():
            tmp_gpkg.unlink()
        gdal.VectorTranslate(
            str(tmp_gpkg),
            str(gpkg_path),
            layers=["ihorombe_districts"],
            where=f"NAME_3 = '{name.replace(chr(39), chr(39)*2)}'",
            format="GPKG",
        )
        mem_dem = gdal.Warp(
            "",
            str(dem_strict_path),
            format="MEM",
            cutlineDSName=str(tmp_gpkg),
            cropToCutline=True,
            dstNodata=-9999.0,
        )
        d_arr = mem_dem.GetRasterBand(1).ReadAsArray().astype(np.float64)
        d_valid = d_arr[d_arr != -9999.0]
        mem_dem = None
        if tmp_gpkg.exists():
            tmp_gpkg.unlink()

        districts_stats.append(
            {
                "name": name,
                "area_km2": round(float(area_km2), 1),
                "min_elev_m": int(round(float(np.min(d_valid)))) if d_valid.size else None,
                "max_elev_m": int(round(float(np.max(d_valid)))) if d_valid.size else None,
                "mean_elev_m": int(round(float(np.mean(d_valid)))) if d_valid.size else None,
            }
        )
    gpkg_ds = None

    stats = {
        "region": TARGET_REGION_NAME,
        "country": "Madagascar",
        "crs": CRS_UTM_38S,
        "dem_source": "Copernicus DEM GLO-90 (ESA)",
        "area_km2": round(float(region_area_km2), 1),
        "min_elev_m": int(round(float(np.min(valid)))),
        "max_elev_m": int(round(float(np.max(valid)))),
        "mean_elev_m": int(round(float(np.mean(valid)))),
        "median_elev_m": int(round(float(np.median(valid)))),
        "std_elev_m": round(float(np.std(valid)), 1),
        "districts": sorted(districts_stats, key=lambda d: d["name"]),
    }

    stats_path = PROCESSED_DIR / "stats.json"
    stats_path.write_text(json.dumps(stats, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[OK] Statistiques Ihorombe : {stats}")
    return stats


def write_sld_styles() -> None:
    """Génère des fichiers de style OGC SLD pour réutilisation directe dans QGIS/GeoServer."""
    sld_ns = "http://www.opengis.net/sld"
    se_ns = "http://www.opengis.net/se"

    styles = {
        "ihorombe_region.sld": f"""<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor xmlns="{sld_ns}" xmlns:se="{se_ns}" version="1.1.0">
  <NamedLayer>
    <se:Name>ihorombe_region</se:Name>
    <UserStyle>
      <se:FeatureTypeStyle>
        <se:Rule>
          <se:Name>Limite Regionale Ihorombe</se:Name>
          <se:PolygonSymbolizer>
            <se:Stroke>
              <se:SvgParameter name="stroke">#27272A</se:SvgParameter>
              <se:SvgParameter name="stroke-width">2.2</se:SvgParameter>
            </se:Stroke>
          </se:PolygonSymbolizer>
        </se:Rule>
      </se:FeatureTypeStyle>
    </UserStyle>
  </NamedLayer>
</StyledLayerDescriptor>
""",
        "ihorombe_districts.sld": f"""<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor xmlns="{sld_ns}" xmlns:se="{se_ns}" version="1.1.0">
  <NamedLayer>
    <se:Name>ihorombe_districts</se:Name>
    <UserStyle>
      <se:FeatureTypeStyle>
        <se:Rule>
          <se:Name>Limites des Districts</se:Name>
          <se:PolygonSymbolizer>
            <se:Stroke>
              <se:SvgParameter name="stroke">#3F3F46</se:SvgParameter>
              <se:SvgParameter name="stroke-width">1.1</se:SvgParameter>
              <se:SvgParameter name="stroke-dasharray">6 3</se:SvgParameter>
            </se:Stroke>
          </se:PolygonSymbolizer>
        </se:Rule>
      </se:FeatureTypeStyle>
    </UserStyle>
  </NamedLayer>
</StyledLayerDescriptor>
""",
        "contours.sld": f"""<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor xmlns="{sld_ns}" xmlns:se="{se_ns}" version="1.1.0">
  <NamedLayer>
    <se:Name>contours</se:Name>
    <UserStyle>
      <se:FeatureTypeStyle>
        <se:Rule>
          <se:Name>Courbes de niveau 100 m</se:Name>
          <se:LineSymbolizer>
            <se:Stroke>
              <se:SvgParameter name="stroke">#6B4F35</se:SvgParameter>
              <se:SvgParameter name="stroke-width">0.45</se:SvgParameter>
              <se:SvgParameter name="stroke-opacity">0.45</se:SvgParameter>
            </se:Stroke>
          </se:LineSymbolizer>
        </se:Rule>
      </se:FeatureTypeStyle>
    </UserStyle>
  </NamedLayer>
</StyledLayerDescriptor>
""",
        "waterways.sld": f"""<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor xmlns="{sld_ns}" xmlns:se="{se_ns}" version="1.1.0">
  <NamedLayer>
    <se:Name>waterways</se:Name>
    <UserStyle>
      <se:FeatureTypeStyle>
        <se:Rule>
          <se:Name>Cours d'eau</se:Name>
          <se:LineSymbolizer>
            <se:Stroke>
              <se:SvgParameter name="stroke">#1D6FA5</se:SvgParameter>
              <se:SvgParameter name="stroke-width">1.1</se:SvgParameter>
            </se:Stroke>
          </se:LineSymbolizer>
        </se:Rule>
      </se:FeatureTypeStyle>
    </UserStyle>
  </NamedLayer>
</StyledLayerDescriptor>
""",
        "roads.sld": f"""<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor xmlns="{sld_ns}" xmlns:se="{se_ns}" version="1.1.0">
  <NamedLayer>
    <se:Name>roads</se:Name>
    <UserStyle>
      <se:FeatureTypeStyle>
        <se:Rule>
          <se:Name>Routes principales</se:Name>
          <se:LineSymbolizer>
            <se:Stroke>
              <se:SvgParameter name="stroke">#B91C1C</se:SvgParameter>
              <se:SvgParameter name="stroke-width">1.6</se:SvgParameter>
            </se:Stroke>
          </se:LineSymbolizer>
        </se:Rule>
      </se:FeatureTypeStyle>
    </UserStyle>
  </NamedLayer>
</StyledLayerDescriptor>
""",
    }

    for filename, content in styles.items():
        (STYLES_DIR / filename).write_text(content, encoding="utf-8")


def _add_utm38s_spatialref(parent: etree._Element) -> None:
    """Insère un bloc spatialrefsys complet pour EPSG:32738 (WGS 84 / UTM zone 38S)."""
    sref = etree.SubElement(parent, "spatialrefsys", nativeFormat="Wkt")
    etree.SubElement(sref, "wkt").text = (
        'PROJCRS["WGS 84 / UTM zone 38S",BASEGEOGCRS["WGS 84",'
        'DATUM["World Geodetic System 1984",ELLIPSOID["WGS 84",6378137,298.257223563,LENGTHUNIT["metre",1]]],'
        'PRIMEM["Greenwich",0,ANGLEUNIT["degree",0.0174532925199433]],ID["EPSG",4326]],'
        'CONVERSION["UTM zone 38S",METHOD["Transverse Mercator",ID["EPSG",9807]],'
        'PARAMETER["Latitude of natural origin",0,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8801]],'
        'PARAMETER["Longitude of natural origin",45,ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8802]],'
        'PARAMETER["Scale factor at natural origin",0.9996,SCALEUNIT["unity",1],ID["EPSG",8805]],'
        'PARAMETER["False easting",500000,LENGTHUNIT["metre",1],ID["EPSG",8806]],'
        'PARAMETER["False northing",10000000,LENGTHUNIT["metre",1],ID["EPSG",8807]]],'
        'CS[Cartesian,2],AXIS["(E)",east,ORDER[1],LENGTHUNIT["metre",1]],'
        'AXIS["(N)",north,ORDER[2],LENGTHUNIT["metre",1]],ID["EPSG",32738]]'
    )
    etree.SubElement(sref, "proj4").text = "+proj=utm +zone=38 +south +datum=WGS84 +units=m +no_defs"
    etree.SubElement(sref, "srsid").text = "3188"
    etree.SubElement(sref, "srid").text = "32738"
    etree.SubElement(sref, "authid").text = CRS_UTM_38S
    etree.SubElement(sref, "description").text = "WGS 84 / UTM zone 38S"
    etree.SubElement(sref, "projectionacronym").text = "utm"
    etree.SubElement(sref, "ellipsoidacronym").text = "EPSG:7030"
    etree.SubElement(sref, "geographicflag").text = "false"


def _add_vector_renderer(ml: etree._Element, geom: str, style_spec: dict) -> None:
    """Ajoute un renderer-v2 simple pour que QGIS affiche directement les couleurs."""
    rv2 = etree.SubElement(ml, "renderer-v2", type="singleSymbol", symbollevels="0", enableorderby="0")
    syms = etree.SubElement(rv2, "symbols")
    sym_type = {"Point": "marker", "Line": "line", "Polygon": "fill"}[geom]
    sym = etree.SubElement(syms, "symbol", name="0", type=sym_type, alpha="1", clip_to_extent="1")

    if geom == "Polygon":
        lay = etree.SubElement(sym, "layer", **{"class": "SimpleFill", "enabled": "1", "locked": "0"})
        opt = etree.SubElement(lay, "Option", type="Map")
        etree.SubElement(opt, "Option", name="style", type="QString", value="no")
        etree.SubElement(opt, "Option", name="outline_color", type="QString", value=style_spec["color"])
        etree.SubElement(opt, "Option", name="outline_width", type="QString", value=style_spec["width"])
        etree.SubElement(opt, "Option", name="outline_style", type="QString", value=style_spec.get("line_style", "solid"))
    elif geom == "Line":
        lay = etree.SubElement(sym, "layer", **{"class": "SimpleLine", "enabled": "1", "locked": "0"})
        opt = etree.SubElement(lay, "Option", type="Map")
        etree.SubElement(opt, "Option", name="line_color", type="QString", value=style_spec["color"])
        etree.SubElement(opt, "Option", name="line_width", type="QString", value=style_spec["width"])
    elif geom == "Point":
        lay = etree.SubElement(sym, "layer", **{"class": "SimpleMarker", "enabled": "1", "locked": "0"})
        opt = etree.SubElement(lay, "Option", type="Map")
        etree.SubElement(opt, "Option", name="name", type="QString", value=style_spec.get("shape", "circle"))
        etree.SubElement(opt, "Option", name="color", type="QString", value=style_spec["color"])
        etree.SubElement(opt, "Option", name="outline_color", type="QString", value="255,255,255,255")
        etree.SubElement(opt, "Option", name="size", type="QString", value=style_spec["size"])


def write_qgis_compatible_project(
    gpkg_path: Path,
    dem_utm_path: Path,
    hillshade_path: Path,
    map_bounds: tuple[float, float, float, float],
    hypso_tif_path: Path | None = None,
    gpkg_3d_path: Path | None = None,
) -> None:
    """Génère un fichier projet .qgs XML complet (avec layer-tree-group, projectCrs et styles)."""
    minx, miny, maxx, maxy = map_bounds
    qgis_el = etree.Element("qgis", projectname="Relief_Ihorombe_Madagascar", version="3.34.0")
    etree.SubElement(qgis_el, "homePath", path="")
    etree.SubElement(qgis_el, "title").text = "Cartographie du Relief - Région d'Ihorombe (Madagascar)"

    proj_crs = etree.SubElement(qgis_el, "projectCrs")
    _add_utm38s_spatialref(proj_crs)

    canvas = etree.SubElement(qgis_el, "mapcanvas", name="theMapCanvas")
    etree.SubElement(canvas, "units").text = "meters"
    extent = etree.SubElement(canvas, "extent")
    etree.SubElement(extent, "xmin").text = f"{minx:.2f}"
    etree.SubElement(extent, "ymin").text = f"{miny:.2f}"
    etree.SubElement(extent, "xmax").text = f"{maxx:.2f}"
    etree.SubElement(extent, "ymax").text = f"{maxy:.2f}"
    dest_crs = etree.SubElement(canvas, "destinationsrs")
    _add_utm38s_spatialref(dest_crs)

    tree_group = etree.SubElement(qgis_el, "layer-tree-group")
    custom_order = etree.SubElement(tree_group, "custom-order", enabled="0")
    proj_layers = etree.SubElement(qgis_el, "projectlayers")

    def add_layer(
        lid: str,
        name: str,
        ltype: str,
        provider: str,
        source: str,
        geom: str | None = None,
        checked: bool = True,
        style_spec: dict | None = None,
    ) -> None:
        # 1. Entrée dans le panneau Couches (layer-tree-group)
        etree.SubElement(
            tree_group,
            "layer-tree-layer",
            id=lid,
            name=name,
            source=source,
            providerKey=provider,
            checked="Qt::Checked" if checked else "Qt::Unchecked",
            expanded="1",
        )
        etree.SubElement(custom_order, "item").text = lid

        # 2. Définition dans projectlayers
        attrs = {"id": lid, "type": ltype}
        if geom:
            attrs["geometry"] = geom
        ml = etree.SubElement(proj_layers, "maplayer", **attrs)
        etree.SubElement(ml, "id").text = lid
        etree.SubElement(ml, "layername").text = name
        etree.SubElement(ml, "datasource").text = source
        etree.SubElement(ml, "provider").text = provider
        srs_el = etree.SubElement(ml, "srs")
        _add_utm38s_spatialref(srs_el)
        if ltype == "vector" and geom and style_spec:
            _add_vector_renderer(ml, geom, style_spec)

    use_3d = gpkg_3d_path is not None and gpkg_3d_path.exists()
    vec_file = gpkg_3d_path.name if use_3d else gpkg_path.name
    sfx = "_3d" if use_3d else ""

    add_layer(
        "places_1",
        "Localités (3D)" if use_3d else "Localités",
        "vector",
        "ogr",
        f"./{vec_file}|layername=places{sfx}",
        "Point",
        checked=True,
        style_spec={"color": "24,24,27,255", "size": "2.4"},
    )
    add_layer(
        "peaks_1",
        "Sommets (3D)" if use_3d else "Sommets",
        "vector",
        "ogr",
        f"./{vec_file}|layername=peaks{sfx}",
        "Point",
        checked=False,
        style_spec={"color": "124,45,18,255", "size": "2.2", "shape": "triangle"},
    )
    add_layer(
        "roads_1",
        "Réseau routier (3D)" if use_3d else "Réseau routier",
        "vector",
        "ogr",
        f"./{vec_file}|layername=roads{sfx}",
        "Line",
        checked=True,
        style_spec={"color": "185,28,28,255", "width": "0.55"},
    )
    add_layer(
        "waterways_1",
        "Hydrographie (3D)" if use_3d else "Hydrographie",
        "vector",
        "ogr",
        f"./{vec_file}|layername=waterways{sfx}",
        "Line",
        checked=True,
        style_spec={"color": "27,108,168,255", "width": "0.45"},
    )
    add_layer(
        "contours_1",
        "Courbes de niveau 100 m (3D)" if use_3d else "Courbes de niveau (100 m)",
        "vector",
        "ogr",
        f"./{vec_file}|layername=contours{sfx}",
        "Line",
        checked=False,
        style_spec={"color": "107,79,53,160", "width": "0.22"},
    )
    add_layer(
        "districts_1",
        "Districts d'Ihorombe",
        "vector",
        "ogr",
        f"./{vec_file}|layername=ihorombe_districts{sfx}",
        "Polygon",
        checked=True,
        style_spec={"color": "63,63,70,255", "width": "0.45", "line_style": "dash"},
    )
    add_layer(
        "region_1",
        "Région d'Ihorombe",
        "vector",
        "ogr",
        f"./{vec_file}|layername=ihorombe_region{sfx}",
        "Polygon",
        checked=True,
        style_spec={"color": "24,24,27,255", "width": "0.9"},
    )
    if hypso_tif_path is not None and hypso_tif_path.exists():
        add_layer(
            "hypso_1",
            "Relief hypsométrique Ihorombe",
            "raster",
            "gdal",
            f"./{hypso_tif_path.name}",
            checked=True,
        )
    add_layer(
        "hillshade_1",
        "Ombrage du relief",
        "raster",
        "gdal",
        f"./{hillshade_path.name}",
        checked=(hypso_tif_path is None),
    )
    add_layer(
        "dem_1",
        "MNT Copernicus 90 m (Terrain 3D)",
        "raster",
        "gdal",
        f"./{dem_utm_path.name}",
        checked=True,
    )

    qgs_path = PROCESSED_DIR / "ihorombe_relief.qgs"
    tree = etree.ElementTree(qgis_el)
    tree.write(
        str(qgs_path),
        pretty_print=True,
        xml_declaration=True,
        encoding="UTF-8",
        doctype="<!DOCTYPE qgis PUBLIC 'http://mrcc.com/qgis.dtd' 'SYSTEM'>",
    )
    print(f"[OK] Projet compatible QGIS généré : {qgs_path}")


def main() -> None:
    ensure_directories()
    gpkg_path = PROCESSED_DIR / "ihorombe_relief.gpkg"

    import_gadm_layers(gpkg_path)
    minx, miny, maxx, maxy = get_layer_extent_utm(gpkg_path, "ihorombe_region")
    map_bounds = (
        minx - MAP_BUFFER_M,
        miny - MAP_BUFFER_M,
        maxx + MAP_BUFFER_M,
        maxy + MAP_BUFFER_M,
    )

    dem_utm_path, dem_strict_path, hillshade_path, _ = build_dem_and_derivatives(
        gpkg_path, map_bounds
    )
    generate_contours(dem_utm_path, gpkg_path)
    clip_osm_layers(gpkg_path, map_bounds)
    compute_elevation_stats(gpkg_path, dem_strict_path)
    write_sld_styles()
    write_qgis_compatible_project(gpkg_path, dem_utm_path, hillshade_path, map_bounds)


if __name__ == "__main__":
    main()
