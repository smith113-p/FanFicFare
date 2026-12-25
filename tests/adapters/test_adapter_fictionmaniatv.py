from datetime import datetime

import pytest

from fanficfare import adapters
from fanficfare.configurable import Configuration
from fanficfare.adapters.adapter_fictionmaniatv import (
    FictionManiaTVAdapter, same_story, split_part_title)

SITE = 'https://fictionmania.tv'
AUTHORURL = SITE + '/searchdisplay/authordisplay.html?word=42'

def text_url(story_id):
    return SITE + '/stories/readtextstory.html?storyID=%s' % story_id

def details_url(story_id):
    return SITE + '/stories/details.html?storyID=%s' % story_id


@pytest.mark.parametrize('title,expected', [
    ('Control Top Pantyhose - Chapter 72 - Disciplining Tammy', True),
    ('Control Top PAntyhose - Chapter 5', True),
    ('Chotrol Top Pantyhose - Chapter 51 - Larry Becomes Laura', True),
    ('Control Top Pantyhose Chaptor 18 - The day beginns', True),
    ('Control Top Pantyhose - Chapteer 60 - Caning', True),
    ('Control Top Paantyhose - The Mall 0 Chapter 31', True),
    ('Control Top Pantyhose', True),
    ('Control Top Pantyhos', True),
    ('Control Top Pantyhose 2', False),
    ('Control Top Pantyhose 2: The Return', False),
    ('Control Panel - Chapter 2', False),
    ('Special Forces - Chapter 3', False),
])
def test_same_story(title, expected):
    assert same_story('Control Top Pantyhose', title) == expected


def test_split_part_title():
    assert split_part_title('Story - Chapter 3 - Name') == ('Story', 'Chapter 3 - Name')
    assert split_part_title('Story Part 2') == ('Story', 'Part 2')
    assert split_part_title('Story') == ('Story', None)
    # nothing before "Chapter": not a part
    assert split_part_title('Chapter 9') == ('Chapter 9', None)


def details(title, added, complete='no', category='Bondage', synopsis='What happens.'):
    row = '<TR><TD BGCOLOR="#bfbfbf" align=right><B>%s</B></TD><TD>%s</TD></TR>\n'
    return ('<html><body><TABLE BORDER="0">\n'
            + row % ('Title:', title)
            + row % ('File Name:', 'file.txt')
            + row % ('File Size:', '10 kB')
            + row % ('Author:', '<a href="/searchdisplay/authordisplay.html?word=42">Writer</a>&nbsp;<br>')
            + row % ('Date Added', added)
            + row % ('Rating:', 'R')
            + row % ('Complete:', complete)
            + row % ('Categories:', '<a href="/searchdisplay/storycatdisplay.html?word=1">%s</a>' % category)
            + row % ('Synopsis:', synopsis)
            + row % ('Reads:', '100')
            + '</TABLE></body></html>')


def entry(story_id, title, added, complete='no'):
    return ('<p><b><a href="/stories/readhtmlstory.html?storyID=%s" target="_blank">%s</a></b>&nbsp;'
            ' by:&nbsp;<a href="/searchdisplay/authordisplay.html?word=42"><b>Writer</a></b>'
            '<br>\nAdded: <b>%s</b>&nbsp;&nbsp;Rating: <b>R</b>&nbsp;&nbsp;Complete: <b>%s</b>&nbsp;&nbsp;\n'
            % (story_id, title, added, complete))

## newest first, like the site
ENTRIES = [
    entry(105, 'The Story - Chapter 4 - End', '03/05/2026', 'yes'),
    entry(104, 'Another Story', '03/04/2026'),
    entry(103, 'Teh Story - Chapter 3', '03/03/2026'),   # typo
    # two parts numbered 2: they're in the order they were added
    entry(102, 'The Story - Chapter 2 - Second', '03/02/2026'),
    entry(101, 'The Story - Chapter 2 - First', '03/01/2026'),
]
OLDER = [
    entry(100, 'The Story', '02/20/2026'),
    entry(99, 'The Story Returns', '02/01/2026'),
]

def author_page(entries, startats):
    links = ''.join('<a href="authordisplay.html?startat=%d&word=42">%d</a> ' % (n, n) for n in startats)
    return '<html><body>%s%s</body></html>' % (''.join(entries), links)

PAGES = {
    details_url(103): details('Teh Story - Chapter 3', '03/03/2026', category='Later'),
    details_url(100): details('The Story', '02/20/2026', synopsis='The beginning.'),
    AUTHORURL: author_page(ENTRIES, [6]),
    SITE + '/searchdisplay/authordisplay.html?startat=6&word=42': author_page(OLDER, [1]),
}


def make_adapter(url, combine):
    config = Configuration(adapters.getConfigSectionsFor(url), 'epub')
    config.read_string('[fictionmania.tv]\ncombine_parts:%s\n' % combine)
    adapter = adapters.getAdapter(config, url)
    assert isinstance(adapter, FictionManiaTVAdapter)
    return adapter


def fake_site(monkeypatch, adapter):
    requests = []
    def get_request(url, usecache=True, **kwargs):
        requests.append(url)
        return PAGES[url]
    monkeypatch.setattr(adapter, 'get_request', get_request)
    return requests


def test_single_part_by_default(monkeypatch):
    adapter = make_adapter(text_url(103), 'false')
    requests = fake_site(monkeypatch, adapter)
    adapter.extractChapterUrlsAndMetadata()
    assert adapter.story.getMetadata('title') == 'Teh Story - Chapter 3'
    assert [ c['url'] for c in adapter.chapterInfos ] == [text_url(103)]
    assert requests == [details_url(103)]


def test_combine_parts(monkeypatch):
    adapter = make_adapter(SITE + '/stories/readhtmlstory.html?storyID=103', 'true')
    fake_site(monkeypatch, adapter)
    adapter.extractChapterUrlsAndMetadata()
    story = adapter.story

    # the story is its first part, whichever part was given
    assert story.getMetadata('storyId') == '100'
    assert adapter.url == text_url(100)
    # the first part's name for it
    assert story.getMetadata('title') == 'The Story'
    assert [ (c['title'], c['url']) for c in adapter.chapterInfos ] == [
        ('The Story', text_url(100)),
        ('Chapter 2 - First', text_url(101)),
        ('Chapter 2 - Second', text_url(102)),
        ('Chapter 3', text_url(103)),
        ('Chapter 4 - End', text_url(105)),
    ]
    assert story.getMetadataRaw('datePublished') == datetime(2026, 2, 20)
    assert story.getMetadataRaw('dateUpdated') == datetime(2026, 3, 5)
    assert story.getMetadata('status') == 'Completed'
    # from the first part, not the one given
    assert story.getList('category') == ['Bondage']
    assert 'The beginning.' in story.getMetadata('description')
    assert not story.getMetadata('fileName')


def test_combine_parts_alone(monkeypatch):
    """A story with no other parts stays as it is."""
    adapter = make_adapter(text_url(104), 'true')
    fake_site(monkeypatch, adapter)
    PAGES[details_url(104)] = details('Another Story', '03/04/2026')
    try:
        adapter.extractChapterUrlsAndMetadata()
    finally:
        del PAGES[details_url(104)]
    assert adapter.story.getMetadata('storyId') == '104'
    assert adapter.story.getMetadata('title') == 'Another Story'
    assert [ c['url'] for c in adapter.chapterInfos ] == [text_url(104)]
