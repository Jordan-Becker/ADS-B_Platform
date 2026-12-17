'use strict';
(() => {
  function receiver(name, path) {
    const target = new URL(path, location.origin);
    return {name, stationUrl:target.href};
  }
  const overrides = AdsbStation.remote || {};
  const receivers = [
    receiver('ADS-B Platform', '/dashboard/'),
    receiver('tar1090', '/tar1090/'),
    receiver('Aircraft playback', '/dashboard/#replay'),
    receiver('Aircraft events', '/dashboard/#events'),
    receiver('Export data', '/dashboard/#export')
  ];
  for (const item of receivers) item.remoteUrl = overrides[item.name] || null;
  for (const [name, remoteUrl] of Object.entries(overrides)) {
    if (!receivers.some(item => item.name === name)) receivers.push({name, remoteUrl});
  }
  window.StationLinks = {
    receivers,
    providers: [
      {
        id: 'radarbox', name: 'AirNav Radar / RadarBox',
        links: [
          {label:'AirNav live map', url:'https://www.airnavradar.com/'}
        ]
      },
      {
        id: 'flightaware', name: 'FlightAware',
        links: [
          {label:'SkyAware Anywhere', url:'https://www.flightaware.com/skyaware/', note:'Sign in to see your receiver.'},
          {label:'FlightAware live map', url:'https://www.flightaware.com/live/'}
        ]
      },
      {
        id: 'fr24', name: 'Flightradar24',
        links: [
          {label:'My Data Sharing', url:'https://www.flightradar24.com/account/data-sharing', note:'Sign in and select the receiver.'},
          {label:'Flightradar24 live map', url:'https://www.flightradar24.com/'}
        ]
      },
      {
        id: 'adsbx', name: 'ADS-B Exchange',
        links: [
          {label:'Worldwide aircraft map', url:'https://globe.adsbexchange.com/'},
          {kind:'mlat', label:'MLAT synchronization', url:'https://map.adsbexchange.com/sync/'},
          {label:'MyIP feed check', url:'https://www.adsbexchange.com/myip/', note:'Open on the station network to identify this receiver.'}
        ]
      },
      {
        id: 'planefinder', name: 'Plane Finder',
        links: [
          {label:'My receivers', url:'https://planefinder.net/account/receivers', note:'Sign in to see the receivers linked to your account.'},
          {label:'Receiver rankings', url:'https://planefinder.net/coverage/receivers/US'},
          {label:'Plane Finder live map', url:'https://planefinder.net/'}
        ]
      },
      {
        id: 'airplaneslive', name: 'Airplanes.Live',
        links: [
          {kind:'mlat', label:'MLAT peer map', url:'https://map.airplanes.live/mlat-map/', note:'Select a receiver to see synchronized peers.'},
          {label:'Worldwide aircraft map', url:'https://globe.airplanes.live/'},
          {label:'MyFeed connection check', url:'https://airplanes.live/myfeed/', note:'Open on the station network. MyFeed checks the public IP of the browser.'}
        ]
      }
    ]
  };
})();
