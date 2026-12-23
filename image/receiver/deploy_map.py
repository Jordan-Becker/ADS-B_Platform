"""Build a self-contained live tar1090 site from the pinned upstream tree."""
import json
from pathlib import Path
import re
import shutil
import sys


def deploy(source, earth, destination):
    version = (source / "version").read_text().strip()
    if version != "3.14.1825":
        raise ValueError("Unexpected tar1090 version")
    shutil.copytree(source / "html", destination)
    index = destination / "index.html"
    markup = index.read_text()
    if 'let databaseFolder = "db2";' not in markup or 'id="webinterface_version">' not in markup:
        raise ValueError("Unexpected tar1090 index")
    for ref in re.findall(r'<(?:script|link) [^>]*(?:src|href)="([^"]+\.(?:js|css))"', markup):
        if not (destination / ref).is_file():
            raise ValueError(f"Missing tar1090 file {ref}")
    markup = markup.replace('id="webinterface_version">', f'id="webinterface_version">({version})')
    index.write_text(markup.replace("<html", "<!-- ADS-B Platform added version, 2026-12-16 -->\n<html", 1))

    # The upstream registry is an independent download. Do not republish it.
    # Keep its expected lookup interface available even with no Internet access.
    db = destination / "db2"
    db.mkdir()
    for key in [*"0123456789ABCDEF", "operators", "icao_aircraft_types2", "airport-coords", "regIcao"]:
        (db / f"{key}.js").write_text("{}\n")
    (db / "ranges.js").write_text('{"military":[]}\n')
    (destination / "upintheair.json").write_text("null\n")
    chunks = destination / "chunks"
    chunks.mkdir()
    (chunks / "chunks.json").write_text('{"chunks":[],"chunks_all":[]}\n')

    features = []
    for name in ("land", "admin_0_boundary_lines_land", "admin_1_states_provinces_lines"):
        collection = json.loads((earth / f"ne_50m_{name}.geojson").read_text())
        for item in collection["features"]:
            features.append({"type": "Feature", "properties": {}, "geometry": item["geometry"]})
    with (destination / "natural-earth.geojson").open("w") as output:
        json.dump({"type": "FeatureCollection", "features": features}, output, separators=(",", ":"))
    with (destination / "config.js").open("a") as config:
        config.write(Path(__file__).with_name("map.js").read_text())


if __name__ == "__main__":
    deploy(*map(Path, sys.argv[1:]))
