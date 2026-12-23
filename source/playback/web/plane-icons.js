'use strict';
(() => {
  // Top views in a 20 by 20 drawing space, nose north. These are original map symbols.
  // Each family outline traces the starboard edge from the nose to the tail.
  // Reflect it once at startup so the glyph rasterizes as a single closed shape.
  function profile(edge) {
    const port = edge.slice(1, -1).reverse().map(([x, y]) => [-x, y]);
    return 'M' + edge.concat(port).map(point => point.join(' ')).join(' L') + 'Z';
  }

  const shapes = {
    unknown: 'M0 -9 A9 9 0 1 1 0 9 A9 9 0 1 1 0 -9Z',
    straightWing: 'M0 -10 Q1.1 -10 1.35 -7 L1.55 -2.6 9.5 1.2 10 3.1 1.5 1.5 1 6.2 4.2 8 4.3 9.4 .65 8.5 0 10 -.65 8.5 -4.3 9.4 -4.2 8 -1 6.2 -1.5 1.5 -10 3.1 -9.5 1.2 -1.55 -2.6 -1.35 -7 Q-1.1 -10 0 -10Z',
    single: 'M0 -9.4 Q1.4 -9.4 1.55 -7 L1.55 -2.8 9.65 -2.6 10 -.5 9 .35 1.35 1.1 .9 6.5 4.1 7.5 4.2 9 0 8.6 -4.2 9 -4.1 7.5 -.9 6.5 -1.35 1.1 -9 .35 -10 -.5 -9.65 -2.6 -1.55 -2.8 -1.55 -7 Q-1.4 -9.4 0 -9.4Z M-3.3 -9.2 Q0 -10 3.3 -9.2 L3.1 -8.6 -3.1 -8.6Z',
    twinProp: 'M0 -10 Q1.3 -9.5 1.4 -6 L1.6 -2.6 3 -2.6 3.3 -5.7 4.7 -5.7 5.1 -2.2 9.75 -.9 10 .9 5.1 .3 4.7 2.8 3.95 3.2 3.3 .35 1.5 .6 .9 6.3 4 8 4.1 9.3 .55 8.7 0 10 -.55 8.7 -4.1 9.3 -4 8 -.9 6.3 -1.5 .6 -3.3 .35 -3.95 3.2 -4.7 2.8 -5.1 .3 -10 .9 -9.75 -.9 -5.1 -2.2 -4.7 -5.7 -3.3 -5.7 -3 -2.6 -1.6 -2.6 -1.4 -6 Q-1.3 -9.5 0 -10Z',
    fourProp: 'M0 -10 Q1.35 -9.6 1.6 -7 L1.6 -3.2 3.1 -3.1 3.3 -5.9 4.4 -5.9 4.6 -2.9 6.2 -2.5 6.45 -4.8 7.4 -4.8 7.6 -2.1 9.8 -1.4 10 .5 7.55 .25 7.1 1.6 6.45 .25 4.6 .2 3.95 2.2 3.25 .3 1.6 .6 1 5.85 4.4 7.5 4.5 9.1 .5 8.6 0 10 -.5 8.6 -4.5 9.1 -4.4 7.5 -1 5.85 -1.6 .6 -3.25 .3 -3.95 2.2 -4.6 .2 -6.45 .25 -7.1 1.6 -7.55 .25 -10 .5 -9.8 -1.4 -7.6 -2.1 -7.4 -4.8 -6.45 -4.8 -6.2 -2.5 -4.6 -2.9 -4.4 -5.9 -3.3 -5.9 -3.1 -3.1 -1.6 -3.2 -1.6 -7 Q-1.35 -9.6 0 -10Z',
    business: 'M0 -10 Q1.05 -9.8 1.2 -6.3 L1.25 -2.7 9.8 2.6 10 4.1 1.35 1.3 1.15 3.8 2.9 3.1 3.3 3.8 3.2 6.1 2.45 6.5 1.12 6.2 3.9 8.5 4 9.6 .45 8.7 0 10 -.45 8.7 -4 9.6 -3.9 8.5 -1.12 6.2 -2.45 6.5 -3.2 6.1 -3.3 3.8 -2.9 3.1 -1.15 3.8 -1.35 1.3 -10 4.1 -9.8 2.6 -1.25 -2.7 -1.2 -6.3 Q-1.05 -9.8 0 -10Z',
    jet: 'M0 -10 Q1.25 -9.6 1.35 -7.1 L1.45 -3.25 3.55 -1.85 3.7 -3.05 4.9 -3.05 5.05 -.95 9.8 2.25 10 3.65 5.1 2.2 4.4 2.6 3.6 1.72 1.4 1.15 1.0 6.2 3.8 8.3 4 9.6 .48 8.6 0 10 -.48 8.6 -4 9.6 -3.8 8.3 -1 6.2 -1.4 1.15 -3.6 1.72 -4.4 2.6 -5.1 2.2 -10 3.65 -9.8 2.25 -5.05 -.95 -4.9 -3.05 -3.7 -3.05 -3.55 -1.85 -1.45 -3.25 -1.35 -7.1 Q-1.25 -9.6 0 -10Z',
    fourJet: 'M0 -10 Q1.35 -9.7 1.5 -7 L1.56 -3.55 3.1 -2.4 3.2 -3.7 4.4 -3.65 4.55 -1.4 6.15 -.25 6.2 -1.5 7.3 -1.5 7.5 .65 9.9 2.45 10 3.7 7.1 2.65 6.75 3.05 6.1 2.3 4.1 1.65 3.65 2.1 3.15 1.4 1.5 .98 1.05 6.1 3.8 8.45 4 9.65 .48 8.7 0 10 -.48 8.7 -4 9.65 -3.8 8.45 -1.05 6.1 -1.5 .98 -3.15 1.4 -3.65 2.1 -4.1 1.65 -6.1 2.3 -6.75 3.05 -7.1 2.65 -10 3.7 -9.9 2.45 -7.5 .65 -7.3 -1.5 -6.2 -1.5 -6.15 -.25 -4.55 -1.4 -4.4 -3.65 -3.2 -3.7 -3.1 -2.4 -1.56 -3.55 -1.5 -7 Q-1.35 -9.7 0 -10Z',
    // Forward nacelles, wing sweep, tips, body taper and tail planform are
    // exaggerated slightly at marker scale to keep these families recognizable.
    b737: profile([
      [0,-10],[.78,-9.35],[1.15,-7.8],[1.22,-3.65],[3.15,-2.3],[3.18,-3.7],[4.35,-3.65],[4.56,-1.48],
      [8.85,2.08],[9.84,.72],[10,2.8],[8.75,3.26],[4.22,1.46],[3.25,1.66],[1.25,.95],
      [.85,6.18],[3.27,7.9],[3.65,9.05],[.58,8.43],[0,10]]),
    a320: profile([
      [0,-10],[.9,-9.58],[1.42,-8.01],[1.52,-3.32],[3.55,-2.4],[3.68,-4.12],[5.18,-4.04],[5.37,-1.53],
      [9.37,.69],[9.62,-.2],[10,2.38],[9.2,2.72],[8.88,2.12],[5.1,1.42],[4.45,2.05],[3.65,1.28],[1.5,1.1],
      [1.22,5.78],[4.05,7.75],[4.1,9.17],[.71,8.35],[0,10]]),
    b747: profile([
      [0,-10],[.95,-9.36],[1.53,-7.43],[1.76,-5.95],[1.56,-4.03],[2.57,-3.35],[2.73,-5.05],[3.91,-5.03],[4.04,-2.38],
      [5.85,-.98],[5.99,-2.61],[7.12,-2.52],[7.25,.03],[9.85,2.38],[10,3.86],
      [7.05,2.88],[6.43,3.21],[5.89,2.5],[3.5,1.66],[2.92,1.94],[1.52,.93],
      [1.36,4.21],[.96,6.56],[3.92,8.62],[4,9.61],[.63,8.91],[0,10]]),
    b777: profile([
      [0,-10],[.88,-9.55],[1.49,-7.7],[1.54,-3.48],[3.32,-2.31],[3.48,-4.84],[5.08,-4.74],[5.35,-.91],
      [8.47,1.58],[10,3.72],[9.65,3.93],[5.23,2.22],[4.54,3.03],[3.6,1.67],[1.53,.88],
      [1.11,5.96],[3.92,8.23],[4,9.26],[.61,8.61],[0,10]]),
    b787: profile([
      [0,-10],[.8,-9.38],[1.32,-7.7],[1.36,-3.82],[3.18,-2.58],[3.4,-4.34],[4.88,-4.22],[5.08,-1.24],
      [6.97,.43],[8.48,2.09],[10,4.67],[9.75,4.75],[7.62,3.13],[5.05,1.88],[4.33,2.47],[3.4,1.19],[1.35,.27],
      [1.04,5.78],[3.52,8.3],[3.66,9.28],[.49,8.48],[0,10]]),
    a380: profile([
      [0,-10],[1.18,-9.72],[1.88,-8.62],[2.13,-6.72],[2.15,-3.9],[3.25,-3.52],[3.37,-5.23],[4.87,-5.19],[5.02,-2.84],
      [6.28,-2.03],[6.42,-3.62],[7.78,-3.54],[7.93,-.9],[9.74,.41],[10,2.02],
      [7.74,1.83],[7.11,2.44],[6.39,1.7],[4.94,1.29],[4.21,2.07],[3.32,1.16],[2.1,1],
      [1.52,5.9],[4.49,7.84],[4.5,9.15],[.79,8.58],[0,10]]),
    b757: profile([
      [0,-10],[.65,-9.47],[1.12,-7.21],[1.13,-3.21],[3.15,-2.12],[3.32,-3.96],[4.54,-3.83],[4.78,-1.18],
      [9.15,1.55],[9.8,.88],[10,2.91],[4.54,1.61],[3.81,2.09],[3.09,1.26],[1.12,.8],
      [.75,6.42],[3.45,8.23],[3.53,9.2],[.5,8.58],[0,10]]),
    b767: profile([
      [0,-10],[.92,-9.42],[1.44,-7.61],[1.49,-3.61],[3.21,-2.56],[3.43,-4.13],[4.8,-4.09],[5.03,-1.41],
      [9.8,1.89],[10,3.23],[5.02,1.95],[4.23,2.4],[3.38,1.43],[1.43,.85],
      [1.04,6.01],[3.73,8.07],[3.86,9.17],[.64,8.57],[0,10]]),
    a330: profile([
      [0,-10],[.9,-9.58],[1.43,-7.7],[1.5,-3.88],[3.46,-2.9],[3.59,-4.56],[4.99,-4.52],[5.17,-1.88],
      [9.1,.77],[9.84,.31],[10,2.55],[9.36,2.83],[5.03,1.66],[4.3,2.27],[3.45,1.18],[1.48,.93],
      [1.04,5.84],[4.06,7.97],[4.18,9.2],[.58,8.5],[0,10]]),
    a340: profile([
      [0,-10],[.88,-9.48],[1.35,-7.65],[1.39,-3.91],[2.92,-3.16],[3.05,-4.6],[4.17,-4.55],[4.29,-2.51],
      [6.02,-1.51],[6.11,-2.82],[7.18,-2.78],[7.31,-.77],[9.37,.62],[9.9,.33],[10,2.59],
      [7.14,1.83],[6.51,2.12],[5.99,1.56],[4.14,1.17],[3.59,1.58],[2.98,1.04],[1.37,.82],
      [.88,6.15],[3.9,8.11],[3.96,9.29],[.54,8.51],[0,10]]),
    a350: profile([
      [0,-10],[.9,-9.48],[1.47,-7.42],[1.51,-3.9],[3.26,-2.72],[3.54,-4.9],[5.12,-4.79],[5.31,-1.3],
      [8.54,.86],[9.27,1.11],[9.89,.69],[10,2.07],[9.31,2.79],[8.56,2.93],[5.16,1.95],[4.29,2.64],[3.38,1.33],[1.5,.69],
      [1.04,5.9],[4,8.07],[4.13,9.33],[.61,8.6],[0,10]]),
    rearJet: profile([
      [0,-10],[.77,-9.32],[1.23,-7.17],[1.25,-1.97],[9.75,2.99],[10,4.03],[1.31,1.74],[1.29,3.55],[2.64,3.01],
      [3,3.69],[2.86,6.12],[2.02,6.54],[1.16,6.17],[3.75,8.3],[3.8,9.47],[.55,8.63],[0,10]]),
    triJet: profile([
      [0,-10],[1.02,-9.44],[1.48,-7.6],[1.56,-3.55],[3.39,-2.31],[3.48,-4.05],[4.86,-4.03],[5.04,-1.13],
      [9.81,2.21],[10,3.56],[4.94,2.05],[4.18,2.59],[3.44,1.54],[1.52,.98],[1.21,5.12],
      [1.49,5.83],[1.53,6.66],[3.91,8.4],[3.98,9.39],[1.05,8.66],[1.03,9.64],[0,10]]),
    fighter: 'M0 -10 Q1 -8 1.3 -5 L2 -2.8 3 -3.1 3.1 -1.2 9.7 4.3 10 5.8 3.1 4.1 3.3 6.2 5.1 8.8 4.8 9.6 1 8.3 .8 10 -.8 10 -1 8.3 -4.8 9.6 -5.1 8.8 -3.3 6.2 -3.1 4.1 -10 5.8 -9.7 4.3 -3.1 -1.2 -3 -3.1 -2 -2.8 -1.3 -5 Q-1 -8 0 -10Z',
    flyingWing: 'M0 -10 10 7.5 6.5 5 4.6 8 2.6 5.7 0 10 -2.6 5.7 -4.6 8 -6.5 5 -10 7.5Z',
    rotor: 'M0 -7.8 Q2.55 -7.1 2.55 -3.4 L2.2 1.1 1.2 3.4 .7 7.1 3.3 7.7 3.35 8.7 .5 8.45 .25 10 -.55 9.7 -1.1 3.4 -2.2 1.1 -2.55 -3.4 Q-2.55 -7.1 0 -7.8Z M-.65 -2.7 -8.5 -7.8 -9 -7 -1.6 -1.5 -8.6 4.1 -8.1 5.1 -.1 -.6 8.1 5.1 8.7 4.2 1.4 -1.6 8.65 -7 8.1 -7.95Z',
    tandemRotor: 'M0 -8.6 Q2.25 -8.6 2.48 -5.9 L2.5 5.42 Q2.4 8.1 0 8.65 Q-2.4 8.1 -2.5 5.42 L-2.48 -5.9 Q-2.25 -8.6 0 -8.6Z '
      + 'M.13 -5.48 7.85 -8.66 8.27 -7.63 .75 -4.29 1.12 1.12 -.03 1.28 -.85 -4.06 -8.37 -7.59 -7.8 -8.73 -.54 -5.35Z '
      + 'M-8.04 9.74 -8.57 8.64 -.72 4.77 -.96 -.7 .22 -.9 .81 4.57 8.84 7.2 8.44 8.44 .58 5.79Z',
    glider: 'M0 -10 Q1 -9 1.05 -5 L1.15 -1.8 9.8 -1.15 10 -.05 1.05 .25 .55 6.8 2.9 7.6 3 8.55 .5 8.4 0 10 -.5 8.4 -3 8.55 -2.9 7.6 -.55 6.8 -1.05 .25 -10 -.05 -9.8 -1.15 -1.15 -1.8 -1.05 -5 Q-1 -9 0 -10Z',
    balloon: 'M0 -9 C8 -9 11 -4.1 8 1.5 L3.5 6.6 2.6 6.6 2.1 8.2 2.25 8.2 2.25 10 -2.25 10 -2.25 8.2 -2.1 8.2 -2.6 6.6 -3.5 6.6 -8 1.5 C-11 -4.1 -8 -9 0 -9Z',
    canopy: 'M-9.5 1 Q-9.9 -8.6 0 -9 Q9.9 -8.6 9.5 1 L8.75 2.2 .9 8.5 .9 10 -.9 10 -.9 8.5 -8.75 2.2Z M-6.9 .8 0 7.3 6.9 .8 Q3 -.8 0 1 Q-3 -.8 -6.9 .8Z',
    ultralight: 'M0 -9.5 10 3.5 9.6 4.8 .7 1.75 .55 7.3 2.6 8.5 2.6 9.4 0 8.9 -2.6 9.4 -2.6 8.5 -.55 7.3 -.7 1.75 -9.6 4.8 -10 3.5Z',
    drone: 'M-8 -6 -6 -8 8 6 6 8Z M-8 6 6 -8 8 -6 -6 8Z '
      + 'M-2.6 -2.1 Q0 -4.9 2.6 -2.1 V2 Q0 4.8 -2.6 2Z '
      + 'M-6.25 -9.85 a3.6 3.6 0 1 1 0 7.2 a3.6 3.6 0 1 1 0 -7.2Z '
      + 'M6.25 -9.85 a3.6 3.6 0 1 1 0 7.2 a3.6 3.6 0 1 1 0 -7.2Z '
      + 'M-6.25 2.65 a3.6 3.6 0 1 1 0 7.2 a3.6 3.6 0 1 1 0 -7.2Z '
      + 'M6.25 2.65 a3.6 3.6 0 1 1 0 7.2 a3.6 3.6 0 1 1 0 -7.2Z',
    vehicle: 'M-4.8 -8.7 Q-4.8 -9.7 -3.8 -9.7 H3.8 Q4.8 -9.7 4.8 -8.7 V-4.1 H6 V-1.1 H4.8 V4.2 H6 V7.1 H4.8 V9.4 H-4.8 V7.1 H-6 V4.2 H-4.8 V-1.1 H-6 V-4.1 H-4.8Z',
    obstacle: 'M-7 -7 H7 V7 H-7Z'
  };
  const kinds = new Map();
  function define(kind, shape, span, length, label) {
    const glyph=Object.freeze({kind,shape,span,length,label,radius:Math.ceil(Math.max(span,length)/2)+1});
    kinds.set(kind,glyph);
    return glyph;
  }
  define('unknown','unknown',7,7,'Unknown aircraft');
  define('light','single',13,12,'Light airplane');
  define('twin','twinProp',16,14,'Twin propeller airplane');
  define('utility','single',16,16,'Utility airplane');
  define('turboprop','twinProp',19,18,'Turboprop');
  define('transportProp','fourProp',25,23,'Four-engine transport');
  define('jetUnknown','jet',16,17,'Jet · size unknown');
  define('small','straightWing',17,17,'Small airplane');
  define('biz','business',18,19,'Business jet');
  define('regional','jet',18,21,'Regional jet');
  define('narrow','jet',22,23,'Large airplane');
  define('longNarrow','jet',23,26,'High-vortex large airplane');
  define('heavy','jet',28,29,'Heavy airplane');
  define('four','fourJet',30,31,'Four-engine jet');
  define('super','fourJet',34,33,'Super-heavy airplane');
  define('fighter','fighter',14,18,'High-performance airplane');
  define('flyingWing','flyingWing',27,15,'Flying wing');
  define('helicopter','rotor',16,18,'Helicopter');
  define('smallRotor','rotor',13,15,'Light helicopter');
  define('largeRotor','rotor',19,22,'Large helicopter');
  define('tandemRotor','tandemRotor',20,26,'Tandem-rotor helicopter');
  define('glider','glider',18,12,'Glider');
  define('balloon','balloon',14,15,'Lighter-than-air aircraft');
  define('canopy','canopy',13,14,'Parachutist');
  define('ultralight','ultralight',13,11,'Ultralight');
  define('uav','drone',12,12,'Unmanned aircraft');
  define('space','fighter',18,22,'Space vehicle');
  define('vehicle','vehicle',14,14,'Surface vehicle');
  define('obstacle','obstacle',10,10,'Obstacle');

  const categories = {A1:'light',A2:'small',A3:'narrow',A4:'longNarrow',A5:'heavy',A6:'fighter',A7:'helicopter',
    B1:'glider',B2:'balloon',B3:'canopy',B4:'ultralight',B6:'uav',B7:'space',C1:'vehicle',C2:'vehicle',C3:'obstacle',C4:'obstacle',C5:'obstacle'};
  const types = new Map();
  function register(kind, codes) {
    for(const code of codes.split(' ')) types.set(code,kinds.get(kind));
  }
  register('light','C120 C140 C150 C152 C162 C170 C172 C175 C177 C180 C182 C185 C188 C206 C207 C210 C240 C350 C400 DA20 DA40 SR20 SR22 PA11 PA12 PA18 PA20 PA22 PA24 PA25 PA28 TB20 P28A P28B P28R P28S P28T P28U PA32 P32R P32T P46T PA46 BE23 BE24 BE33 BE35 BE36 M20P M20T RV4 RV6 RV7 RV8 RV9 RV10 RV12 RV14 AA1 AA5');
  register('utility','PC6 PC12 C208 TBM7 TBM8 TBM9 TBM2 AT40 AT50 AT60 AT80 KODI');
  register('twin','C303 C310 C320 C335 C336 C337 C340 C401 C402 C404 C411 C414 C421 BE50 BE55 BE56 BE58 BE60 BE95 BE9L BE9T BE10 BE20 BE30 B350 PA23 PA27 PA30 PA31 PA34 PA39 PA44 PA60 DA42 DA62');
  register('turboprop','AT43 AT44 AT45 AT46 AT72 AT73 AT75 AT76 DH8A DH8B DH8C DH8D SF34 SB20 J328 E110 E120 DHC6 D228 D328 JS31 JS32 JS41 SW3 SW4 C212 C295');
  register('transportProp','C130 C30J A400 P3 P3AE L188');
  register('biz','BE40 PRM1 H25A H25B H25C HA4T HDJT SF50 EA50 E50P E55P E545 E550 C500 C501 C510 C525 C25A C25B C25C C25M C550 C551 C560 C56X C650 C680 C68A C700 C750 LJ24 LJ25 LJ28 LJ31 LJ35 LJ40 LJ45 LJ55 LJ60 LJ70 LJ75 PC24 CL30 CL35 CL60 BD70 G150 G280 GLF2 GLF3 GLF4 GLF5 GLF6 GA5C GA6C GA7C GL5T GL7T GL8T GLEX F2TH F900 FA10 FA20 FA50 FA7X FA8X');
  register('regional','CRJ1 CRJ2 CRJ7 CRJ9 CRJX E135 E145 E35L E45X E170 E75L E75S E190 E195 E290 E295 BCS1 BCS3 F70 F100 RJ70 RJ85 RJ1H');
  register('narrow','A318 A319 A320 A321 A19N A20N A21N B712 B731 B732 B733 B734 B735 B736 B737 B738 B739 B37M B38M B39M B3XM B703 B720 DC91 DC92 DC93 DC94 DC95 MD80 MD81 MD82 MD83 MD87 MD88 MD90');
  register('longNarrow','B752 B753');
  register('heavy','A306 A30B A310 A332 A333 A337 A338 A339 A359 A35K B762 B763 B764 B772 B773 B778 B779 B77L B77W B788 B789 B78X DC10 MD11 L101 KC10');
  register('four','A342 A343 A345 A346 B741 B742 B743 B744 B748 C17 A124 C5 C5M');
  register('super','A388 A225');
  register('flyingWing','B2');
  register('fighter','F4 F5 F14 F15 F16 F18 F22 F35 EUFI RFAL MIR2');
  register('helicopter','R22 R44 R66 B06 B407 B412 B429 B430 B47G B505 B212 B222 EC20 EC25 EC30 EC35 EC45 EC55 H160 AS32 AS50 AS55 AS65 S61 S64 S70 S76 S92 A109 A119 A139 A169 A189 UH1 UH60 H60 H64 UHEL');
  register('smallRotor','R22 R44 R66 B47G H269 EN28');
  register('largeRotor','S61 S64 S70 S92 H60 H53 CH53');
  register('tandemRotor','H21 H46 H47 CH46 CH47 V107 B234');
  register('glider','GLID AS21 AS28 DG80 DG1T LS4 LS6 JS1');
  register('balloon','BALL BLIM');
  register('ultralight','ULAC');
  register('vehicle','GRND GND');
  register('uav','UAV DRON Q1 Q4 Q9 RQ4 MQ9 PRED');
  function family(kind, shape, label, codes) {
    const glyph = Object.freeze({...kinds.get(kind), shape, label});
    for (const code of codes.split(' ')) types.set(code, glyph);
  }
  family('narrow','b737','Boeing 737','B737 B731 B732 B733 B734 B735 B736 B738 B739 B37M B38M B39M B3XM');
  family('four','b747','Boeing 747','B747 B741 B742 B743 B744 B748 B74R B74S BLCF');
  family('longNarrow','b757','Boeing 757','B757 B752 B753');
  family('heavy','b767','Boeing 767','B767 B762 B763 B764');
  family('heavy','b777','Boeing 777','B777 B772 B773 B778 B779 B77L B77W');
  family('heavy','b787','Boeing 787','B787 B788 B789 B78X');
  family('narrow','a320','Airbus A320 family','A318 A319 A320 A321 A19N A20N A21N');
  family('heavy','a330','Airbus A330','A330 A332 A333 A338 A339');
  family('four','a340','Airbus A340','A340 A342 A343 A345 A346');
  family('heavy','a350','Airbus A350','A350 A359 A35K');
  family('super','a380','Airbus A380','A380 A388');
  family('narrow','rearJet','Rear-engine airliner','B712 DC91 DC92 DC93 DC94 DC95 MD80 MD81 MD82 MD83 MD87 MD88 MD90');
  family('regional','rearJet','Rear-engine regional jet','CRJ1 CRJ2 CRJ7 CRJ9 CRJX E135 E145 E35L E45X F70 F100');
  family('heavy','triJet','Three-engine widebody','DC10 MD11 L101 KC10');
  // Representative model dimensions (rounded metres, wingspan x length). Values may
  // vary with variant or winglets. Sources: FAA Aircraft Characteristics Database,
  // October 2024; ICAO RASMAG/31 WP/13 Appendix A Table 2; Airbus A320
  // family airport characteristics and Boeing 737 MAX/777X specifications.
  const dimensions = `A124:73:69 A306:45:54 A310:44:47 A318:34:31 A19N:36:34 A20N:36:38 A21N:36:45 A319:34:34 A320:34:38 A321:34:45 A332:60:59 A333:60:64 A337:60:63 A338:64:59 A339:64:64 A342:60:59 A343:60:64 A345:63:68 A346:63:75 A359:65:67 A35K:65:74 A388:80:73 B2:52:21 B37M:36:36 B38M:36:40 B39M:36:42 B3XM:36:44 B52:56:49 B736:34:31 B737:34:34 B738:34:39 B739:34:42 B741:60:71 B742:60:71 B743:60:71 B744:65:71 B748:68:76 B752:38:47 B762:48:49 B763:48:55 B764:52:61 B772:61:64 B773:61:74 B778:72:71 B779:72:77 B77L:65:64 B77W:65:74 B788:60:57 B789:60:63 B78X:60:68 C17:52:53 C172:11:8 CL60:20:21 CRJ2:21:27 F2TH:19:20 F900:19:20 GL5T:29:29 GLEX:27:30 GLF4:24:27 GLF5:29:29 H25B:16:16 MD11:52:62`;
  function pixels(metres) { return Math.round((5 + 3.25*Math.sqrt(metres))*2)/2; }
  for(const row of dimensions.split(' ')) {
    const [code,w,l]=row.split(':');
    const base=types.get(code)||kinds.get('heavy'), span=pixels(+w), length=pixels(+l);
    types.set(code,Object.freeze({...base,span,length,radius:Math.ceil(Math.max(span,length)/2)+1}));
  }

  // A recorded category can veto an incompatible registration-based type
  // lookup when an address has been reassigned since an old recording.
  const compatibleKinds = {
    A1:'light twin utility biz small', A2:'twin utility turboprop small biz regional',
    A3:'biz regional narrow longNarrow transportProp', A4:'longNarrow',
    A5:'heavy four super flyingWing transportProp', A6:'fighter', A7:'helicopter smallRotor largeRotor tandemRotor',
    B1:'glider', B2:'balloon', B3:'canopy', B4:'ultralight', B6:'uav', B7:'space',
    C1:'vehicle', C2:'vehicle', C3:'obstacle', C4:'obstacle', C5:'obstacle'
  };
  for(const [cat, list] of Object.entries(compatibleKinds)) compatibleKinds[cat]=new Set(list.split(' '));
  function compatible(category, model, descriptor) {
    const cat=String(category||'').trim().toUpperCase();
    if(!Object.hasOwn(compatibleKinds,cat))return true;
    const exact=types.get(String(model||'').trim().toUpperCase());
    if(exact)return compatibleKinds[cat].has(exact.kind);
    const desc=String(descriptor||'').trim().toUpperCase();
    if(/^H[1-9]/.test(desc))return cat==='A7';
    if(/^[LAS][1-9][TPJ]$/.test(desc))return /^A[1-6]$/.test(cat);
    return false;
  }

  function resolve(record) {
    if(!record)return kinds.get('unknown');
    const code=String(record.t||record.typeDesignator||'').trim().toUpperCase();
    const explicit=types.get(code);
    if(explicit)return explicit;
    const cat=String(record.category||'').trim().toUpperCase();
    const descriptor=String(record.descType||'').trim().toUpperCase();
    if(/^H[1-9]/.test(descriptor))return kinds.get('helicopter');
    if(/^[BC]/.test(cat) && Object.hasOwn(categories,cat))return kinds.get(categories[cat]);
    if(cat==='A7'||cat==='A6')return kinds.get(categories[cat]);
    if(/^[LAST][12468][PTJ]$/.test(descriptor)) {
      const count=Number(descriptor[1]), engine=descriptor[2];
      if(engine==='J') {
        if(count>=4)return kinds.get('four');
        if(cat && Object.hasOwn(categories,cat))return kinds.get(categories[cat]);
        return kinds.get('jetUnknown');
      }
      if(count>=4)return kinds.get('transportProp');
      if(count>1)return kinds.get(engine==='T'?'turboprop':'twin');
      return kinds.get(engine==='T'?'utility':'light');
    }
    return kinds.get(categories[cat])||kinds.get('unknown');
  }

  const paths = new Map();
  function draw(ctx,glyph,headingDegrees,fill,outline) {
    let path=paths.get(glyph.shape);
    if(!path) { path=new Path2D(shapes[glyph.shape]); paths.set(glyph.shape,path); }
    ctx.save();
    if(Number.isFinite(headingDegrees))ctx.rotate(headingDegrees*Math.PI/180);
    ctx.scale(glyph.span/20,glyph.length/20);
    ctx.strokeStyle=outline; ctx.fillStyle=fill; ctx.lineJoin='round';
    ctx.lineWidth=21/Math.min(glyph.span,glyph.length);
    ctx.stroke(path);ctx.fill(path);
    ctx.restore();
  }
  window.StationPlaneIcons = {resolve,draw,compatible};
})();
