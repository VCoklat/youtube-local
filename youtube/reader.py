'''Mode baca halaman umum (generic reader mode).

/read?url=<url>        -> extracts the main article, strips scripts/ads/
                          trackers and serves a light page
/read?url=<url>&img=0  -> text only (no images at all)
/read/img?url=<url>    -> proxied + compressed (WebP/JPEG, resized) image
'''
import re
import urllib.parse

import flask
from flask import request

from youtube import yt_app, util
import settings

try:
    import lxml.html
    import lxml.etree
    from readability import Document
    have_readability = True
except ImportError:
    have_readability = False

USER_AGENT = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/124.0 Safari/537.36')
MAX_PAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGE_BYTES = 15 * 1024 * 1024

ALLOWED_TAGS = {
    'a', 'p', 'br', 'hr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ul', 'ol',
    'li', 'blockquote', 'pre', 'code', 'em', 'strong', 'b', 'i', 'u', 's',
    'sub', 'sup', 'small', 'mark', 'figure', 'figcaption', 'img', 'table',
    'thead', 'tbody', 'tfoot', 'tr', 'th', 'td', 'caption', 'dl', 'dt', 'dd',
    'abbr', 'cite', 'q', 'time', 'del', 'ins', 'span', 'div', 'section',
    'article', 'picture',
}
# tags removed together with their content
DROP_TAGS = {
    'script', 'style', 'noscript', 'iframe', 'object', 'embed', 'form',
    'input', 'button', 'select', 'textarea', 'svg', 'canvas', 'video',
    'audio', 'source', 'link', 'meta', 'nav', 'aside', 'footer', 'template',
}
ALLOWED_ATTRS = {
    'a': {'href', 'title'},
    'img': {'src', 'alt', 'title', 'width', 'height'},
    'td': {'colspan', 'rowspan'},
    'th': {'colspan', 'rowspan'},
    'time': {'datetime'},
    'abbr': {'title'},
}
LAZY_SRC_ATTRS = ('data-src', 'data-lazy-src', 'data-original', 'data-url',
                  'data-srcset', 'srcset', 'src')
TRACKING_PARAM_RE = re.compile(r'^(utm_|fbclid$|gclid$|mc_|igshid$|ref_src$)')


def normalize_url(url):
    url = (url or '').strip()
    if not url:
        return None
    if '://' not in url:
        url = 'https://' + url
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        return None
    query = [(k, v) for k, v in urllib.parse.parse_qsl(
                 parsed.query, keep_blank_values=True)
             if not TRACKING_PARAM_RE.match(k)]
    return urllib.parse.urlunsplit(parsed._replace(
        query=urllib.parse.urlencode(query), fragment=''))


def reader_link(url):
    return '/read?url=' + urllib.parse.quote(url, safe='')


def image_link(url):
    return '/read/img?url=' + urllib.parse.quote(url, safe='')


def _first_from_srcset(value):
    # "a.jpg 320w, b.jpg 640w" -> pick the smallest that is >= 320w, else first
    candidates = []
    for part in value.split(','):
        bits = part.strip().split()
        if not bits:
            continue
        width = 0
        if len(bits) > 1 and bits[1].endswith('w'):
            try:
                width = int(bits[1][:-1])
            except ValueError:
                pass
        candidates.append((width, bits[0]))
    if not candidates:
        return None
    big_enough = sorted(c for c in candidates if c[0] >= 320)
    return (big_enough[0] if big_enough else candidates[0])[1]


def _image_source(el):
    for attr in LAZY_SRC_ATTRS:
        value = el.get(attr)
        if not value or value.startswith('data:'):
            continue
        if 'srcset' in attr:
            value = _first_from_srcset(value)
            if not value:
                continue
        return value
    return None


def sanitize(html_fragment, base_url, with_images=True, title=None):
    '''Whitelist-based cleanup of the extracted article.
    Rewrites links to go through reader mode and images through the
    compressing image proxy. Returns (html, image_count).'''
    root = lxml.html.fragment_fromstring(html_fragment, create_parent='div')
    lxml.etree.strip_elements(root, lxml.etree.Comment,
                              lxml.etree.ProcessingInstruction, with_tail=False)
    image_count = 0
    for el in list(root.iter()):
        if not isinstance(el.tag, str):
            continue
        tag = el.tag.lower()
        if el is root:
            el.attrib.clear()
            continue
        if tag in DROP_TAGS:
            el.drop_tree()
            continue
        if tag == 'img':
            src = _image_source(el)
            if not with_images or not src:
                el.drop_tree()
                continue
            src = urllib.parse.urljoin(base_url, src)
            if not src.startswith(('http://', 'https://')):
                el.drop_tree()
                continue
            alt = el.get('alt', '')
            el.attrib.clear()
            el.set('src', image_link(src))
            el.set('loading', 'lazy')
            if alt:
                el.set('alt', alt)
            image_count += 1
            continue
        if tag not in ALLOWED_TAGS:
            el.drop_tag()                       # keep text and children
            continue
        allowed = ALLOWED_ATTRS.get(tag, set())
        for attr in list(el.attrib):
            if attr not in allowed:
                del el.attrib[attr]
        if tag == 'a':
            href = el.get('href')
            if href:
                href = urllib.parse.urljoin(base_url, href)
                if href.startswith(('http://', 'https://')):
                    el.set('href', reader_link(href))
                elif href.startswith('#'):
                    pass
                else:
                    del el.attrib['href']
    # drop the article's own title heading; the page shows it already
    if title:
        for h in root.iter('h1', 'h2'):
            if h.text_content().strip().lower() == title.strip().lower():
                h.drop_tree()
            break
    # remove empty wrappers left behind
    for el in list(root.iter('div', 'span', 'section', 'p', 'figure')):
        if (el is not root and not (el.text or '').strip() and len(el) == 0
                and el.getparent() is not None):
            el.drop_tree()
    html = lxml.html.tostring(root, encoding='unicode', method='html')
    return html, image_count


def fetch(url, max_bytes):
    response, cleanup = util.fetch_url_response(
        url, {'User-Agent': USER_AGENT,
              'Accept': 'text/html,application/xhtml+xml,image/*,*/*;q=0.8',
              'Accept-Language': 'id,en;q=0.8'},
        timeout=20, max_redirects=10)
    try:
        status = response.status
        final_url = url
        try:
            final_url = response.geturl() or url
            if not final_url.startswith('http'):
                final_url = urllib.parse.urljoin(url, final_url)
        except Exception:
            pass
        content_type = response.headers.get('Content-Type', '')
        chunks, total = [], 0
        while True:
            chunk = response.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise util.FetchError('413', reason='Halaman terlalu besar')
            chunks.append(chunk)
        content = b''.join(chunks)
        encoding = (response.headers.get('Content-Encoding') or '').lower()
        content = util.decode_content(content, encoding)
    finally:
        cleanup(response)
    return status, content_type, content, final_url


def _render_form(error=None, url=''):
    return flask.render_template('reader.html', title='Mode Baca',
                                 article=None, error=error, url=url,
                                 have_readability=have_readability)


@yt_app.route('/read')
def reader_page():
    raw_url = request.args.get('url', '')
    if not raw_url:
        return _render_form()
    if not have_readability:
        return _render_form('Library readability-lxml belum terpasang. '
                            'Jalankan: pip install readability-lxml')
    url = normalize_url(raw_url)
    if url is None:
        return _render_form('URL tidak valid.', raw_url)
    # YouTube/Reddit links go to their dedicated clients
    host = urllib.parse.urlsplit(url).hostname.lower()
    if host.endswith(('youtube.com', 'youtu.be')):
        return flask.redirect('/' + url)
    if host.endswith('reddit.com'):
        return flask.redirect('/reddit' + urllib.parse.urlsplit(url).path)

    with_images = request.args.get('img', '1') != '0'
    try:
        status, content_type, content, final_url = fetch(url, MAX_PAGE_BYTES)
    except Exception as e:
        return _render_form('Gagal mengambil halaman: ' + str(e), url)
    if status >= 400:
        return _render_form('Situs membalas dengan kode %d.' % status, url)
    if content_type.startswith('image/'):
        return flask.redirect(image_link(url))
    if 'html' not in content_type and 'xml' not in content_type \
            and content_type:
        return _render_form('Bukan halaman HTML (%s).' % content_type, url)

    try:
        doc = Document(content, url=final_url)
        title = doc.short_title() or doc.title() or url
        article_html, image_count = sanitize(doc.summary(html_partial=True),
                                             final_url, with_images, title)
    except Exception as e:
        return _render_form('Gagal mengekstrak artikel: ' + str(e), url)

    text_len = len(re.sub(r'<[^>]+>', '', article_html))
    return flask.render_template(
        'reader.html', title=title + ' - Mode Baca', article=article_html,
        article_title=title, url=url, host=host, error=None,
        with_images=with_images, image_count=image_count,
        read_minutes=max(1, round(len(re.sub(r'<[^>]+>', ' ', article_html)
                                      .split()) / 200)),
        original_kb=round(len(content) / 1024),
        text_len=text_len, have_readability=True,
    )


@yt_app.route('/read/img')
def reader_image():
    url = normalize_url(request.args.get('url', ''))
    if url is None:
        flask.abort(400)
    use_webp = bool(settings.image_webp
                    and 'image/webp' in request.headers.get('Accept', ''))
    key = ('reader', url, use_webp, settings.image_quality,
           settings.image_max_width)
    cached = util.image_cache.get(key)
    if cached is None:
        try:
            status, content_type, data, _ = fetch(url, MAX_IMAGE_BYTES)
        except Exception:
            flask.abort(502)
        if status >= 400 or not content_type.startswith('image/'):
            flask.abort(404)
        content_type = content_type.split(';')[0].strip()
        if (util.have_pillow and settings.compress_images
                and content_type in ('image/jpeg', 'image/png',
                                     'image/webp', 'image/bmp')):
            # Article images are wider than thumbnails; allow 2x the setting
            max_width = settings.image_max_width * 2 \
                if settings.image_max_width else 0
            data, content_type = util.compress_image_async(
                data, content_type, settings.image_quality,
                webp=use_webp, max_width=max_width)
        cached = (data, content_type)
        util.image_cache.put(key, cached)
    data, content_type = cached
    response = flask.Response(data, mimetype=content_type)
    response.headers['Cache-Control'] = 'public, max-age=604800'
    response.headers['Vary'] = 'Accept'
    return response
