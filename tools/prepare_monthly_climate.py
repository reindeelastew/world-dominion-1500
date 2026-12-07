#!/usr/bin/env python3
"""Build monthly CHELSA v2.1 climate rasters for WORLD DOMINION.

Downloads 12 monthly mean near-surface temperatures (tas) and 12 monthly
precipitation totals (pr), resamples them to the existing 0.1-degree game
grid (3600 x 1700), and writes 16-bit values into RGB PNG channels.

Requirements: rasterio, numpy, Pillow
"""
import json
import os
import zipfile

import numpy as np
import rasterio
from PIL import Image
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject

BASE = "https://os.unil.cloud.switch.ch/chelsa02/chelsa/global/climatologies"
PERIOD = "1981-2010"
WIDTH, HEIGHT = 3600, 1700
DST_TRANSFORM = from_origin(-180, 85, 0.1, 0.1)
NODATA = -9999.0
OUTPUT_ZIP = "climate_monthly_data.zip"


def source_url(variable, month):
    filename = f"CHELSA_{variable}_{month:02d}_{PERIOD}_V.2.1.tif"
    return f"{BASE}/{variable}/{PERIOD}/{filename}"


def read_resampled(url, label):
    print(f"Processing {label}: {url}")
    with rasterio.Env(GDAL_HTTP_MULTIRANGE="NO"):
        with rasterio.open("/vsicurl/" + url) as src:
            scale = src.scales[0] if src.scales else 1.0
            offset = src.offsets[0] if src.offsets else 0.0
            src_nodata = src.nodata
            print(
                f"  source={src.width}x{src.height}, crs={src.crs}, "
                f"scale={scale}, offset={offset}, nodata={src_nodata}"
            )
            output = np.full((HEIGHT, WIDTH), NODATA, dtype=np.float32)
            reproject(
                source=rasterio.band(src, 1),
                destination=output,
                src_transform=src.transform,
                src_crs=src.crs,
                src_nodata=src_nodata,
                dst_transform=DST_TRANSFORM,
                dst_crs="EPSG:4326",
                dst_nodata=NODATA,
                resampling=Resampling.average,
                num_threads=2,
                init_dest_nodata=True,
            )
    valid = np.isfinite(output) & (output != NODATA)
    # Apply GeoTIFF scale/offset after spatial resampling.
    output[valid] = output[valid] * scale + offset
    print(f"  valid game cells: {int(valid.sum()):,}")
    return output, valid


def encode_png(values, valid, kind, path):
    if kind == "temperature":
        # CHELSA tas is stored in Kelvin; encode tenths of a degree Celsius.
        encoded_values = np.rint((values - 273.15) * 10).astype(np.int32) + 10000
    elif kind == "precipitation":
        # 1 kg m-2 month-1 is equivalent to 1 mm/month.
        encoded_values = np.rint(values).astype(np.int32) + 1
    else:
        raise ValueError(kind)

    encoded = np.clip(encoded_values, 1, 65535).astype(np.uint16)
    encoded[~valid] = 0
    rgb = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
    rgb[:, :, 0] = (encoded >> 8).astype(np.uint8)
    rgb[:, :, 1] = (encoded & 255).astype(np.uint8)
    Image.fromarray(rgb, mode="RGB").save(path, format="PNG", optimize=True)
    print(f"  saved {path}: {os.path.getsize(path) / 1024 / 1024:.1f} MiB")


def main():
    metadata = {
        "source": "CHELSA v2.1 climatologies",
        "reference_period": PERIOD,
        "license": "CC0 1.0",
        "width": WIDTH,
        "height": HEIGHT,
        "resolution_degrees": 0.1,
        "bounds": [-180, -85, 180, 85],
        "months": list(range(1, 13)),
        "temperature": {
            "variable": "tas",
            "meaning": "monthly mean near-surface air temperature",
            "unit": "degree_Celsius",
            "encoding": "round((Kelvin - 273.15) * 10) + 10000",
            "files": [f"climate_temp_{m:02d}.png" for m in range(1, 13)],
        },
        "precipitation": {
            "variable": "pr",
            "meaning": "monthly precipitation accumulation",
            "unit": "mm/month",
            "encoding": "round(mm_per_month) + 1",
            "files": [f"climate_precip_{m:02d}.png" for m in range(1, 13)],
        },
        "png_encoding": "16-bit unsigned integer stored in red/green channels; 0 is nodata",
        "resampling": "area average to the existing 0.1-degree game grid",
        "note": "Modern 1981-2010 climatological monthly means, not a reconstruction of climate in AD 1500. Temperature source values are converted from Kelvin to Celsius using GeoTIFF scale/offset metadata.",
        "citation": "Karger, D. N., Brun, P., Zilker, F. (2025). CHELSA-monthly climate data at high resolution. EnviDat. doi:10.16904/envidat.686",
    }

    with zipfile.ZipFile(OUTPUT_ZIP, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for month in range(1, 13):
            for variable, kind, prefix in (
                ("tas", "temperature", "climate_temp"),
                ("pr", "precipitation", "climate_precip"),
            ):
                url = source_url(variable, month)
                label = f"{variable} month {month:02d}"
                values, valid = read_resampled(url, label)
                filename = f"{prefix}_{month:02d}.png"
                encode_png(values, valid, kind, filename)
                archive.write(filename)
                os.remove(filename)

        with open("climate_monthly_metadata.json", "w", encoding="utf-8") as f:
            json.dump(metadata, f, ensure_ascii=False, indent=2)
        archive.write("climate_monthly_metadata.json")

    print(f"\nComplete: {OUTPUT_ZIP} ({os.path.getsize(OUTPUT_ZIP) / 1024 / 1024:.1f} MiB)")
    print("The ZIP contains 12 monthly temperature PNGs, 12 monthly precipitation PNGs, and metadata.")


if __name__ == "__main__":
    main()
