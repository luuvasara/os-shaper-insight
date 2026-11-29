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
    let data = null;
    /* one view, two pages (2026.11.25c): the compiled configuration, and Diagnostics, the full issue report */
    const DIAG = '{{ siMode|default("compiled") }}' === 'diagnostics';

    function redacted() {
        return $('#sa-redact').is(':checked');
    }

    /* 2026.11.25e: private addresses are hidden by default too; the second checkbox keeps them */
    function keepPrivate() {
        return $('#sa-keep-private').is(':checked');
    }

    function panelText(p) {
        return redacted() ? (keepPrivate() ? p.redacted_keep : p.redacted) : p.text;
    }

    function render() {
        if (!data || !data.panels) {
            $('#sa-panels').html('<div class="alert alert-danger" role="alert"><i class="fa fa-times-circle" aria-hidden="true"></i> ' +
                '{{ lang._("Could not read the compiled configuration (configd did not answer). Try again in a moment.") }}</div>');
            return;
        }
        const r = (keepPrivate() ? data.redactions_keep : data.redactions) || {};
        const urls = (r.url || 0) + (r.cred || 0);
        const lan = (r.lan4 || 0) + (r.lan6 || 0);
        const hidden = r.v4 + r.v6 + lan + r.mac + r.duid + r.host + (r.descr || 0) + urls + (r.user || 0) + (r.email || 0) + (r.secret || 0);
        $('#sa-keep-private').prop('disabled', !redacted());
        $('#sa-redact-info').text(redacted() ?
            ('{{ lang._("Hidden") }}: ' + hidden + ' (' + r.v4 + ' public IPv4, ' + r.v6 + ' public IPv6, ' + lan + ' {{ lang._("private addresses") }}, ' + (r.mac + r.duid) +
             ' MAC/DUID, ' + r.host + ' host names, ' + urls + ' {{ lang._("URL paths, queries or logins") }}, ' + (r.user || 0) + ' {{ lang._("login names") }}, ' + (r.email || 0) + ' {{ lang._("email addresses") }}, ' + (r.secret || 0) + ' {{ lang._("password, token or key values") }}, ' + (r.descr || 0) + ' {{ lang._("descriptions and comments, which can name people or places; descriptions of only digits are kept") }}). ' +
             (keepPrivate() ? r.private_kept + ' {{ lang._("private addresses kept, as you chose.") }}' : '{{ lang._("Kept: 0.0.0.0, :: and loopback, which identify nothing.") }}')) :
            '{{ lang._("Showing everything, including public addresses. Turn hiding back on before you post.") }}');
        $('#sa-panels').html(data.panels.map(function (p) {
            const text = panelText(p) || '{{ lang._("(empty)") }}';
            return '<section class="content-box sa-section sa-panel" aria-labelledby="sa-h-' + p.id + '">' +
                '<h2 id="sa-h-' + p.id + '">' + SA.esc(p.title) + '</h2>' +
                '<p class="sa-lead">' + SA.esc(p.help) + '</p>' +
                '<div class="sa-panel-tools"><button type="button" class="btn btn-default btn-xs sa-copy" data-id="' + p.id + '">' +
                '<i class="fa fa-clipboard" aria-hidden="true"></i> {{ lang._("Copy") }}</button></div>' +
                '<pre tabindex="0" aria-label="' + SA.esc(p.title) + '">' + SA.esc(text) + '</pre></section>';
        }).join(''));
        renderReport();
        document.body.setAttribute('data-sa-ready', '1');
    }

    /* 2026.11.25c: one Markdown issue report built by the backend (compiled.py, lib/report.py), so the copy,
       the download and the shown block are the same text; the redacted form when hiding is on */
    function forumPost() {
        return (redacted() ? (keepPrivate() ? data.report_redacted_keep : data.report_redacted) : data.report) || '';
    }

    function renderReport() {
        const c = (keepPrivate() ? data.redaction_check_keep : data.redaction_check) || {};
        const left = Object.keys(c.left || {});
        $('#sa-report-check').html(redacted() ? (c.clean ?
            SA.badge('ok', '{{ lang._("redaction check passed") }}') + ' {{ lang._("A second scan of the finished report found nothing left to hide.") }}' :
            SA.badge('warn', '{{ lang._("redaction check") }}') + ' {{ lang._("A second scan still found") }}: ' + SA.esc(left.map(function (k) { return c.left[k] + ' ' + k; }).join(', ')) +
            '. {{ lang._("Read the report before posting it.") }}') :
            SA.badge('warn', '{{ lang._("not redacted") }}') + ' {{ lang._("Turn hiding on before you post.") }}');
        /* 2026.11.25g: without the login names the redaction cannot be trusted: copying the redacted text is
           disabled and the page says why (fail closed) */
        const blocked = redacted() && !!c.error;
        $('#sa-copy-forum, #sa-download, .sa-copy').prop('disabled', blocked);
        if (blocked) {
            $('#sa-report-check').html(SA.badge('bad', '{{ lang._("copying disabled") }}') + ' ' + SA.esc(c.error) +
                '. {{ lang._("Ex.: reload the page once config.xml is readable again.") }}');
        }
        if (DIAG) {
            $('#sa-report pre').text(blocked ? '' : forumPost());
        }
    }

    function copy(text, btn) {
        const done = function () {
            const $b = $(btn), old = $b.html();
            $b.html('<i class="fa fa-check" aria-hidden="true"></i> {{ lang._("Copied") }}');
            setTimeout(function () { $b.html(old); }, 2000);
        };
        if (navigator.clipboard && window.isSecureContext) {
            navigator.clipboard.writeText(text).then(done, function () { fallback(text); done(); });
        } else {
            fallback(text);
            done();
        }
    }

    function fallback(text) {
        const ta = document.createElement('textarea');
        ta.value = text;
        ta.setAttribute('readonly', '');
        ta.style.position = 'fixed';
        ta.style.top = '-1000px';
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        document.body.removeChild(ta);
    }

    function load() {
        $('#sa-reload i').addClass('fa-spin');
        return SA.get(DIAG ? '/api/shaperinsight/diagnostics/show' : '/api/shaperinsight/compiled/show').then(function (d) { data = d; render(); },
            function () { data = null; render(); }).finally(function () { $('#sa-reload i').removeClass('fa-spin'); });
    }

    $('#sa-redact, #sa-keep-private').on('change', render);
    $('#sa-reload').on('click', load);
    $(document).on('click', '.sa-copy', function () {
        const id = $(this).data('id');
        const p = data.panels.find(function (x) { return x.id === id; });
        copy(panelText(p), this);
    });
    $('#sa-copy-forum').on('click', function () { copy(forumPost(), this); });
    $('#sa-download').on('click', function () {
        const blob = new Blob([forumPost()], {type: 'text/markdown'});
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = (DIAG ? 'shaper-issue-report' : 'shaper-config') + (redacted() ? '-redacted' : '') + '.md';
        a.click();
        setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
    });
    SA.loadGlossary().then(load);
});
</script>

<div class="content-box sa-section">
{% if siMode|default('compiled') == 'diagnostics' %}
    <h1 class="sr-only">{{ lang._('Shaper diagnostics') }}</h1>
    <p class="sa-lead">{{ lang._('Everything a bug report on the shaper or CAKE needs, so nobody has to look it up in a shell: versions, file paths and packages, where the configuration comes from, runtime settings, interfaces, the system, the checks, the generated and loaded configuration, counters and recent log lines. Each line names the command or file it was read from. Ex.: paste the copied report into a GitHub issue for os-cake or Shaper Insight. Read-only: nothing here changes the firewall.') }}</p>
{% else %}
    <h1 class="sr-only">{{ lang._('Compiled shaper configuration') }}</h1>
    <p class="sa-lead">{{ lang._('Everything the shaper generated and what the kernel has loaded, as text you can paste into a forum post or bug report, headed by the versions and files it runs on. Read-only: nothing here changes the firewall.') }}
        {{ lang._('Full issue report (runtime settings, interfaces, system, checks, logs):') }} <a href="/ui/shaperinsight/diagnostics">{{ lang._('Diagnostics') }}</a>.</p>
{% endif %}
    <div class="sa-toolbar">
        <div class="checkbox" style="margin:0">
            <label for="sa-redact"><input type="checkbox" id="sa-redact" checked> {{ lang._('Hide addresses, MAC addresses, host names and descriptions') }}</label>
        </div>
        <div class="checkbox" style="margin:0">
            <label for="sa-keep-private"><input type="checkbox" id="sa-keep-private"> {{ lang._('Keep private addresses (RFC 1918 / ULA)') }}</label>
            <span class="sa-meta">{{ lang._('Off by default: they show the inside of your network. Ex.: keep them when a rule should match 192.168.1.20 and does not.') }}</span>
        </div>
        <p class="sa-meta" id="sa-read-first" style="flex-basis:100%;margin:0"><i class="fa fa-eye" aria-hidden="true"></i> {{ lang._('Check the report before posting: hiding is automatic but cannot know every secret format.') }}</p>
        <button type="button" id="sa-copy-forum" class="btn btn-primary btn-sm"><i class="fa fa-clipboard" aria-hidden="true"></i> {% if siMode|default('compiled') == 'diagnostics' %}{{ lang._('Copy issue report (Markdown)') }}{% else %}{{ lang._('Copy all as forum post (Markdown)') }}{% endif %}</button>
        <button type="button" id="sa-download" class="btn btn-default btn-sm"><i class="fa fa-download" aria-hidden="true"></i> {{ lang._('Download .md') }}</button>
        <button type="button" id="sa-reload" class="btn btn-default btn-sm"><i class="fa fa-refresh" aria-hidden="true"></i> {{ lang._('Read again') }}</button>
    </div>
    <p id="sa-redact-info" class="sa-meta" aria-live="polite"></p>
    <p id="sa-report-check" class="sa-meta"></p>
{% if siMode|default('compiled') == 'diagnostics' %}
    <details id="sa-report">
        <summary>{{ lang._('Show the issue report (exactly what the copy button copies)') }}</summary>
        <pre tabindex="0" aria-label="{{ lang._('Issue report') }}"></pre>
    </details>
{% endif %}
</div>
<div id="sa-panels"><div class="content-box sa-section"><i class="fa fa-spinner fa-pulse" aria-hidden="true"></i> {{ lang._('Reading the configuration...') }}</div></div>
