# Dashboard

`collector.py` reads decoder snapshots and system data and publishes JSON. `insights_backend.py` supplies trend and cooling data. The files under `web/` provide the shared dashboard. The [build tool](../../tools/build.py) adds the station settings, map, report template and scripts from Events and Playback.
