# Station settings and privacy

On a Pi flashed with beta 2, use the [one-time setup form](../first-boot.md). The file instructions below apply to local development.

Copy `station.example.json` outside the repository, edit the copy, and pass its path as the first argument to the [build command](../installation/README.md). The demo always uses synthetic coordinates. The builder shares one location and time zone across the collector, Events, Playback and flight reports. A configured dashboard displays its configured latitude, longitude, elevation and antenna height. Its offline flight exports also include the position. Treat a configured build, settings, exports and logs as private.

The latitude and longitude are decimal degrees, `elev_ft` is antenna elevation above sea level and `agl_ft` is height above ground. Use an IANA time zone. The optional `mlat_name` is a public display label for matching provider status. It stays out of the web assets. No keys belong in this file. The Airplanes.Live identity hash must be supplied privately at deployment for its status check. Remote links default to empty and can be configured by service name. Any such URLs are visible to dashboard visitors.

## Offline map

By default the build generates a projected latitude and longitude grid. Playback retains range rings, aircraft, pan and zoom. Both the Playback map and the map embedded in the standalone report come from the same generated SVG. The live tar1090 map on the Pi uses its own local Natural Earth outlines.

For regional geography, the optional `--earth FOLDER` argument accepts the following local Natural Earth GeoJSON inputs. No download is performed.

- `ne_50m_lakes.geojson`
- `ne_50m_rivers_lake_centerlines.geojson`
- `ne_50m_admin_1_states_provinces_lines.geojson`
- `ne_10m_populated_places_simple.geojson`
