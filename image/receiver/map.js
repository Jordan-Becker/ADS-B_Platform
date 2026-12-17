
// ADS-B Platform, 2026-12-16. Append to stock tar1090 config.js.
// All live data and default map features are fetched from the receiver.
MapType_tar1090 = "natural-earth-local";
showPictures = false;
planespottersAPI = false;
planespottingAPI = false;
routeApiUrl = "";
useRouteAPI = false;
custom_layers.push(new ol.layer.Vector({
    name: MapType_tar1090,
    title: "Natural Earth (offline)",
    type: "base",
    background: "#142431",
    source: new ol.source.Vector({
        url: "natural-earth.geojson",
        format: new ol.format.GeoJSON(),
        attributions: "Made with Natural Earth · naturalearthdata.com",
    }),
    style: new ol.style.Style({
        fill: new ol.style.Fill({color: "#333935"}),
        stroke: new ol.style.Stroke({color: "#777f79", width: 1}),
    }),
}));
