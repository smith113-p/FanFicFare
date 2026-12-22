import os
from datetime import datetime
from unittest.mock import patch

import pytest

from fanficfare import adapters, exceptions
from fanficfare.configurable import Configuration
from fanficfare.adapters.adapter_grometsplazanet import GrometsPlazaNetAdapter

DEFAULTS_INI = os.path.join(os.path.dirname(__file__), '..', '..', 'fanficfare', 'defaults.ini')

BOUND = 'https://www.boundstories.net/storiesad/'
PONY = 'https://grometsplaza.net/world/ponygirl/storiesek/'


def new_page(name, part, subtitle, published, codes, prev=None, next=None, prologue=''):
    """A part in the current (2021+) page layout."""
    nav_prev = '<p class="story5l">Continues from <a rel="prev" href="%s">part %d</a></p>' % (prev, part-1) if prev else ''
    nav_next = '<p class="story5l">Continues in <a rel="next" href="%s">part %d</a></p>' % (next, part+1) if next else ''
    return '''<!DOCTYPE html>
<html lang='en'>
<head><title>%(name)s %(part)d: %(subtitle)s by Jane Writer</title>
<meta name="title" content="%(name)s" />
<meta name="subtitle" content="%(subtitle)s" />
<meta name="part" content="%(part)d" />
<meta name="author" content="Jane Writer" />
<meta name="copyright" content="Copyright 2026 - Jane Writer - Used on Gromet's Plaza by permission of author" />
<meta name="published" content="%(published)s" />
<meta name="grometsplaza:copyrightyear" content="2026" />
<meta name="grometsplaza:storycodes" content="%(codes)s" />
</head>
<body>
<div id='head' class="story1"><span><b>Gromet's</b> Plaza</span><span class="story1r"><b>Bound</b> Stories</span></div>
<h1>%(name)s</h1>
<h3 id="author">by <a href="https://grometsplaza.net/search.html?author=Jane Writer">Jane Writer</a></h3>
<div class="story1" id="forum"><a href="https://forum.grometsplaza.net/index.php?topic=1.0">Forum Feedback</a>
<p id='storycodes'>Storycodes: %(codes)s</p></div>
<div id='prologue' class="story5l">%(nav_prev)s%(prologue)s</div>
<div id='main' class="storym">
<h3>Part %(part)d: %(subtitle)s</h3>
<p>Text of part %(part)d.</p>
</div>
<div id='epilogue' class="story5l">%(nav_next)s</div>
<span class="story5l">You can also leave your feedback on the <a href="#forum">Plaza Forum</a></span>
</body></html>''' % dict(name=name, part=part, subtitle=subtitle, published=published,
                         codes=codes, nav_prev=nav_prev, nav_next=nav_next, prologue=prologue)


def old_page(title, body, prev=None, next=None, date=None, year=2013):
    """A part in the old page layout, with everything inside div.storym."""
    nav_prev = "<span class='story1'>(story continues from <a href='%s' rel='prev'>before</a>)</span>" % prev if prev else ''
    nav_next = "<p class='story1c'>story continues in <a href='%s' rel='next'>more</a></p>" % next if next else ''
    datep = '<p>%s</p>' % date if date else ''
    return '''<!DOCTYPE html>
<html lang='en'>
<head><title>%(title)s by Old Author</title>
<meta name="title" content="%(title)s | Ponygirl &amp; PetGirl Stories | Gromet's Plaza" />
<meta name="author" content="Old Author" />
<meta name="copyright" content="All content copyright %(year)d Gromet's Plaza" />
</head>
<body>
<div class="story1"><span><b>Gromet's</b> Plaza</span><span class="story1r"><b>PonyGirl/PetGirl</b> Stories</span></div>
<h1>%(title)s</h1>
<h3 id="author">by <a href="https://grometsplaza.net/search.html?author=Old Author">Old Author</a></h3>
<div class="story1" id="forum"><a href="https://forum.grometsplaza.net/">Forum Feedback</a>
<p id='storycodes'>Storycodes: M/f; ponygirl; cart; cons; XX</div>
<div class="storym">
%(nav_prev)s
%(body)s
<p><span class="story5l"><a name="forum" id="forum"></a>You can also leave feedback on the <a href="https://forum.grometsplaza.net/index.php?topic=2.0">Plaza Forum</a></span></p>
%(datep)s%(nav_next)s<p class='story1c'>o0o</p>
</div>
<div class="story1c">back to <a href="../ponygirl_stories.html">ponygirl stories</a></div>
</body></html>''' % dict(title=title, body=body, nav_prev=nav_prev, nav_next=nav_next,
                         datep=datep, year=year)


def make_adapter(url, pages):
    config = Configuration(adapters.getConfigSectionsFor(url), 'epub')
    with open(DEFAULTS_INI) as f:
        config.read_string(f.read())
    config.read_string('[defaults]\nis_adult:true\n')
    adapter = adapters.getAdapter(config, url)
    assert isinstance(adapter, GrometsPlazaNetAdapter)

    requested = []
    def get_request(u, *args, **kwargs):
        requested.append(u)
        if u not in pages:
            raise exceptions.HTTPErrorFFF(u, 404, 'Not Found')
        return pages[u]
    adapter.get_request = get_request
    adapter.requested = requested
    return adapter


def chapter_files(adapter):
    return [ c['url'].rsplit('/', 1)[1] for c in adapter.chapterInfos ]


@pytest.mark.parametrize('url,expected', [
    ('http://boundstories.net/storiesad/a_story3.html', BOUND+'a_story3.html'),
    ('https://www.boundstories.net/storiesad/a_story.html', BOUND+'a_story.html'),
    ('https://www.grometsplaza.net/world/ponygirl/storiesek/the_farm.html', PONY+'the_farm.html'),
    ('https://grometsplaza.net/eroticstories/storieslr/melancholia.html',
     'https://grometsplaza.net/eroticstories/storieslr/melancholia.html'),
    ('https://latexstories.net/storiesek/the_institute4-24.html',
     'https://www.latexstories.net/storiesek/the_institute4-24.html'),
])
def test_story_urls(url, expected):
    adapter = make_adapter(url, {})
    assert adapter.url == expected


@pytest.mark.parametrize('url', [
    'https://grometsplaza.net/world/ponygirl/ponygirl_stories.html',
    'https://www.boundstories.net/bdstories.html',
    'https://grometsplaza.net/main.html',
])
def test_index_pages_not_accepted(url):
    config = Configuration(adapters.getConfigSectionsFor(url), 'epub')
    with pytest.raises(exceptions.InvalidStoryURL):
        adapters.getAdapter(config, url)


def three_part_story():
    return {
        BOUND+'collar.html': new_page('The Collar', 1, 'The Dig', '08.11.2026', 'F/f; bond; collar; cons; X',
                                      next='collar2.html', prologue='<p><em>Foreword: about this story.</em></p>'),
        BOUND+'collar2.html': new_page('The Collar', 2, 'Back Home', '08.11.2026', 'F/f; bond; tease; cons; XX',
                                       prev='collar.html', next='collar3.html'),
        BOUND+'collar3.html': new_page('The Collar', 3, 'Click', '22.11.2026', 'F/f; mast; cons; X',
                                       prev='collar2.html', next='collar4.html'),
    }


def test_new_layout_from_middle_part():
    adapter = make_adapter(BOUND+'collar2.html', three_part_story())
    adapter.extractChapterUrlsAndMetadata()
    story = adapter.story

    assert adapter.url == BOUND+'collar.html'
    assert story.getMetadata('storyId') == 'storiesad/collar'
    assert story.getMetadata('title') == 'The Collar'
    assert story.getMetadata('author') == 'Jane Writer'
    assert story.getMetadata('authorUrl') == 'https://grometsplaza.net/search.html?author=Jane Writer'
    assert story.getList('category') == ['Bound Stories']
    assert story.getMetadata('rating') == 'XX'
    assert sorted(story.getList('eroticatags')) == sorted(['F/f', 'bond', 'collar', 'cons', 'tease', 'mast'])
    assert story.getMetadataRaw('datePublished') == datetime(2026, 11, 8)
    assert story.getMetadataRaw('dateUpdated') == datetime(2026, 11, 22)
    assert chapter_files(adapter) == ['collar.html', 'collar2.html', 'collar3.html']
    assert [ c['title'] for c in adapter.chapterInfos ] == ['The Dig', 'Back Home', 'Click']
    assert 'Foreword: about this story.' in story.getMetadata('description')
    # part 4 is announced in part 3 but not there.
    assert story.getMetadata('status') == 'In-Progress'


def test_chapter_text_new_layout():
    adapter = make_adapter(BOUND+'collar.html', three_part_story())
    adapter.extractChapterUrlsAndMetadata()
    text = adapter.getChapterText(BOUND+'collar2.html')
    assert 'Text of part 2.' in text
    assert 'Continues' not in text
    assert 'Plaza Forum' not in text
    assert 'Storycodes' not in text

    text = adapter.getChapterText(BOUND+'collar.html')
    assert 'Foreword: about this story.' in text


def test_broken_links_are_repaired():
    # As on the site: part 2 has no next link, part 3's first next
    # link goes back to part 2, part 4 lists an extra part 4b first
    # and part 5's first prev link skips 4b.
    pages = {
        BOUND+'cafe1.html': new_page('Cafe', 1, 'One', '01.01.2025', 'X', next='cafe2.html'),
        BOUND+'cafe2.html': new_page('Cafe', 2, 'Two', '02.01.2025', 'X', prev='cafe1.html'),
        BOUND+'cafe3.html': new_page('Cafe', 3, 'Three', '03.01.2025', 'X', prev='cafe2.html',
                                     next='cafe2.html').replace(
            '</div>\n<span', '<a rel="next" href="cafe4.html">4</a></div>\n<span'),
        BOUND+'cafe4.html': new_page('Cafe', 4, 'Four', '04.01.2025', 'X', prev='cafe3.html', next='cafe4b.html'),
        BOUND+'cafe4b.html': new_page('Cafe', 4, 'Four and a half', '05.01.2025', 'X', prev='cafe4.html',
                                      next='cafe5.html'),
        BOUND+'cafe5.html': new_page('Cafe', 5, 'Five', '06.01.2025', 'X', prev='cafe4.html').replace(
            '</div>\n<div id=\'main\'', '<a rel="prev" href="cafe4b.html">4b</a></div>\n<div id=\'main\''),
    }
    for start in ['cafe1.html', 'cafe3.html', 'cafe5.html']:
        adapter = make_adapter(BOUND+start, pages)
        adapter.extractChapterUrlsAndMetadata()
        assert chapter_files(adapter) == ['cafe1.html', 'cafe2.html', 'cafe3.html',
                                          'cafe4.html', 'cafe4b.html', 'cafe5.html'], start
        assert adapter.url == BOUND+'cafe1.html'
        assert adapter.story.getMetadata('status') == ''


def test_guessed_part_by_other_author_not_used():
    pages = three_part_story()
    # collar2 loses its next link; collar3 has no prev link and a
    # different author, so it isn't taken as part 3.
    pages[BOUND+'collar2.html'] = new_page('The Collar', 2, 'Back Home', '08.11.2026', 'X', prev='collar.html')
    pages[BOUND+'collar3.html'] = new_page('Other', 1, 'Else', '22.11.2026', 'X').replace('Jane Writer', 'Someone')
    adapter = make_adapter(BOUND+'collar.html', pages)
    adapter.extractChapterUrlsAndMetadata()
    assert chapter_files(adapter) == ['collar.html', 'collar2.html']


def test_old_layout_without_prev_links():
    pages = {
        PONY+'farm.html': old_page('The Farm 1: Afternoon', '<p>First text.</p>', next='farm2.html', date='09.03.13'),
        PONY+'farm2.html': old_page('The Farm 2: Morning', '<p>Second text.</p>', next='farm3.html', date='25.04.13'),
        PONY+'farm3.html': old_page('The Farm 3: Evening', '<p>Third text.</p>', date='02.02.14'),
    }
    adapter = make_adapter(PONY+'farm3.html', pages)
    adapter.extractChapterUrlsAndMetadata()
    story = adapter.story

    assert chapter_files(adapter) == ['farm.html', 'farm2.html', 'farm3.html']
    assert story.getMetadata('title') == 'The Farm'
    assert [ c['title'] for c in adapter.chapterInfos ] == ['Afternoon', 'Morning', 'Evening']
    assert story.getList('category') == ['PonyGirl/PetGirl Stories']
    assert story.getMetadata('rating') == 'XX'
    assert story.getMetadataRaw('datePublished') == datetime(2013, 3, 9)
    assert story.getMetadataRaw('dateUpdated') == datetime(2014, 2, 2)


def test_chapter_text_old_layout():
    body = ('<span class="story5l">Note: this is a re-edit.</span>'
            '<p>Story text.</p>')
    pages = {
        PONY+'farm.html': old_page('The Farm 1: Afternoon', '<p>First.</p>', next='farm2.html'),
        PONY+'farm2.html': old_page('The Farm 2: Morning', body, prev='farm.html', date='25.04.13'),
    }
    adapter = make_adapter(PONY+'farm.html', pages)
    adapter.extractChapterUrlsAndMetadata()
    text = adapter.getChapterText(PONY+'farm2.html')
    assert 'Story text.' in text
    # author notes use the same class as the forum line.
    assert 'Note: this is a re-edit.' in text
    for gone in ['continues', 'Plaza Forum', 'o0o', '25.04.13', 'back to']:
        assert gone not in text


def test_single_story_without_date_uses_copyright_year():
    pages = {
        PONY+'lament.html': old_page("Alison's Lament", '<p>Text.</p>', year=2008),
    }
    adapter = make_adapter(PONY+'lament.html', pages)
    adapter.extractChapterUrlsAndMetadata()
    story = adapter.story
    assert story.getMetadata('title') == "Alison's Lament"
    assert [ c['title'] for c in adapter.chapterInfos ] == ["Alison's Lament"]
    assert story.getMetadataRaw('datePublished') == datetime(2008, 1, 1)
    assert story.getMetadataRaw('dateUpdated') == datetime(2008, 1, 1)


def test_missing_story():
    adapter = make_adapter(PONY+'nothing.html', {})
    with pytest.raises(exceptions.StoryDoesNotExist):
        adapter.extractChapterUrlsAndMetadata()


SEARCH = 'https://grometsplaza.net/search_ajax.php?author=Old%20Author'


def listing_page(entries, xnext=None):
    """A page of the author search: (href, date) pairs."""
    lis = ''.join('<li class="ch"><a href="%s">x</a><p>M/f; X<br>%s</li>\n' % (href, date or '')
                  for href, date in entries)
    return "<ul class='stories'%s>\n%s</ul>" % (' xnext="%s"' % xnext if xnext else '', lis)


def undated_farm():
    # Old pages with no dates; farm2 links straight to farm3, so
    # farm2a, an interlude, is only in the author's story list.
    return {
        PONY+'farm.html': old_page('The Farm 1: One', '<p>1</p>', next='farm2.html', year=2012),
        PONY+'farm2.html': old_page('The Farm 2: Two', '<p>2</p>', prev='farm.html', next='farm3.html', year=2012),
        PONY+'farm2a.html': old_page('The Farm: Interlude', '<p>2a</p>', prev='farm2.html', next='farm3.html', year=2012),
        PONY+'farm3.html': old_page('The Farm 3: Three', '<p>3</p>', prev='farm2.html', year=2013),
        PONY+'farmhouse2.html': old_page('Farmhouse 2', '<p>other story</p>', year=2014),
        SEARCH: listing_page([('world/ponygirl/storiesek/farm3.html', '02.02.13'),
                              ('world/ponygirl/storiesek/farm2a.html', '01.12.12'),
                              ('world/ponygirl/storiesek/farmhouse2.html', '01.01.14'),
                              ('https://www.boundstories.net/storiesad/other.html', '05.05.15')],
                             xnext='author=Old Author&nstart=100'),
        SEARCH+'&nstart=100': listing_page([('world/ponygirl/storiesek/farm2.html', '15.11.12'),
                                            ('world/ponygirl/storiesek/farm.html', '09.10.12')]),
    }


def test_author_listing_adds_parts_and_dates():
    adapter = make_adapter(PONY+'farm2.html', undated_farm())
    adapter.extractChapterUrlsAndMetadata()
    story = adapter.story

    assert chapter_files(adapter) == ['farm.html', 'farm2.html', 'farm2a.html', 'farm3.html']
    assert [ c['title'] for c in adapter.chapterInfos ] == ['One', 'Two', 'Interlude', 'Three']
    # from the listing's second page and first page.
    assert story.getMetadataRaw('datePublished') == datetime(2012, 10, 9)
    assert story.getMetadataRaw('dateUpdated') == datetime(2013, 2, 2)


def test_author_listing_parts_can_be_turned_off():
    adapter = make_adapter(PONY+'farm2.html', undated_farm())
    adapter.configuration.read_string('[grometsplaza.net]\nadd_parts_from_author_search:false\n')
    adapter.extractChapterUrlsAndMetadata()
    assert chapter_files(adapter) == ['farm.html', 'farm2.html', 'farm3.html']
    # dates are still used.
    assert adapter.story.getMetadataRaw('datePublished') == datetime(2012, 10, 9)


def test_author_listing_part_by_other_author_not_added():
    pages = undated_farm()
    pages[PONY+'farm2a.html'] = pages[PONY+'farm2a.html'].replace('Old Author', 'Someone Else')
    adapter = make_adapter(PONY+'farm.html', pages)
    adapter.extractChapterUrlsAndMetadata()
    assert chapter_files(adapter) == ['farm.html', 'farm2.html', 'farm3.html']


def test_author_listing_failure_is_ignored():
    pages = undated_farm()
    del pages[SEARCH]
    adapter = make_adapter(PONY+'farm.html', pages)
    adapter.extractChapterUrlsAndMetadata()
    assert chapter_files(adapter) == ['farm.html', 'farm2.html', 'farm3.html']
    assert adapter.story.getMetadataRaw('datePublished') == datetime(2012, 1, 1)
    assert adapter.story.getMetadataRaw('dateUpdated') == datetime(2013, 1, 1)
