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

// Sharing page: a refresh must never move the page (2026.11.23c). Lab VM only.
//   SA_PW=<root password> node no-jump.js <base-url> <outdir> <tag> [what]
//     what: "all" (default: every combination the page lists, SAviews.combos()) or "l2:g4+g5,l4:g3"
//   env: VP=1400x900,390x844   POLLS=6 (refreshes after the scroll)   NEG=1 (negative control: the page is
//        loaded with window.SA_STEADY = false, the fix off; this run must FAIL)   SHOTS="l2:g4+g5" (viewport
//        screenshots after every refresh + a before/after strip for these combinations)
//        PW=playwright (module to load; default playwright-core with the system Chrome, CHANNEL= for none)
// The sampler's history, names, MACs and priorities come from a fixture that alternates between a short
// answer (idle line, 3 coloured hosts with short names, no limited period, no drops, a short status line)
// and a long one (line limiting, 8 coloured hosts with long names, 4 limited periods, drops in every class,
// 20 hosts sending now, every optional clause of the status line). Every host of the window stays in the
// "every host" list (a host idle now still has history in the window), as the sampler sends it.
// Per run: the page is opened with ?layout=&graphs= (link view, nothing remembered), scrolled to the middle,
// then refreshed POLLS times (SAviews.refresh(), the page's own poll path). It FAILS when the browser reports
// any layout shift (PerformanceObserver 'layout-shift', value > 0) or window.scrollY changes.
// Writes <outdir>/report-<tag>.json and prints one line per run; exit 1 when any run failed.
//
// Status page (2026.11.24b): what = "status". The page's 5 s reading (status/get) comes from a fixture that
// alternates a short answer (OK, no error, fresh read, one pipe's CAKE instance missing, small counters) and a
// long one (problems, a long summary, two source errors, shared cache, every instance, 12-digit counters,
// readings above the payload cap). The page has seen both answers once (PRIME=2 readings) before it is scrolled
// (middle, or top with WHERE=top) and watched over POLLS more readings (SAstatus.refresh(), the timer's path).
// A part may grow the first time a longer content arrives and is then held; that first growth is not periodic.
// PRIME=1 watches from the second reading on (the stricter variant, reported too).
// SWEEP=250 checks every 250 px from the top to the bottom (POLLS readings at each place) and names the places that
// moved and the parts that changed height there (above, in or below the view).
// what = "chart": the live graph at load, reading 1 and reading 2 (see runChart).
// VARIANT=perhost (2026.11.25a): the answers carry what the per-host variant of CAKE adds: the history's exact
// per-host counts ("cake_hosts": long answer 8 hosts with drops and marks, earlier hosts, per-row series; short
// answer no drops), and the status reading's "cake_variant" (long: per-host counters not readable, short: on).
// Default (VARIANT=upstream): neither, as with upstream os-cake, so the pages must read as before.
// Bufferbloat page: what = "bufferbloat": a running test (bufferbloat/status every 1 s, samples growing, the
// phase line changing) watched for POLLS seconds.
const pw = require(process.env.PW || 'playwright-core');
const fs = require('fs');
const path = require('path');

const VPS = (process.env.VP || '1400x900,390x844').split(',').map((s) => {
  const [w, h] = s.split('x').map(Number);
  return { width: w, height: h };
});
const POLLS = Number(process.env.POLLS || 6);
const NEG = process.env.NEG === '1';
const SHOTS = (process.env.SHOTS || '').split(',').filter(Boolean);
const PERHOST = process.env.VARIANT === 'perhost';

/* ------------------------------------------------------------------ the fixture */
const STEP = 10, N = 360, CAP = 874e6, BW = 900e6;
const IPS = Array.from({ length: 20 }, (_, i) => '192.168.1.' + (20 + i));
IPS[19] = '2001:db8:4a1f:77:1c2e:9a3b:5d10:fe21';
const NAMES = {};
IPS.forEach((ip, i) => { NAMES[ip] = i < 3 ? ['tv', 'nas', 'pc'][i] : 'living-room-media-server-' + i + '.home.example'; });
let t0 = Math.floor(Date.now() / 1000 / STEP) * STEP;
let served = 0;

function wave(i, base, amp, k) { return Math.max(0, base + amp * Math.sin(i / (7 + k))); }
function history(long, all, nowS) {
  const start = nowS - (N - 1) * STEP;
  const busyRow = (i) => long && (i >= N - 30 || [[40, 70], [120, 150], [200, 215], [260, 300]].some(([a, b]) => i >= a && i < b));
  const pipe = (n, cap, bw, desc, factor) => {
    const bits = Array.from({ length: N }, (_, i) => busyRow(i) ? cap * 0.97 : cap * (long ? 0.3 : 0.04) * factor * (1 + 0.2 * Math.sin(i / 9)));
    const drops = bits.map((v, i) => busyRow(i) ? 6 + (i % 5) : 0);
    const tins = ['Bulk', 'Best Effort', 'Video', 'Voice'];
    const share = [0.55, 0.35, 0.07, 0.03];
    const ts = {};
    tins.forEach((_, k) => {
      ts['t' + k + 'b'] = bits.map((v) => v * share[k]);
      ts['t' + k + 'd'] = drops.map((d) => long ? d * (k === 0 ? 0.9 : 0.034) : 0);
    });
    return {
      description: desc, where: ['vtnet1'], start, step: STEP, payload_cap: cap, bandwidth: bw, overhead: 44, cake: true, diffserv: 2,
      series: { bytes: bits, drops, marks: drops.map((d) => d / 3), delay: bits.map((v) => v / cap * 4), backlog: bits.map(() => 0) },
      cap_rows: bits.map(() => cap), tins, tin_series: ts,
      latest_tins: tins.map((_, k) => [bits[N - 1] * share[k] / 8 * 10, (long ? 40 : 0) * (k === 0 ? 1 : 0.05), long ? 3 : 0, long ? 12 : 0]),
      bulk: long ? { state: 'yielding', text: 'Bulk is yielding: the backup box sends 58 % of the line in Bulk and gives way within a second when anything else wants the line.', floor_text: 'It keeps at least 1/16 of the cap (55 Mbit/s).' }
        : { state: 'idle', text: 'Bulk is idle.' },
      above_cap: 0
    };
  };
  const pipes = { 10000: pipe('10000', CAP, BW, 'Download', 1), 10001: pipe('10001', CAP / 9, BW / 9, 'Upload', 1) };
  const hosts = {}, hostsAll = {}, other = {}, method = {};
  Object.keys(pipes).forEach((n) => {
    const bits = pipes[n].series.bytes;
    const series = IPS.map((ip, k) => bits.map((v, i) => {
      /* every host has traffic somewhere in the window; in the newest step 3 send (short) or all 20 (long) */
      const now = i >= N - 3;
      if (now && !long && k >= 3) { return 0; }
      return v * (k < 3 ? 0.18 : 0.02) * (0.6 + 0.4 * Math.abs(Math.sin(i / (5 + k))));
    }));
    const named = long ? 8 : 3;
    hosts[n] = IPS.slice(0, named).map((ip, k) => [ip, series[k]]);
    const rest = bits.map((_, i) => series.slice(named).reduce((s, x) => s + x[i], 0));
    hosts[n].push(['', rest]);
    other[n] = { seen: IPS.length - named, sending: long ? IPS.length - named : 0 };
    method[n] = {};
    IPS.forEach((ip, k) => { method[n][ip] = k % 4 === 3 ? { fair: 0.4 } : { exact: 1 }; });
    hostsAll[n] = IPS.map((ip, k) => [ip, series[k]]);
  });
  const d = {
    now: nowS, window: 3600, step: STEP, hosts_shown: 8, hosts_since: start - 3600, hosts_keep_s: 21600,
    hosts_store: { mode: 'every', top: 16, ceiling: 2000, pipes: { 10000: { complete: true }, 10001: { complete: true } } },
    state: 'running', enabled: true, pipes, hosts, hosts_other: other, hosts_method: method, hosts_offered: {},
    cost: long ? { cpu_ms_per_sample: 1234, states: 48213, hosts_every_s: 30, rss_kb: 61234, rss_peak_kb: 80345, rrd_bytes: 45678901, ring_bytes: 12345678,
      hosts_over: { 10000: 2400 }, hosts_paused: 'more than 50,000 pf states for 3 samples in a row' }
      : { cpu_ms_per_sample: 9, states: 120, rss_kb: 20000, rss_peak_kb: 21000, rrd_bytes: 4000000, ring_bytes: 10000 },
    watchdog: long ? { count: 3, last: nowS - 600 } : {}
  };
  if (all) { d.hosts_all = hostsAll; }
  if (PERHOST) {
    d.cake_hosts = { state: 'on', resets: 0, why: {}, keep_s: 21600, window: 3600, pipes: {} };
    Object.keys(pipes).forEach((n) => {
      const drops = pipes[n].series.drops;
      const hostsE = IPS.slice(0, long ? 8 : 3).map((ip, k) => {
        const dr = long ? Math.round(52000 / (k + 1)) : 0, mk = long && k % 2 ? 1300 : 0;
        return { addr: ip, bytes: Math.round(4e9 / (k + 1)), drops: dr, marks: mk, shared: 0, tins: { 0: [Math.round(4e9 / (k + 1)), dr, mk] } };
      });
      const earlier = long ? { bytes: 123456, drops: 377, marks: 12 } : { bytes: 0, drops: 0, marks: 0 };
      const total = { bytes: hostsE.reduce((a, h) => a + h.bytes, 0) + earlier.bytes, drops: hostsE.reduce((a, h) => a + h.drops, 0) + earlier.drops,
        marks: hostsE.reduce((a, h) => a + h.marks, 0) + earlier.marks };
      const series = long ? IPS.slice(0, 5).map((ip, k) => [ip, drops.map((x) => x / (k + 2)), drops.map((x) => (k % 2 ? x / 20 : 0))])
        .concat([['', drops.map((x) => x / 10), drops.map(() => 0)]]) : [];
      d.cake_hosts.pipes[n] = { covered_s: N * STEP, first: start, hosts: hostsE, rest: { bytes: 0, drops: 0, marks: 0 }, rest_hosts: 0, earlier, total, series };
    });
  }
  return d;
}
const DEVICES = { devices: IPS.map((ip) => ({ address: ip, hostname: NAMES[ip] })), aliases: [] };
const HOSTINFO = { hosts: Object.fromEntries(IPS.map((ip, k) => [ip, { mac: '02:00:00:00:00:' + (16 + k).toString(16), vendor: k % 2 ? 'Long Vendor Name Industries Co., Ltd.' : '', random: k % 2 === 0 }])) };
const PRIO = { classes: [{ class: 'background', tin: 'Bulk', members: [{ target: '192.168.1.21', addresses: ['192.168.1.21/32'] }] }] };


/* ------------------------------------------------------------------ the status page fixture (2026.11.24b) */
function tinsOf(sched, inst, big) {
  return ['Best Effort', 'Bulk', 'Video', 'Voice'].map((name, k) => ({ sched, inst, diffserv: 2, tin: k, name,
    pkts: big ? 733889336123 + k : (k < 2 ? 1420 + k : 0), bytes: big ? 131416749732123 + k : (k < 2 ? 164309 : 0),
    drops: big ? 5571715123 : (k === 1 ? 5 : 0), marks: big ? 1429212 : 0, ack_drops: 0, backlog: big ? 10240 : 0, backlog_bytes: 0,
    sparse: big ? 1234 : 0, bulk: big ? 987 : 0, peak_delay: big ? 123456 : 197, avg_delay: big ? 98765 : 3, base_delay: big ? 4567 : 3 }));
}
let statusTs = Date.now() / 1000;
let statusBytes = 1e9;
function statusAnswer(long) {
  statusTs += 5;
  statusBytes += long ? 9e9 : 1e6;     /* the long reading carries far more than the cap: "above the payload cap" */
  const pipe = (num, desc, cake, level, text) => ({ number: num, uuid: '00000000-0000-4000-8000-0000000' + num, description: desc, enabled: true,
    bandwidth_config: 900e6, bandwidth_kernel: 900e6, intended: cake ? 'CAKE' : 'WF2Q+', loaded: cake ? 'CAKE' : 'WF2Q+', kernel_params: '', mask: 'none',
    cake_entry: cake, rules_via_queue: 5, rules_direct: 0,
    instances: !cake ? [] : (num === 10001 && !long ? [] : [{ inst: num === 10000 ? 0 : 1, tins: tinsOf(num, num === 10000 ? 0 : 1, long) }]),
    intended_words: cake ? '{{term:cake|CAKE}}' : 'WF2Q+', loaded_words: cake ? '{{term:cake|CAKE}}' : 'WF2Q+',
    sched_why: cake ? 'Your CAKE entry replaces the pipe scheduler with {{term:cake}}.' : 'Chosen in your pipe settings.',
    level, claim: cake ? 'cake-active' : '', text });
  const okText = '{{term:cake}} is really running on this pipe (the kernel reports scheduler type CAKE).';
  /* 2026.11.25c/d: Module and timing rows come from the backend (lib/specs.module_rows), each with its source; the long
     answer changes the values (host lines, the per-host counters' state and reason) as a real poll can */
  const hostReason = long ? 'Per-host counters are on, but the statistics carry no host lines although CAKE passed traffic. Host lines go only to a reader allowed to administer dummynet (root): this happens when the reader lacks that right, or no packet passed since they were switched on.'
    : 'Per-host counters are on: drops, ECN marks and sent bytes per host are CAKE\'s own exact counts, read every 10 s by the history sampler.';
  const row = (item, badges, text, source, links) => ({ item, badges, text, source, claim: '', links: links || [] });
  const moduleRows = [
    row('os-cake plugin', [['ok', 'installed']], 'os-cake ' + (PERHOST ? '2026.11.25a' : '1.4.17') + ', version file /usr/local/opnsense/version/cake (product_version ' + (PERHOST ? '2026.11.25a' : '1.4.17') + ', product_hash 65b08c8a6)', 'pkg query os-cake; /usr/local/opnsense/version/cake'),
    row('CAKE kernel module', [['ok', 'loaded'], ['ok', 'usable on this kernel']], 'dummynet_st.ko loaded from /boot/modules/dummynet_st.ko (size 1b940 = 112960 bytes, kld id ' + (long ? 44 : 43) + '), installed by package dummynet-st ' + (PERHOST ? '2026.11.25a' : '1.0.17') + '.', '/sbin/kldstat -v -n dummynet_st.ko; pkg which /boot/modules/dummynet_st.ko'),
    row('dummynet.ko check', [], '/boot/kernel/dummynet.ko SHA256 9e41ffea…; cake-kmod recorded 9e41ffea… (/usr/local/libexec/cake/dummynet.sha256): match. os-cake says: match', 'sha256 of /boot/kernel/dummynet.ko; /usr/local/libexec/cake/dummynet.sha256; os-cake status.py'),
    row('Loaded modules', [], 'ipfw.ko, dummynet_st.ko', 'kldstat'),
    PERHOST ? row('Which CAKE', [['ok', 'per-host variant']], 'per-host variant 2026.11.25a, based on opnsense-cake v1.5.17 (cake-kmod 1.5.17, dummynet-st 1.0.17, os-cake 1.4.17) (package dummynet-st: "dummynet with CAKE and sub-tick release, for os-cake (per-host counters variant)"). CAKE also counts drops, ECN marks and sent bytes per host, so the per-host drops on the sharing page and the dashboard are exact counts, not estimates.', '/usr/local/opnsense/version/cake (product_version, product_website); pkg query; Shaper Insight\'s base-release table (lib/specs.py)', [{ url: 'https://github.com/pletch/opnsense-cake/releases/tag/v1.5.17', label: 'v1.5.17 release' }, { url: 'https://github.com/pletch/opnsense-cake', label: 'os-cake website' }])
      : row('Which CAKE', [['info', 'upstream']], 'upstream os-cake 1.4.17 (cake-kmod 1.5.17, dummynet-st 1.0.17) (package dummynet-st: "dummynet with CAKE and sub-tick release, for os-cake"). CAKE counts drops and ECN marks per class (tin), not per host, so per-host numbers on the sharing page are an estimate from the connection states. Ex.: the busiest host while CAKE dropped is named, not counted.', '/usr/local/opnsense/version/cake (product_version, product_website); pkg query; sysctl net.inet.ip.dummynet.cake.host_stats absent', [{ url: 'https://github.com/pletch/opnsense-cake/releases/tag/v1.5.17', label: 'v1.5.17 release' }, { url: 'https://github.com/pletch/opnsense-cake', label: 'os-cake website' }]),
    ...(PERHOST ? [row('Per-host counters', [[long ? 'warn' : 'ok', long ? 'not readable' : 'on']], 'sysctl net.inet.ip.dummynet.cake.host_stats = 1; the last read had ' + (long ? 0 : 12) + ' host lines. ' + hostReason, 'sysctl -ie net.inet.ip.dummynet.cake.host_stats; sysctl -in net.inet.ip.dummynet.cake.stats (host lines)')] : []),
    row('kern.hz (timer)', [['ok', 'fine']], 'sysctl kern.hz = 1000', 'sysctl -ie kern.hz')];
  const pipes = [pipe(10000, 'Download', true, 'ok', okText), pipe(10001, 'Upload', true, 'ok', okText),
    pipe(10002, 'Control up', false, 'ok', 'Runs WF2Q+, as configured (no CAKE entry for this pipe).'),
    pipe(10003, 'Control down', false, 'ok', 'Runs WF2Q+, as configured (no CAKE entry for this pipe).')];
  const diff = [];
  pipes.forEach((p) => {
    diff.push({ object: 'pipe ' + p.number + ' "' + p.description + '"', field: 'rate (shaping limit)', intended: '900 Mbit/s', loaded: '900 Mbit/s', level: 'ok', claim: '', text: 'Matches: the kernel limits this pipe to 900 Mbit/s, as configured.' });
    diff.push({ object: 'pipe ' + p.number + ' "' + p.description + '"', field: 'scheduler', intended: p.intended, loaded: p.loaded, level: 'ok', claim: '', text: 'Matches: the kernel runs ' + p.loaded + ' on this pipe, as configured.' });
  });
  const rp = {};
  pipes.forEach((p) => { rp[p.number] = { bytes: p.number < 10002 ? statusBytes : 84376, pkts: 924, drops: 0, marks: 0, avg_delay_us: long ? 22671 : 114,
    peak_delay_us: long ? 23706 : 198, ts: statusTs, bandwidth: 900e6, payload_cap: 875e6 }; });
  return {
    summary: long ? { level: 'warn', problems: 3, text: '{{term:cake}} is running on both pipes that have a CAKE entry, but the kernel lists objects that are no longer configured, ' +
        'two settings have no effect with the chosen scheduler, and the history sampler missed its last three samples while the firewall was busy (2 other active pipes use their own scheduler, for example a small control lane).' }
      : { level: 'ok', problems: 0, text: '{{term:cake}} is running on both pipes.' },
    module: { installed: true, loaded: true, usable: true, reason: '', dummynet: 'match', builtin: false, warnings: [], modules: ['ipfw.ko', 'dummynet_st.ko'] },
    module_rows: moduleRows,
    pipes, diff, ignored: [], tunables: [], sysctl: { 'kern.hz': '1000' }, stats_available: true, generated: Math.floor(statusTs), cached: long,
    versions: {}, config_error: '', errors: long ? ['dnctl did not answer within 5 s (the counters are from the previous reading)', 'os-cake status: no reply from configd'] : [],
    rates: { ts: statusTs, pipes: rp }, apply: null, timing: {}, elapsed_ms: 12,
    ...(PERHOST ? { cake_variant: 'perhost', host_stats: long ? 'unreadable' : 'on',
      host_stats_info: { variant: 'perhost', host_stats: long ? 'unreadable' : 'on', usable: !long, os_cake: '2026.11.25a',
        reason: long ? 'Per-host counters are on, but the statistics carry no host lines although CAKE passed traffic. Host lines go only to a reader allowed to administer dummynet (root): this happens when the reader lacks that right, or no packet passed since they were switched on.'
          : 'Per-host counters are on: drops, ECN marks and sent bytes per host are CAKE\'s own exact counts, read every 10 s by the history sampler.' } }
      : { cake_variant: 'upstream', host_stats: 'absent', host_stats_info: { variant: 'upstream', host_stats: 'absent', usable: false, os_cake: '1.4.17',
        reason: 'The installed CAKE counts drops and ECN marks per class (tin), not per host: per-host numbers on these pages are estimates from the connection states.' } })
  };
}
let bbT = 0;
function bbAnswer() {
  bbT += 1;
  const phases = [{ name: 'idle', seconds: 10 }, { name: 'download', seconds: 15 }, { name: 'upload', seconds: 15 }, { name: 'both', seconds: 15 }];
  const n = Math.min(55, 5 + bbT);
  const rows = Array.from({ length: n }, (_, t) => t);
  const phase = n < 10 ? 'idle' : n < 25 ? 'download' : n < 40 ? 'upload' : 'both';
  return { state: 'running', phase, elapsed: n, total: 55, interface: 'WAN', gateway: '10.98.0.1', targets: ['10.98.0.1', '1.1.1.1', '9.9.9.9'], phases,
    samples: { rates: rows.map((t) => ({ t, down: (t % 7) * 100, up: (t % 5) * 10 })),
      latency: rows.map((t) => ({ t, '10.98.0.1': 1 + t % 3, '1.1.1.1': 10 + (t % 9) * 4, '9.9.9.9': 12 + (t % 4) })),
      cake: rows.map((t) => ({ t, tins: { '10000/Best Effort': { mbit: 100 + t, delay_ms: t % 6, drops: t % 3 }, '10001/Bulk': { mbit: 10, delay_ms: 2, drops: 0 } } })) } };
}

/* ------------------------------------------------------------------ the run */
async function waitPoll(page, before) {
  for (let k = 0; k < 100 && served <= before; k++) { await page.waitForTimeout(100); }
  /* the answer is drawn, Tabulator renders, charts draw: let two frames and a second pass */
  await page.waitForTimeout(1500);
  await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
}

async function strip(browser, a, b, lines, outFile, title) {
  const p = await browser.newPage({ viewport: { width: 1200, height: 800 } });
  const img = (f) => 'data:image/png;base64,' + fs.readFileSync(f).toString('base64');
  const svgLines = lines.map((y) => '<line x1="0" x2="100%" y1="' + y + '" y2="' + y + '" stroke="#d00" stroke-width="2" stroke-dasharray="6 4"/>').join('');
  await p.setContent('<html><body style="margin:0;font:14px sans-serif;background:#fff"><p style="margin:6px">' + title + '</p><div style="display:flex;gap:12px">' +
    ['refresh 1 (short answer)', 'refresh 2 (long answer)'].map((t, k) => '<figure style="margin:0;position:relative"><figcaption>' + t + '</figcaption><div style="position:relative">' +
      '<img src="' + img(k ? b : a) + '" style="display:block;width:560px;border:1px solid #888">' +
      '<svg style="position:absolute;left:0;top:0;width:560px;height:100%" viewBox="0 0 VW VH" preserveAspectRatio="none">' + svgLines + '</svg></div></figure>').join('') + '</div></body></html>');
  await p.evaluate(() => {
    document.querySelectorAll('svg').forEach((s) => {
      const im = s.parentNode.querySelector('img');
      s.setAttribute('viewBox', '0 0 ' + im.naturalWidth + ' ' + im.naturalHeight);
      s.style.height = im.clientHeight + 'px';
    });
  });
  await p.screenshot({ path: outFile, fullPage: true });
  await p.close();
}


/* status page runs count the status readings only (the history route also counts in `served`) */
let stServed = 0;
async function waitReading(page, kind, before) {
  const count = () => (kind === 'bufferbloat' ? served : stServed);
  for (let k = 0; k < 100 && count() <= before; k++) { await page.waitForTimeout(100); }
  await page.waitForTimeout(1500);
  await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
}
async function nextReading(page, kind) {
  const before = kind === 'bufferbloat' ? served : stServed;
  /* 2026.11.24a has no SAstatus: its own 5 s timer brings the next reading */
  if (kind !== 'bufferbloat') { await page.evaluate(() => { if (window.SAstatus) { window.SAstatus.refresh(); } }); }
  await waitReading(page, kind, before);
}
function observeShifts(page) {
  return page.evaluate(() => {
    window.__ls = [];
    if (window.__lsObs) { window.__lsObs.disconnect(); }
    window.__lsObs = new PerformanceObserver((l) => {
      for (const e of l.getEntries()) {
        window.__ls.push({ t: Math.round(e.startTime), v: e.value, src: (e.sources || []).slice(0, 4).map((s) => {
          const n = s.node && (s.node.nodeType === 1 ? s.node : s.node.parentElement);
          const named = n && n.closest('[id]');
          const id = (named ? '#' + named.id + ' ' : '') + (n ? n.tagName.toLowerCase() + (typeof n.className === 'string' && n.className ? '.' + n.className.split(' ')[0] : '') : '?');
          return id + ' x ' + Math.round(s.previousRect.x) + '->' + Math.round(s.currentRect.x) + ' y ' + Math.round(s.previousRect.y) + '->' + Math.round(s.currentRect.y) +
            ' w ' + Math.round(s.previousRect.width) + '->' + Math.round(s.currentRect.width) + ' h ' + Math.round(s.previousRect.height) + '->' + Math.round(s.currentRect.height);
        }) });
      }
    });
    window.__lsObs.observe({ type: 'layout-shift', buffered: false });
  });
}
/* the parts of the status page, their page y and height: which changed, above or inside the view */
const PARTS = ['.sa-head', '#sa-summary', '#sa-errors', '#sa-pipes', '.sa-chart-box', '#sa-chart-flag', '#sa-chart-empty', '#sa-diff', '#sa-ignored',
  '#sa-health', '#sa-tins', '#sa-shares', '#sa-module'];
function partBoxes(page) {
  return page.evaluate((parts) => parts.map((q) => {
    const e = document.querySelector(q);
    if (!e) { return [q, null, null]; }
    const r = e.getBoundingClientRect();
    return [q, Math.round(r.top + scrollY), Math.round(r.height * 10) / 10, e.offsetParent !== null || getComputedStyle(e).display !== 'none'];
  }), PARTS);
}
function partChanges(a, b, y, vh) {
  const out = [];
  a.forEach((p, i) => {
    const q = b[i];
    if (p[2] !== q[2] || p[1] !== q[1]) {
      const where = q[1] + q[2] <= y ? 'above the view' : q[1] >= y + vh ? 'below the view' : 'in the view';
      out.push(p[0] + ' h ' + p[2] + '->' + q[2] + ' at y ' + q[1] + ' (' + where + ')');
    }
  });
  return out;
}

/* one run on the status or bufferbloat page; same measurement as the sharing runs.
   SWEEP=<px> (status): instead of one place, every SWEEP px from the top to the bottom, POLLS readings at each */
async function runPage(page, base, kind, vp, out, tag, shoot) {
  const errors = [];
  const onCon = (m) => { if (m.type() === 'error') { errors.push(m.text()); } };
  const onErr = (e) => errors.push('pageerror: ' + e.message);
  page.on('console', onCon); page.on('pageerror', onErr);
  served = 0; stServed = 0;
  const where = process.env.WHERE || 'middle';
  const prime = Number(process.env.PRIME || 2);
  const sweep = kind === 'status' ? Number(process.env.SWEEP || 0) : 0;
  await page.goto(base + (kind === 'bufferbloat' ? '/ui/shaperinsight/bufferbloat' : '/ui/shaperinsight/'), { waitUntil: 'load' });
  if (kind === 'status') {
    await page.waitForSelector('[data-sa-ready="1"]', { timeout: 30000 });
    await waitReading(page, kind, 0);
    /* health checks and the devices list load once after the first reading: let them land */
    await page.waitForTimeout(2500);
    while (stServed < prime) { await nextReading(page, kind); }
  } else {
    await page.waitForSelector('#sa-bb-progress', { state: 'visible', timeout: 30000 });
    await page.waitForTimeout(2500);
  }
  const H = await page.evaluate(() => document.documentElement.scrollHeight - innerHeight);
  const spots = sweep ? Array.from({ length: Math.floor(H / sweep) + 1 }, (_, k) => k * sweep).concat(H % sweep ? [H] : [])
    : [where === 'top' ? 0 : Math.round(H / 2)];
  const tagc = tag + '-' + kind + '-' + (sweep ? 'sweep' : where) + '-' + vp.width;
  const spotRuns = [];
  const allLs = [];
  let frames = [], guide = [];
  for (const target of spots) {
    const y0 = await page.evaluate((y) => { window.scrollTo(0, y); return window.scrollY; }, target);
    await page.waitForTimeout(400);
    await observeShifts(page);
    if (shoot && !sweep) {
      const f = path.join(out, tagc + '-p0.png'); await page.screenshot({ path: f }); frames.push(f);
      guide = await page.evaluate(() => Array.from(document.querySelectorAll('.sa-section h2, .sa-section h3, canvas, .content-box h2'))
        .map((e) => Math.round(e.getBoundingClientRect().top)).filter((y) => y > 0 && y < innerHeight).slice(0, 8));
    }
    const ys = [y0], hs = [await page.evaluate(() => document.documentElement.scrollHeight)];
    let parts = kind === 'status' ? await partBoxes(page) : null;
    const changed = [];
    for (let k = 1; k <= POLLS; k++) {
      await nextReading(page, kind);
      if (kind === 'bufferbloat') { await page.waitForTimeout(500); }
      const y = await page.evaluate(() => window.scrollY);
      ys.push(y);
      hs.push(await page.evaluate(() => document.documentElement.scrollHeight));
      if (parts) {
        const now = await partBoxes(page);
        partChanges(parts, now, ys[k - 1], vp.height).forEach((c) => changed.push('reading ' + k + ': ' + c));
        parts = now;
      }
      if (shoot && !sweep) { const f = path.join(out, tagc + '-p' + k + '.png'); await page.screenshot({ path: f }); frames.push(f); }
    }
    const ls = await page.evaluate(() => window.__ls);
    allLs.push(...ls);
    const ok = !ls.some((e) => e.v > 0) && !ys.some((y) => y !== y0);
    spotRuns.push({ at: target, ok, scrollY: ys, height: hs, shifts: ls.length, cls_sum: Number(ls.reduce((a, e) => a + e.v, 0).toFixed(4)),
      sources: ls.slice(0, 4).map((e) => e.src.join(' | ')), changed: changed.slice(0, 8) });
    if (sweep) {
      const r = spotRuns[spotRuns.length - 1];
      console.log('   ' + (ok ? 'still ' : 'MOVED ') + vp.width + ' at ' + target + ': scrollY ' + Array.from(new Set(ys)).join('/') + ' shifts ' + r.shifts +
        ' sum ' + r.cls_sum + (ok ? '' : (r.changed.length ? '; changed: ' + r.changed.slice(0, 3).join('; ') : '') + (r.sources[0] ? '; shift: ' + r.sources[0] : '')));
    }
  }
  const sum = allLs.reduce((a, e) => a + e.v, 0), max = allLs.reduce((m, e) => Math.max(m, e.v), 0);
  const ok = spotRuns.every((r) => r.ok);
  const run = { combo: kind + ' ' + (sweep ? 'sweep ' + sweep + ' px' : where) + (kind === 'status' ? ' prime ' + prime : ''), vp: vp.width + 'x' + vp.height, ok,
    shifts: allLs.length, cls_sum: Number(sum.toFixed(4)), max: Number(max.toFixed(4)), spots: spotRuns,
    moved_at: spotRuns.filter((r) => !r.ok).map((r) => r.at), errors };
  const one = spotRuns[0];
  console.log((ok ? 'PASS ' : 'FAIL ') + run.combo + ' ' + run.vp + ' shifts ' + allLs.length + ' sum ' + run.cls_sum + ' max ' + run.max +
    (sweep ? ' places ' + (spotRuns.length - run.moved_at.length) + '/' + spotRuns.length + ' still' + (run.moved_at.length ? ', moved at ' + run.moved_at.join(',') : '')
      : ' scrollY ' + Array.from(new Set(one.scrollY)).join('/') + ' height ' + Array.from(new Set(one.height)).join('/')) +
    (errors.length ? ' console errors ' + errors.length + ': ' + errors.slice(0, 2).join(' | ') : '') +
    (ok || sweep ? '' : '\n     first sources: ' + (one.sources.slice(0, 3).join(' || ') || '(scroll only)') + (one.changed.length ? '\n     changed: ' + one.changed.slice(0, 4).join('; ') : '')));
  if (shoot && !sweep) {
    await page.screenshot({ path: path.join(out, tagc + '-full.png'), fullPage: true });
    if (frames.length > 2) {
      await strip(page.context().browser(), frames[1], frames[2], guide, path.join(out, tagc + '-strip.png'),
        tag + ' ' + run.combo + ' at ' + run.vp + ': the dashed lines mark where headings and charts were before reading 1');
    }
  }
  page.off('console', onCon); page.off('pageerror', onErr);
  return run;
}

/* status page, the live graph (2026.11.24a: empty on load, a few points at the left edge after the first
   reading, the whole width after the second). With stored history available, the graph must cover its whole
   10-minute window from the first paint, keep that window (x max - min = 600 s), end at the right edge and show at
   least 2 time labels, at every reading. Frames of the graph at load (first reading), reading 1 and reading 2 go to <outdir>. */
async function runChart(page, base, vp, out, tag) {
  stServed = 0; served = 0;
  await page.goto(base + '/ui/shaperinsight/', { waitUntil: 'load' });
  await page.waitForSelector('[data-sa-ready="1"]', { timeout: 30000 });
  await page.waitForTimeout(1200);
  const box = page.locator('.sa-chart-box').first();
  await box.scrollIntoViewIfNeeded();
  const stages = [];
  for (let k = 0; k <= 2; k++) {
    if (k) { await nextReading(page, 'status'); }
    const g = await page.evaluate(() => {
      const c = window.Chart && Chart.getChart('sa-chart');
      if (!c || !c.chartArea) { return { chart: false }; }
      const a = c.chartArea, x = c.scales.x;
      let lo = Infinity, hi = -Infinity, pts = 0;
      c.data.datasets.forEach((ds, i) => {
        const m = c.getDatasetMeta(i);
        m.data.forEach((el, j) => {
          const v = ds.data[j];
          const y = v && typeof v === 'object' ? v.y : v;
          if (y === null || y === undefined || !isFinite(el.x)) { return; }
          pts++; lo = Math.min(lo, el.x); hi = Math.max(hi, el.x);
        });
      });
      const empty = document.getElementById('sa-chart-empty');
      return { chart: true, sets: c.data.datasets.length, pts, left: Math.round(lo - a.left), right: Math.round(a.right - hi), width: Math.round(a.right - a.left),
        span: x.max - x.min, ticks: x.ticks.filter((t) => t.label).length, note: !!empty && getComputedStyle(empty).display !== 'none' && getComputedStyle(empty).visibility !== 'hidden' };
    });
    const cover = g.chart && g.pts > 1 ? (g.width - g.left - g.right) / g.width : 0;
    g.cover = Number(cover.toFixed(3));
    g.ok = g.chart && g.pts > 1 && cover >= 0.9 && g.right <= 0.03 * g.width && Math.abs(g.span - 600) < 1 && !g.note && g.ticks >= 2;
    stages.push(g);
    await box.screenshot({ path: path.join(out, tag + '-chart-' + vp.width + '-' + ['load', 'reading1', 'reading2'][k] + '.png') });
  }
  const ok = stages.every((g) => g.ok);
  console.log((ok ? 'PASS ' : 'FAIL ') + 'chart ' + vp.width + 'x' + vp.height + ' ' + stages.map((g, k) => ['load', 'reading 1', 'reading 2'][k] + ': ' +
    (g.chart ? g.pts + ' points, covers ' + Math.round(g.cover * 100) + ' % of the width, ' + g.right + ' px from the right edge, window ' + Math.round(g.span) + ' s, ' + g.ticks + ' time labels' + (g.note ? ', "starts after" note shown' : '') : 'no graph')).join('; '));
  return { combo: 'chart', vp: vp.width + 'x' + vp.height, ok, stages };
}

(async () => {
  const [base, out, tag, what0] = process.argv.slice(2);
  const what = what0 || 'all';
  fs.mkdirSync(out, { recursive: true });
  const launch = { args: ['--ignore-certificate-errors'] };
  if (!process.env.PW && process.env.CHANNEL !== '') { launch.channel = process.env.CHANNEL || 'chrome'; }
  const browser = await pw.chromium.launch(launch);
  const report = { tag, neg: NEG, polls: POLLS, when: new Date().toISOString(), runs: [] };
  let failed = 0;
  for (const vp of VPS) {
    const ctx = await browser.newContext({ ignoreHTTPSErrors: true, viewport: vp });
    if (NEG) { await ctx.addInitScript(() => { window.SA_STEADY = false; }); }
    await ctx.route('**/api/shaperinsight/sampler/history/**', (route) => {
      const u = new URL(route.request().url());
      const long = served % 2 === 1;          /* the page's first answer is the short one */
      served++;
      t0 += STEP;
      route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(history(long, u.searchParams.get('all') === '1', t0)) });
    });
    await ctx.route('**/api/shaperinsight/devices/list', (r) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(DEVICES) }));
    await ctx.route('**/api/shaperinsight/sampler/hosts', (r) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(HOSTINFO) }));
    await ctx.route('**/api/shaperinsight/priorities/status', (r) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(PRIO) }));
    await ctx.route('**/api/shaperinsight/status/get', (route) => {
      const long = stServed % 2 === 1;        /* the page's first answer is the short one */
      stServed++;
      route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(statusAnswer(long)) });
    });
    await ctx.route('**/api/shaperinsight/bufferbloat/status', (route) => {
      served++;
      route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(bbAnswer()) });
    });
    await ctx.route('**/api/shaperinsight/bufferbloat/results', (r) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ results: [] }) }));
    const page = await ctx.newPage();
    await page.goto(base + '/');
    await page.fill('#usernamefld', 'root');
    await page.fill('#passwordfld', process.env.SA_PW);
    await Promise.all([page.waitForNavigation(), page.click('button[type=submit], input[type=submit]')]);
    if (what === 'status' || what === 'bufferbloat' || what === 'chart') {
      bbT = 0;
      const run = what === 'chart' ? await runChart(page, base, vp, out, tag) : await runPage(page, base, what, vp, out, tag, SHOTS.indexOf(what) >= 0);
      report.runs.push(run);
      if (!run.ok) { failed++; }
      await ctx.close();
      continue;
    }
    let combos;
    if (what === 'all') {
      await page.goto(base + '/ui/shaperinsight/sharing', { waitUntil: 'load' });
      await page.waitForSelector('[data-sa-ready="1"]', { timeout: 30000 });
      combos = await page.evaluate(() => window.SAviews.combos());
    } else {
      combos = what.split(',').map((c) => { const [l, g] = c.split(':'); return { layout: l, graphs: g.split('+') }; });
    }
    for (const c of combos) {
      const name = c.layout + ':' + c.graphs.join('+');
      const errors = [];
      const onCon = (m) => { if (m.type() === 'error') { errors.push(m.text()); } };
      const onErr = (e) => errors.push('pageerror: ' + e.message);
      page.on('console', onCon); page.on('pageerror', onErr);
      served = 0;
      await page.goto(base + '/ui/shaperinsight/sharing?layout=' + c.layout + '&graphs=' + c.graphs.join(','), { waitUntil: 'load' });
      await page.waitForSelector('#sa-pipe-title', { timeout: 30000 });
      await waitPoll(page, 0);
      await page.waitForTimeout(1000);
      /* after the first (short) answer: the middle of the page, then watch */
      const y0 = await page.evaluate(() => {
        const y = Math.round((document.documentElement.scrollHeight - innerHeight) / 2);
        window.scrollTo(0, y);
        return window.scrollY;
      });
      await page.waitForTimeout(800);
      await page.evaluate(() => {
        window.__ls = [];
        new PerformanceObserver((l) => {
          for (const e of l.getEntries()) {
            window.__ls.push({ t: Math.round(e.startTime), v: e.value, input: e.hadRecentInput, src: (e.sources || []).slice(0, 4).map((s) => {
              const n = s.node;
              const id = n ? (n.id ? '#' + n.id : (n.className && n.className.baseVal === undefined ? '.' + String(n.className).split(' ')[0] : n.nodeName)) : '?';
              return id + ' y ' + Math.round(s.previousRect.y) + '->' + Math.round(s.currentRect.y) + ' h ' + Math.round(s.previousRect.height) + '->' + Math.round(s.currentRect.height);
            }) });
          }
        }).observe({ type: 'layout-shift', buffered: false });
      });
      const shoot = SHOTS.indexOf(name) >= 0;
      const tagc = tag + '-' + c.layout + '-' + c.graphs.join('-') + '-' + vp.width;
      const frames = [];
      const ys = [y0], hs = [await page.evaluate(() => document.documentElement.scrollHeight)];
      let guide = [];
      if (shoot) {
        const f = path.join(out, tagc + '-p0.png');
        await page.screenshot({ path: f });
        frames.push(f);
        guide = await page.evaluate(() => Array.from(document.querySelectorAll('#sa-view h3, #sa-view h4, #sa-view canvas, #sa-view .sa-hz'))
          .map((e) => Math.round(e.getBoundingClientRect().top)).filter((y) => y > 0 && y < innerHeight).slice(0, 6));
      }
      for (let k = 1; k <= POLLS; k++) {
        const before = served;
        await page.evaluate(() => window.SAviews.refresh());
        await waitPoll(page, before);
        ys.push(await page.evaluate(() => window.scrollY));
        hs.push(await page.evaluate(() => document.documentElement.scrollHeight));
        if (process.env.DIAG === '1') {
          /* which parts of the view changed height since the previous refresh (debugging aid) */
          const ch = await page.evaluate(() => {
            const out = [], prev = window.__h || {}, now = {};
            document.querySelectorAll('.sa-page *').forEach((e) => {
              if (!e.offsetParent && e.tagName !== 'svg') { return; }
              let k = '', n = e;
              for (let d = 0; n && n.classList && !n.classList.contains('sa-page') && d < 30; d++, n = n.parentElement) {
                k = (n.id ? '#' + n.id : n.tagName.toLowerCase() + (n.classList[0] ? '.' + n.classList[0] : '') + ':' + Array.prototype.indexOf.call(n.parentElement.children, n)) + (k ? '>' + k : '');
                if (n.id) { break; }
              }
              const r = e.getBoundingClientRect();
              now[k] = Math.round(r.height * 10) / 10;
              if (prev[k] !== undefined && prev[k] !== now[k]) { out.push(k + ' ' + prev[k] + '->' + now[k] + ' @y' + Math.round(r.top + scrollY)); }
            });
            window.__h = now;
            return out.slice(0, 12);
          });
          if (k > 1) { console.log('   poll ' + k + ' changed: ' + (ch.join('\n      ') || 'nothing')); }
        }
        if (shoot) {
          const f = path.join(out, tagc + '-p' + k + '.png');
          await page.screenshot({ path: f });
          frames.push(f);
        }
      }
      const ls = await page.evaluate(() => window.__ls);
      const sum = ls.reduce((s, e) => s + e.v, 0);
      const max = ls.reduce((m, e) => Math.max(m, e.v), 0);
      const moved = ys.some((y) => y !== y0);
      const ok = !ls.some((e) => e.v > 0) && !moved;
      if (!ok) { failed++; }
      const run = { combo: name, vp: vp.width + 'x' + vp.height, ok, shifts: ls.length, cls_sum: Number(sum.toFixed(4)), max: Number(max.toFixed(4)),
        scrollY: ys, height: hs, sources: ls.slice(0, 6).map((e) => e.src.join(' | ')), errors };
      report.runs.push(run);
      console.log((ok ? 'PASS ' : 'FAIL ') + name + ' ' + run.vp + ' shifts ' + ls.length + ' sum ' + run.cls_sum + ' max ' + run.max +
        ' scrollY ' + Array.from(new Set(ys)).join('/') + ' height ' + Array.from(new Set(hs)).join('/') + (errors.length ? ' console errors ' + errors.length : '') +
        (ok ? '' : '\n     first sources: ' + (run.sources[0] || '(scroll only)')));
      if (shoot) { await page.screenshot({ path: path.join(out, tagc + '-full.png'), fullPage: true }); }
      if (shoot && frames.length > 2) {
        await strip(browser, frames[0], frames[1], guide, path.join(out, tagc + '-strip.png'),
          tag + ' ' + name + ' at ' + run.vp + ': the dashed lines mark where headings and charts were after refresh 1');
      }
      page.off('console', onCon); page.off('pageerror', onErr);
    }
    await ctx.close();
  }
  await browser.close();
  report.failed = failed;
  report.total = report.runs.length;
  fs.writeFileSync(path.join(out, 'report-' + tag + '.json'), JSON.stringify(report, null, 1));
  console.log((failed ? 'FAILED ' : 'OK ') + (report.total - failed) + '/' + report.total + ' runs without a shift' + (NEG ? ' (negative control: the fix is off)' : ''));
  process.exit(failed ? 1 : 0);
})();
