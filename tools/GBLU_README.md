# GBLU data preparation

This project keeps the original 30 m GBLU files out of the browser. The conversion script creates a global 0.1-degree categorical raster for the game.

## Source

Use the official GBLU v1.1 raster dataset:
https://zenodo.org/records/14874265

The source is distributed as latitude-band ZIP files containing GeoTIFF tiles. Download the raster ZIP files and extract them into one folder. Do not put the original multi-gigabyte archives in this GitHub repository.

## Confirmed source raster format

The source inspection notebook was run against sample tiles. The inspected files reported:

- CRS: EPSG:3857 (Web Mercator)
- Pixel type: one-band uint8
- NoData: 255
- Observed class codes include 101, 102, 211, 221, 231, 242, and 252
- Tile dimensions and geographic coverage vary by tile

The converter uses the GeoTIFF NoData metadata (255 in the inspected files), with a fallback to 255 if that metadata is absent. It converts output NoData to index 0, keeping the original GBLU class codes in the legend.

## Convert

Python 3.10+ is recommended.

```bash
python -m pip install rasterio numpy pillow
python tools/prepare_gblu.py /path/to/extracted_gblu --output-dir gblu_output
```

For a quick smoke test on a small subset:

```bash
python tools/prepare_gblu.py /path/to/extracted_gblu --max-tiles 2 --output-dir gblu_test
```

The script produces:

- `gblu_0.1deg.png`: 3600 × 1700, 8-bit palette-index raster. Pixel 0 means no data.
- `gblu_legend.json`: maps each nonzero pixel index back to its original GBLU class code.

Categorical data is resampled with mode aggregation, not bilinear interpolation, so class codes are not blended. The output is EPSG:4326, spanning longitude -180° to 180° and latitude 85°N to 85°S.

## Important

- The script is a conversion pipeline; it does not include the GBLU source data.
- Run it on a computer with enough free storage and memory. The source archive is several gigabytes.
- Inspect the generated legend and a preview image before connecting it to the game. The game must map the actual GBLU class codes to terrain categories; do not assume that a numeric code directly means “plain”, “plateau”, or “mountain”.
- Cite the GBLU authors and dataset when distributing derived data. Check the source record for the current license and attribution requirements.

## Run the full conversion in Google Colab

Open the [GBLU full conversion notebook in Google Colab](https://colab.research.google.com/github/reindeelastew/world-dominion/blob/main/tools/prepare_gblu_colab.ipynb). Run the cells from top to bottom. It downloads every ZIP listed in the Zenodo record, checks file sizes and MD5 checksums when provided, extracts the GeoTIFF tiles, runs this converter, displays a preview, and packages the PNG and JSON into `GBLU_game_data.zip`.

The notebook keeps a completion marker for each extracted ZIP so you can rerun it in the same Colab runtime without repeating completed archives. If the runtime is reset, its temporary files are lost and the downloads must be repeated. Make sure the Colab runtime has enough free disk space before starting. The complete source download and conversion may take a long time.

The [GBLU inspection notebook](https://colab.research.google.com/github/reindeelastew/world-dominion/blob/main/tools/inspect_gblu.ipynb) remains available for checking a small sample of source tiles.
