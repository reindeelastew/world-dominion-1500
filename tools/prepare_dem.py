#!/usr/bin/env python3
"""Prepare NOAA ETOPO 2022 global relief data for WORLD DOMINION.

Downloads the global 60-arc-second ice-surface GeoTIFF and resamples it
to a 0.1-degree, 3600 x 1700 grid covering 85S..85N.
"""
import json
import os
import zipfile

import numpy as np
import rasterio
import requests
from PIL import Image
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject

SOURCE_URL = (
    "https://www.ngdc.noaa.gov/mgg/global/relief/ETOPO2022/data/"
    "60s/60s_surface_elev_gtif/ETOPO_2022_v1_60s_N90W180_surface.tif"
)
SOURCE_FILE = "ETOPO_2022_v1_60s_surface.tif"
WIDTH, HEIGHT = 3600, 1700
DST_TRANSFORM = from_origin(-180, 85, 0.1, 0.1)
NODATA = -9999.0
ENCODING_OFFSET = 12001


def download_source():
    if os.path.exists(SOURCE_FILE) and os.path.getsize(SOURCE_FILE) > 100_000_000:
        print(f"Using existing source file: {SOURCE_FILE} ({os.path.getsize(SOURCE_FILE)/1e6:.1f} MB)")
        return
    if os.path.exists(SOURCE_FILE):
        os.remove(SOURCE_FILE)
    print("Downloading NOAA ETOPO 2022 60-arc-second global GeoTIFF...")
    print("The source file is large (roughly 466 MB); keep this Colab session running.")
    response = requests.get(SOURCE_URL, stream=True, timeout=(30, 180))
    response.raise_for_status()
    total = int(response.headers.get("content-length", 0))
    downloaded = 0
    with open(SOURCE_FILE, "wb") as output:
        for chunk in response.iter_content(chunk_size=8 * 1024 * 1024):
            if not chunk:
                continue
            output.write(chunk)
            downloaded += len(chunk)
            if total:
                print(f"Downloaded {downloaded/1e6:.0f} / {total/1e6:.0f} MB")
            elif downloaded % (64 * 1024 * 1024) < len(chunk):
                print(f"Downloaded {downloaded/1e6:.0f} MB")
    if os.path.getsize(SOURCE_FILE) < 100_000_000:
        raise RuntimeError("Downloaded file is unexpectedly small; NOAA may be temporarily unavailable.")
    print(f"Download complete: {os.path.getsize(SOURCE_FILE)/1e6:.1f} MB")


def main():
    download_source()
    print("Opening ETOPO source raster...")
    with rasterio.open(SOURCE_FILE) as src:
        print("Source:", src.width, "x", src.height, "| CRS:", src.crs,
              "| bounds:", src.bounds, "| nodata:", src.nodata)
        output = np.full((HEIGHT, WIDTH), NODATA, dtype=np.float32)
        print("Resampling to 0.1-degree global grid (area average)...")
        reproject(
            source=rasterio.band(src, 1),
            destination=output,
            src_transform=src.transform,
            src_crs=src.crs,
            src_nodata=src.nodata,
            dst_transform=DST_TRANSFORM,
            dst_crs="EPSG:4326",
            dst_nodata=NODATA,
            resampling=Resampling.average,
            num_threads=2,
            init_dest_nodata=True,
        )

    valid = np.isfinite(output) & (output != NODATA)
    if not valid.any():
        raise RuntimeError("No valid elevation cells were produced.")
    print(f"Valid cells: {valid.sum():,} / {WIDTH*HEIGHT:,}")
    print(f"Elevation range: {output[valid].min():.0f} m to {output[valid].max():.0f} m")

    # Store signed elevations as unsigned 16-bit values across the PNG R/G channels.
    # Code 0 is reserved for nodata; elevation in metres = code - 12001.
    encoded = np.rint(output).astype(np.int32) + ENCODING_OFFSET
    if encoded[valid].min() < 1 or encoded[valid].max() > 65535:
        raise RuntimeError("Elevation values exceed the PNG encoding range.")
    encoded = np.clip(encoded, 1, 65535).astype(np.uint16)
    encoded[~valid] = 0

    rgb = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
    rgb[:, :, 0] = (encoded >> 8).astype(np.uint8)
    rgb[:, :, 1] = (encoded & 255).astype(np.uint8)
    Image.fromarray(rgb, mode="RGB").save("dem_elevation.png", format="PNG", optimize=True)
    print(f"Saved dem_elevation.png ({os.path.getsize('dem_elevation.png')/1024/1024:.1f} MiB)")

    metadata = {
        "format": "ETOPO2022-v1",
        "source": "NOAA NCEI ETOPO 2022, 60 arc-second ice-surface global relief",
        "doi": "10.25921/fd45-gt74",
        "license": "CC0 1.0",
        "vertical_units": "metres",
        "vertical_reference": "EGM2008 geoid",
        "width": WIDTH,
        "height": HEIGHT,
        "resolution_degrees": 0.1,
        "bounds": [-180, -85, 180, 85],
        "encoding": "meters_plus_12001",
        "resampling": "area average",
        "note": "ETOPO combines land elevation and ocean bathymetry. The 0.1-degree grid is a generalized global relief layer, not a high-resolution local terrain model."
    }
    with open("dem_metadata.json", "w", encoding="utf-8") as f:
        json.dump(metadata, f, ensure_ascii=False, indent=2)

    with zipfile.ZipFile("dem_data.zip", "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        archive.write("dem_elevation.png")
        archive.write("dem_metadata.json")
    print(f"\nComplete: dem_data.zip ({os.path.getsize('dem_data.zip')/1024/1024:.1f} MiB)")
    print("Upload dem_data.zip with the ⛰ elevation button in WORLD DOMINION.")


if __name__ == "__main__":
    main()
