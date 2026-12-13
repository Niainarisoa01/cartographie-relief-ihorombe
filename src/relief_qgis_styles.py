"""Styles OGC SLD et projet XML compatible QGIS pour le relief d'Ihorombe (extrait de 02_process_relief)."""

from __future__ import annotations

from pathlib import Path

from lxml import etree

from config import CRS_UTM_38S, PROCESSED_DIR, STYLES_DIR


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
