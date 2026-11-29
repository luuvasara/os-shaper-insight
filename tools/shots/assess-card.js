// Copyright (C) 2026 os-shaper-insight contributors
// All rights reserved.
//
// Redistribution and use in source and binary forms, with or without
// modification, are permitted provided that the following conditions are met:
//
// 1. Redistributions of source code must retain the above copyright notice,
//    this list of conditions and the following disclaimer.
//
// 2. Redistributions in binary form must reproduce the above copyright
//    notice, this list of conditions and the following disclaimer in the
//    documentation and/or other materials provided with the distribution.
//
// THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
// INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
// AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
// AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
// OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
// SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
// INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
// CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
// ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
// POSSIBILITY OF SUCH DAMAGE.

// The "Recording settings" card (insight level suggestion) and health check S10, lab VM only (2026-11-23).
//   SA_PW=<root password> node assess-card.js <base-url> <outdir> <tag> [assess.json]
// With assess.json the page's /api/shaperinsight/sampler/assess answer is replaced by that file (in the
// browser only, nothing on the firewall changes): the card then shows another box's numbers, e.g. the
// 12-core fixture of tests/test_sharing.py. Viewports 1400x900 and 390x844. Writes
// <outdir>/<tag>-card-<w>.png, <tag>-s10-<w>.png (STATUS=1) and prints console errors/warnings, HTTP >= 400,
// horizontal overflow and axe violations (card and S10); exits 3 on any.
const fs = require('fs');
const path = require('path');
const pw = require(process.env.PW || 'playwright');
const axeSource = fs.readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8');

async function axe(page, sel) {
  await page.addScriptTag({ content: axeSource });
  return page.evaluate(async (s) => {
    const r = await window.axe.run({ include: [[s]] }, {
      runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice'] },
      rules: { 'target-size': { enabled: true } }
    });
    return r.violations.map((v) => v.id + ' (' + v.impact + ', ' + v.nodes.length + ': ' + v.nodes.slice(0, 3).map((n) => n.target.join(' ')).join(' | ') + ')');
  }, sel);
}

function staticHeaders(page) {
  // fixed header and footer would be painted over an element capture
  return page.evaluate(() => document.querySelectorAll('body *').forEach((el) => {
    const pos = getComputedStyle(el).position;
    if (pos === 'fixed' || pos === 'sticky') { el.style.setProperty('position', 'static', 'important'); }
  }));
}

(async () => {
  const [base, out, tag, fake] = process.argv.slice(2);
  fs.mkdirSync(out, { recursive: true });
  const browser = await pw.chromium.launch({ args: ['--ignore-certificate-errors'] });
  let bad = 0;
  for (const [width, height] of [[1400, 900], [390, 844]]) {
    const msgs = [];
    const ctx = await browser.newContext({ ignoreHTTPSErrors: true, viewport: { width, height } });
    const page = await ctx.newPage();
    page.on('console', (m) => { if (m.type() === 'error' || m.type() === 'warning') { msgs.push(m.type() + ': ' + m.text()); } });
    page.on('pageerror', (e) => msgs.push('pageerror: ' + e.message));
    page.on('response', (r) => { if (r.status() >= 400) { msgs.push('HTTP ' + r.status() + ' ' + r.url()); } });
    if (fake) {
      const body = fs.readFileSync(fake, 'utf8');
      await page.route('**/api/shaperinsight/sampler/assess*', (route) => route.fulfill({ status: 200, contentType: 'application/json', body }));
    }
    await page.goto(base + '/');
    await page.fill('#usernamefld', 'root');
    await page.fill('#passwordfld', process.env.SA_PW);
    await Promise.all([page.waitForNavigation(), page.click('button[type=submit], input[type=submit]')]);
    msgs.length = 0;
    await page.goto(base + '/ui/shaperinsight/sharing', { waitUntil: 'load' });
    await page.waitForSelector('[data-sa-ready="1"]', { timeout: 30000 }).catch(() => msgs.push('not ready in 30 s'));
    await page.evaluate(() => { const d = document.getElementById('sa-rec'); if (d) { d.open = true; } });
    await page.waitForSelector('#sa-assess-tbl .tabulator-row, #sa-assess-tbl li', { timeout: 15000 }).catch(() => msgs.push('assessment table not drawn'));
    await page.waitForTimeout(1200);
    const info = await page.evaluate(() => ({
      overflowX: document.documentElement.scrollWidth > window.innerWidth,
      suggest: ((document.querySelector('.sa-assess h3') || {}).innerText || '').trim(),
      // the table (desktop) or, from 2026.11.23b on a phone, the list
      rows: Array.from(document.querySelectorAll('#sa-assess-tbl .tabulator-row')).map((r) =>
        Array.from(r.querySelectorAll('.tabulator-cell')).map((c) => c.innerText.replace(/\s+/g, ' ').trim()).join(' | '))
        .concat(Array.from(document.querySelectorAll('#sa-assess-tbl li')).map((li) => li.innerText.replace(/\s+/g, ' ').trim()))
    }));
    await staticHeaders(page);
    await page.locator('#sa-rec').scrollIntoViewIfNeeded();
    await page.locator('#sa-rec').screenshot({ path: path.join(out, tag + '-card-' + width + '.png') });
    const ax = await axe(page, '#sa-rec');
    let s10 = '';
    let ax10 = [];
    if (process.env.STATUS === '1') {
      await page.goto(base + '/ui/shaperinsight/');
      await page.waitForSelector('#sa-health details.sa-check', { timeout: 60000 });
      await page.waitForTimeout(1500);
      const check = page.locator('#sa-health details.sa-check', { has: page.locator('.sa-check-id', { hasText: /^S10$/ }) });
      await check.evaluate((d) => { d.open = true; });
      await page.waitForTimeout(400);
      await staticHeaders(page);
      await check.scrollIntoViewIfNeeded();
      await check.screenshot({ path: path.join(out, tag + '-s10-' + width + '.png') });
      s10 = await check.evaluate((d) => Array.from(d.querySelectorAll('li')).map((li) => li.innerText.replace(/\s+/g, ' ')).join('\n      '));
      await check.evaluate((d) => { d.id = 'sa-shot-s10'; });
      ax10 = await axe(page, '#sa-shot-s10');
    }
    const n = msgs.length + ax.length + ax10.length + (info.overflowX ? 1 : 0);
    bad += n;
    console.log(tag + ' ' + width + 'x' + height + ': ' + info.suggest + '; console errors/warnings + HTTP>=400: ' + msgs.length +
      (msgs.length ? '\n    ' + msgs.join('\n    ') : '') + '; horizontal overflow: ' + info.overflowX +
      '; axe card: ' + (ax.length ? ax.join('; ') : '0') + (process.env.STATUS === '1' ? '; axe S10: ' + (ax10.length ? ax10.join('; ') : '0') : '') +
      '\n    ' + info.rows.join('\n    ') + (s10 ? '\n    S10:\n      ' + s10 : ''));
    await ctx.close();
  }
  await browser.close();
  process.exit(bad ? 3 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
