import json

import geopandas as gpd
import pandas as pd

try:
    import polars as pl
    POLARS_DF_TYPE = pl.DataFrame
except ImportError:
    POLARS_DF_TYPE = ()

try:
    import plotly.graph_objects as go
    PLOTLY_FIG_TYPE = go.Figure
except ImportError:
    PLOTLY_FIG_TYPE = ()


def map_content_to_frontend(content):
    print(f"MAP_TO_CONTENT: {type(content)}")
    if isinstance(content, gpd.GeoDataFrame):
        # Convert to WGS84 just in case, typical for Leaflet
        if content.crs is None:
            content = content.set_crs("EPSG:28992")
        if content.crs.to_string() != "EPSG:4326":
            content = content.to_crs("EPSG:4326")

        # Convert datetime columns to strings before serialization
        for col in content.select_dtypes(
            include=[
                'datetime64',
                'datetimetz']).columns:
            content[col] = content[col].astype(str)

        # Handle NaNs (replace with None so it serializes to json null instead
        # of string "")
        content = content.where(pd.notnull(content), None)

        # also handle "NaT" string from datetime conversion
        content = content.replace("NaT", None)

        geojson_data = json.loads(content.to_json(drop_id=True))
        return {
            "type": "geojson_map",
            "content": {
                "features": geojson_data.get(
                    "features",
                    [])}}

    elif isinstance(content, pd.DataFrame):
        html_table = content.to_html(classes="dataframe-table", index=False)
        return {"type": "dataframe", "content": html_table}

    elif isinstance(content, POLARS_DF_TYPE):
        # Convert Polars to Pandas to reuse to_html
        html_table = content.to_pandas().to_html(
            classes="dataframe-table", index=False)
        return {"type": "dataframe", "content": html_table}

    elif isinstance(content, PLOTLY_FIG_TYPE):
        return {"type": "plotly", "content": content.to_json()}

    elif isinstance(content, dict):
        if content.get("type") in [
            "geojson_map",
            "dataframe",
            "picture",
            "html",
            "plotly",
            "dict",
                "download"]:
            return content
        return {"type": content.get("type"), "content": content}
    elif isinstance(content, str):
        return {"answer": content}
    else:
        return {
            "type": "error",
            "content": f"Error: unknown datatype {
                type(content)}."}
