# Playback and export

`web/replay.js` reads indexed recordings, displays tracks and links to aircraft details. The flight export worker filters by callsign or address, checks available radio frames and creates a ZIP. The staging tool embeds the map and `offline-report.html` in the worker assets. The report retains the configured station position.
