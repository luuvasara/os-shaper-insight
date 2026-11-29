{#
 # Copyright (C) 2026 os-shaper-insight contributors
 # All rights reserved.
 #
 # Redistribution and use in source and binary forms, with or without
 # modification, are permitted provided that the following conditions are met:
 #
 # 1. Redistributions of source code must retain the above copyright notice,
 #    this list of conditions and the following disclaimer.
 #
 # 2. Redistributions in binary form must reproduce the above copyright
 #    notice, this list of conditions and the following disclaimer in the
 #    documentation and/or other materials provided with the distribution.
 #
 # THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
 # INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
 # AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
 # AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
 # OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
 # SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
 # INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
 # CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
 # ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
 # POSSIBILITY OF SUCH DAMAGE.
 #}
<link rel="stylesheet" href="{{ cache_safe('/ui/css/shaperinsight/shaperinsight.css') }}">
<script src="{{ cache_safe('/ui/js/shaperinsight/ipcompare.js') }}"></script>
<script src="{{ cache_safe('/ui/js/shaperinsight/common.js') }}"></script>
<script>
'use strict';
$(document).ready(function () {
    const esc = SA.esc;
    const grid = $("#{{ formGridPriority['table_id'] }}").UIBootgrid({
        search: '/api/shaperinsight/priorities/search_item/',
        get: '/api/shaperinsight/priorities/get_item/',
        set: '/api/shaperinsight/priorities/set_item/',
        add: '/api/shaperinsight/priorities/add_item/',
        del: '/api/shaperinsight/priorities/del_item/',
        toggle: '/api/shaperinsight/priorities/toggle_item/'
    });
    $("#reconfigureAct").SimpleActionButton({onAction: function () { loadStatus(); } });

    let chosen = {};
    let aliasInfo = {};
    let hostInfo = {};
    function addAs(target, label) {
        const has = chosen[target.toLowerCase()];
        return has ? '<span class="sa-pick-has">' + esc(has === 'interactive' ? 'Interactive' : 'Background') + '</span>' :
            ['interactive', 'background'].map(function (c) {
                return '<button type="button" class="btn btn-default btn-xs sa-pick" data-target="' + esc(target) +
                    '" data-class="' + c + '" data-descr="' + esc(label) + '">' + (c === 'interactive' ? 'Interactive' : 'Background') + '</button>';
            }).join(' ');
    }
    const DEV_COLS = [{title: 'Name', field: 'name'}, {title: 'IP', field: 'ip', type: 'ip'}, {title: 'MAC', field: 'mac', wide: true, minWidth: 140},
        {title: 'Manufacturer', field: 'vendor', wide: true}, {title: 'Known from', field: 'source', wide: true}, {title: 'Add as', field: 'add', type: 'html', sort: false, minWidth: 100}];
    const ALIAS_COLS = [{title: 'Alias', field: 'alias', type: 'html'}, {title: 'Type', field: 'type'},
        {title: 'Content', field: 'content', minWidth: 120}, {title: 'Add as', field: 'add', type: 'html', sort: false, minWidth: 100}];
    function loadDevices() {
        ajaxGet('/api/shaperinsight/priorities/search_item/', {rowCount: -1}, function (rows) {
            if (!rows || !Array.isArray(rows.rows)) {
                SA.table('#sa-devices', DEV_COLS, [], {empty: 'Not available: the saved priorities could not be read, so the list cannot show which devices have one.'});
                return;
            }
            chosen = {};
            (rows.rows || []).forEach(function (r) {
                chosen[String(r.target).toLowerCase()] = r['class'];
            });
            Promise.all([SA.get('/api/shaperinsight/devices/list'),
                SA.get('/api/shaperinsight/sampler/hosts').catch(function () { return {}; })]).then(function (res) {
                const d = res[0];
                hostInfo = (res[1] && res[1].hosts) || {};
                if (!d || !d.devices) { throw new Error('no data'); }
                aliasInfo = {};
                (d.aliases || []).forEach(function (a) { aliasInfo[a.name] = a; });
                SA.table('#sa-devices', DEV_COLS, (d.devices || []).map(function (x) {
                    /* a MAC follows the device to a new address; without one, the address */
                    const target = x.mac || x.address;
                    const info = hostInfo[x.address] || {};
                    return {name: x.hostname || '', ip: x.address, mac: x.mac || info.mac || '', vendor: info.vendor || '',
                        source: x.sources.join(', ') + (x.static ? '' : (x.mac ? ' (address may change; picked by MAC)' :
                            ' (no MAC known: picked by this address, which may change)')),
                        add: addAs(target, x.hostname || x.address)};
                }), {sort: ['ip', 'asc'], label: 'Devices', empty: 'No DHCP leases or reservations found (Kea or Dnsmasq). Use + above to enter a MAC or IP address.'});
                SA.table('#sa-aliases', ALIAS_COLS, (d.aliases || []).map(function (x) {
                    return {alias: SA.ref('alias', x.name, x) + (x.description ? '<br><span class="sa-note">' + esc(x.description) + '</span>' : ''),
                        type: x.type, content: x.content, add: addAs(x.name, x.name)};
                }), {sort: ['alias', 'asc'], label: 'Aliases', empty: 'No host or network aliases.'});
                loadStatus();
            }).catch(function (e) {
                // an API error is an error, not "no devices" (core's ajaxGet hands {} to the callback)
                SA.table('#sa-devices', DEV_COLS, [], {empty: 'Not available: the device list could not be read (' + e.message + '). Use + above to enter a MAC or IP address.'});
            });
        });
    }
    $(document).on('click', '.sa-pick', function () {
        const b = $(this);
        ajaxCall('/api/shaperinsight/priorities/add_item/', {priority: {enabled: '1', target: b.attr('data-target'),
            'class': b.attr('data-class'), description: b.attr('data-descr')} }, function (r) {
            if (r.result === 'saved') {
                grid.bootgrid('reload');
                loadDevices();
                $('#sa-apply-hint').show();
            } else {
                $('#sa-pick-error').text(Object.values(r.validations || {}).join(' ')).show();
            }
        });
    });
    grid.on('loaded.rs.jquery.bootgrid', function () { loadDevices(); });

    function loadStatus() {
        SA.get('/api/shaperinsight/priorities/status').then(function (d) {
            if (!d || !d.classes) { throw new Error((d && d.message) || 'no data'); }
            const rules = {};
            (d.rules || []).forEach(function (r) { rules[r.number] = r; });
            let html = '';
            if (d.last && d.last.status !== 'ok') {
                html += '<div class="alert alert-danger" role="alert"><b>The last ' + esc(d.last.command || 'load') +
                    ' of the marks failed</b>' + (d.last.kept_previous ? ' (the previous marks stay loaded)' : '') + ': ' +
                    (d.last.errors || []).map(esc).join('; ') + '</div>';
            }
            if (!(d.links || []).length) {
                html += '<div class="alert alert-warning" role="status">No internet link has a CAKE pipe that sorts by priority ' +
                    '(diffserv4), so marks would change nothing yet. Run <a href="/ui/shaperinsight/wizard">setup</a> again: ' +
                    'with priorities saved, its plan switches the CAKE pipes to diffserv4.</div>';
            } else {
                /* what is loaded (rules 2000-2009 clear the marks), not only what is saved */
                const loaded = (d.rules || []).length > 0;
                const cleared = (d.rules || []).some(function (r) { return r.number >= 2000 && r.number <= 2009; });
                html += '<p>Marked on: <b>' + d.links.map(esc).join(', ') + '</b>. The marks only choose a class inside the ' +
                    'same shared pipe: no extra pipe, nothing reserved.' + (loaded ? ' Incoming marks from the internet: <b>' +
                    (cleared ? 'cleared' : 'kept') + '</b>' + (cleared === !!d.trust_incoming ?
                        ' (the saved setting differs: press Apply to load it)' : '') + '.' : '') + '</p>';
            }
            /* the table node stays across refreshes, so SA.table keeps the sort */
            $('#sa-prio-head').html(html);
            SA.table('#sa-prio-classes', [
                {title: 'Priority', field: 'cls', type: 'html'}, {title: 'What it does', field: 'what'},
                {title: 'Devices now', field: 'members', type: 'html', minWidth: 120},
                {title: 'Marked so far', field: 'bytes', type: 'num', fmt: function (v) { return v === null ? 'not loaded' : (v / 1e6).toFixed(1) + ' MB'; }}
            ], (d.classes || []).map(function (c) {
                const mine = (d.rules || []).filter(function (r) { return r.rule.indexOf('setdscp ' + c.dscp + ' ') === 0; });
                const bytes = mine.reduce(function (a, r) { return a + r.bytes; }, 0);
                return {cls: '<b>' + esc(c['class'] === 'interactive' ? 'Interactive' : 'Background') + '</b><br>' +
                        '<span class="sa-note">CAKE ' + esc(c.tin) + ' class, DSCP ' + esc(c.dscp.toUpperCase()) + '</span>',
                    what: c.what, bytes: mine.length ? bytes : null,
                    members: c.members.length ? c.members.map(function (m) {
                        const name = aliasInfo[m.target] ? SA.ref('alias', m.target, aliasInfo[m.target]) : esc(m.target);
                        if (m.port) {
                            return name + ': every device, this port on either end';
                        }
                        return name + ': ' + (m.addresses.length ? m.addresses.map(esc).join(', ') :
                            '<i class="fa fa-exclamation-triangle" aria-hidden="true"></i> ' +
                            (aliasInfo[m.target] ? 'this alias resolves to no address: nothing is marked' : 'no address found yet (device offline?)')) +
                            (m.warning ? '<br>' + SA.badge('warn', 'Shared MAC') + ' <span class="sa-note">' + esc(m.warning) + '</span>' : '');
                    }).join('<br>') : '<span class="sa-note">none</span>'};
            }), {sort: ['cls', 'asc'], label: 'Priorities now loaded', empty: 'No priority is set.'});
            document.body.setAttribute('data-sa-ready', '1');
        }).catch(function (e) {
            $('#sa-prio-head').html('<div class="alert alert-danger" role="alert">' + SA.badge('bad', 'Not available') +
                ' The status could not be read (' + esc(e.message) + '), so nothing is known about the marks right now.</div>');
            document.body.setAttribute('data-sa-ready', '1');
        });
    }
    loadStatus();

    /* marks from the internet: cleared (default) or kept; saved now, loaded by Apply */
    SA.get('/api/shaperinsight/settings/get').then(function (r) {
        const g = (r.shaperinsight || {}).general || {};
        $('#sa-trust-dscp').prop('checked', g.trust_incoming_dscp === '1').prop('disabled', false);
    }).catch(function () {
        $('#sa-trust-error').text('The setting could not be read, so it cannot be changed right now.').show();
    });
    $('#sa-trust-dscp').on('change', function () {
        const box = $(this);
        $('#sa-trust-error').hide();
        ajaxCall('/api/shaperinsight/settings/set', {shaperinsight: {general: {trust_incoming_dscp: box.is(':checked') ? '1' : '0'}}}, function (r) {
            if (r && r.result === 'saved') {
                $('#sa-trust-hint').show();
                loadStatus();      /* the head line now says the saved setting differs */
            } else {
                box.prop('checked', !box.is(':checked'));
                $('#sa-trust-error').text('Not saved: ' + Object.values((r && r.validations) || {}).join(' ')).show();
            }
        });
    });
    // after Apply: show what loaded, including a failure
    $(document).ajaxComplete(function (ev, xhr, opts) {
        if (opts.url && opts.url.indexOf('/api/shaperinsight/priorities/apply') === 0) { loadStatus(); }
    });
});
</script>

<section class="page-content-main">
<div class="content-box sa-intro">
    <p>Give chosen devices a priority on the internet line. A device is not given its own speed limit: its traffic is
    marked (<span class="sa-chip-slot" data-term="dscp">DSCP</span>), and CAKE sorts it into one of its
    <span class="sa-chip-slot" data-term="tin">tins</span> (classes) inside the same shared pipe. Unused capacity is always shared,
    so nothing is reserved or wasted.</p>
    <p>A priority is <b>per device</b>: picked by its MAC address, it covers every address the device uses
    (IPv4 and all its IPv6 addresses), looked up again every minute. CAKE's fair sharing is different: it is per
    address (<span class="sa-chip-slot" data-term="host-isolation">host isolation</span>), so a device that uses
    IPv4 and IPv6 at the same time gets one share for each.</p>
    <p>A priority can also be <b>per port</b>: <code>udp/51820</code> or <code>tcp+udp/6881-6889</code> marks
    that traffic from every device, in both directions. Background is generic: anything that should give way
    (backups, a VPN tunnel full of downloads, a file-sharing port, update servers by alias).</p>
    <p class="sa-note">Example: <b>Interactive</b> for the console and the work laptop keeps calls and games
    responsive while someone downloads; <b>Background</b> for the backup server makes it give way. Marking a heavy
    download as Interactive does not make it faster: Interactive has priority only up to half the line.</p>
</div>
<div class="content-box">
    <h2 class="sa-h">Priorities</h2>
    {{ partial('layout_partials/base_bootgrid_table', formGridPriority) }}
</div>
<div class="content-box sa-intro">
    <h2 class="sa-h">Pick from your network</h2>
    <p class="sa-note" id="sa-apply-hint" style="display:none" role="status">Added. Press Apply below to load the marks.</p>
    <p class="text-danger" id="sa-pick-error" style="display:none" role="alert"></p>
    <details open><summary>Devices (DHCP leases and reservations)</summary>
    <div id="sa-devices"></div>
    </details>
    <details><summary>Aliases (host and network)</summary>
    <div id="sa-aliases"></div>
    </details>
</div>
<div class="content-box sa-intro">
    <h2 class="sa-h">Marks from the internet</h2>
    <p>While a priority is enabled, the DSCP mark on <b>every packet arriving from the internet</b> is cleared
    on the marked links, not only on the traffic of your chosen devices. Then only the priorities above choose a
    class for incoming traffic. Without this, any remote sender could mark its packets as Voice and get ahead of
    your devices, and a provider that marks all traffic CS1 would push ordinary downloads into Background.
    Marks your own devices set on outgoing traffic are kept.</p>
    <p><label><input type="checkbox" id="sa-trust-dscp" disabled>
    Keep incoming marks (do not clear them)</label></p>
    <p class="sa-note">Tick this only if your provider's marks are worth keeping (ex. a VoIP provider that marks its
    calls EF, on a line whose provider does not re-mark traffic). Remote senders then choose the class of any
    incoming traffic your priorities do not mark. Press Apply below after changing it.</p>
    <p class="sa-note" id="sa-trust-hint" style="display:none" role="status">Saved. Press Apply below to load it.</p>
    <p class="text-danger" id="sa-trust-error" style="display:none" role="alert"></p>
</div>
<div class="content-box sa-intro">
    <h2 class="sa-h">Now loaded</h2>
    <div id="sa-prio-status"><div id="sa-prio-head" aria-live="polite"></div><div id="sa-prio-classes"></div>
        <p class="sa-note">Addresses are looked up again every minute (DHCP leases, ARP, IPv6 neighbours).</p></div>
</div>
</section>
{{ partial('layout_partials/base_apply_button', {'data_endpoint': '/api/shaperinsight/priorities/apply'}) }}
{{ partial('layout_partials/base_dialog',['fields':formDialogPriority,'id':formGridPriority['edit_dialog_id'],'label':lang._('Edit priority')]) }}
