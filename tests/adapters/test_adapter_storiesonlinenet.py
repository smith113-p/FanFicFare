from unittest.mock import patch

import pytest

from fanficfare import adapters, exceptions
from fanficfare.configurable import Configuration

SITE = 'https://storiesonline.net'

INDEX_PAGE = '''<html><body>
<article>
<header>
<h1>A Story</h1>
<a href="/s/1234/a-story" rel="bookmark">A Story</a>
<div id="index-list">
<a href="/s/1234/a-story/1">Chapter 1</a>
<a href="/s/1234/a-story/2">Chapter 2</a>
</div>
</header>
</article>
<footer><a rel="author" href="/a/some-author">Some Author's Page</a></footer>
</body></html>'''

LOGGED_OUT_PAGE = INDEX_PAGE.replace('<footer>', '<a href="/sol-secure/login.php">Log In</a><footer>')


class FakeSite:
    """Pages by URL: (html, URL redirected to), or None for a 404."""

    def __init__(self, pages):
        self.pages = pages
        self.requested = []

    def get_request_redirected(self, url, usecache=True, **kwargs):
        self.requested.append(url)
        page = self.pages.get(url)
        if page is None:
            raise exceptions.HTTPErrorFFF(url, 404, 'Not Found')
        return page

    def get_request(self, url, usecache=True, **kwargs):
        return self.get_request_redirected(url, usecache=usecache)[0]


def extract(url, pages, logged_out_until_login=False):
    config = Configuration(adapters.getConfigSectionsFor(url), 'epub')
    adapter = adapters.getAdapter(config, url)
    site = FakeSite(pages)
    logins = []

    def login(u):
        logins.append(u)
        for k, (html, rurl) in list(site.pages.items()):
            site.pages[k] = (html.replace('<a href="/sol-secure/login.php">Log In</a>', ''), rurl)

    with patch.object(adapter, 'get_request_redirected', side_effect=site.get_request_redirected), \
         patch.object(adapter, 'get_request', side_effect=site.get_request), \
         patch.object(adapter, 'performLogin', side_effect=login), \
         patch.object(adapter, 'getStoryMetadataFromAuthorPage'):
        adapter.doExtractChapterUrlsAndMetadata(get_cover=False)
    return adapter, site.requested, logins


def chapter_urls(adapter):
    return [ c['url'] for c in adapter.chapterInfos ]


def test_index_requested_directly():
    pages = {SITE+'/s/1234/a-story?ind=1': (INDEX_PAGE, SITE+'/s/1234/a-story/i')}
    adapter, requested, logins = extract(SITE+'/s/1234/a-story', pages)

    # the story's main page, slow for logged in accounts, isn't loaded.
    assert requested == [SITE+'/s/1234/a-story?ind=1']
    assert adapter.url == SITE+'/s/1234/a-story'
    assert adapter.story.getMetadata('title') == 'A Story'
    assert adapter.story.getList('author') == ['Some Author']
    assert chapter_urls(adapter) == [SITE+'/s/1234/a-story/1', SITE+'/s/1234/a-story/2']
    assert logins == []


def test_wrong_title_redirects_to_index():
    pages = {SITE+'/s/1234/old-title?ind=1': (INDEX_PAGE, SITE+'/s/1234/a-story/i')}
    adapter, requested, logins = extract(SITE+'/s/1234/old-title', pages)
    assert requested == [SITE+'/s/1234/old-title?ind=1']
    assert adapter.url == SITE+'/s/1234/a-story'


def test_url_without_title_redirected_to_main_page():
    # ?ind=1 without the title redirects to the main page, so the
    # index is loaded from the URL with the title.
    main_page = INDEX_PAGE.replace('<div id="index-list">', '<div id="other">')
    pages = {SITE+'/s/1234?ind=1': (main_page, SITE+'/s/1234/a-story'),
             SITE+'/s/1234/a-story?ind=1': (INDEX_PAGE, SITE+'/s/1234/a-story/i')}
    adapter, requested, logins = extract(SITE+'/s/1234', pages)
    assert requested == [SITE+'/s/1234?ind=1', SITE+'/s/1234/a-story?ind=1']
    assert adapter.url == SITE+'/s/1234/a-story'
    assert len(chapter_urls(adapter)) == 2


def test_index_404_falls_back_to_main_page():
    pages = {SITE+'/n/1234': (INDEX_PAGE.replace('/s/', '/n/'), SITE+'/n/1234'),
             SITE+'/n/1234/a-story?ind=1': (INDEX_PAGE.replace('/s/', '/n/'), SITE+'/n/1234/a-story/i')}
    adapter, requested, logins = extract(SITE+'/n/1234', pages)
    assert requested == [SITE+'/n/1234?ind=1', SITE+'/n/1234', SITE+'/n/1234/a-story?ind=1']
    assert adapter.url == SITE+'/n/1234/a-story'


def test_not_found():
    with pytest.raises(exceptions.FailedToDownload, match='Page Not Found'):
        extract(SITE+'/n/1234', {})


def test_login_when_needed():
    pages = {SITE+'/s/1234/a-story?ind=1': (LOGGED_OUT_PAGE, SITE+'/s/1234/a-story/i')}
    adapter, requested, logins = extract(SITE+'/s/1234/a-story', pages)
    assert logins == [SITE+'/s/1234/a-story']
    assert requested == [SITE+'/s/1234/a-story?ind=1', SITE+'/s/1234/a-story?ind=1']
    assert len(chapter_urls(adapter)) == 2
