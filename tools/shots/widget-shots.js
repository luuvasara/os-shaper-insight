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

// Dashboard widget shots, axe and the no-jump check (2026.11.24a). Lab VM only.
//   SA_PW=<root password> node widget-shots.js <base-url> <outdir> <tag>
//   env: VP=1920x1080,390x844   TILES=1 (also a narrow ~300 px and a wide ~900 px tile at the first viewport;
//        the layout is changed in the page only, never saved)   NOJUMP=<ticks> (after the shots: reload, then
//        wait that many widget ticks of 15 s while the sampler history alternates between the real answer and a
//        short one: drops and marks zeroed, one host left, the line idle; FAIL on any layout-shift entry > 0 or a
//        change of the widget's height)   NEG=1 (negative control for NOJUMP: the fixed heights switched off by a
//        style tag; this run must FAIL)   PW=playwright-core module path
//        VARIANT=upstream (2026.11.25a: the history answers lose "cake_hosts", as with upstream os-cake, so the footer
//        must read as before; default: the VM's own answers, with exact per-host counts when it runs the per-host
//        variant of CAKE; the short NOJUMP answer then has no drops per host either)
// Writes <outdir>/<name>-<tag>.png and <outdir>/report-<tag>.json; exit 1 when the no-jump check failed.
const pw = require(process.env.PW || 'playwright-core');
const fs = require('fs');
const path = require('path');
const axeSource = fs.readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8');

const VPS = (process.env.VP || '1920x1080,390x844').split(',').map((s) => {
  const [w, h] = s.split('x').map(Number);
  return { width: w, height: h };
});
const TILES = process.env.TILES === '1';
const NOJUMP = Number(process.env.NOJUMP || 0);
const NEG = process.env.NEG === '1';
const UPSTREAM = process.env.VARIANT === 'upstream';
// the history answer as upstream os-cake gives it: no exact per-host counts
function variantFix(d) {
  if (UPSTREAM && d) { delete d.cake_hosts; }
  return d;
}

// the widget's grid item, old (2026.11.23c table) or new (graphs)
const ITEM = `(() => { const r = document.querySelector('#sa-w-root, #shaperinsight-container');
  return r ? r.closest('.grid-stack-item') : null; })()`;

async function login(page, base) {
  await page.goto(base + '/');
  await page.fill('#usernamefld', 'root');
  await page.fill('#passwordfld', process.env.SA_PW);
  await Promise.all([page.waitForNavigation(), page.click('button[type=submit], input[type=submit]')]);
}

async function openDashboard(page, base) {
  await page.goto(base + '/ui/core/dashboard', { waitUntil: 'load' });
  await page.waitForFunction(`!!${ITEM}`, null, { timeout: 30000 });
  // first tick done: the old table has rows, the new widget left "Loading"
  await page.waitForFunction(() => {
    const t = document.querySelector('#shaperinsight-table');
    if (t) { return t.textContent.trim().length > 0; }
    const r = document.querySelector('#sa-w-root');
    return r && !r.querySelector('.sa-w-msg') || (r && !/Loading/.test(r.textContent));
  }, null, { timeout: 30000 }).catch(() => {});
  await page.waitForTimeout(3000);
}

async function shotItem(page, file) {
  const h = await page.evaluateHandle(ITEM);
  const el = h.asElement();
  await el.scrollIntoViewIfNeeded();
  await el.screenshot({ path: file });
  return page.evaluate((e) => { const b = e.getBoundingClientRect(); return { w: Math.round(b.width), h: Math.round(b.height) }; }, el);
}

async function axeRun(page) {
  await page.addScriptTag({ content: axeSource });
  return page.evaluate(async (itemExpr) => {
    // itemExpr is this script's own constant ITEM (a selector expression), not page data
    const item = eval(itemExpr);
    const content = document.querySelector('#sa-w-root, #shaperinsight-container');
    const r = await window.axe.run(document, {
      runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice'] },
      rules: { 'target-size': { enabled: true } }
    });
    const inWidget = (n) => {
      const sel = n.target[n.target.length - 1];
      try { const e = document.querySelector(sel); return !!(e && content && content.contains(e)); } catch (x) { return false; }
    };
    const inFrame = (n) => {
      const sel = n.target[n.target.length - 1];
      try { const e = document.querySelector(sel); return !!(e && item && item.contains(e) && !(content && content.contains(e))); } catch (x) { return false; }
    };
    const all = r.violations.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length,
      frame: v.nodes.filter(inFrame).length,
      ours: v.nodes.filter(inWidget).map((n) => n.target.join(' ') + ' :: ' + (n.failureSummary || '').replace(/\s+/g, ' ').slice(0, 200)) }));
    return { all, ours: all.filter((v) => v.ours.length) };
  }, ITEM);
}

async function setTile(page, px) {
  return page.evaluate(({ itemExpr, px }) => {
    const item = eval(itemExpr); // this script's own constant
    const gridEl = item.closest('.grid-stack');
    const grid = gridEl.gridstack;
    const cols = grid.getColumn();
    const colW = gridEl.clientWidth / cols;
    const w = Math.max(2, Math.min(cols, Math.round(px / colW)));
    grid.update(item, { w });
    return { cols, colW: Math.round(colW), w, px: Math.round(w * colW) };
  }, { itemExpr: ITEM, px });
}

(async () => {
  const [base, out, tag] = process.argv.slice(2);
  fs.mkdirSync(out, { recursive: true });
  const launch = { args: ['--ignore-certificate-errors'] };
  if (!process.env.PW && process.env.CHANNEL !== '') { launch.channel = process.env.CHANNEL || 'chrome'; }
  const browser = await pw.chromium.launch(launch);
  const report = { tag, when: new Date().toISOString(), runs: [], nojump: [] };
  let failed = false;
  for (const vp of VPS) {
    const ctx = await browser.newContext({ ignoreHTTPSErrors: true, viewport: vp });
    const page = await ctx.newPage();
    const errors = [];
    page.on('console', (m) => { if (m.type() === 'error') { errors.push(m.text()); } });
    page.on('pageerror', (e) => errors.push(String(e)));
    await login(page, base);
    if (UPSTREAM) {
      await page.route(/\/api\/shaperinsight\/sampler\/history\/\d+/, async (route) => {
        const resp = await route.fetch();
        await route.fulfill({ response: resp, json: variantFix(await resp.json()) });
      });
    }
    const calls = {};
    page.on('response', async (r) => {
      const u = new URL(r.url());
      if (u.pathname.startsWith('/api/shaperinsight/')) {
        const k = u.pathname.replace(/\/\d+$/, '/<n>');
        let size = 0;
        try { size = (await r.body()).length; } catch (e) { /* redirect */ }
        calls[k] = calls[k] || { n: 0, bytes: 0, ms: [] };
        calls[k].n++; calls[k].bytes = size;
        const t = r.request().timing();
        if (t && t.responseEnd > 0) { calls[k].ms.push(Math.round(t.responseEnd)); }
      }
    });
    await openDashboard(page, base);
    const v = `${vp.width}x${vp.height}`;
    const foot = await page.addStyleTag({ content: '.page-foot { position: static !important; }' });
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({ path: path.join(out, `dashboard-${v}-${tag}.png`), fullPage: true });
    await foot.evaluate((el) => el.remove());
    const size = await shotItem(page, path.join(out, `widget-${v}-${tag}.png`));
    const axe = await axeRun(page);
    const run = { viewport: v, widget: size, axe, errors: errors.slice(), calls };
    if (TILES && vp === VPS[0]) {
      run.narrow = await setTile(page, 300);
      await page.waitForTimeout(2500);
      run.narrow.size = await shotItem(page, path.join(out, `widget-narrow-${tag}.png`));
      run.wide = await setTile(page, 900);
      await page.waitForTimeout(2500);
      run.wide.size = await shotItem(page, path.join(out, `widget-wide-${tag}.png`));
    }
    report.runs.push(run);
    console.log(v, 'widget', JSON.stringify(size), 'axe (page)', axe.all.map((x) => `${x.id}(${x.nodes})`).join(' ') || 'none',
      '| core frame', axe.all.filter((x) => x.frame).map((x) => `${x.id}(${x.frame})`).join(' ') || 'none', '| ours', axe.ours.length ? JSON.stringify(axe.ours) : 'none', '| console errors', errors.length,
      run.narrow ? '| narrow ' + JSON.stringify(run.narrow) : '', run.wide ? '| wide ' + JSON.stringify(run.wide) : '');

    if (process.env.STATES === '1') {
      // each non-graph state from a fixture (in the browser only; the VM is not changed): the sentence and its link
      const states = {
        error: { summary: { status: 500 } },
        nopipes: { summary: (d) => Object.assign(d, { pipes: [] }) },
        herror: { history: { status: 500 } },
        off: { history: (d) => Object.assign(d, { enabled: false, running: false }) },
        stopped: { history: (d) => Object.assign(d, { running: false }) },
        empty: { history: (d) => Object.assign(d, { pipes: {}, hosts: {} }) }
      };
      run.states = {};
      for (const [name, fx] of Object.entries(states)) {
        await page.unrouteAll({ behavior: 'ignoreErrors' });
        for (const [kind, re] of [['summary', /\/api\/shaperinsight\/status\/summary/], ['history', /\/api\/shaperinsight\/sampler\/history\/\d+/]]) {
          if (!fx[kind]) { continue; }
          await page.route(re, async (route) => {
            if (typeof fx[kind] !== 'function') { await route.fulfill({ status: fx[kind].status, body: 'fixture' }); return; }
            const resp = await route.fetch();
            await route.fulfill({ response: resp, json: fx[kind](await resp.json()) });
          });
        }
        await openDashboard(page, base);
        await page.waitForTimeout(1500);
        const text = await page.evaluate(() => { const m = document.querySelector('#sa-w-root .sa-w-msg'); return m ? m.innerText : '(graphs)'; });
        await shotItem(page, path.join(out, `state-${name}-${v}-${tag}.png`));
        run.states[name] = text;
        console.log(v, 'state', name, '->', text);
      }
      await page.unrouteAll({ behavior: 'ignoreErrors' });
    }
    if (NOJUMP) {
      let served = 0;
      await page.route(/\/api\/shaperinsight\/sampler\/history\/\d+/, async (route) => {
        const resp = await route.fetch();
        const d = await resp.json();
        served++;
        if (served % 2 === 0) {
          for (const n of Object.keys(d.pipes || {})) {
            const s = d.pipes[n].series || {};
            s.drops = (s.drops || []).map((x) => (x === null ? null : 0));
            s.marks = (s.marks || []).map((x) => (x === null ? null : 0));
            s.bytes = (s.bytes || []).map((x) => (x === null ? null : Math.round(x * 0.02)));
            d.hosts[n] = (d.hosts[n] || []).filter((h) => h[0] !== '').slice(0, 1);
          }
          // the exact per-host counts of the short answer: one host, no drops or marks
          Object.values((d.cake_hosts || {}).pipes || {}).forEach((e) => {
            e.hosts = (e.hosts || []).slice(0, 1).map((h) => Object.assign({}, h, { drops: 0, marks: 0 }));
            e.total = { bytes: (e.total || {}).bytes || 0, drops: 0, marks: 0 };
            e.earlier = { bytes: 0, drops: 0, marks: 0 };
            e.series = [];
          });
        }
        await route.fulfill({ response: resp, json: variantFix(d) });
      });
      if (process.env.FROZEN === '1') {
        // control: the widget's two answers replayed unchanged, so it rewrites nothing; shifts left come from elsewhere
        const keep = {};
        await page.unrouteAll({ behavior: 'ignoreErrors' });
        await page.route(/\/api\/shaperinsight\/(status\/summary|sampler\/history\/\d+)/, async (route) => {
          const k = route.request().url().includes('summary') ? 's' : 'h';
          if (!keep[k]) { const r = await route.fetch(); keep[k] = { body: await r.body(), headers: r.headers() }; }
          served++;
          await route.fulfill({ status: 200, headers: keep[k].headers, body: keep[k].body });
        });
      }
      await page.addInitScript(() => {
        window.__shifts = [];
        new PerformanceObserver((l) => l.getEntries().forEach((e) => {
          if (e.value > 0) {
            window.__shifts.push({ v: e.value, src: (e.sources || []).map((s) => (s.node ? (s.node.className ? String(s.node.className).slice(0, 40) : s.node.nodeName) : 'removed node') +
              ' y ' + Math.round(s.previousRect.y) + '->' + Math.round(s.currentRect.y) + ' h ' + Math.round(s.previousRect.height) + '->' + Math.round(s.currentRect.height)) });
          }
        })).observe({ type: 'layout-shift', buffered: true });
      });
      await openDashboard(page, base);
      if (NEG) {
        await page.addStyleTag({ content: '.sa-w-foot{height:auto!important;-webkit-line-clamp:unset!important}.sa-w-legend li.e{display:none!important}.sa-w-legend{grid-auto-rows:auto!important}' });
      }
      await page.evaluate(`${ITEM}.scrollIntoView({block: 'start'})`);
      await page.waitForTimeout(1000);
      await page.evaluate(() => { window.__shifts = []; });
      const heights = [];
      for (let k = 0; k < NOJUMP; k++) {
        await page.waitForTimeout(15500);
        heights.push(await page.evaluate(`(() => { const i = ${ITEM}; const r = document.querySelector('#sa-w-root');
          return [Math.round(i.getBoundingClientRect().height), Math.round(r.getBoundingClientRect().height), !!r.querySelector('.sa-w-foot') && /stepped in/.test(r.querySelector('.sa-w-foot').textContent)]; })()`));
      }
      const shifts = await page.evaluate(() => window.__shifts);
      const hs = new Set(heights.map((h) => h[0] + '/' + h[1]));
      const ok = shifts.length === 0 && hs.size === 1;
      failed = failed || !ok;
      const res = { viewport: v, neg: NEG, served, heights, shifts: shifts.slice(0, 10), shiftSum: shifts.reduce((a, s) => a + s.v, 0), pass: ok };
      report.nojump.push(res);
      console.log(v, NEG ? 'NEGATIVE' : '', 'no-jump', ok ? 'PASS' : 'FAIL', 'history answers', served, 'heights (tile/root/drops line)',
        JSON.stringify(heights), 'shifts', shifts.length, 'sum', res.shiftSum.toFixed(4));
      await page.screenshot({ path: path.join(out, `nojump-${v}-${tag}.png`) });
    }
    await ctx.close();
  }
  await browser.close();
  fs.writeFileSync(path.join(out, `report-${tag}.json`), JSON.stringify(report, null, 1));
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
