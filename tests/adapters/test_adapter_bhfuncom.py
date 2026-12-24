import io
import json
import zipfile
from datetime import datetime
from urllib.parse import urlparse, parse_qs

import pytest

from fanficfare import adapters, exceptions
from fanficfare.configurable import Configuration
from fanficfare.adapters.adapter_bhfuncom import BHFunComAdapter, pdf_xml_to_paragraphs

SITE = 'https://bhfun.com'
CATEGORY = SITE + '/category/a-story/'
CH1 = SITE + '/2026/08/26/a-story-chapter-1/'
CH2 = SITE + '/2026/09/22/a-story-chapter-2/'


def make_adapter(url, personal=''):
    config = Configuration(adapters.getConfigSectionsFor(url), 'epub')
    config.read_string('[defaults]\nis_adult:true\n[bhfun.com]\nextra_valid_entries:eroticatags\n' + personal)
    adapter = adapters.getAdapter(config, url)
    assert isinstance(adapter, BHFunComAdapter)
    return adapter


@pytest.mark.parametrize('url,expected,storyid', [
    ('https://bhfun.com/category/a-story/', CATEGORY, 'a-story'),
    ('http://www.bhfun.com/category/a-story', CATEGORY, 'a-story'),
    ('https://bhfun.com/category/commissioned/a-story/', SITE + '/category/commissioned/a-story/', 'a-story'),
    ('https://bhfun.com/2026/08/26/a-story-chapter-1/', CH1, 'a-story-chapter-1'),
])
def test_story_urls(url, expected, storyid):
    adapter = make_adapter(url)
    assert adapter.url == expected
    assert adapter.story.getMetadata('storyId') == storyid


## PDF text, as pdftohtml -xml gives it.

def text(top, left, width, content):
    return '<text top="%d" left="%d" width="%d" height="18" font="1">%s</text>' % (top, left, width, content)

def page(number, *texts):
    return '<page number="%d" position="absolute" top="0" left="0" height="1188" width="918">\n%s\n</page>' % (
        number, '\n'.join(texts))

FULL = 705  # justified lines run from 108 to 813

PDF_XML = '<pdf2xml>' + page(
    1,
    text(1116, 454, 13, '1'),                               # page number
    text(112, 108, 80, '<b>Chapter One</b>'),
    text(165, 108, 4, ' '),                                 # empty line
    text(191, 108, FULL, 'First paragraph runs across'),
    text(217, 108, 300, 'two lines.'),
    text(243, 108, 4, ' '),
    text(270, 108, FULL, 'Second paragraph, he said'),
    text(296, 108, 200, 'we'),
    text(296, 308, 6, '’'),                                 # piece touching the next
    text(296, 314, 499, 're done, and it goes on'),
    text(322, 108, FULL, 'to the end of the page'),
) + page(
    2,
    text(1116, 454, 13, '2'),
    text(112, 108, 400, 'and continues on the next.'),
    text(138, 108, 4, ' '),
    text(165, 108, 120, '“Short line.”'),
    text(191, 108, 140, 'Another one.'),
) + '</pdf2xml>'


def test_pdf_paragraphs():
    assert pdf_xml_to_paragraphs(PDF_XML) == [
        '<b>Chapter One</b>',
        'First paragraph runs across two lines.',
        'Second paragraph, he said we’re done, and it goes on to the end of the page and continues on the next.',
        '“Short line.”',
        'Another one.',
    ]


def test_pdf_paragraph_break_at_page_end():
    xml = '<pdf2xml>' + page(
        1,
        text(112, 108, FULL, 'A full line'),
        text(138, 108, 200, 'ending the page short.'),
    ) + page(
        2,
        text(112, 108, FULL, 'New paragraph on the next page.'),
    ) + '</pdf2xml>'
    assert pdf_xml_to_paragraphs(xml) == ['A full line ending the page short.',
                                          'New paragraph on the next page.']


## A whole story, with the REST API and pages faked.

POSTS = [
    {'id': 1, 'date': '2026-08-26T21:22:20', 'link': CH1, 'title': {'rendered': 'A Story &#8211; Chapter 1'},
     'tags': [10, 11], 'author': 5, 'categories': [1416, 1519]},
    {'id': 2, 'date': '2026-09-22T23:32:28', 'link': CH2, 'title': {'rendered': 'A Story &#8211; Chapter 2'},
     'tags': [10], 'author': 5, 'categories': [1416, 1519, 1392]},
]

def chapter_page(post, inner):
    return ('<html><head><meta property="og:image" content="https://bhfun.com/cover.jpg"></head><body>'
            '<a class="bhfun-chapter-series" href="https://bhfun.com/category/a-story/">A Story</a>'
            '<p class="bhfun-chapter-synopsis">Synopsis of %s.</p>%s'
            '<a href="https://bhfun.com/wp-login.php?action=logout">Log out</a></body></html>') % (post, inner)

def site(category_page='<html><body></body></html>', chapter_inner='<button data-pdf-url="https://dropbox.test/ch.pdf">Read</button>'):
    def get_request(url, usecache=True, **kwargs):
        u = urlparse(url)
        q = { k: v[0] for k, v in parse_qs(u.query).items() }
        if u.path == '/wp-json/wp/v2/categories' and q.get('slug') == 'a-story':
            return json.dumps([{'id': 1519, 'name': 'A Story', 'slug': 'a-story'}])
        if u.path == '/wp-json/wp/v2/categories':
            return json.dumps([{'id': 1416, 'name': 'Stories', 'slug': 'stories', 'parent': 0},
                               {'id': 1392, 'name': 'Commissioned', 'slug': 'commissioned', 'parent': 0}])
        if u.path == '/wp-json/wp/v2/posts':
            return json.dumps(POSTS)
        if u.path == '/wp-json/wp/v2/tags':
            return json.dumps([{'id': 10, 'name': 'f-sub'}, {'id': 11, 'name': 'A Story'}])
        if u.path == '/wp-json/wp/v2/users/5':
            return json.dumps({'name': 'BHFun', 'slug': 'bonhypfun', 'link': SITE + '/author/bonhypfun/'})
        if url == CATEGORY:
            return category_page
        if url in (CH1, CH2):
            return chapter_page(url, chapter_inner)
        raise exceptions.HTTPErrorFFF(url, 404, 'Not Found')
    return get_request


def test_metadata_from_chapter_url(monkeypatch):
    adapter = make_adapter(CH2)
    monkeypatch.setattr(adapter, 'get_request', site())
    monkeypatch.setattr(adapter, 'setCoverImage', lambda *a: None)
    adapter.extractChapterUrlsAndMetadata()
    story = adapter.story

    assert adapter.url == CATEGORY
    assert story.getMetadata('storyId') == 'a-story'
    assert story.getMetadata('title') == 'A Story'
    assert story.getMetadata('author') == 'BHFun'
    assert story.getMetadata('authorUrl') == SITE + '/author/bonhypfun/'
    assert story.getList('category') == ['Commissioned']
    # the tag with the story's own name is left out
    assert story.getList('eroticatags') == ['f-sub']
    assert story.getMetadataRaw('datePublished') == datetime(2026, 8, 26, 21, 22, 20)
    assert story.getMetadataRaw('dateUpdated') == datetime(2026, 9, 22, 23, 32, 28)
    assert [ (c['title'], c['url']) for c in adapter.chapterInfos ] == [('Chapter 1', CH1), ('Chapter 2', CH2)]
    assert 'Synopsis of' in story.getMetadata('description')


def test_locked_chapter(monkeypatch):
    locked = ('<section class="bhfun-locked-panel"><h2>This chapter is for Superstar members.</h2>'
              '<a href="https://bhfun.com/membership-levels/">Become a Superstar</a></section>')
    adapter = make_adapter(CATEGORY)
    monkeypatch.setattr(adapter, 'get_request', site(chapter_inner=locked))
    with pytest.raises(exceptions.FailedToDownload, match='This chapter is for Superstar members'):
        adapter.getChapterText(CH1)


def test_logged_out_chapter(monkeypatch):
    locked = ('<section class="bhfun-locked-panel"><h2>This chapter is for all members.</h2>'
              '<a href="https://bhfun.com/login/">Log in</a></section>')
    adapter = make_adapter(CATEGORY)
    def logged_out(url, **kwargs):
        return site(chapter_inner=locked)(url, **kwargs).replace('action=logout', '')
    monkeypatch.setattr(adapter, 'get_request', logged_out)
    with pytest.raises(exceptions.FailedToLogin, match='Set login_cookie'):
        adapter.getChapterText(CH1)


def make_epub(chapters):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('mimetype', 'application/epub+zip')
        z.writestr('META-INF/container.xml',
                   '<container><rootfiles><rootfile full-path="OEBPS/content.opf"/></rootfiles></container>')
        items = '<item id="title_page" href="title.html"/>' + ''.join(
            '<item id="c%d" href="chapter_%d.html"/>' % (i, i) for i in range(1, len(chapters)+1))
        spine = '<itemref idref="title_page"/>' + ''.join(
            '<itemref idref="c%d"/>' % i for i in range(1, len(chapters)+1))
        z.writestr('OEBPS/content.opf', '<package><manifest>%s</manifest><spine>%s</spine></package>' % (items, spine))
        z.writestr('OEBPS/title.html', '<html><body><h1>A Story</h1></body></html>')
        for i, text in enumerate(chapters, 1):
            z.writestr('OEBPS/chapter_%d.html' % i,
                       '<html><body><h2 class="chapter-title">Chapter %d</h2><p>%s</p></body></html>' % (i, text))
    return buf.getvalue()


@pytest.mark.parametrize('epub_chapters,from_epub', [
    (['Epub one.', 'Epub two.'], True),
    (['Only one.'], False),  # doesn't match the posts: PDFs are used
])
def test_site_epub(monkeypatch, epub_chapters, from_epub):
    category_page = '<html><body><a href="https://bhfun.com/?bhfun_epub=a-story">Download the ePub</a></body></html>'
    adapter = make_adapter(CATEGORY, 'login_cookie:abc%%7Cdef\n')
    monkeypatch.setattr(adapter, 'get_request', site(category_page=category_page))
    monkeypatch.setattr(adapter, 'setCoverImage', lambda *a: None)
    adapter.extractChapterUrlsAndMetadata()
    assert adapter.epuburl == 'https://bhfun.com/?bhfun_epub=a-story'

    raw = []
    def get_request_raw(url, **kwargs):
        raw.append(url)
        return make_epub(epub_chapters) if 'bhfun_epub' in url else b'%PDF'
    monkeypatch.setattr(adapter, 'get_request_raw', get_request_raw)
    monkeypatch.setattr('fanficfare.adapters.adapter_bhfuncom.pdf_to_xml', lambda tool, data: PDF_XML)
    monkeypatch.setattr('fanficfare.adapters.adapter_bhfuncom.find_pdftohtml', lambda configured=None: '/bin/true')

    text = adapter.getChapterText(CH2)
    if from_epub:
        assert 'Epub two.' in text
        assert 'chapter-title' not in text
        assert raw == ['https://bhfun.com/?bhfun_epub=a-story']
    else:
        assert 'Second paragraph' in text
        assert raw == ['https://bhfun.com/?bhfun_epub=a-story', 'https://dropbox.test/ch.pdf']


def test_login_cookie_name(monkeypatch):
    adapter = make_adapter(CATEGORY, 'login_cookie:user%%7C123%%7Cabc\n')
    assert adapter.performLogin()
    names = [ c.name for c in adapter.get_configuration().get_cookiejar() if c.domain == 'bhfun.com' ]
    assert names == ['wordpress_logged_in_d988137a93407c364e9069cb03d4186d']

    adapter = make_adapter(CATEGORY, 'login_cookie:wordpress_logged_in_other=user%%7C123\n')
    adapter.performLogin()
    cookies = [ (c.name, c.value) for c in adapter.get_configuration().get_cookiejar() if c.domain == 'bhfun.com' ]
    assert ('wordpress_logged_in_other', 'user%7C123') in cookies
