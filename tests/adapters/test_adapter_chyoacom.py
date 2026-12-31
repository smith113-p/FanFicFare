import re
from datetime import datetime

import pytest

from fanficfare import adapters, exceptions
from fanficfare.configurable import Configuration
from fanficfare.adapters.adapter_chyoacom import ChyoaComAdapter

SITE = 'https://chyoa.com'
STORY = SITE + '/story/A-Story.100'


def make_adapter(url, personal=''):
    config = Configuration(adapters.getConfigSectionsFor(url), 'epub')
    config.read_string('[defaults]\nis_adult:true\n[chyoa.com]\nextra_valid_entries:eroticatags,contributors,pov,likes,views\n' + personal)
    adapter = adapters.getAdapter(config, url)
    assert isinstance(adapter, ChyoaComAdapter)
    return adapter


@pytest.mark.parametrize('url,expected,storyid', [
    ('https://chyoa.com/story/A-Story.100', STORY, '100'),
    ('http://www.chyoa.com/story/A-Story.100/comments', STORY, '100'),
    ('https://chyoa.com/story/Lucia%2527s-Mission.77711', SITE + '/story/Lucia%2527s-Mission.77711', '77711'),
    ('https://chyoa.com/chapter/Jason-Humphries%252C-student.1936437',
     SITE + '/chapter/Jason-Humphries%252C-student.1936437', 'chapter1936437'),
])
def test_story_urls(url, expected, storyid):
    adapter = make_adapter(url)
    assert adapter.url == expected
    assert adapter.story.getMetadata('storyId') == storyid


def test_url_search_ignores_title():
    search = adapters.get_url_search(STORY)
    regexp = re.search(r':~(\^.*)"$', search).group(1)
    assert re.search(regexp, 'https://chyoa.com/story/Renamed-Story.100')
    assert not re.search(regexp, 'https://chyoa.com/story/A-Story.1001')


## Pages as the site has them, cut down.

def meta_row(label, value):
    return ('<span class="rd-story-menu-meta__row"><span class="rd-story-menu-meta__label">%s</span>'
            '<span class="rd-story-menu-meta__value">%s</span></span>' % (label, value))

def question(text, choices, parent=None):
    links = ''.join('<li><a class="rd-story-branch-link" href="%s/chapter/%s.%s">'
                    '<span class="rd-story-branch-link__title"><span class="rd-story-branch-link__text">%s</span>'
                    '</span></a></li>' % (SITE, slug, cid, title) for slug, cid, title in choices)
    back = ('<a aria-label="Go back to the previous chapter" href="%s/chapter/Previous-Chapter.%s">Back</a>' % (SITE, parent)
            if parent else '')
    return ('<section class="rd-story-question question js-story-question">'
            '<header class="question-header"><h2>%s</h2></header>'
            '<ul class="rd-story-branch-list">%s'
            '<li><a class="rd-story-branch-link nopop" href="https://chyoa.com/auth/login">Add a new chapter</a></li></ul>'
            '<div class="rd-story-navigation"><span class="rd-story-navigation__links">%s'
            '<a href="%s">Start Over</a></span></div></section>' % (text, links, back, STORY))

def page(chapter_id, header, text, words, qtext, choices, parent=None, story_id='100', extra=''):
    return ('<html><head>%s</head><body><div id="content" data-story-id="%s" data-chapter-id="%s">'
            '<section class="rd-story-chapter chapter">%s'
            '<div class="rd-story-prose chapter-content"><p>%s</p></div>'
            '<div class="rd-story-menu-meta">%s%s</div>'
            '<a href="https://chyoa.com/chapter/Introduction.%s/report">Report chapter</a></section>'
            '%s</div></body></html>') % (
        extra, story_id, chapter_id, header, text, meta_row('Words', '{:,}'.format(words)),
        meta_row('Published', '<time datetime="2026-12-2%sT02:57:51+00:00">Dec</time>' % (int(chapter_id) % 10)),
        chapter_id, question(qtext, choices, parent) if choices is not None else '')

def chapter_header(title, author):
    return ('<header class="rd-story-reading-header chapter-header"><h2>question</h2><h1>%s</h1>'
            '<div class="meta"><p class="rd-story-reading-byline">Chapter 2 by '
            '<a href="https://chyoa.com/user/%s">%s</a></p></div></header>' % (title, author, author))

STORY_HEAD = '''
<meta property="og:url" content="https://chyoa.com/story/A-Story.100">
<meta property="og:image" content="https://chyoa.com/data/covers/l/0/100.jpg">
<meta property="article:published_time" content="2026-12-24T02:57:51+00:00">
<meta property="article:modified_time" content="2026-12-31T19:15:12+00:00">
<meta property="article:tag" content="Christmas,Best Friends">
<meta property="article:tag" content="Cabin">
'''
STORY_HEADER = ('<header class="rd-story-reading-header rd-story-reading-header--story story-header">'
                '<h1>A Story</h1><h2>A tagline</h2><div class="meta"><p class="rd-story-reading-byline">Chapter 1 by '
                '<a class="redesign-profile-identity" href="https://chyoa.com/user/Owner">Owner</a></p></div></header>')
SIDEBAR = '''
<aside><p class="synopsis">What the story is about.</p>
<dl><div class="rd-story-info-item"><dt>POV</dt><dd><a>3rd Person</a>, <a>Male</a></dd></div>
<div class="rd-story-info-item"><dt>Category</dt><dd><a href="https://chyoa.com/category/fantasy">Fantasy</a></dd></div>
<div class="rd-story-info-item"><dt>Language</dt><dd><a>English</a></dd></div></dl>
<div class="story-contributors__group"><a aria-label="Owner" href="https://chyoa.com/user/Owner"></a></div>
<div class="story-contributors__group"><a aria-label="Helper" href="https://chyoa.com/user/Helper"></a></div>
<ul class="rd-story-stat-grid"><li><span class="rd-story-stat-grid__text"><strong>561</strong><span>Likes</span></span></li>
<li><span class="rd-story-stat-grid__text"><strong>118,242</strong><span>Views</span></span></li></ul></aside>
'''

## The tree:  1 (story page) -> 2 -> 3
##                           \-> 4 -> 2 (again, a link back)
##                           \-> 5 (in another story)
PAGES = {
    '1': page('1', STORY_HEADER, 'Start.', 100, 'Which way?',
              [('Left', '2', 'Go left'), ('Right', '4', 'Go right'), ('Elsewhere', '5', 'Elsewhere')],
              extra=STORY_HEAD).replace('<section class="rd-story-chapter', SIDEBAR + '<section class="rd-story-chapter'),
    '2': page('2', chapter_header('Go left', 'Owner'), 'Left text.', 20, 'And then?',
              [('Deeper', '3', 'Deeper')], parent='1'),
    '3': page('3', chapter_header('Deeper', 'Helper'), 'Deeper text.', 3, None, None, parent='2'),
    '4': page('4', chapter_header('Go right', 'Owner'), 'Right text.', 4, 'Back?',
              [('Left', '2', 'Back to the left')], parent='1'),
    '5': page('5', chapter_header('Elsewhere', 'Other'), 'Other story.', 5, None, None, parent='9', story_id='200'),
}

def chapter_url(slug, cid):
    return '%s/chapter/%s.%s' % (SITE, slug, cid)

def site(requests):
    def get_request(url, usecache=True, **kwargs):
        requests.append(url)
        m = re.match(r'https://chyoa\.com/(story|chapter)/[^/]+\.(\d+)$', url)
        if m and m.group(1) == 'story' and m.group(2) == '100':
            return PAGES['1']
        if m and m.group(1) == 'chapter':
            cid = '1' if m.group(2) == '1' else m.group(2)
            if cid in PAGES:
                return PAGES[cid]
        raise exceptions.HTTPErrorFFF(url, 404, 'Not Found')
    return get_request


def crawl(url, personal=''):
    adapter = make_adapter(url, personal)
    requests = []
    adapter.get_request = site(requests)
    adapter.setCoverImage = lambda *a: None
    adapter.extractChapterUrlsAndMetadata()
    return adapter, requests


def test_story_metadata_and_chapters():
    adapter, requests = crawl(STORY)
    story = adapter.story
    assert story.getMetadata('title') == 'A Story'
    assert story.getMetadata('author') == 'Owner'
    assert story.getMetadata('authorUrl') == 'https://chyoa.com/user/Owner'
    assert story.getList('contributors') == ['Helper']
    assert story.getList('category') == ['Fantasy']
    assert story.getList('pov') == ['3rd Person', 'Male']
    assert story.getMetadata('language') == 'English'
    assert story.getList('eroticatags') == ['Best Friends', 'Cabin', 'Christmas']
    assert 'What the story is about.' in story.getMetadata('description')
    assert story.getMetadataRaw('datePublished') == datetime(2026, 12, 24, 2, 57, 51)
    assert story.getMetadataRaw('dateUpdated') == datetime(2026, 12, 31, 19, 15, 12)
    assert story.getMetadata('views') == '118,242'

    ## depth first; the link back to 2 and the other story's chapter
    ## are left out
    assert [ (c['title'], c['url']) for c in adapter.chapterInfos ] == [
        ('Introduction', STORY),
        ('Go left', chapter_url('Left', '2')),
        ('Deeper', chapter_url('Deeper', '3')),
        ('Go right', chapter_url('Right', '4')),
    ]
    assert story.getMetadataRaw('numWords') == 127
    ## every page once
    assert requests == [STORY, chapter_url('Left', '2'), chapter_url('Deeper', '3'),
                        chapter_url('Right', '4'), chapter_url('Elsewhere', '5')]


def test_chapter_text_has_choices_and_links():
    adapter, requests = crawl(STORY)
    del requests[:]

    text = adapter.getChapterText(STORY)
    assert 'Start.' in text
    assert 'Which way?' in text
    assert '<a href="%s">Go left</a>' % chapter_url('Left', '2') in text
    ## not in the book
    assert '<li>Elsewhere</li>' in text

    ## right after its parent: no note; written by someone else
    text = adapter.getChapterText(chapter_url('a-title', '3'))
    assert 'Continued from' not in text
    assert 'by Helper' in text

    ## after another branch
    text = adapter.getChapterText(chapter_url('Right', '4'))
    assert 'Continued from <a href="%s">Introduction</a>' % STORY in text
    assert '<a href="%s">Back to the left</a>' % chapter_url('Left', '2') in text
    assert 'by Owner' not in text

    ## the text comes from the crawl
    assert requests == []


def test_chapter_text_without_choices():
    adapter, requests = crawl(STORY, 'include_chapter_choices:false\n')
    text = adapter.getChapterText(chapter_url('Right', '4'))
    assert 'Right text.' in text
    assert 'Continued from' not in text
    assert 'Back?' not in text


def test_max_crawled_chapters():
    adapter, requests = crawl(STORY, 'max_crawled_chapters:2\n')
    assert [ c['title'] for c in adapter.chapterInfos ] == ['Introduction', 'Go left']


def test_chapter_url():
    adapter, requests = crawl(chapter_url('Right', '4'))
    story = adapter.story
    assert story.getMetadata('storyId') == 'chapter4'
    assert story.getMetadata('title') == 'A Story: Go right'
    assert adapter.url == chapter_url('Right', '4')
    ## the way there, then what follows, which is 2 and 3
    assert [ (c['title'], c['url']) for c in adapter.chapterInfos ] == [
        ('Introduction', STORY),
        ('Go right', chapter_url('Right', '4')),
        ('Go left', chapter_url('Left', '2')),
        ('Deeper', chapter_url('Deeper', '3')),
    ]
    assert story.getMetadataRaw('numWords') == 127


def test_story_does_not_exist():
    adapter = make_adapter(SITE + '/chapter/Gone.999')
    adapter.get_request = site([])
    with pytest.raises(exceptions.StoryDoesNotExist):
        adapter.extractChapterUrlsAndMetadata()


def test_adult_check():
    url = 'https://chyoa.com/story/A-Story.12345'
    config = Configuration(adapters.getConfigSectionsFor(url), 'epub')
    adapter = adapters.getAdapter(config, url)
    with pytest.raises(exceptions.AdultCheckRequired):
        adapter.extractChapterUrlsAndMetadata()
