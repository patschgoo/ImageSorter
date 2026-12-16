// Renders banner.png and tour.png from banner.html: node docs/readme/render.js "$PWD/docs/readme"
const { chromium } = require('playwright');
(async () => {
  const dir = process.argv[2];
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1640, height: 1600 }, deviceScaleFactor: 1 });
  await p.goto('file://' + dir + '/banner.html');
  await p.waitForTimeout(500);
  await (await p.$('#banner')).screenshot({ path: dir + '/banner.png' });
  await (await p.$('#tour')).screenshot({ path: dir + '/tour.png' });
  await b.close();
})();
