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

from urllib.parse import urljoin, urlparse, parse_qs, urlencode, quote

from .. import exceptions as exceptions
from .base_adapter import BaseSiteAdapter, makeDate

## Gromet's Plaza is a network of story sites that all share one page
## template.  The main site hosts several collections in
## sub-directories (/world/ponygirl/storiesad/..., /eroticstories/...),
## the others each have their own domain.
## Each page of a story is a separate file: part one is name.html,
## the following parts usually name2.html, name3.html etc., chained
## together by <a rel="prev"> and <a rel="next"> links.
MAIN_DOMAIN = 'grometsplaza.net'
OTHER_DOMAINS = ['boundstories.net',
                 'devouredstories.net',
                 'dollstories.net',
                 'latexstories.net',
                 'maidbots.net',
                 'mummified.net',
                 'packagedstories.net',
                 'selfbound.net',
                 'trashcanstories.net']

## Upper bound on parts followed, in case prev/next links loop.
MAX_PARTS = 1000

## The site search the author links go to lists 100 stories a page.
SEARCH_BASE = 'https://grometsplaza.net/'
SEARCH_URL = SEARCH_BASE + 'search_ajax.php'
MAX_SEARCH_PAGES = 20

def getClass():
    return GrometsPlazaNetAdapter

class GrometsPlazaNetAdapter(BaseSiteAdapter):

    def __init__(self, config, url):
        BaseSiteAdapter.__init__(self, config, url)

        self.story.setMetadata('siteabbrev','gromet')
        self._setStoryURL(url)
        ## raw html of each part, by URL, so chapters aren't fetched twice.
        self.pages = {}

    def _setStoryURL(self, url):
        m = re.match(self.getSiteURLPattern(), url)
        if not m:
            raise exceptions.InvalidStoryURL(url,
                                             self.getSiteDomain(),
                                             self.getSiteExampleURLs())
        domain = m.group('domain')
        ## Links on the sites use grometsplaza.net without www and
        ## the other domains with www.
        host = domain if domain == MAIN_DOMAIN else 'www.'+domain
        path = m.group('path')
        self.story.setMetadata('storyId', path)
        self._setURL('https://%s/%s.html' % (host, path))

    @staticmethod
    def getSiteDomain():
        return MAIN_DOMAIN

    @classmethod
    def getAcceptDomains(cls):
        return [ prefix+domain
                 for domain in [MAIN_DOMAIN]+OTHER_DOMAINS
                 for prefix in ('', 'www.') ]

    @classmethod
    def getSiteExampleURLs(cls):
        return ("https://grometsplaza.net/world/ponygirl/storiesad/a_story.html "
                "https://www.boundstories.net/storiesad/a_story2.html "
                "https://www.latexstories.net/storiesek/a_story.html "
                "https://grometsplaza.net/special/halloween20/a_story.html")

    def getSiteURLPattern(self):
        domains = '|'.join(re.escape(d) for d in [MAIN_DOMAIN]+OTHER_DOMAINS)
        ## Story pages are in a storiesXX directory, or for the
        ## holiday specials in special/<event>/; this keeps index and
        ## author pages out.
        return (r"https?://(?:www\.)?(?P<domain>%s)/"
                r"(?P<path>(?:(?:[\w-]+/)*stories[a-z]*|special/[\w-]+)/"
                r"(?!index\.)[\w-]+)\.html?$") % domains

    def _normalizeURL(self, url):
        m = re.match(self.getSiteURLPattern(), url)
        if not m:
            return None
        domain = m.group('domain')
        host = domain if domain == MAIN_DOMAIN else 'www.'+domain
        return 'https://%s/%s.html' % (host, m.group('path'))

    def _fetch(self, url):
        if url not in self.pages:
            self.pages[url] = self.get_request(url)
        return self.make_soup(self.pages[url])

    def _tryFetch(self, url):
        ## Parsed page, or None if it doesn't exist.
        if url not in self.soups:
            try:
                soup = self._fetch(url)
                self.soups[url] = soup if soup.select_one('.storym') else None
            except exceptions.HTTPErrorFFF as e:
                if e.status_code != 404:
                    raise
                self.soups[url] = None
        return self.soups[url]

    def _relLinks(self, soup, rel, url):
        ## Links in HTML comments aren't tags, so commented out "next"
        ## links are ignored.
        links = []
        for a in soup.select('a[rel~=%s][href]' % rel):
            link = self._normalizeURL(urljoin(url, a['href']))
            if link and link != url and link not in links:
                links.append(link)
        return links

    def _numberedNeighbours(self, url, step):
        ## Parts are usually name.html, name2.html, name3.html...
        ## (sometimes name1.html, or name4-24.html for book 4 chapter 24)
        m = re.match(r'^(.*?)(\d+)?\.html$', url)
        base, num = m.group(1), m.group(2)
        if step > 0:
            return [ '%s%d.html' % (base, int(num or 1)+1) ]
        if not num:
            return []
        num = int(num)
        if num == 1:
            return [ base+'.html' ]
        if num == 2:
            return [ base+'1.html', base+'.html' ]
        return [ '%s%d.html' % (base, num-1) ]

    def _neighbour(self, url, rel, seen):
        """
        Returns (url, missing): the URL of the previous or next part,
        or None, and whether a linked part doesn't exist (yet).

        The links aren't always right: a part may be missing its
        link, link to the wrong part first ("next" back to the
        previous part), or list two parts.  So use the first link to
        a part not seen yet, and if there isn't one, try the next
        number in the file name.  A guessed part must link back, or
        have no such link and the same author.
        """
        soup = self.soups[url]
        missing = False
        for link in self._relLinks(soup, rel, url):
            if link in seen:
                continue
            if self._tryFetch(link):
                return link, False
            missing = True
        back = 'next' if rel == 'prev' else 'prev'
        for guess in self._numberedNeighbours(url, -1 if rel == 'prev' else 1):
            if guess == url or guess in seen:
                continue
            gsoup = self._tryFetch(guess)
            if not gsoup:
                continue
            backlinks = self._relLinks(gsoup, back, guess)
            if url in backlinks or ( not backlinks and
                                     self._meta(gsoup, 'author') == self._meta(soup, 'author') ):
                return guess, False
        return None, missing

    def _walk(self, start, rel, seen):
        urls = []
        missing = False
        url = start
        while len(seen) < MAX_PARTS:
            url, missing = self._neighbour(url, rel, seen)
            if not url:
                break
            seen.add(url)
            urls.append(url)
        return urls, missing

    def extractChapterUrlsAndMetadata(self):
        if not (self.is_adult or self.getConfig("is_adult")):
            raise exceptions.AdultCheckRequired(self.url)

        self.soups = {}
        start = self.url
        if not self._tryFetch(start):
            raise exceptions.StoryDoesNotExist(self.url)

        ## Any part can be given, so walk back to the first part,
        ## then forward from it, which gets the parts in the order the
        ## "next" links give.
        back, x = self._walk(start, 'prev', set([start]))
        firsturl = back[-1] if back else start
        seen = set([firsturl])
        forward, in_progress = self._walk(firsturl, 'next', seen)
        urls = [firsturl] + forward
        if start not in urls:
            ## The chain forward is broken somewhere before the given part.
            logger.warning("Parts from %s don't lead to %s, adding parts from there."%(firsturl,start))
            seen.add(start)
            forward, in_progress = self._walk(start, 'next', seen)
            urls += [start] + forward

        ## Identify the story by its first part, whichever part
        ## was given.
        self._setStoryURL(urls[0])
        first = self.soups[urls[0]]

        ## Author
        author = self._meta(first, 'author')
        authora = first.select_one('h3#author a')
        if not author and authora:
            author = authora.get_text().strip()
        authorurl = None
        if author:
            self.story.setMetadata('author', author)
            self.story.setMetadata('authorId', author)
            if authora and authora.has_attr('href'):
                authorurl = urljoin(self.url, authora['href'])
                self.story.setMetadata('authorUrl', authorurl)

        ## The author's story list has dates for parts that have none
        ## on their page, and can have parts that no link leads to.
        listing = self._authorListing(author, authorurl)
        if self.getConfig('add_parts_from_author_search', True):
            urls = self._addListedParts(urls, listing, author)
        parts = [ (u, self.soups[u]) for u in urls ]

        ## Title.  Newer pages have a meta title of just the story
        ## title, with the part number and name in their own meta
        ## tags.  Older ones have "Title 1: Part Name | Collection |
        ## Gromet's Plaza".
        title = (self._meta(first, 'title') or '').split(' | ')[0].strip()
        if not title:
            title = first.select_one('h1').get_text().strip()
        if len(parts) > 1 and not self._meta(first, 'part'):
            title = re.sub(r'\s+\d[\d-]*(:.*)?$', '', title)
        self.story.setMetadata('title', title)

        ## Collection the story is in, like "Bound Stories".
        collection = first.select_one('span.story1r')
        if collection:
            self.story.addToList('category', ' '.join(collection.get_text(' ').split()))

        rating = ''
        dates = []
        for i, (url, soup) in enumerate(parts):
            for code in self._storycodes(soup):
                ## The last code, X, XX or XXX, is the intensity rating.
                if re.match(r'^X+$', code):
                    if len(code) > len(rating):
                        rating = code
                else:
                    self.story.addToList('eroticatags', code)
            date = self._pageDate(soup) or listing.get(url)
            if date:
                dates.append(date)
            self.add_chapter(self._chapterTitle(soup, title, author, i, len(parts)),
                             url)

        if rating:
            self.story.setMetadata('rating', rating)

        ## Pages from before about 2021 often have no date at all,
        ## then use January 1 of the copyright year.
        if not dates:
            dates = [ d for d in [self._copyrightDate(parts[0][1]),
                                  self._copyrightDate(parts[-1][1])] if d ]
        if dates:
            self.story.setMetadata('datePublished', min(dates))
            self.story.setMetadata('dateUpdated', max(dates))

        if in_progress:
            self.story.setMetadata('status', 'In-Progress')

        ## Some stories have a foreword before part one.
        prologue = self.make_soup(self.pages[parts[0][0]]).select_one('div#prologue')
        if prologue:
            self._removeNavigation(prologue)
            if prologue.get_text().strip():
                self.setDescription(self.url, prologue)

    def _authorListing(self, author, authorurl):
        """
        Returns {part URL: date or None} of all the author's stories,
        from the site search the author link goes to.  Empty if that
        fails; it's only extra information.
        """
        listing = {}
        if not author:
            return listing
        ## Same author name as the link uses, if there is one.
        query = None
        if authorurl:
            query = parse_qs(urlparse(authorurl).query).get('author', [None])[0]
        query = urlencode({'author': query or author}, quote_via=quote)
        try:
            for page in range(MAX_SEARCH_PAGES):
                soup = self.make_soup(self.get_request(SEARCH_URL + '?' + query))
                for li in soup.select('ul.stories li'):
                    a = li.find('a', href=True)
                    url = a and self._normalizeURL(urljoin(SEARCH_BASE, a['href']))
                    if not url:
                        continue
                    m = re.search(r'(\d\d\.\d\d\.\d\d)\s*$', li.get_text())
                    listing[url] = m and self._shortDate(m.group(1))
                ## Further pages are loaded as the page is scrolled.
                ul = soup.select_one('ul.stories[xnext]')
                if not ul:
                    break
                query = quote(ul['xnext'], safe='=&+%')
        except Exception as e:
            logger.warning("Author search for %s failed, continuing without it: %s" % (author, e))
        logger.debug("Author search found %d pages" % len(listing))
        return listing

    def _partKey(self, url):
        ## animal_cafe17a.html -> ((17,), 'a'), the_institute4-24 ->
        ## ((4, 24), ''), first part without number -> ((1,), '')
        m = re.match(r'^(\d+(?:-\d+)*)?([a-z]?)$', self._partSuffix(url))
        nums = tuple(int(n) for n in m.group(1).split('-')) if m.group(1) else (1,)
        return (nums, m.group(2))

    def _partSuffix(self, url):
        name = url.rsplit('/', 1)[1][:-len('.html')]
        return re.search(r'(\d+(?:-\d+)*[a-z]?)?$', name).group(0)

    def _stem(self, url):
        base = url[:-len('.html')]
        return base[:len(base)-len(self._partSuffix(url))]

    def _addListedParts(self, urls, listing, author):
        """
        Adds parts listed for the author that have the same file name
        apart from the part number, that the links didn't lead to,
        like animal_cafe17a.html between parts 17 and 18.
        """
        stems = set(self._stem(u) for u in urls)
        for url in sorted(listing, key=self._partKey):
            if url in urls or self._stem(url) not in stems:
                continue
            soup = self._tryFetch(url)
            if not soup or self._meta(soup, 'author') != author:
                continue
            key = self._partKey(url)
            ## after the last part numbered before it.
            pos = 0
            for i, u in enumerate(urls):
                if self._stem(u) == self._stem(url) and self._partKey(u) <= key:
                    pos = i+1
            logger.debug("Adding %s, found in author search" % url)
            urls = urls[:pos] + [url] + urls[pos:]
        return urls

    def _meta(self, soup, name):
        meta = soup.find('meta', attrs={'name':name})
        if meta and meta.get('content'):
            return meta['content'].strip()
        return None

    def _storycodes(self, soup):
        codes = self._meta(soup, 'grometsplaza:storycodes')
        if not codes:
            p = soup.select_one('#storycodes')
            if not p:
                ## Old table layout: a plain cell starting with
                ## "Storycodes:".
                p = soup.find(['td', 'p'], string=re.compile(r'^\s*Storycodes:'))
            if p:
                codes = re.sub(r'^\s*Storycodes:', '', p.get_text())
        return [ c.strip() for c in (codes or '').split(';') if c.strip() ]

    def _pageDate(self, soup):
        published = self._meta(soup, 'published')
        if published:
            try:
                return makeDate(published, '%d.%m.%Y')
            except ValueError:
                logger.debug("Unparsable published date: %s"%published)
        ## Older pages have a <p>dd.mm.yy</p> at the end.
        for p in reversed(soup.select('.storym p')):
            text = p.get_text().strip()
            if re.match(r'^\d\d\.\d\d\.\d\d$', text):
                return self._shortDate(text)
        return None

    def _shortDate(self, text):
        ## Some pages have placeholders like 00.00.07 instead of a date.
        try:
            return makeDate(text, '%d.%m.%y')
        except ValueError:
            logger.debug("Unparsable date: %s"%text)
            return None

    def _copyrightDate(self, soup):
        year = self._meta(soup, 'grometsplaza:copyrightyear')
        if not year:
            m = re.search(r'\b(\d{4})\b', self._meta(soup, 'copyright') or '')
            year = m and m.group(1)
        if year:
            return makeDate(year, '%Y')
        return None

    def _chapterTitle(self, soup, title, author, index, count):
        subtitle = self._meta(soup, 'subtitle')
        if subtitle:
            return subtitle
        ## "Story Title 3: Part Name by Author", on some old pages
        ## followed by " | Gromet's Plaza | Collection".
        pagetitle = soup.title.get_text().strip() if soup.title else ''
        pagetitle = pagetitle.split(' | ')[0].strip()
        if author:
            pagetitle = re.sub(r'\s+by\s+%s$' % re.escape(author), '', pagetitle)
        rest = pagetitle
        if title and pagetitle.lower().startswith(title.lower()):
            rest = pagetitle[len(title):].lstrip(' :-').strip()
        m = re.match(r'^(\d[\d.-]*)\s*(?::\s*(.*))?$', rest)
        if m:
            return m.group(2) or 'Part %s' % m.group(1)
        if rest:
            return rest
        if count == 1:
            return title
        return 'Part %d' % (index+1)

    def _removeNavigation(self, tag):
        ## "Continues in part 2" etc.
        for a in tag.select('a[rel~=prev], a[rel~=next]'):
            if a.decomposed:
                continue
            parent = a.find_parent(['p', 'span'])
            ## Only drop a short wrapper, never a paragraph of story
            ## text that happens to contain the link.
            if ( parent and any(x is tag for x in parent.parents)
                 and len(parent.get_text()) < 500 ):
                parent.decompose()
            else:
                a.decompose()
        ## Old pages: forum link, date and "o0o" at the end.
        ## story5l is also used for author notes, so only the
        ## forum line goes.
        for t in tag.select('p.story5l, span.story5l'):
            if ( not t.decomposed and
                 t.select_one('a[name=forum], a[id=forum], a[href*="forum.grometsplaza.net"]') ):
                t.decompose()
        for t in tag.select('p.story1c'):
            if t.get_text().strip() == 'o0o':
                t.decompose()
        for p in tag.find_all('p'):
            if re.match(r'^\d\d\.\d\d\.\d\d$', p.get_text().strip()):
                p.decompose()

    def getChapterText(self, url):
        logger.debug('Getting chapter text from: %s' % url)
        soup = self._fetch(url)

        ## Old pages have the story in a <td class="storym">.
        main = soup.select_one('div#main.storym') or soup.select_one('.storym')
        if not main:
            raise exceptions.FailedToDownload("Error downloading Chapter: %s!  Missing required element!" % url)
        if main.name != 'div':
            main.name = 'div'
            main.attrs = {'class': main.get('class')}

        ## Newer pages put author notes before and after the story.
        chapter = soup.new_tag('div')
        for tag in [soup.select_one('div#prologue'), main, soup.select_one('div#epilogue')]:
            if tag:
                chapter.append(tag.extract())
        self._removeNavigation(chapter)
        for tag in chapter.select('div#prologue, div#epilogue'):
            if not tag.get_text().strip() and not tag.find('img'):
                tag.decompose()

        return self.utf8FromSoup(url, chapter)
