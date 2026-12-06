#!/usr/bin/env python3
"""Convert extracted GBLU GeoTIFF tiles into a compact 0.025-degree global raster.

The conversion is resumable: a NumPy mosaic and JSON manifest are checkpointed
after every N successfully visited tiles. Re-running the command resumes from
the last checkpoint instead of starting over.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from rasterio.warp import transform_bounds, reproject

RESOLUTION = 0.025
WIDTH = 14400
HEIGHT = 6800
WEST = -180.0
NORTH = 85.0
TARGET_CRS = "EPSG:4326"
GBLU_SOURCE_NODATA = 255
OUTPUT_NODATA = 0


def destination_window(bounds):
    west, south, east, north = bounds
    west = max(-180.0, west)
    east = min(180.0, east)
    south = max(-85.0, south)
    north = min(85.0, north)
    if west >= east or south >= north:
        return None
    col0 = max(0, int(math.floor((west - WEST) / RESOLUTION)))
    col1 = min(WIDTH, int(math.ceil((east - WEST) / RESOLUTION)))
    row0 = max(0, int(math.floor((NORTH - north) / RESOLUTION)))
    row1 = min(HEIGHT, int(math.ceil((NORTH - south) / RESOLUTION)))
    if col0 >= col1 or row0 >= row1:
        return None
    transform = from_origin(
        WEST + col0 * RESOLUTION,
        NORTH - row0 * RESOLUTION,
        RESOLUTION,
        RESOLUTION,
    )
    return row0, row1, col0, col1, transform


def save_checkpoint(mosaic, manifest_path, mosaic_path, processed, failed):
    temp_mosaic = mosaic_path.with_suffix(".npy.tmp")
    with temp_mosaic.open("wb") as f:
        np.save(f, mosaic, allow_pickle=False)
    temp_mosaic.replace(mosaic_path)

    payload = {
        "processed": sorted(processed),
        "failed": failed,
        "width": WIDTH,
        "height": HEIGHT,
        "resolution_degrees": RESOLUTION,
    }
    temp_manifest = manifest_path.with_suffix(".json.tmp")
    temp_manifest.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temp_manifest.replace(manifest_path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_dir", type=Path, help="Folder containing extracted .tif/.tiff tiles")
    parser.add_argument("--output-dir", type=Path, default=Path("gblu_output"))
    parser.add_argument("--max-tiles", type=int, default=0, help="Optional small test; 0 processes all tiles")
    parser.add_argument("--checkpoint-every", type=int, default=10, help="Save resumable progress every N tiles")
    parser.add_argument("--fresh", action="store_true", help="Discard the previous checkpoint and start over")
    args = parser.parse_args()

    files = sorted([*args.input_dir.rglob("*.tif"), *args.input_dir.rglob("*.tiff")])
    if not files:
        raise SystemExit("No GeoTIFF files found. Extract the GBLU ZIP files first.")
    if args.max_tiles > 0:
        files = files[:args.max_tiles]

    args.output_dir.mkdir(parents=True, exist_ok=True)
    mosaic_path = args.output_dir / "gblu_mosaic_checkpoint.npy"
    manifest_path = args.output_dir / "gblu_checkpoint.json"

    if args.fresh:
        mosaic_path.unlink(missing_ok=True)
        manifest_path.unlink(missing_ok=True)

    if mosaic_path.exists() and manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("width") != WIDTH or manifest.get("height") != HEIGHT:
            raise SystemExit("Checkpoint dimensions do not match this converter. Use --fresh to restart.")
        mosaic = np.load(mosaic_path, allow_pickle=False)
        processed = set(manifest.get("processed", []))
        failed = list(manifest.get("failed", []))
        print(f"既存チェックポイントから再開: {len(processed)}/{len(files)} タイル", flush=True)
    else:
        mosaic = np.zeros((HEIGHT, WIDTH), dtype=np.uint16)
        processed = set()
        failed = []
        print("新規変換を開始します。", flush=True)

    checkpoint_every = max(1, args.checkpoint_every)
    visited_this_run = 0

    for i, path in enumerate(files, 1):
        rel = str(path.relative_to(args.input_dir))
        if rel in processed:
            continue
        try:
            with rasterio.open(path) as src:
                if src.count < 1 or src.crs is None:
                    raise ValueError("band or CRS missing")
                source_nodata = src.nodata
                if source_nodata is None:
                    source_nodata = GBLU_SOURCE_NODATA

                bounds = transform_bounds(src.crs, TARGET_CRS, *src.bounds, densify_pts=21)
                window = destination_window(bounds)
                if window is not None:
                    row0, row1, col0, col1, dst_transform = window
                    tile = np.full((row1 - row0, col1 - col0), OUTPUT_NODATA, dtype=np.uint16)
                    reproject(
                        source=rasterio.band(src, 1),
                        destination=tile,
                        src_transform=src.transform,
                        src_crs=src.crs,
                        src_nodata=source_nodata,
                        dst_transform=dst_transform,
                        dst_crs=TARGET_CRS,
                        dst_nodata=OUTPUT_NODATA,
                        resampling=Resampling.mode,
                        num_threads=2,
                    )
                    valid = tile != OUTPUT_NODATA
                    target = mosaic[row0:row1, col0:col1]
                    target[valid] = tile[valid]
            processed.add(rel)
        except Exception as exc:
            failed.append({"file": rel, "error": str(exc)})
            processed.add(rel)
            print(f"WARNING: skipped {rel}: {exc}", flush=True)

        visited_this_run += 1
        if visited_this_run % checkpoint_every == 0:
            save_checkpoint(mosaic, manifest_path, mosaic_path, processed, failed)
        if visited_this_run % 5 == 0 or i == len(files):
            print(f"進捗: {len(processed)}/{len(files)} タイル確認済み（今回 {visited_this_run}）", flush=True)

    save_checkpoint(mosaic, manifest_path, mosaic_path, processed, failed)

    codes = np.unique(mosaic)
    codes = codes[codes != OUTPUT_NODATA]
    if len(codes) == 0:
        raise SystemExit("No valid class codes were read. Check the GeoTIFF CRS and input files.")
    if len(codes) > 254:
        raise SystemExit(f"Found {len(codes)} class codes; expected at most 254 for an 8-bit PNG.")

    indexed = np.zeros(mosaic.shape, dtype=np.uint8)
    legend = {}
    for index, code in enumerate(codes, start=1):
        indexed[mosaic == code] = index
        legend[str(index)] = int(code)

    image_path = args.output_dir / "gblu_0.025deg.png"
    legend_path = args.output_dir / "gblu_legend.json"
    Image.fromarray(indexed, mode="L").save(image_path, optimize=True)
    legend_path.write_text(
        json.dumps(
            {
                "source": "Global Basic Landform Units (GBLU), version 1.1",
                "source_dtype": "uint8",
                "source_nodata": GBLU_SOURCE_NODATA,
                "resolution_degrees": RESOLUTION,
                "width": WIDTH,
                "height": HEIGHT,
                "bounds": [-180, -85, 180, 85],
                "crs": TARGET_CRS,
                "nodata_index": OUTPUT_NODATA,
                "index_to_gblu_code": legend,
                "processed_tiles": len(processed),
                "failed_tiles": failed,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"Created {image_path} ({image_path.stat().st_size / 1024 / 1024:.2f} MiB)", flush=True)
    print(f"Created {legend_path}", flush=True)
    print("チェックポイントは出力フォルダに残ります。完了後も削除しないでください。", flush=True)


if __name__ == "__main__":
    main()
