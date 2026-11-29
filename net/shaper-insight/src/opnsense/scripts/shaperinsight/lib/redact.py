"""
    Copyright (c) 2026 os-shaper-insight contributors
    All rights reserved.

    Redistribution and use in source and binary forms, with or without
    modification, are permitted provided that the following conditions are met:

    1. Redistributions of source code must retain the above copyright notice,
     this list of conditions and the following disclaimer.

    2. Redistributions in binary form must reproduce the above copyright
     notice, this list of conditions and the following disclaimer in the
     documentation and/or other materials provided with the distribution.

    THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
    INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
    AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
    AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
    OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
    SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
    INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
    CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
    ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
    POSSIBILITY OF SUCH DAMAGE.
    --------------------------------------------------------------------------------------
    Redaction for text that users paste into forum posts and issue reports. It fails closed.

    2026.11.25h: one tokenizer instead of passes in a row (five reviews each found a new
    ordering bug). The text is split into maximal non-space runs; each run is classified
    once, as a whole where it is a URL, otherwise per token inside it, in this order:

      URL scheme://...: userinfo -> <cred-N>, host classified (address, allow-listed name
        or <host-N>), path + query + fragment -> one <url-N>; only the exact allow-list
        (the opnsense-cake project and its release tags) stays as written
      /home/<name> or /usr/home/<name> in a path -> /home/<user-N>
      then each token of the run (word characters and . : % -, an optional /NN):
        IPv4/IPv6 address (CIDR, zone, v4:port, [v6]:port)  -> <public-v4-N>, <public-v6-N>,
          with lan=True <lan-v4-N>/<lan-v6-N> for private ones (prefix length kept);
          0.0.0.0, :: and loopback stay; with lan=False private ones stay
        MAC (aa:bb.., aa-bb.., aabb.ccdd.eeff, aabbccddeeff with a letter) -> <mac-N>
        DUID and longer colon/dash hex byte strings          -> <duid-N>
        non-canonical dotted quads (010.0.0.1, 300.1.1.1)    -> <addr-N>
        host names (a dot, last label starting with a letter) -> <host-N>
        any other token: login names (case-insensitive, any non-alphanumeric is a
          boundary) -> <user-N>; one-word descriptions -> <descr-N>
    Kept: numbers and versions (26.7.9_3, 15.1-RELEASE), tokens that EXACTLY match the
    caller's allow-list (sysctl names read from the kernel, file names the caller emits).

    Descriptions of several words are found first, on the raw text, and become opaque
    sentinels (private-use characters stripped from every input): a sentinel counts as part
    of the token it sits in, and a token holding one is replaced whole. With
    descriptions=True the free text after "#" or "//" (not "://") is replaced whole, before
    tokenizing. Placeholders already in the text (a rescan of a redacted report) stay.
    The same value gets the same placeholder in every panel of one page.
"""
import ipaddress
import re
import unicodedata

# a token inside a run; description sentinels (\ue000-\ue0ff) are token characters
TOKEN = re.compile(r'(?:[\w\ue000-\ue0ff]|:(?=[:0-9A-Fa-f]))[\w.:%\-\ue000-\ue0ff]*(?:/\d{1,3})?')
TRAIL = '.:-_%'
RUN = re.compile(r'(\s+)')
MAC_COLON = re.compile(r'[0-9A-Fa-f]{2}([:-])[0-9A-Fa-f]{2}(?:\1[0-9A-Fa-f]{2}){4,}')
MAC_DOTTED = re.compile(r'[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}')
MAC_BARE = re.compile(r'(?=[0-9]*[A-Fa-f])[0-9A-Fa-f]{12}')
# "#" or "//" (not after a scheme's ':') starts a comment; \ue002 marks where a description that itself held "#"
# or "//" ended: what follows on that line was a comment
COMMENT_MARK = re.compile('#|(?<!:)//|\ue002')
# a scheme: the letters, digits, + . - before "://", starting at a letter that no letter precedes ("-https://",
# "...https://" and "1.https://" all start a URL; 25j review)
URL_START = re.compile(r'(?<![A-Za-z])[A-Za-z][A-Za-z0-9+.-]*://')
# an email address, whoever it belongs to -> <email-N> (outside URLs)
# (a quoted local part, a one-label domain such as localhost, or an [address] domain too)
# (any characters but space @ < > " ( ) , ; : and sentinels before the @, or a quoted local part; a Unicode
# domain of one or more labels, or an [address]; 25k)
EMAIL = re.compile(r'(?:"[^"\n@]*"|(?<![^\s@<>"(),;:\ue000-\uf8ff])[^\s@<>"(),;:\ue000-\uf8ff]+)@'
                   r'(?:\[[^\]\s]+\]|[^\W_](?:[\w-]*[^\W_])?(?:\.[^\W_](?:[\w-]*[^\W_])?)*)(?![\w-])')
# key=value and key: value secrets anywhere (outside URLs; a URL's query is the URL classifier's): the value ->
# <secret-N>. A compound key (db_password, X-Api-Key, --token) and a quoted key ("password": "x") count; only a key
# after "." (a sysctl name such as net.inet.ip.dummynet.key) or glued inside a word (monkey) is not one; pass...,
# secret... and token... take any suffix (passphrase, secret_key). Separators = : => := == (25l). A quoted value
# may hold escaped quotes; an unquoted one runs to the next whitespace; after a Bearer/Basic/Token/Digest scheme
# word, the next word is the value. Prefix and suffix are bounded so a run like pass_pass_... stays linear.
# Spotting secrets in free text is best effort: the log panel keeps only shaper lines for that reason (25l).
# pass/secret/token may be glued to a prefix (PGPASSWORD, onepass: hidden too); the short keys need a _ or - before
# them (db_key, X-Auth), so monkey= and hotkey= stay
SECRET_KEY = (r'(?:[\w-]{0,40}(?:pass[\w-]{0,40}|secret[\w-]{0,40}|token[\w-]{0,40})|'
              r'(?:[\w-]{0,40}[_-])?(?:pwd|api[_-]?key|key|auth(?:orization)?|cred(?:ential)?s?|psk))')
# = : => := == and any run of = and : with an optional > (:=>, ==>, =:)
SEP = r'(?:[=:]{1,3}>?)'
# a value that starts with a quote hides the rest of the line, from the opening quote on: no quote parsing, so no
# reading of escapes can differ from the program that wrote the line (25n, after two rounds of quote differentials)
QUOTED = r'"[^\n]*|\'[^\n]*'
SECRET_KV = re.compile(r'(?i)(?<![\w.:-])(' + SECRET_KEY + r')(["\']?[ \t]*' + SEP + r'[ \t]*)'
                       r'((?:(?:bearer|basic|token|digest)[ \t]+)?)(' + QUOTED + r'|\S+)')
# a command-line option with a space: --password X, --api-key X, -p X (25l)
SECRET_OPT = re.compile(r'(?i)(?<![\w.-])(--?' + SECRET_KEY + r'|-p)([ \t]+)()(' + QUOTED + r'|(?!-)\S+)')
# HTTP credentials: the rest of the line after the key is the secret, whatever scheme word it has; inside a
# quoted string ("Authorization: Bearer x"), up to the closing quote, which stays (25l)
SECRET_HEADER = re.compile(r'(?i)(?<![\w.-])((?:proxy-)?authorization|(?:set-)?cookie)(["\']?[ \t]*' + SEP +
                           r'[ \t]*)(\S.*)$')
# a description's words are split at any run of non-word characters or "_"; in the text any run of those, or
# none, may stand between them (Kids room, Kids-room, Kids_room, Kids.room, Kids+room, and Kids<WJ>room, which
# reads "Kidsroom" once the invisible joiner is dropped); sentinels never count as a separator
WORD_SPLIT = r'[\W_]+'
WORD_SEP = r'(?:[^\w\ue000-\uf8ff]|_)*'
URL_TRAIL = '.,;:!?)]}>\'"`'
URL_PAIRS = {'(': ')', '[': ']', '{': '}', '<': '>', '"': '"', "'": "'", '`': '`'}
# the only URLs a report keeps as written: the upstream CAKE project and its release tags
URL_ALLOW = re.compile(r'https://github\.com/pletch/opnsense-cake(?:/releases/tag/v\d+(?:\.\d+)*)?')
HOME = re.compile(r'(/(?:usr/)?home/)([^/\s]+)')
HOME_TRAIL = '.,;:!?)]}>\'"`'
# description sentinels (token characters) and output sentinels (boundaries), both private-use characters
DSENT = re.compile('\ue000([\ue010-\ue0ff]+)\ue001')
OSENT = re.compile('\ue100([\ue110-\ue1ff]+)\ue101')
LABELS = ('public-v4', 'public-v6', 'lan-v4', 'lan-v6', 'mac', 'duid', 'addr', 'host', 'descr', 'url', 'cred',
          'user', 'email', 'secret')
PLACEHOLDER = re.compile(r'<[a-z0-9]+(?:-[a-z0-9]+)*-\d+>')
KNOWN_PLACEHOLDER = re.compile(r'<(?:%s)-\d+>' % '|'.join(LABELS))
SEALED = re.compile(KNOWN_PLACEHOLDER.pattern + '["\']*')
# every address shape the redaction check looks for in a finished report (IPv4, IPv6, with or without /NN)
ADDR_V4 = re.compile(r'(?<![\w.])(\d{1,3}(?:\.\d{1,3}){3})(?:/\d{1,2})?(?![\w])')
ADDR_V6 = re.compile(r'(?<![\w:.])([0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{0,4}){2,7})(?:%\w+)?(?:/\d{1,3})?(?![\w:])')
# a multi-word description as a whole: no [\w.:%-] around it; a sentence's '.' or ':' after it still ends it
LIT_BEFORE = r'(?<![\w.:%-])'
LIT_AFTER = r'(?![\w%-])(?![.:][\w%-])'
QUAD = re.compile(r'(?<!\d)(\d+(?:\.\d+){3})(?!\d)')
# an IPv6 address glued to other characters (x2a01:4f8::1): found inside a token (review S12)
EMBEDDED6 = re.compile(r'[0-9A-Fa-f]{1,4}(?::[0-9A-Fa-f]{0,4}){2,7}')
CGNAT = ipaddress.ip_network('100.64.0.0/10')
SYSCTL_NAME = re.compile(r'^([a-z][a-z0-9_]*(?:\.[a-z0-9_%]+)+)[=:]', re.M)


def sysctl_names(text):
    """ the names of `sysctl -e` (name=value) or `sysctl` (name: value) output lines; only
    for text read from the kernel, never for config or user text """
    return set(SYSCTL_NAME.findall(text or ''))


def normalize(text):
    """ the one normalization for text, descriptions, login names and the check (25j): format characters
    (Unicode Cf: zero-width space/joiners, bidi marks, soft hyphen) could hide a name from every pattern, and
    private-use characters (Co) are what the sentinels are made of; both are dropped """
    if not text:
        return text or ''
    return ''.join(c for c in text if unicodedata.category(c) not in ('Cf', 'Co'))


def identifying(v):
    """ a description that can name someone: at least 3 characters and a letter; one of only digits or
    punctuation ("10", "1-2") or shorter than 3 is kept and not looked for (25j) """
    v = normalize(v or '').strip()
    return len(v) >= 3 and re.search(r'[^\W\d_]', v) is not None


def words_of(v):
    """ a description's words, split where WORD_SEP splits them """
    return [w for w in re.split(WORD_SPLIT, v) if w]


def _sent(start, k):
    return start + chr(ord(start) + 0x10 + k % 240) * (1 + k // 240) + chr(ord(start) + 1)


def _sent_index(body, start):
    return (len(body) - 1) * 240 + (ord(body[0]) - ord(start) - 0x10)


class Redactor:
    def __init__(self, allow=(), lan=False):
        """ :param allow: exact tokens to keep (sysctl names, file names the caller emits)
        :param lan: replace private addresses too (<lan-v4-N>, <lan-v6-N>); only 0.0.0.0, :: and loopback stay """
        self.allow = set(allow)
        self.lan = lan
        self.maps = {'v4': {}, 'v6': {}, 'mac': {}, 'duid': {}, 'addr': {}, 'host': {}, 'descr': {}, 'url': {},
                     'cred': {}, 'lan4': {}, 'lan6': {}, 'user': {}, 'email': {}, 'secret': {}}
        self.private_kept = set()
        self._descr = []      # description sentinels: index -> description
        self._out = []        # output sentinels: index -> final text
        self._names_rx, self._names_kind, self._names_orig = None, {}, {}

    # ------------------------------------------------------------------ placeholders
    def _tag(self, kind, value, label):
        table = self.maps[kind]
        if value not in table:
            table[value] = '<%s-%d>' % (label, len(table) + 1)
        return table[value]

    def _o(self, text):
        """ final text that no later step may look into (a placeholder, a classified URL) """
        self._out.append(text)
        return _sent('\ue100', len(self._out) - 1)

    def _dmark(self, v):
        if v not in self._descr:
            self._descr.append(v)
        return _sent('\ue000', self._descr.index(v))

    def _descr_of(self, token):
        """ the <descr-N> of the first description sentinel in a token """
        m = DSENT.search(token)
        return self._tag('descr', self._descr[_sent_index(m.group(1), '\ue000')], 'descr')

    # ------------------------------------------------------------------ classes
    def _ip(self, text):
        """ placeholder for a public address (and with lan=True a private one), the text itself for a kept
        one, None when text is not an IP address """
        core, _, prefix = text.partition('/')
        try:
            ip = ipaddress.ip_address(core)
        except ValueError:
            return None
        check = ip.ipv4_mapped if ip.version == 6 and ip.ipv4_mapped else ip
        local = any([check.is_private, check.is_loopback, check.is_link_local, check.is_unspecified,
                     check.version == 4 and check in CGNAT])
        private = local and not _documentation(check)
        if private and self.lan and not (check.is_unspecified or check.is_loopback):
            kind = 'lan4' if ip.version == 4 else 'lan6'
            return self._tag(kind, str(ip).lower(), 'lan-v%d' % ip.version) + ('/' + prefix if prefix else '')
        if private:
            self.private_kept.add(str(ip))
            return text
        kind, label = ('v4', 'public-v4') if ip.version == 4 else ('v6', 'public-v6')
        return self._tag(kind, str(ip).lower(), label) + ('/' + prefix if prefix else '')

    def _quad(self, m):
        """ a dotted quad inside a token: a canonical private address is kept, anything
        else (public, leading zeros, octet > 255) is replaced """
        q = m.group(1)
        out = self._ip(q)
        return out if out is not None else self._tag('addr', q, 'addr')

    def _token(self, tok):
        """ one token, classified as a whole: (text, 'other' when no class took it) """
        if DSENT.search(tok):
            # a token holding (part of) a description is replaced whole
            return self._descr_of(tok), 'class'
        if MAC_BARE.fullmatch(tok):
            return self._tag('mac', tok.lower(), 'mac'), 'class'
        if MAC_COLON.fullmatch(tok) or MAC_DOTTED.fullmatch(tok):
            octets = len(re.findall(r'[0-9A-Fa-f]{2}', tok.replace('.', '')))
            norm = re.sub(r'[^0-9a-f]', '', tok.lower())
            return (self._tag('mac', norm, 'mac') if octets == 6 else self._tag('duid', norm, 'duid')), 'class'
        out = self._ip(tok)
        if out is not None:
            return out, 'class'
        if tok.count(':') == 1 and '.' in tok:
            host, port = tok.split(':')
            out = self._ip(host)
            if out is not None and port.isdigit():
                return out + ':' + port, 'class'
        if tok in self.allow:
            return tok, 'class'
        new = tok
        if ':' in tok and EMBEDDED6.search(tok):
            def emb(m):
                out = self._ip(m.group(0))
                return out if out is not None else m.group(0)
            new = EMBEDDED6.sub(emb, tok)
        if '.' in new and QUAD.search(new):
            new = QUAD.sub(self._quad, new)
        if new != tok or QUAD.search(tok):
            # an address inside the token (25j): a dotted token that still has a label with a letter outside the
            # address is a host name, replaced whole; otherwise names are looked for in the parts outside the
            # placeholders only (a user called "lan" never splits <lan-v4-1>)
            if '.' in tok:
                labels = [x for x in KNOWN_PLACEHOLDER.sub('\x00', new).split('.') if '\x00' not in x]
                if any(re.search(r'[^\W\d_]', x) for x in labels):
                    return self._tag('host', tok.lower(), 'host'), 'class'
            return ''.join(x if KNOWN_PLACEHOLDER.fullmatch(x) else self._names(x)
                           for x in re.split('(%s)' % KNOWN_PLACEHOLDER.pattern, new)), 'class'
        if '.' in tok and not tok.rsplit('.', 1)[1][:1].isdigit():
            return self._tag('host', tok.lower(), 'host'), 'class'
        return tok, 'other'      # a word, a number or a version (100.000, 26.7.9_3, 15.1-RELEASE-p6)

    def _names(self, tok):
        """ inside an 'other' token only: login names and one-word descriptions, one pass (no match can land
        inside a placeholder another one just wrote) """
        if self._names_rx is None:
            return tok

        def sub(m):
            word = m.group(0).lower()
            kind = self._names_kind[word]
            return self._tag(kind, word if kind == 'user' else self._names_orig[word], kind)
        return self._names_rx.sub(sub, tok)

    def _repl(self, m):
        tok = m.group(0)
        core = tok.rstrip(TRAIL)
        tail = tok[len(core):]
        if not core:
            return tok
        out, kind = self._token(core)
        if kind == 'other':
            out = self._names(out)
        return self._o(out) + tail

    def _url(self, run, start):
        """ the URL that starts at `start` in a run: (prefix end, replaced URL, tail). Kept only when it is
        exactly an allow-listed URL; otherwise userinfo -> <cred-N>, host classified, path + query + fragment
        -> one <url-N>. Description sentinels inside are part of the URL; known placeholders already in it
        (a rescan) stay. """
        opener = run[start - 1] if start > 0 else ''
        core, tail = run[start:], ''
        closer = URL_PAIRS.get(opener)
        if closer and closer in core:
            k = core.rfind(closer)
            core, tail = core[:k], core[k:]
        stripped = core
        while stripped and stripped[-1] in URL_TRAIL and not re.search(KNOWN_PLACEHOLDER.pattern + '$', stripped):
            stripped = stripped[:-1]
        tail = core[len(stripped):] + tail
        core = stripped
        if URL_ALLOW.fullmatch(core):
            return core, tail
        scheme, rest = core.split('://', 1)
        cut = min([k for k in (rest.find('/'), rest.find('?'), rest.find('#')) if k >= 0] or [len(rest)])
        authority, remainder = rest[:cut], rest[cut:]
        userinfo, at, hostport = authority.rpartition('@')
        out = scheme + '://'
        keep = KNOWN_PLACEHOLDER.fullmatch
        if at:
            out += (userinfo if keep(userinfo) else self._tag('cred', userinfo, 'cred')) + '@'
        if hostport.startswith('['):
            host, _, port = hostport[1:].partition(']')
            out += '[' + (host if keep(host) else self._url_host(host)) + ']' + (port if re.fullmatch(r'(:\d+)?', port)
                                                                              else self._tag('url', port, 'url'))
        else:
            host, colon, port = hostport.rpartition(':') if hostport.count(':') == 1 else (hostport, '', '')
            if colon and not port.isdigit():
                host, colon, port = hostport, '', ''
            if host:
                out += host if keep(host) else self._url_host(host)
            out += colon + port
        if remainder:
            # a lone "/", "?" or "#" carries nothing
            out += remainder[0] + (remainder[1:] if not remainder[1:] or keep(remainder[1:])
                                   else self._tag('url', remainder, 'url'))
        return out, tail

    def _url_host(self, host):
        if DSENT.search(host):
            return self._descr_of(host)
        ip = self._ip(host)
        if ip is not None:
            return ip
        return host if host in self.allow else self._tag('host', host.lower(), 'host')

    def _home(self, m):
        name = m.group(2)
        core = name.rstrip(HOME_TRAIL)
        if not core or OSENT.match(core):
            return m.group(0)     # nothing, or a placeholder already there (a rescan)
        if KNOWN_PLACEHOLDER.fullmatch(core):
            return m.group(1) + self._o(core) + name[len(core):]
        return m.group(1) + self._o(self._tag('user', core.lower(), 'user')) + name[len(core):]

    def _segment(self, seg):
        """ the non-URL part of a run: known placeholders stay, /home/<name>, then the tokens """
        seg = KNOWN_PLACEHOLDER.sub(lambda m: self._o(m.group(0)), seg)
        seg = HOME.sub(self._home, seg)
        return TOKEN.sub(self._repl, seg)

    def _comment(self, line):
        """ free text the admin typed (descriptions, comments) can name people and places: everything after
        the first "#", "//" (not "://") or description-held marker that is not inside a URL is replaced whole;
        a comment that is exactly a description or a known placeholder keeps it """
        spans = self._url_spans(line)
        for m in COMMENT_MARK.finditer(line):
            if any(a <= m.start() < b for a, b in spans):
                continue
            body = line[m.end():].strip(' \t')
            if not body:
                continue
            if DSENT.fullmatch(body.replace('\ue002', '')) or KNOWN_PLACEHOLDER.fullmatch(body):
                return line
            lead = '' if m.group(0) == '\ue002' else m.group(0) + ' '
            return line[:m.start()] + lead + self._o(self._tag('descr', body, 'descr'))
        return line

    @staticmethod
    def _url_spans(line):
        spans = []
        for m in URL_START.finditer(line):
            end = re.search(r'\s', line[m.start():])
            spans.append((m.start(), m.start() + end.start() if end else len(line)))
        return spans

    def _kv_email(self, line):
        """ outside URLs (the URL classifier owns its userinfo and query): HTTP credential headers, key=value and
        --option value secrets, then email addresses (25l: secrets first, so a value holding an @ goes whole),
        sealed before tokenizing """
        spans = self._url_spans(line)

        def inside(m):
            return any(a <= m.start() < b for a, b in spans)

        def sealed(v):
            # a placeholder already (a rescan), with the closing quote of a quoted header after it
            return SEALED.fullmatch(v) or OSENT.match(v)

        def headers(text, pos):
            """ every header in text from pos on; a quoted one ends at its closing quote and the search goes on
            after it (-H "Authorization: x" -H 'Cookie: y') """
            while True:     # a loop, not recursion: a line of many quoted headers stays within the stack
                spans[:] = self._url_spans(text)     # positions move as values are sealed
                m = SECRET_HEADER.search(text, pos)
                if not m:
                    return text
                value, tail = m.group(3), ''
                q = text[m.start() - 1] if m.start() else ''
                if q == '"':
                    # the one exception (25n): -H "Authorization: x" ends at its closing double quote when the
                    # reading is unambiguous: no backslash and no quote of either kind before it, and whitespace
                    # or the end of the line after it. Anything else: the rest of the line
                    end = re.match(r'[^"\'\\]*"(?=\s|$)', value)
                    if end:
                        value, tail = value[:end.end() - 1], value[end.end() - 1:]
                if inside(m) or not value.strip() or sealed(value.strip()):
                    pos = m.end(2)
                    continue
                head = text[:m.start()] + m.group(1) + m.group(2) + self._o(self._tag('secret', value, 'secret'))
                text, pos = head + tail, len(head)

        def kvs(rx, text):
            """ every rx match from the start; a skipped match (inside a URL, or already a placeholder) never
            consumes text: the search goes on from the next character, so a skipped quoted value, which runs to
            the end of the line, cannot hide the next real secret from the scan (25o) """
            pos = 0
            while True:
                spans[:] = self._url_spans(text)
                m = rx.search(text, pos)
                if not m:
                    return text
                if inside(m) or sealed(m.group(4)):
                    pos = m.start() + 1
                    continue
                head = text[:m.start()] + m.group(1) + m.group(2) + m.group(3) + \
                    self._o(self._tag('secret', m.group(4), 'secret'))
                text, pos = head + text[m.end():], len(head)

        def email(m):
            return m.group(0) if inside(m) else self._o(self._tag('email', m.group(0).lower(), 'email'))
        line = headers(line, 0)
        spans[:] = self._url_spans(line)
        line = kvs(SECRET_KV, line)
        line = kvs(SECRET_OPT, line)
        spans[:] = self._url_spans(line)
        return EMAIL.sub(email, line)

    def _run(self, run):
        m = URL_START.search(run)
        if not m:
            return self._segment(run)
        url, tail = self._url(run, m.start())
        return self._segment(run[:m.start()]) + self._o(url) + self._run(tail) if tail else \
            self._segment(run[:m.start()]) + self._o(url)

    # ------------------------------------------------------------------ public
    @staticmethod
    def literal_pattern(v):
        """ a description as a regex: whole tokens only, any case, any run of non-word characters (or none)
        between its words (a line break mid-sentence, Kids-room for "Kids room") """
        body = WORD_SEP.join(re.escape(w) for w in words_of(normalize(v)))
        return re.compile(LIT_BEFORE + body + LIT_AFTER, re.I)

    @staticmethod
    def user_pattern(name):
        """ a login name: case-insensitive, any non-alphanumeric character is a boundary (alice:, Alice) """
        return re.compile(r'(?<![A-Za-z0-9])' + re.escape(name) + r'(?![A-Za-z0-9])', re.I)

    def text(self, text, descriptions=False, literals=(), users=()):
        """ :param descriptions: replace the free text after "#" or "//" (comments, descriptions)
        :param literals: descriptions typed into config.xml
        :param users: login names (config.xml system users; root is not hidden) """
        if not text:
            return text
        text = normalize(text)
        words, multi = {}, []
        for v in {normalize(x).strip() for x in literals or () if x and identifying(x)}:
            if re.fullmatch(r'[^\W_]+', v):
                words[v.lower()] = ('descr', v)
            else:
                multi.append(v)
        for u in users or ():
            u = normalize(u or '').strip()
            if u and u.lower() != 'root':
                words[u.lower()] = ('user', u)
        self._names_kind = {k: v[0] for k, v in words.items()}
        self._names_orig = {k: v[1] for k, v in words.items()}
        self._names_rx = re.compile(r'(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])' % '|'.join(
            re.escape(w) for w in sorted(words, key=len, reverse=True)), re.I) if words else None
        # descriptions of several words (or with punctuation) first, on the raw text
        for v in sorted(multi, key=len, reverse=True):
            mark = self._dmark(v) + ('\ue002' if re.search(r'#|(?<!:)//', v) else '')
            text = self.literal_pattern(v).sub(lambda m, s=mark: s, text)
        if descriptions:
            text = '\n'.join(self._comment(line) for line in text.split('\n'))
        text = text.replace('\ue002', '')
        text = '\n'.join(self._kv_email(line) for line in text.split('\n'))
        out = ''.join(part if k % 2 else self._run(part) for k, part in enumerate(RUN.split(text)))
        # sentinels back: descriptions to <descr-N>, final texts as written
        out = DSENT.sub(lambda m: self._tag('descr', self._descr[_sent_index(m.group(1), '\ue000')], 'descr'), out)
        for _ in range(3):
            if not OSENT.search(out):
                break
            out = OSENT.sub(lambda m: self._out[_sent_index(m.group(1), '\ue100')], out)
        return out

    def counts(self):
        out = {k: len(v) for k, v in self.maps.items()}
        out['private_kept'] = len(self.private_kept)
        return out


def _documentation(ip):
    """ RFC 5737 / RFC 3849 documentation ranges: never kept, so examples stay visible as redacted """
    nets = ('192.0.2.0/24', '198.51.100.0/24', '203.0.113.0/24', '2001:db8::/32')
    return any(ip in ipaddress.ip_network(n) for n in nets if ipaddress.ip_network(n).version == ip.version)
