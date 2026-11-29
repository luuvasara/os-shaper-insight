/*
 * Copyright (C) 2026 os-shaper-insight contributors
 * All rights reserved.
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions are met:
 *
 * 1. Redistributions of source code must retain the above copyright notice,
 *    this list of conditions and the following disclaimer.
 *
 * 2. Redistributions in binary form must reproduce the above copyright
 *    notice, this list of conditions and the following disclaimer in the
 *    documentation and/or other materials provided with the distribution.
 *
 * THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
 * INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
 * AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
 * AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
 * OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
 * SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
 * INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
 * CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
 * ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
 * POSSIBILITY OF SUCH DAMAGE.
 */

/*
 * Dashboard widget (2026.11.24a): the status line, then per pipe a sparkline of the last 15 minutes
 * (rate as a filled area, the shaped cap dashed, CAKE's average wait as a number), then per direction
 * who used the line (top 5 hosts + others as one 100 % bar) and, when CAKE dropped or marked packets,
 * one sentence naming the busiest hosts at those moments. With the per-host variant of CAKE (2026.11.25a,
 * history "cake_hosts") that sentence names the hosts with their exact drop and mark counts instead; with
 * upstream CAKE it reads as before (CAKE counts per class there, so the hosts are only the busiest).
 *
 * Data: /api/shaperinsight/status/summary (badge, summary, pipe order for the status page's colours),
 * /api/shaperinsight/sampler/history/900 (the sampler's stored 10 s rows: no client ring that needs
 * minutes to fill), /api/shaperinsight/devices/list (host names, at most every 5 minutes).
 * Drawn as inline SVG and plain elements (no chart library: fixed sizes, no canvas per tick).
 * Steady layout (as the sharing page, 2026.11.23c): every part has a fixed height, the skeleton is
 * built once per set of pipes, and a refresh rewrites a text or a path only when it changed.
 */
export default class ShaperInsight extends BaseWidget {
    constructor(config) {
        super(config);
        this.tickTimeout = 15;      // seconds; the sampler writes a row every 10 s
        this.WINDOW = 900;          // the graphs' window, s
        this.TOP = 5;               // hosts named in a share bar; the rest are "others"
        this.names = {};
        this.namesAt = 0;
        this.layoutKey = null;
        this.state = null;
        this.pipeEls = {};
        this.width = 0;
    }

    /* the status page's pipe colours (index.volt PALETTE, by the pipe's place among all pipes) */
    static get PALETTE() {
        return ['#E69F00', '#56B4E9', '#009E73', '#CC79A7', '#0072B2', '#D55E00', '#F0E442'];
    }

    /* the sharing page's host colours (sharing/model.js STEPS), a light and a dark step each */
    static get HOSTS() {
        return {
            light: {series: ['#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4', '#008300'], other: '#b9b8b0'},
            dark: {series: ['#3987e5', '#d95926', '#199e70', '#c98500', '#d55181', '#0ca30c'], other: '#6e6d68'}
        };
    }

    getGridOptions() {
        return {minW: 2};
    }

    getMarkup() {
        const t = this.translations;
        return $(`<div class="sa-w" id="sa-w-root">
<style>
.sa-w{position:relative;text-align:left;container-type:inline-size;font-variant-numeric:tabular-nums;line-height:1.4}
.sa-w a.sa-w-a{color:inherit;text-decoration:underline}
.sa-w-status{margin:0 0 6px;height:2.8em;overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}
.sa-w-msg{margin:4px 0 2px}
.sa-w-pipes,.sa-w-shares{display:grid;grid-template-columns:1fr;gap:6px 18px}
.sa-w-pipe{display:grid;grid-template-columns:minmax(0,1fr) 9.4em;grid-template-rows:18px 36px;column-gap:8px;height:56px}
.sa-w-lbl{grid-column:1;font-size:.92em;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-weight:600}
.sa-w-sw{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px;vertical-align:-1px}
.sa-w-spark{grid-column:1;grid-row:2;width:100%;height:36px;display:block;overflow:visible;cursor:crosshair}
.sa-w-num{grid-column:2;grid-row:1/3;align-self:center;text-align:right;white-space:nowrap;font-size:.92em;overflow:hidden;text-overflow:ellipsis}
.sa-w-num b{display:block;font-weight:600}
.sa-w-num span{display:block;opacity:.85}
.sa-w-h{font-size:1em;font-weight:600;margin:10px 0 4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sa-w-h span{font-weight:400;opacity:.85}
.sa-w-share{min-width:0}
.sa-w-sharehead{font-size:.92em;height:1.4em;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sa-w-barbox{position:relative;height:14px}
.sa-w-bar{display:block;width:100%;height:14px;border-radius:3px;outline:1px solid var(--chart-js-border-color,rgba(128,128,128,.35));outline-offset:-1px}
.sa-w-legend{list-style:none;margin:4px 0 0;padding:0;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));grid-auto-rows:1.45em;column-gap:10px;font-size:.92em}
.sa-w-legend li{display:flex;gap:5px;align-items:center;min-width:0}
.sa-w-legend .n{flex:1 1 auto;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sa-w-legend .p{flex:none;min-width:3.3em;text-align:right}
.sa-w-legend .sa-w-sw{margin:0;flex:none}
.sa-w-legend li.e{visibility:hidden}
.sa-w-none{position:absolute;left:6px;top:0;font-size:.85em;line-height:14px;white-space:nowrap;overflow:hidden;max-width:calc(100% - 12px);text-overflow:ellipsis}
.sa-w-foot{margin:8px 0 0;height:2.8em;overflow:hidden;font-size:.92em;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}
.sa-w-tip{position:absolute;z-index:5;pointer-events:none;max-width:260px;padding:4px 7px;border-radius:4px;font-size:.9em;
 background:var(--sa-w-tipbg,#222);color:var(--sa-w-tipfg,#fff);box-shadow:0 1px 4px rgba(0,0,0,.3);white-space:normal}
.sa-w-sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
@container (max-width:340px){
 .sa-w-pipe{grid-template-columns:minmax(0,1fr);grid-template-rows:18px 36px 1.4em;height:76px}
 .sa-w-num{grid-column:1;grid-row:3;text-align:left;align-self:end}
 .sa-w-num b{display:inline-block;width:8.8em;overflow:hidden;text-overflow:ellipsis;vertical-align:bottom}
 .sa-w-num span{display:inline}
 .sa-w-num span::before{content:"· "}
 .sa-w-legend{font-size:.85em;column-gap:6px}
 .sa-w-legend li{gap:3px}
 .sa-w-legend .p{min-width:2.7em}
}
@container (min-width:560px){
 .sa-w-pipes,.sa-w-shares{grid-template-columns:1fr 1fr}
 .sa-w-legend{grid-template-columns:repeat(2,minmax(0,1fr))}
 .sa-w-foot{height:1.4em;-webkit-line-clamp:1}
}
@container (min-width:900px){
 .sa-w-legend{grid-template-columns:repeat(3,minmax(0,1fr))}
}
</style>
<p class="sa-w-status"><a class="sa-w-a sa-w-statuslink" href="/ui/shaperinsight/"><span class="sa-w-badge"></span> <span class="sa-w-sum"></span></a></p>
<div class="sa-w-body"><p class="sa-w-msg">${this.esc(t.loading)}</p></div>
<div class="sa-w-tip" hidden></div>
</div>`);
    }

    async onMarkupRendered() {
        this.root = document.getElementById('sa-w-root');
        this.tip = this.root.querySelector('.sa-w-tip');
    }

    onWidgetResize(elem, width) {
        // the legend's columns follow the width (container queries): let the dashboard refit the tile
        const changed = Math.abs(width - this.width) > 1;
        this.width = width;
        return changed;
    }

    /* ------------------------------------------------------------------ helpers */

    esc(s) {
        return $('<div/>').text(s === undefined || s === null ? '' : String(s)).html();
    }

    fmt(str, ...args) {
        let k = 0;
        return String(str).replace(/%s/g, () => (k < args.length ? args[k++] : ''));
    }

    /* rewrite only on change: the steady-layout rule */
    setText(el, text) {
        if (el && el.textContent !== text) {
            el.textContent = text;
        }
    }

    setAttr(el, name, value) {
        if (el && el.getAttribute(name) !== String(value)) {
            el.setAttribute(name, value);
        }
    }

    unescapeApi(data) {
        if (data && data._probe === '&lt;') {
            // the API HTML-escapes browser responses; undo it once (text goes in with textContent)
            return JSON.parse(JSON.stringify(data).replace(/&(lt|gt|amp);/g, (m, e) => ({lt: '<', gt: '>', amp: '&'}[e])));
        }
        return data;
    }

    async get(url) {
        try {
            return this.unescapeApi(await this.ajaxCall(url));
        } catch (e) {
            return null;
        }
    }

    theme() {
        const m = /rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(getComputedStyle(document.body).backgroundColor || '');
        const lum = m ? (0.2126 * m[1] + 0.7152 * m[2] + 0.0722 * m[3]) / 255 : 1;
        return lum < 0.5 ? 'dark' : 'light';
    }

    cssVar(name, fallback) {
        const v = getComputedStyle(document.body).getPropertyValue(name).trim();
        return v || fallback;
    }

    /* "31.2 / 38.9 Mbit/s": both in the cap's unit, so the two numbers compare at a glance */
    pair(v, cap) {
        const g = cap >= 1e9;
        const div = g ? 1e9 : 1e6;
        const f = (x) => {
            const y = x / div;
            return y >= 100 ? String(Math.round(y)) : y.toFixed(1);
        };
        return `${v === null ? '–' : f(v)} / ${f(cap)} ${g ? 'Gbit/s' : 'Mbit/s'}`;
    }

    rate(bps) {
        if (bps >= 1e9) {
            return `${(bps / 1e9).toFixed(2)} Gbit/s`;
        }
        if (bps >= 1e6) {
            return `${(bps / 1e6).toFixed(bps >= 1e8 ? 0 : 1)} Mbit/s`;
        }
        return `${Math.round(bps / 1e3)} kbit/s`;
    }

    ms(v) {
        return v >= 10 ? `${Math.round(v)} ms` : `${v.toFixed(1)} ms`;
    }

    pct(x) {
        return x > 0 && x < 0.005 ? '<1 %' : `${Math.round(x * 100)} %`;
    }

    num(n) {
        return Math.round(n).toLocaleString();
    }

    hostName(ip) {
        if (ip === '') {
            return this.translations.others;
        }
        return this.names[ip] || ip;
    }

    lastIndex(arr) {
        let i = arr.length - 1;
        while (i >= 0 && (arr[i] === null || arr[i] === undefined)) {
            i--;
        }
        return i;
    }

    /* ------------------------------------------------------------------ the model */

    model(summary, hist) {
        const t = this.translations;
        const order = (summary.pipes || []).map((p) => String(p.number)).sort();
        const pipes = [];
        Object.keys(hist.pipes || {}).sort((a, b) => Number(a) - Number(b)).forEach((n) => {
            const p = hist.pipes[n];
            const s = p.series || {};
            const bits = s.bytes || [];
            if (!bits.length) {
                return;
            }
            const where = p.where || [];
            const down = where.length && where.every((w) => / down$/.test(w));
            const up = where.length && where.every((w) => / up$/.test(w));
            const dirWord = down ? t.download : up ? t.upload : '';
            const desc = (p.description || '').trim();
            let label = dirWord || desc || `${t.pipe} ${n}`;
            if (dirWord && desc && desc.toLowerCase() !== dirWord.toLowerCase()) {
                label = `${dirWord} · ${desc}`;
            }
            const i = this.lastIndex(bits);
            const caps = (p.cap_rows || []).filter((c) => c);
            const cap = caps.length ? caps[caps.length - 1] : (p.payload_cap || p.bandwidth || 0);
            const k = order.indexOf(n);
            const step = p.step || hist.step || 10;
            const hosts = ((hist.hosts || {})[n] || []).map((h) => ({ip: h[0], series: h[1],
                total: h[1].reduce((a, v) => a + (v || 0), 0)}));
            const drops = s.drops || [];
            const marks = s.marks || [];
            const sum = (arr) => arr.reduce((a, v) => a + (v || 0), 0) * step;
            pipes.push({n, label, dir: down ? 'down' : up ? 'up' : 'x', colour: ShaperInsight.PALETTE[(k < 0 ? pipes.length : k) % 7],
                bits, delay: s.delay || [], start: p.start, step, cap, i,
                now: i >= 0 ? bits[i] : null, wait: i >= 0 && s.delay ? s.delay[i] : null,
                peak: bits.reduce((a, v) => Math.max(a, v || 0), 0),
                avg: bits.reduce((a, v) => a + (v || 0), 0) / Math.max(1, bits.filter((v) => v !== null).length),
                hosts, drops, marks, dropN: sum(drops), markN: sum(marks), exact: this.exactOf(n, hist)});
        });
        return pipes;
    }

    /* the exact per-host CAKE counts of this pipe over the window (per-host variant), or null */
    exactOf(n, hist) {
        const ch = hist.cake_hosts;
        const e = ch && ch.pipes ? ch.pipes[n] : null;
        return e && e.covered_s > 0 && e.total ? e : null;
    }

    /* "1,100", "23 marks" or "1,100 + 23 marks": one host's exact share of what CAKE did */
    hostCount(d, m) {
        const t = this.translations;
        if (d >= 1 && m >= 1) {
            return this.fmt(t.plusmarks, this.num(d), this.num(m));
        }
        return d >= 1 ? this.num(d) : this.fmt(t.marksonly, this.num(m));
    }

    /* "download 1,234 drops — living-room-tv 1,100, backup-nas 134": exact, from CAKE's per-host counters */
    exactPart(P) {
        const t = this.translations;
        const E = P.exact;
        const tot = E.total;
        let s = this.fmt(t.stepped, P.label.toLowerCase(), this.num(tot.drops)) +
            (tot.marks >= 1 ? this.fmt(t.marked, this.num(tot.marks)) : '');
        const named = E.hosts.filter((h) => h.drops + h.marks >= 1).slice(0, 2);
        const list = named.map((h) => `${this.hostName(h.addr)} ${this.hostCount(h.drops, h.marks)}`);
        const restD = tot.drops - named.reduce((a, h) => a + h.drops, 0);
        const restM = tot.marks - named.reduce((a, h) => a + h.marks, 0);
        if (restD + restM >= 1) {
            const earlier = (E.earlier.drops + E.earlier.marks) >= 1;
            list.push(`${earlier ? t.othersearlier : t.others} ${this.hostCount(restD, restM)}`);
        }
        s += ` — ${list.join(', ')}`;
        if (E.covered_s < this.WINDOW * 0.9) {
            s += ' ' + this.fmt(t.covered, Math.max(1, Math.round(E.covered_s / 60)));
        }
        return s;
    }

    /* top hosts by bytes over the window, the rest (and the sampler's summed rest) as "others" */
    shares(P) {
        const named = P.hosts.filter((h) => h.ip !== '' && h.total > 0).sort((a, b) => b.total - a.total);
        const total = P.hosts.reduce((a, h) => a + h.total, 0);
        const top = named.slice(0, this.TOP);
        const rest = total - top.reduce((a, h) => a + h.total, 0);
        const out = top.map((h, k) => ({ip: h.ip, v: h.total, share: total ? h.total / total : 0, slot: k}));
        if (rest > total * 0.0005 && total > 0) {
            out.push({ip: '', v: rest, share: rest / total, slot: -1});
        }
        return {total, list: out};
    }

    /* who was busiest in the rows where CAKE dropped or marked */
    busiestWhileDropping(P) {
        const rows = [];
        P.bits.forEach((_, k) => {
            if ((P.drops[k] || 0) + (P.marks[k] || 0) > 0) {
                rows.push(k);
            }
        });
        const tot = P.hosts.filter((h) => h.ip !== '').map((h) => ({ip: h.ip, v: rows.reduce((a, k) => a + (h.series[k] || 0), 0)}))
            .filter((h) => h.v > 0).sort((a, b) => b.v - a.v);
        return tot.slice(0, 2).map((h) => this.hostName(h.ip));
    }

    /* ------------------------------------------------------------------ skeleton (once per set of pipes) */

    build(pipes) {
        const t = this.translations;
        const body = this.root.querySelector('.sa-w-body');
        const legend = () => Array.from({length: this.TOP + 1}, () =>
            '<li class="e"><span class="sa-w-sw"></span><span class="n"></span><span class="p"></span></li>').join('');
        body.innerHTML = '<div class="sa-w-pipes">' + pipes.map((P) => `<div class="sa-w-pipe" data-n="${this.esc(P.n)}">
<div class="sa-w-lbl"><span class="sa-w-sw" style="background:${P.colour}"></span><span class="l"></span></div>
<svg class="sa-w-spark" viewBox="0 0 100 36" preserveAspectRatio="none" role="img" focusable="false">
<line class="base" x1="0" x2="100" y1="35.5" y2="35.5" vector-effect="non-scaling-stroke" stroke-width="1"></line>
<path class="area" stroke="none" fill-opacity="0.28" fill="${P.colour}"></path>
<path class="line" fill="none" stroke="${P.colour}" stroke-width="1.6" stroke-linejoin="round" vector-effect="non-scaling-stroke"></path>
<line class="cap" x1="0" x2="100" stroke-width="1.2" stroke-dasharray="4 3" vector-effect="non-scaling-stroke"></line>
<line class="hov" y1="0" y2="36" stroke-width="1" vector-effect="non-scaling-stroke" visibility="hidden"></line>
</svg>
<div class="sa-w-num"><b class="r"></b><span class="w"></span></div>
</div>`).join('') + '</div>' +
            `<p class="sa-w-h"><a class="sa-w-a" href="/ui/shaperinsight/sharing">${this.esc(t.who)}</a> <span>· ${this.esc(t.window)}</span></p>` +
            '<div class="sa-w-shares">' + pipes.map((P) => `<div class="sa-w-share" data-n="${this.esc(P.n)}">
<div class="sa-w-sharehead"></div>
<div class="sa-w-barbox"><svg class="sa-w-bar" viewBox="0 0 100 14" preserveAspectRatio="none" aria-hidden="true" focusable="false">${
    Array.from({length: this.TOP + 1}, () => '<rect class="sa-w-seg" x="0" y="0" width="0" height="14"></rect>').join('')}</svg>
<span class="sa-w-none" style="visibility:hidden"></span></div>
<ul class="sa-w-legend">${legend()}</ul>
</div>`).join('') + '</div>' +
            '<p class="sa-w-foot"></p>';
        this.pipeEls = {};
        pipes.forEach((P) => {
            const row = body.querySelector(`.sa-w-pipe[data-n="${P.n}"]`);
            const share = body.querySelector(`.sa-w-share[data-n="${P.n}"]`);
            this.pipeEls[P.n] = {row, share, svg: row.querySelector('svg'), area: row.querySelector('.area'),
                line: row.querySelector('.line'), cap: row.querySelector('.cap'), hov: row.querySelector('.hov'),
                base: row.querySelector('.base'), label: row.querySelector('.l'), rate: row.querySelector('.r'),
                wait: row.querySelector('.w'), head: share.querySelector('.sa-w-sharehead'),
                segs: Array.from(share.querySelectorAll('.sa-w-seg')), none: share.querySelector('.sa-w-none'),
                items: Array.from(share.querySelectorAll('.sa-w-legend li'))};
            const e = this.pipeEls[P.n];
            e.svg.addEventListener('pointermove', (ev) => this.hoverSpark(P.n, ev));
            e.svg.addEventListener('pointerleave', () => this.hideTip(P.n));
            e.segs.forEach((seg, k) => {
                seg.addEventListener('pointermove', (ev) => this.hoverSeg(P.n, k, ev));
                seg.addEventListener('pointerleave', () => this.hideTip());
            });
        });
    }

    /* ------------------------------------------------------------------ tooltips */

    showTip(text, ev) {
        const r = this.root.getBoundingClientRect();
        this.setText(this.tip, text);
        this.tip.hidden = false;
        const w = this.tip.offsetWidth;
        let x = ev.clientX - r.left + 12;
        if (x + w > r.width) {
            x = Math.max(0, ev.clientX - r.left - w - 12);
        }
        this.tip.style.left = `${x}px`;
        this.tip.style.top = `${ev.clientY - r.top + 14}px`;
    }

    hideTip(n) {
        this.tip.hidden = true;
        if (n && this.pipeEls[n]) {
            this.pipeEls[n].hov.setAttribute('visibility', 'hidden');
        }
    }

    hoverSpark(n, ev) {
        const P = (this.pipes || []).find((p) => p.n === n);
        const e = this.pipeEls[n];
        if (!P || !P.bits.length) {
            return;
        }
        const r = e.svg.getBoundingClientRect();
        const N = P.bits.length;
        const k = Math.max(0, Math.min(N - 1, Math.round((ev.clientX - r.left) / Math.max(1, r.width) * (N - 1))));
        const x = N > 1 ? k / (N - 1) * 100 : 100;
        e.hov.setAttribute('x1', x);
        e.hov.setAttribute('x2', x);
        e.hov.setAttribute('visibility', 'visible');
        const when = new Date((P.start + k * P.step) * 1000).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', second: '2-digit'});
        const v = P.bits[k];
        const d = P.delay[k];
        const t = this.translations;
        let text = `${when} · ${P.label}: ` + (v === null || v === undefined ? t.nodata_row : `${this.rate(v)} (${this.pct(P.cap ? v / P.cap : 0)} ${t.ofcap})`);
        if (v && d !== null && d !== undefined && v >= P.cap * 0.01) {
            text += ` · ${t.wait} ${this.ms(d)}`;
        }
        if ((P.drops[k] || 0) + (P.marks[k] || 0) > 0) {
            text += ` · ${this.fmt(t.dropsrow, (P.drops[k] || 0).toFixed(1), (P.marks[k] || 0).toFixed(1))}`;
        }
        this.showTip(text, ev);
    }

    hoverSeg(n, k, ev) {
        const e = this.pipeEls[n];
        const item = e && e.shareList ? e.shareList[k] : null;
        if (!item) {
            return;
        }
        const P = (this.pipes || []).find((p) => p.n === n);
        const name = this.hostName(item.ip);
        const label = item.ip && this.names[item.ip] ? `${name} (${item.ip})` : name;
        const avg = item.v / Math.max(1, P.bits.length);
        this.showTip(`${P.label}: ${label} · ${this.pct(item.share)} · ${this.translations.avg} ${this.rate(avg)}`, ev);
    }

    /* ------------------------------------------------------------------ states */

    message(key, html) {
        // one sentence with a link that fixes it; the graphs' skeleton is dropped
        if (this.state === key) {
            return;
        }
        this.state = key;
        this.layoutKey = null;
        this.pipes = [];
        this.root.querySelector('.sa-w-body').innerHTML = `<p class="sa-w-msg">${html}</p>`;
    }

    link(href, text) {
        return `<a class="sa-w-a" href="${href}">${this.esc(text)}</a>`;
    }

    // the apply countdown banner, shared with the plugin pages (common.js); loaded only when needed
    showCountdown(apply) {
        if (!apply && !window.SA) {
            return;
        }
        if (window.SA) {
            window.SA.countdown(apply);
            return;
        }
        $('head').append('<link rel="stylesheet" href="/ui/css/shaperinsight/shaperinsight.css">');
        $.getScript('/ui/js/shaperinsight/common.js').done(() => window.SA.countdown(apply));
    }

    renderStatus(summary) {
        const t = this.translations;
        const level = summary.summary.level;
        const words = {ok: t.ok, info: t.note, warn: t.check, bad: t.problem};
        const cls = {ok: 'success', info: 'info', warn: 'warning', bad: 'danger'}[level] || 'info';
        const icon = {ok: 'fa-check-circle', info: 'fa-info-circle', warn: 'fa-exclamation-triangle', bad: 'fa-times-circle'}[level] || 'fa-info-circle';
        const badge = this.root.querySelector('.sa-w-badge');
        const key = `${cls}|${words[level] || t.note}`;
        if (badge.dataset.k !== key) {
            // the word carries the meaning in the body colour; only the icon takes the theme colour
            badge.dataset.k = key;
            badge.innerHTML = `<span style="font-weight:600;white-space:nowrap"><i class="fa ${icon} text-${cls}" aria-hidden="true"></i> ${this.esc(words[level] || t.note)}</span>`;
        }
        const text = summary.summary.text.replace(/\{\{term:([a-z0-9-]+)(?:\|([^}]*))?\}\}/g, (m, id, w) => w || id.toUpperCase());
        this.setText(this.root.querySelector('.sa-w-sum'), text);
        this.setAttr(this.root.querySelector('.sa-w-statuslink'), 'title', text);
    }

    /* ------------------------------------------------------------------ drawing (rewrites only what changed) */

    renderPipe(P, th) {
        const t = this.translations;
        const e = this.pipeEls[P.n];
        const fg = this.cssVar('--chart-js-font-color', getComputedStyle(document.body).color);
        const grid = this.cssVar('--chart-js-border-color', 'rgba(128,128,128,0.35)');
        this.setText(e.label, P.label);
        this.setAttr(e.cap, 'stroke', fg);
        this.setAttr(e.cap, 'stroke-opacity', '0.7');
        this.setAttr(e.base, 'stroke', grid);
        this.setAttr(e.hov, 'stroke', fg);
        // y: the cap near the top; a reading above it (cap changed, or ipfw counting) still fits
        const N = P.bits.length;
        const ymax = Math.max(P.cap || 0, P.peak) * 1.08 || 1;
        const y = (v) => (36 - (v / ymax) * 34).toFixed(2);
        const x = (k) => (N > 1 ? (k / (N - 1)) * 100 : 100).toFixed(2);
        let line = '';
        let area = '';
        let run = [];
        const flush = () => {
            if (run.length) {
                line += `M${run.map((k) => `${x(k)},${y(P.bits[k])}`).join('L')}`;
                area += `M${x(run[0])},36L${run.map((k) => `${x(k)},${y(P.bits[k])}`).join('L')}L${x(run[run.length - 1])},36Z`;
            }
            run = [];
        };
        P.bits.forEach((v, k) => {
            if (v === null || v === undefined) {
                flush();
            } else {
                run.push(k);
            }
        });
        flush();
        this.setAttr(e.line, 'd', line || 'M0,36');
        this.setAttr(e.area, 'd', area || 'M0,36');
        const cy = P.cap ? y(P.cap) : '-10';
        this.setAttr(e.cap, 'y1', cy);
        this.setAttr(e.cap, 'y2', cy);
        this.setText(e.rate, this.pair(P.now, P.cap));
        const busy = P.now !== null && P.now >= P.cap * 0.01;
        this.setText(e.wait, busy && P.wait !== null && P.wait !== undefined ? `${t.wait} ${this.ms(P.wait)}` : t.idle);
        this.setAttr(e.wait, 'title', t.waitwhy);
        const sr = this.fmt(t.srpipe, P.label, P.now === null ? '–' : this.rate(P.now), this.rate(P.cap), this.rate(P.avg), this.rate(P.peak)) +
            (busy && P.wait !== null && P.wait !== undefined ? ' ' + this.fmt(t.srwait, this.ms(P.wait)) : '');
        this.setAttr(e.svg, 'aria-label', sr);

        // who used the line
        this.setText(e.head, P.label);
        const sh = this.shares(P);
        e.shareList = sh.list;
        const any = sh.total > 0 && sh.list.length > 0;
        // the bar and the "no host traffic" sentence share one fixed box: only visibility switches
        this.setAttr(e.none, 'style', any ? 'visibility:hidden' : 'visibility:visible');
        this.setText(e.none, any ? '' : t.nohosts);
        // SVG rects, not flex boxes: a new share moves a mark inside the drawing, never a layout box
        let x0 = 0;
        e.segs.forEach((seg, k) => {
            const it = any ? sh.list[k] : null;
            const w = it ? it.share * 100 : 0;
            const colour = it ? (it.slot < 0 ? th.other : th.series[it.slot % th.series.length]) : 'none';
            // a 0.25-unit gap in the card's background between neighbours, so they part without colour
            this.setAttr(seg, 'x', x0.toFixed(2));
            this.setAttr(seg, 'width', Math.max(0, w - (k > 0 && w > 0.5 ? 0.25 : 0)).toFixed(2));
            if (k > 0 && w > 0.5) {
                this.setAttr(seg, 'x', (x0 + 0.25).toFixed(2));
            }
            this.setAttr(seg, 'fill', colour);
            x0 += w;
        });
        e.items.forEach((li, k) => {
            const it = any ? sh.list[k] : null;
            const cls = it ? '' : 'e';
            if (li.className !== cls) {
                li.className = cls;
            }
            const sw = li.querySelector('.sa-w-sw');
            const colour = it ? (it.slot < 0 ? th.other : th.series[it.slot % th.series.length]) : 'transparent';
            if (sw.dataset.c !== colour) {
                sw.style.background = colour;
                sw.dataset.c = colour;
            }
            const name = it ? this.hostName(it.ip) : '';
            this.setText(li.querySelector('.n'), name);
            this.setAttr(li.querySelector('.n'), 'title', it && it.ip && this.names[it.ip] ? `${name} (${it.ip})` : name);
            this.setText(li.querySelector('.p'), it ? this.pct(it.share) : '');
        });
    }

    renderFoot(pipes) {
        const t = this.translations;
        const counts = (P) => (P.exact ? P.exact.total.drops + P.exact.total.marks : P.dropN + P.markN);
        const stepped = pipes.filter((P) => counts(P) >= 1);
        const exact = stepped.length > 0 && stepped.every((P) => P.exact);
        const parts = stepped.map((P) => {
            if (P.exact) {
                return this.exactPart(P);
            }
            const busy = this.busiestWhileDropping(P);
            return this.fmt(t.stepped, P.label.toLowerCase(), this.num(P.dropN)) +
                (P.markN >= 1 ? this.fmt(t.marked, this.num(P.markN)) : '') +
                (busy.length ? ' ' + this.fmt(t.busiest, busy.join(', ')) : '');
        });
        // only when CAKE stepped in; otherwise the same fixed line says where the numbers come from
        // exact: named hosts with CAKE's own per-host counts; otherwise the per-class wording of earlier releases
        const text = parts.length ? `${t.steppedin} ${parts.join('; ')}. ${exact ? t.exactnote : t.perclass}` :
            (pipes.some((P) => P.exact) ? t.sourceexact : t.source);
        const foot = this.root.querySelector('.sa-w-foot');
        this.setText(foot, text);
        this.setAttr(foot, 'title', text);
    }

    async onWidgetTick() {
        if (document.visibilityState === 'hidden') {
            return;
        }
        const t = this.translations;
        const summary = await this.get('/api/shaperinsight/status/summary');
        this.showCountdown(summary ? summary.apply : null);
        if (!summary || !summary.summary) {
            this.root.querySelector('.sa-w-status').hidden = true;
            this.message('error', `${this.esc(t.unavailable)} ${this.link('/ui/shaperinsight/', t.openstatus)}`);
            return;
        }
        this.root.querySelector('.sa-w-status').hidden = false;
        this.renderStatus(summary);
        if (!(summary.pipes || []).some((p) => p.enabled)) {
            this.message('nopipes', `${this.esc(t.nopipes)} ${this.link('/ui/shaperinsight/wizard', t.setup)}`);
            return;
        }
        const [hist] = await Promise.all([
            this.get(`/api/shaperinsight/sampler/history/${this.WINDOW}`),
            Date.now() - this.namesAt > 300000 ? this.loadNames() : Promise.resolve()
        ]);
        if (!hist || hist.status === 'failed') {
            this.message('herror', `${this.esc(t.historyerror)} ${this.link('/ui/shaperinsight/sharing', t.opensharing)}`);
            return;
        }
        if (hist.enabled === false) {
            this.message('off', `${this.esc(t.sampleroff)} ${this.link('/ui/shaperinsight/sharing', t.samplerfix)}`);
            return;
        }
        if (hist.running === false) {
            this.message('stopped', `${this.esc(t.samplerstopped)} ${this.link('/ui/shaperinsight/sharing', t.samplerstart)}`);
            return;
        }
        const pipes = this.model(summary, hist);
        if (!pipes.length) {
            this.message('empty', `${this.esc(t.nodata)} ${this.link('/ui/shaperinsight/sharing', t.opensharing)}`);
            return;
        }
        const key = pipes.map((P) => `${P.n}:${P.colour}`).join(',');
        if (this.layoutKey !== key) {
            this.build(pipes);
            this.layoutKey = key;
        }
        this.state = 'graphs';
        this.pipes = pipes;
        const mode = this.theme();
        const th = ShaperInsight.HOSTS[mode];
        this.root.style.setProperty('--sa-w-tipbg', mode === 'dark' ? '#f2f2f2' : '#262626');
        this.root.style.setProperty('--sa-w-tipfg', mode === 'dark' ? '#111' : '#fff');
        pipes.forEach((P) => this.renderPipe(P, th));
        this.renderFoot(pipes);
    }

    async loadNames() {
        this.namesAt = Date.now();
        const r = await this.get('/api/shaperinsight/devices/list');
        if (r && Array.isArray(r.devices)) {
            const names = {};
            r.devices.forEach((x) => {
                if (x.hostname) {
                    names[x.address] = x.hostname;
                }
            });
            this.names = names;
        }
    }

    onWidgetClose() {
        super.onWidgetClose();
        this.pipeEls = {};
    }
}
