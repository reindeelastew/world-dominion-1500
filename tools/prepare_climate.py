#!/usr/bin/env python3
"""Prepare a compact 0.1-degree CHELSA climate archive for WORLD DOMINION.

The two source rasters are CHELSA v2.1 BIO1 (annual mean temperature,
0.1 degree C units) and BIO12 (annual precipitation, mm/year), averaged
to the same 3600 x 1700 grid used by the game's GBLU terrain layer.
"""
import json
import os
import zipfile

import numpy as np
import rasterio
from PIL import Image
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject

BASE = "https://os.zhdk.cloud.switch.ch/chelsav2/GLOBAL/climatologies/1981-2010/bio"
SOURCES = {
    "temperature": f"{BASE}/CHELSA_bio1_1981-2010_V.2.1.tif",
    "precipitation": f"{BASE}/CHELSA_bio12_1981-2010_V.2.1.tif",
}
WIDTH, HEIGHT = 3600, 1700
DST_TRANSFORM = from_origin(-180, 85, 0.1, 0.1)
NODATA = -9999.0


def resample_raster(url, label):
    print(f"Opening CHELSA {label} raster (GDAL multirange disabled)...")
    # The source is a COG, so GDAL can request only the overview blocks needed
    # for the 0.1-degree output rather than downloading the full-resolution raster.
    # Match the minimal GDAL configuration verified in Colab.
    # Avoid extra directory-listing / extension filters that can trigger
    # incompatible HTTP requests against the CHELSA object-storage endpoint.
    with rasterio.Env(GDAL_HTTP_MULTIRANGE="NO"):
        with rasterio.open("/vsicurl/" + url) as src:
            print("Source:", src.width, "x", src.height, "| CRS:", src.crs, "| nodata:", src.nodata)
            output = np.full((HEIGHT, WIDTH), NODATA, dtype=np.float32)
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
    print(f"Finished {label}: {valid.sum():,} valid cells")
    return output, valid


def encode_png(values, valid, kind, path):
    # Store a 16-bit integer in the PNG's red/green channels. Blue is unused;
    # alpha remains fully opaque so browser canvas premultiplication cannot
    # corrupt the encoded values.
    raw = np.rint(values).astype(np.int32)
    if kind == "temperature":
        # CHELSA BIO1 raw values are 0.1 K. Convert to 0.1 C:
        # Celsius = raw * 0.1 - 273.15, then shift by 10000.
        deci_celsius = np.rint(values * 0.1 * 10 - 273.15 * 10).astype(np.int32)
        encoded = np.clip(deci_celsius + 10000, 1, 65535).astype(np.uint16)
    else:
        # CHELSA BIO12 raw values use scale 0.1, so convert to mm/year.
        # Add 1 because zero is reserved for nodata in the browser importer.
        millimeters = np.rint(values * 0.1).astype(np.int32)
        encoded = np.clip(millimeters + 1, 1, 65535).astype(np.uint16)
    encoded[~valid] = 0
    rgb = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
    rgb[:, :, 0] = (encoded >> 8).astype(np.uint8)
    rgb[:, :, 1] = (encoded & 255).astype(np.uint8)
    Image.fromarray(rgb, mode="RGB").save(path, format="PNG", optimize=True)
    print("Saved", path, f"({os.path.getsize(path) / 1024 / 1024:.1f} MiB)")


def main():
    temp, temp_valid = resample_raster(SOURCES["temperature"], "BIO1 / annual mean temperature")
    precip, precip_valid = resample_raster(SOURCES["precipitation"], "BIO12 / annual precipitation")

    encode_png(temp, temp_valid, "temperature", "climate_temperature.png")
    encode_png(precip, precip_valid, "precipitation", "climate_precipitation.png")

    metadata = {
        "source": "CHELSA v2.1",
        "reference_period": "1981-2010",
        "license": "CC0 1.0",
        "width": WIDTH,
        "height": HEIGHT,
        "resolution_degrees": 0.1,
        "bounds": [-180, -85, 180, 85],
        "temperature_variable": "BIO1 annual mean temperature, 0.1 degree C units",
        "temperature_encoding": "decicelsius_plus_10000",
        "precipitation_variable": "BIO12 annual precipitation, mm/year",
        "precipitation_encoding": "millimeters_plus_1",
        "resampling": "area average",
        "note": "CHELSA BIO1 raw scale=0.1, offset=-273.15; BIO12 raw scale=0.1, offset=0. Modern climate baseline, not a reconstruction of climate in AD 1500. Simplified climate zones in the game are not official Koppen-Geiger classes."
    }
    with open("climate_metadata.json", "w", encoding="utf-8") as f:
        json.dump(metadata, f, ensure_ascii=False, indent=2)

    with zipfile.ZipFile("climate_data.zip", "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        archive.write("climate_temperature.png")
        archive.write("climate_precipitation.png")
        archive.write("climate_metadata.json")
    print("\nComplete: climate_data.zip", f"({os.path.getsize('climate_data.zip') / 1024 / 1024:.1f} MiB)")
    print("Upload this ZIP with the ☀ climate button in WORLD DOMINION.")


if __name__ == "__main__":
    main()
