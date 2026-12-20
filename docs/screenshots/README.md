# Dashboard screenshots

[Back to ADS-B Platform](../../README.md) · [Playback](#playback) · [Radio messages](#radio-messages) · [Events](#events) · [Coverage](#coverage) · [Trends](#trends)

These are real recordings from my development receiver. I joined overlapping screenshots, moved a few panels together and left out the station coordinates. Select any image to see it at full size.

## Playback

At 10:00:04 a.m. the receiver heard **151 aircraft**. The map shows 143 in view. The circle marks GTI2567, and gray icons show estimated positions. Drag the timeline to review a different moment or search for a callsign.

[![GTI2567 selected on the recorded traffic map, with the playback controls above and the aircraft list on the right](playback.png)](playback.png)

My receiver uses [optional regional map data](../configuration/README.md#offline-map). The default Playback map uses a grid with range rings.

## Radio messages

Select GTI2567 to see its reported altitude of **21,650 ft** and ground speed of **486.7 knots**. The table shows messages 81–100 of 245 from this aircraft during that minute. The download below it includes all 20,881 archived messages for the minute, across all aircraft.

[![Flight details for GTI2567 beside the timestamps, signal readings and hexadecimal radio messages for aircraft A5CD55](radio.png)](radio.png)

## Events

Expand an event to compare samples before and after the trigger. In this recording, the first sample showing `nordo` is at **+1 second**. Squawk `7600` first appears at **+8 seconds**. The log shows what the receiver picked up. It can’t tell us why the aircraft sent it.

[![Event log with the FDX1206 samples expanded, plus links to open Playback or download CSV and JSON](events.png)](events.png)

## Coverage

The green line shows today’s maximum range in each direction. The dashed line shows the station’s longer-term baseline. The table compares a 30-minute window with the same time over the past week. In this window, typical reach was **182.9 nautical miles south** and **48.2 north**.

[![Polar range chart and a table comparing aircraft counts and typical reach in eight directions](coverage.png)](coverage.png)

## Trends

The message rate fell overnight and climbed again in the morning. Across 1,440 one-minute samples, the receiver averaged **601.5 messages per second**. The panel below the graph shows the current tuner gain and signal readings.

[![24-hour message rate chart with minimum, average and maximum readings and current signal and gain](trends.png)](trends.png)

### Choosing a metric

Switch to **Farthest aircraft** to see how range changed through the day. The same menu includes dropped radio samples, noise level, Pi temperature and fan duty. Choose one hour, 24 hours or seven days.

[![Open metric menu showing receiver, signal, gain and Raspberry Pi readings over the farthest-aircraft chart](metrics.png)](metrics.png)

[Back to ADS-B Platform](../../README.md) · [Try the demo](../demo.md) · [Give feedback](https://github.com/Jordan-Becker/ADS-B_Platform/issues/new?template=feedback.yml)
