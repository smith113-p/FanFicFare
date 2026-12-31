# -*- coding: utf-8 -*-

# Copyright 2026 FanFicFare team
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#

import logging
logger = logging.getLogger(__name__)
import re
from html import escape
from urllib.parse import unquote

from .. import exceptions as exceptions
from ..htmlcleanup import stripHTML
from .base_adapter import BaseSiteAdapter, makeDate

## CHYOA ("Choose Your Own Adventure") stories branch: every chapter
## ends with a question and choices, each leading to another chapter.
## Without a login there's no list of a story's chapters (the story
## map is for members), so the chapters are found by following the
## choices from page to page.  Every page has to be read for that
## anyway, so the chapters' text is kept from that crawl instead of
## fetching the pages a second time.

SITE = 'https://chyoa.com'
URL_RE = r'https?://(?:www\.)?chyoa\.com/(?P<kind>story|chapter)/(?P<slug>[^/?#]+)\.(?P<id>\d+)(?:[/?#].*)?$'

def getClass():
    return ChyoaComAdapter


def parse_chapter_page(soup):
    '''
    What the crawl needs from a chapter's page (the story's page is
    its first chapter): the chapter itself and the choices that lead
    from it.
    '''
    frame = soup.select_one('#content[data-story-id]')
    if frame is None:
        raise exceptions.FailedToDownload("Not a CHYOA story or chapter page")
    chapter = {
        'story_id': frame['data-story-id'],
        'chapter_id': frame.get('data-chapter-id'),
        'title': None,
        'question': None,
        'choices': [],
        'parent_url': None,
        'author': None,
        'words': 0,
        'published': None,
        'updated': None,
    }

    header = soup.select_one('header.rd-story-reading-header')
    if header is not None and 'story-header' not in header.get('class', []):
        h1 = header.select_one('h1')
        if h1 is not None:
            chapter['title'] = stripHTML(h1)
    if header is not None:
        author = header.select_one('.rd-story-reading-byline a[href*="/user/"]')
        if author is not None:
            chapter['author'] = stripHTML(author)

    for row in soup.select('.rd-story-menu-meta__row'):
        label = row.select_one('.rd-story-menu-meta__label')
        value = row.select_one('.rd-story-menu-meta__value')
        if label is None or value is None:
            continue
        label = stripHTML(label)
        if label == 'Words':
            chapter['words'] = int(re.sub(r'\D', '', stripHTML(value)) or 0)
        elif label in ('Published', 'Updated'):
            time = value.select_one('time[datetime]')
            if time is not None:
                chapter[label.lower()] = time['datetime']

    content = soup.select_one('.chapter-content')
    chapter['html'] = str(content) if content is not None else ''

    question = soup.select_one('section.js-story-question')
    if question is not None:
        h2 = question.select_one('.question-header h2')
        if h2 is not None:
            chapter['question'] = stripHTML(h2)
        for a in question.select('a.rd-story-branch-link[href]'):
            m = re.match(URL_RE, a['href'])
            if m and m.group('kind') == 'chapter':
                text = a.select_one('.rd-story-branch-link__text')
                chapter['choices'].append({'id': m.group('id'),
                                           'url': a['href'],
                                           'text': stripHTML(text if text is not None else a)})
        back = question.select_one('.rd-story-navigation__links a[href*="/chapter/"]')
        if back is not None and 'previous chapter' in back.get('aria-label', '').lower():
            chapter['parent_url'] = back['href']
    return chapter


class ChyoaComAdapter(BaseSiteAdapter):

    def __init__(self, config, url):
        BaseSiteAdapter.__init__(self, config, url)
        self.story.setMetadata('siteabbrev', 'chyoa')

        m = re.match(URL_RE, url)
        self.kind = m.group('kind')
        self.slug = m.group('slug')
        self.start_id = m.group('id')
        if self.kind == 'story':
            self.story.setMetadata('storyId', self.start_id)
        else:
            ## A chapter's URL is a book of its own: the way there
            ## from the story's start, and every branch after it.
            self.story.setMetadata('storyId', 'chapter' + self.start_id)
        self._setURL('%s/%s/%s.%s' % (SITE, self.kind, self.slug, self.start_id))

        ## chapter id -> what parse_chapter_page found, plus the URL
        ## it's in the book with.
        self.chapters = {}

    @staticmethod
    def getSiteDomain():
        return 'chyoa.com'

    @classmethod
    def getAcceptDomains(cls):
        return ['chyoa.com', 'www.chyoa.com']

    @classmethod
    def getSiteExampleURLs(cls):
        return ('https://chyoa.com/story/A-Story-Title.12345 '
                'https://chyoa.com/chapter/A-Chapter-Title.1234567')

    def getSiteURLPattern(self):
        return URL_RE

    ## The title is in the URL, but the site goes by the number.

    @classmethod
    def get_section_url(cls, url):
        m = re.match(URL_RE, url)
        if m:
            url = '%s/%s/a-title.%s' % (SITE, m.group('kind'), m.group('id'))
        return url

    @classmethod
    def get_url_search(cls, url):
        regexp = super(ChyoaComAdapter, cls).get_url_search(url)
        return re.sub(r'(com/(?:story|chapter)/).*?(\\\.\d+\$)', r'\1[^/]+\2', regexp)

    def normalize_chapterurl(self, url):
        return self.get_section_url(url)

    def fetch_chapter(self, url):
        try:
            data = self.get_request(url)
        except exceptions.HTTPErrorFFF as e:
            if e.status_code == 404:
                return None
            raise
        return parse_chapter_page(self.make_soup(data))

    def extractChapterUrlsAndMetadata(self):
        if not (self.is_adult or self.getConfig('is_adult')):
            raise exceptions.AdultCheckRequired(self.url)
        path = []
        if self.kind == 'chapter':
            ## the chapter, then the ones before it back to the start
            url = self.url
            while url:
                chapter = self.fetch_chapter(url)
                if chapter is None:
                    if not path:
                        raise exceptions.StoryDoesNotExist(self.url)
                    break
                chapter['url'] = url
                path.append(chapter)
                url = chapter['parent_url']
            path.reverse()
            story_id = path[0]['story_id']
            start = path[-1]
        else:
            story_id = self.start_id

        ## The site goes by the number; any title will do.
        soup = self.make_soup(self.get_request('%s/story/%s.%s' % (
                    SITE, self.slug if self.kind == 'story' else 'a-title', story_id)))
        root = parse_chapter_page(soup)
        if root['story_id'] != story_id:
            raise exceptions.StoryDoesNotExist(self.url)
        self.parse_story_metadata(soup)
        ## The story's page is its first chapter, with the story's
        ## title where the chapter's would be.
        root['title'] = self.root_chapter_title(soup)
        root['url'] = self.story_url

        limit = int(self.getConfig('max_crawled_chapters') or 0)
        order = []
        def add(chapter, parent_id):
            chapter['parent_id'] = parent_id
            self.chapters[chapter['chapter_id']] = chapter
            order.append(chapter['chapter_id'])

        if self.kind == 'chapter':
            ## The way back ends at the story's page.
            if path[0]['chapter_id'] == root['chapter_id']:
                path[0].update(title=root['title'], url=root['url'])
            parent = None
            for chapter in path:
                add(chapter, parent)
                parent = chapter['chapter_id']
            stack = [(c, start['chapter_id']) for c in reversed(start['choices'])]
        else:
            add(root, None)
            stack = [(c, root['chapter_id']) for c in reversed(root['choices'])]

        ## depth first, in the order the choices are shown
        while stack:
            if limit and len(order) >= limit:
                logger.warning("CHYOA: stopped after max_crawled_chapters:%s chapters" % limit)
                break
            choice, parent_id = stack.pop()
            if choice['id'] in self.chapters:
                continue
            chapter = self.fetch_chapter(choice['url'])
            if chapter is None:
                logger.info("CHYOA: chapter gone: %s" % choice['url'])
                continue
            if chapter['story_id'] != story_id:
                logger.info("CHYOA: choice leads to another story: %s" % choice['url'])
                continue
            chapter['chapter_id'] = chapter['chapter_id'] or choice['id']
            chapter['url'] = choice['url']
            if not chapter['title']:
                chapter['title'] = choice['text']
            add(chapter, parent_id)
            stack.extend((c, chapter['chapter_id']) for c in reversed(chapter['choices']))

        words = 0
        previous = None
        for chapter_id in order:
            chapter = self.chapters[chapter_id]
            chapter['previous_id'] = previous
            previous = chapter_id
            words += chapter['words']
            self.add_chapter(chapter['title'], chapter['url'])
        self.story.setMetadata('numWords', words)

        if self.kind == 'chapter':
            self.story.setMetadata('title', '%s: %s' % (self.story.getMetadata('title'), start['title']))
            dates = [ self.chapters[c][k] for c in order for k in ('published', 'updated') if self.chapters[c][k] ]
            if dates:
                self.story.setMetadata('dateUpdated', makeDate(max(dates)[:19], '%Y-%m-%dT%H:%M:%S'))

    def root_chapter_title(self, soup):
        ## The first chapter's own title only shows in its URLs.
        for a in soup.select('a[href*="/chapter/"][href$="/report"]'):
            m = re.match(URL_RE, a['href'])
            if m:
                return unquote(unquote(m.group('slug'))).replace('-', ' ').strip() or 'Introduction'
        return 'Introduction'

    def parse_story_metadata(self, soup):
        meta = lambda prop: soup.select_one('meta[property="%s"]' % prop)

        h1 = soup.select_one('header.story-header h1') or soup.select_one('h1')
        self.story.setMetadata('title', stripHTML(h1))
        url = meta('og:url')
        self.story_url = url['content'] if url is not None else '%s/story/%s.%s' % (
            SITE, self.slug, self.start_id)
        if self.kind == 'story':
            self._setURL(self.story_url)

        ## The story's owner; others may have written chapters.
        owner = soup.select_one('header.story-header .rd-story-reading-byline a[href*="/user/"]')
        if owner is not None:
            self.story.setMetadata('author', stripHTML(owner))
            self.story.setMetadata('authorId', owner['href'].rstrip('/').split('/')[-1])
            self.story.setMetadata('authorUrl', owner['href'])
        for a in soup.select('.story-contributors__group a[aria-label][href*="/user/"]'):
            if a['aria-label'] != self.story.getMetadata('author'):
                self.story.addToList('contributors', a['aria-label'])

        synopsis = soup.select_one('p.synopsis')
        if synopsis is not None:
            self.setDescription(self.url, synopsis)

        for item in soup.select('.rd-story-info-item'):
            dt = item.select_one('dt')
            dd = item.select_one('dd')
            if dt is None or dd is None:
                continue
            label = stripHTML(dt)
            if label == 'Category':
                for a in dd.select('a'):
                    self.story.addToList('category', stripHTML(a))
            elif label == 'Language':
                self.story.setMetadata('language', stripHTML(dd))
            elif label == 'POV':
                for a in dd.select('a'):
                    self.story.addToList('pov', stripHTML(a))
        for tag in soup.select('meta[property="article:tag"]'):
            for t in tag['content'].split(','):
                if t.strip():
                    self.story.addToList('eroticatags', t.strip())

        for prop, key in (('article:published_time', 'datePublished'),
                          ('article:modified_time', 'dateUpdated')):
            m = meta(prop)
            if m is not None:
                self.story.setMetadata(key, makeDate(m['content'][:19], '%Y-%m-%dT%H:%M:%S'))

        stats = {}
        for li in soup.select('ul.rd-story-stat-grid li'):
            value = li.select_one('strong')
            label = li.select_one('.rd-story-stat-grid__text > span')
            if value is not None and label is not None:
                stats[stripHTML(label)] = stripHTML(value)
        for label, key in (('Likes', 'likes'), ('Views', 'views')):
            if label in stats:
                self.story.setMetadata(key, stats[label])

        cover = meta('og:image')
        if cover is not None and self.getConfig('include_images'):
            self.setCoverImage(self.url, cover['content'])

    def getChapterText(self, url):
        ## The URL may be the normalized one, so go by the number.  The
        ## story's page is its first chapter.
        chapter = None
        m = re.match(URL_RE, url)
        if m and m.group('kind') == 'chapter':
            chapter = self.chapters.get(m.group('id'))
        elif m:
            chapter = next((c for c in self.chapters.values() if c['parent_id'] is None), None)
        if chapter is None:
            ## not from this run's crawl
            chapter = self.fetch_chapter(url)
            if chapter is None:
                raise exceptions.FailedToDownload("Chapter gone: %s" % url)
            chapter['previous_id'] = chapter['parent_id'] = None

        html = ''
        if self.getConfig('include_chapter_choices', True):
            parent = self.chapters.get(chapter.get('parent_id'))
            if parent is not None and chapter['previous_id'] != parent['chapter_id']:
                html += ('<p class="chyoa-from"><i>Continued from <a href="%s">%s</a></i></p>'
                         % (escape(parent['url']), escape(parent['title'])))
            if chapter['author'] and chapter['author'] != self.story.getMetadata('author'):
                html += '<p class="chyoa-author"><i>by %s</i></p>' % escape(chapter['author'])
        html += chapter['html']
        if self.getConfig('include_chapter_choices', True) and chapter['choices']:
            html += '<div class="chyoa-choices"><hr/>'
            if chapter['question']:
                html += '<p><b>%s</b></p>' % escape(chapter['question'])
            html += '<ul>'
            for choice in chapter['choices']:
                target = self.chapters.get(choice['id'])
                if target is not None:
                    html += '<li><a href="%s">%s</a></li>' % (escape(target['url']), escape(choice['text']))
                else:
                    html += '<li>%s</li>' % escape(choice['text'])
            html += '</ul></div>'
        return self.utf8FromSoup(url, self.make_soup('<div>%s</div>' % html))
