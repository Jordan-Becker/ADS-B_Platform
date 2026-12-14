# System integration

The examples under `services/` describe separate processes for telemetry, events and recording. The staging step copies these definitions and the lighttpd rules to a development directory.

`optional-pi3/` contains experimental fan and CPU controls for specific hardware. These are excluded from staging and the demo. Do not enable them on an existing receiver. The automated tests simulate control logic only.
