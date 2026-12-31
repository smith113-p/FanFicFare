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
import hashlib
import io
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import zipfile
from html import unescape
from http import cookiejar as cl
from urllib.parse import urlencode, urljoin

from .. import exceptions as exceptions
from ..htmlcleanup import stripHTML
from .base_adapter import BaseSiteAdapter, makeDate

SITE = 'https://bhfun.com'
API = SITE + '/wp-json/wp/v2/'
## WordPress names its login cookie after a hash of the site URL.
LOGIN_COOKIE = 'wordpress_logged_in_' + hashlib.md5(SITE.encode('utf-8')).hexdigest()
## Categories that aren't a story's own.
GENERAL_CATEGORIES = ['stories']

## The story page's status label, to FanFicFare's usual words.
STATUSES = {'ongoing': 'In-Progress',
            'complete': 'Completed',
            'completed': 'Completed'}

def getClass():
    return BHFunComAdapter

## Chapters are PDFs exported from Word.  pdftohtml -xml gives each
## piece of text with its position; paragraphs are rebuilt from that.

TEXT_RE = re.compile(r'<text top="(-?\d+)" left="(-?\d+)" width="(\d+)" height="(\d+)" font="\d+">(.*?)</text>', re.S)
PAGE_RE = re.compile(r'<page number="\d+"[^>]*height="(\d+)"[^>]*>(.*?)</page>', re.S)

def find_pdftohtml(configured=None):
    """
    pdftohtml from poppler: the configured one, Calibre's own (which
    Calibre has on all platforms) or one on the PATH.
    """
    if configured:
        return configured
    try:
        from calibre.ebooks.pdf.pdftohtml import PDFTOHTML
        if PDFTOHTML and os.path.exists(PDFTOHTML):
            return PDFTOHTML
    except Exception:
        pass
    return shutil.which('pdftohtml')

def pdf_to_xml(pdftohtml, pdfdata):
    fd, path = tempfile.mkstemp(suffix='.pdf')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(pdfdata)
        kwargs = {}
        if sys.platform == 'win32':
            kwargs['creationflags'] = 0x08000000 # CREATE_NO_WINDOW
        result = subprocess.run([pdftohtml, '-xml', '-i', '-q', '-stdout', '-enc', 'UTF-8', path],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=300, **kwargs)
        if result.returncode != 0:
            raise exceptions.FailedToDownload("pdftohtml failed: %s" %
                                              result.stderr.decode('utf-8', 'replace')[:200])
        return result.stdout.decode('utf-8', 'replace')
    finally:
        os.remove(path)

def pdf_xml_to_paragraphs(xml):
    """
    Paragraphs as HTML.  A paragraph ends at a gap bigger than the
    normal line spacing (Word's empty line between paragraphs), at an
    indented line, or after a line that stops short of the right
    margin.  Page numbers alone in the top or bottom margin are left
    out.
    """
    plain = lambda html: unescape(re.sub(r'<[^>]+>', '', html))
    pages = []
    for pm in PAGE_RE.finditer(xml):
        height = int(pm.group(1))
        items = []
        for m in TEXT_RE.finditer(pm.group(2)):
            top, left, width = int(m.group(1)), int(m.group(2)), int(m.group(3))
            inner = m.group(5)
            text = plain(inner)
            if not text.strip():
                continue
            if re.fullmatch(r'\s*\d+\s*', text) and (top > height*0.88 or top < height*0.08):
                continue
            items.append((top, left, width, inner))
        lines = []
        for top, left, width, inner in sorted(items):
            if lines and abs(lines[-1]['top'] - top) <= 3:
                line = lines[-1]
                line['parts'].append((left, width, inner))
                line['left'] = min(line['left'], left)
                line['right'] = max(line['right'], left+width)
            else:
                lines.append({'top': top, 'left': left, 'right': left+width,
                              'parts': [(left, width, inner)]})
        pages.append(lines)

    alllines = [ line for page in pages for line in page ]
    if not alllines:
        return []
    margin_left = statistics.mode(line['left'] for line in alllines)
    full_right = max(line['right'] for line in alllines)
    gaps = [ b['top']-a['top'] for page in pages for a, b in zip(page, page[1:]) if b['top'] > a['top'] ]
    pitch = statistics.median(gaps) if gaps else 20

    paragraphs = []
    prev = None
    for page in pages:
        for i, line in enumerate(page):
            ## pieces of a line touch unless there's a space between
            text = ''
            end = None
            for left, width, inner in sorted(line['parts'], key=lambda p: p[0]):
                if end is not None and left - end > 2 and not text.endswith(' ') and not inner.startswith(' '):
                    text += ' '
                text += inner
                end = left + width
            if prev is None:
                new = True
            elif i == 0:
                ## continues from the last page only if that ran to the
                ## right margin
                new = prev['right'] < full_right - 30 or line['left'] > margin_left + 10
            else:
                new = ( line['top'] - prev['top'] > pitch*1.4
                        or line['left'] > margin_left + 10
                        or prev['right'] < full_right - 30 )
            if new:
                paragraphs.append([])
            paragraphs[-1].append(text.strip())
            prev = line
    out = []
    for lines in paragraphs:
        joined = ''
        for text in lines:
            if re.search(r'[a-z]-$', joined):
                joined += text
            else:
                joined = (joined + ' ' + text) if joined else text
        joined = re.sub(r'\s+', ' ', joined).strip()
        if plain(joined).strip():
            out.append(joined)
    return out

class BHFunComAdapter(BaseSiteAdapter):
    """
    bhfun.com is a WordPress site.  Each chapter is a post; the
    chapters of a story share a category, which the chapter pages
    link to.  A one shot is a single post without such a link.

    Story and chapter lists come from the WordPress REST API.  The
    chapters themselves are PDFs, linked from the chapter pages for
    members only: the site's login has bot protection, so a browser's
    login cookie is used instead of username and password.  The PDFs
    are converted to text with poppler's pdftohtml; finished stories
    can have an ePub instead, which is used when it matches.
    """

    def __init__(self, config, url):
        BaseSiteAdapter.__init__(self, config, url)
        self.story.setMetadata('siteabbrev', 'bhf')
        self.logged_in = False
        self.is_category = False
        ## site ePub: None until looked for, '' for none
        self.epuburl = None
        self.epubchapters = None
        self._setStoryURL(url)

    def _setStoryURL(self, url):
        m = re.match(self.getSiteURLPattern(), url)
        if not m:
            raise exceptions.InvalidStoryURL(url,
                                             self.getSiteDomain(),
                                             self.getSiteExampleURLs())
        if m.group('category'):
            ## stories under a parent category are at
            ## /category/parent/story/
            self.story.setMetadata('storyId', m.group('category'))
            self._setURL('%s/category/%s%s/' % (SITE, m.group('parents') or '', m.group('category')))
        else:
            ## a chapter: which story it belongs to is found later.
            self.story.setMetadata('storyId', m.group('post'))
            self._setURL('%s/%s/%s/' % (SITE, m.group('date'), m.group('post')))

    @staticmethod
    def getSiteDomain():
        return 'bhfun.com'

    @classmethod
    def getAcceptDomains(cls):
        return ['bhfun.com', 'www.bhfun.com']

    @classmethod
    def getSiteExampleURLs(cls):
        return ("https://bhfun.com/category/a-story/ "
                "https://bhfun.com/2026/12/21/a-story-chapter-5/")

    def getSiteURLPattern(self):
        return (r"https?://(?:www\.)?bhfun\.com/"
                r"(?:category/(?P<parents>(?:[\w-]+/)*)(?P<category>[\w-]+)"
                r"|(?P<date>\d{4}/\d\d/\d\d)/(?P<post>[\w-]+))/?(?:[?#].*)?$")

    ## Login

    def performLogin(self):
        value = (self.getConfig('login_cookie') or '').strip()
        if not value:
            return False
        name = LOGIN_COOKIE
        if '=' in value.split('%7C')[0].split('|')[0]:
            ## copied as name=value
            name, value = value.split('=', 1)
        jar = self.get_configuration().get_cookiejar()
        jar.set_cookie(cl.Cookie(
            version=0, name=name.strip(), value=value.strip(),
            port=None, port_specified=False,
            domain=self.getSiteDomain(), domain_specified=True, domain_initial_dot=False,
            path="/", path_specified=True,
            secure=True, expires=None, discard=True,
            comment=None, comment_url=None, rest={"HttpOnly": None},
            rfc2109=False))
        self.logged_in = True
        logger.debug("Set bhfun.com login cookie")
        return True

    ## REST API

    def _api(self, path, **params):
        url = API + path
        if params:
            url += '?' + urlencode(params)
        return json.loads(self.get_request(url))

    def _apiList(self, path, **params):
        """All pages of a list."""
        items = []
        page = 1
        while True:
            try:
                batch = self._api(path, per_page=100, page=page, **params)
            except exceptions.HTTPErrorFFF as e:
                ## page past the last one
                if e.status_code == 400 and items:
                    break
                raise
            items.extend(batch)
            if len(batch) < 100:
                break
            page += 1
        return items

    ## Metadata

    def _inStories(self, post):
        for group in post.get('_embedded', {}).get('wp:term', []):
            for term in group:
                if isinstance(term, dict) and term.get('taxonomy') == 'category' \
                        and term.get('slug') == 'stories':
                    return True
        return False

    def extractChapterUrlsAndMetadata(self):
        if not (self.is_adult or self.getConfig("is_adult")):
            raise exceptions.AdultCheckRequired(self.url)
        self.performLogin()

        ## Author, categories and tag names come embedded in the post
        ## list, instead of needing more requests.
        postparams = dict(_fields='id,date,link,title,tags,author,categories,_links,_embedded',
                          _embed='author,wp:term')
        category = None
        if '/category/' in self.url:
            cats = self._api('categories', slug=self.story.getMetadata('storyId'),
                             _fields='id,name,slug,count,link')
            if not cats:
                raise exceptions.StoryDoesNotExist(self.url)
            category = cats[0]
            if not category.get('count'):
                ## Some stories have an empty category besides the one
                ## their chapters are in, with the same name.
                for cat in self._api('categories', search=unescape(category['name']),
                                     _fields='id,name,slug,count,link'):
                    if cat.get('count') and cat['name'] == category['name'] and cat.get('link'):
                        logger.debug("Category %s is empty, using %s" % (category['slug'], cat['slug']))
                        self._setStoryURL(cat['link'])
                        category = cat
                        break
        else:
            ## Chapter page: its story is the category it links to.
            try:
                soup = self.make_soup(self.get_request(self.url))
            except exceptions.HTTPErrorFFF as e:
                if e.status_code == 404:
                    raise exceptions.StoryDoesNotExist(self.url)
                raise
            series = soup.select_one('a.bhfun-chapter-series[href*="/category/"]')
            if series:
                self._setStoryURL(series['href'])
                return self.extractChapterUrlsAndMetadata()

        if category:
            posts = self._apiList('posts', categories=category['id'], orderby='date',
                                  order='asc', **postparams)
            if not posts:
                raise exceptions.StoryDoesNotExist(self.url)
            ## Chapters are all in Stories too; other posts in a story's
            ## category, like a vote on how it goes on, are not.
            chapters = [ post for post in posts if self._inStories(post) ]
            if chapters:
                posts = chapters
            title = unescape(category['name'])
        else:
            ## one shot
            posts = self._api('posts', slug=self.story.getMetadata('storyId'), **postparams)
            if not posts:
                raise exceptions.StoryDoesNotExist(self.url)
            title = stripHTML(posts[0]['title']['rendered'])
        self.story.setMetadata('title', title)

        ## Author
        authors = []
        for post in posts:
            for user in post.get('_embedded', {}).get('author', []):
                if user.get('name') and user not in authors:
                    authors.append(user)
        for user in authors:
            self.story.addToList('author', unescape(user['name']))
            self.story.addToList('authorId', user.get('slug') or str(user.get('id')))
            self.story.addToList('authorUrl', user.get('link') or SITE)
        if not authors:
            self.story.setMetadata('author', 'BHFun')
            self.story.setMetadata('authorId', 'bhfun')
            self.story.setMetadata('authorUrl', SITE)

        ## Other categories (like Commissioned) and tags.
        seen = set()
        for post in posts:
            for group in post.get('_embedded', {}).get('wp:term', []):
                for term in group:
                    if not isinstance(term, dict) or (term.get('taxonomy'), term.get('id')) in seen:
                        continue
                    seen.add((term.get('taxonomy'), term.get('id')))
                    name = unescape(term.get('name', ''))
                    if term.get('taxonomy') == 'category':
                        if (not category or term.get('id') != category['id']) \
                                and term.get('slug') not in GENERAL_CATEGORIES:
                            self.story.addToList('category', name)
                    elif term.get('taxonomy') == 'post_tag':
                        if name.lower() != title.lower():
                            self.story.addToList('eroticatags', name)

        ## Chapters
        dates = []
        for post in posts:
            chaptitle = stripHTML(post['title']['rendered'])
            ## "Story – Chapter 5" -> "Chapter 5"
            if len(posts) > 1 and chaptitle.lower().startswith(title.lower()):
                chaptitle = chaptitle[len(title):].lstrip(' -–—:') or chaptitle
            self.add_chapter(chaptitle, post['link'])
            dates.append(makeDate(post['date'], '%Y-%m-%dT%H:%M:%S'))
        self.story.setMetadata('datePublished', min(dates))
        self.story.setMetadata('dateUpdated', max(dates))

        ## Whether there's an ePub is looked at with the first chapter.
        self.epuburl = None
        self.epubchapters = None
        self.is_category = bool(category)

        ## Summary and cover from the first chapter's page.
        soup = self.make_soup(self.get_request(posts[0]['link']))
        synopsis = soup.select_one('p.bhfun-chapter-synopsis')
        if synopsis:
            self.setDescription(self.url, synopsis)
        cover = soup.select_one('meta[property="og:image"]')
        if cover and cover.get('content'):
            self.setCoverImage(self.url, cover['content'])

        ## Each chapter's page and, when logged in, the story's page
        ## list themes, which the posts' tags only have some of.  The
        ## story's page also has its status.  The pages are cached
        ## (use_basic_cache) for getChapterText.
        pages = [soup] + [ self.make_soup(self.get_request(post['link']))
                           for post in posts[1:] ]
        if category:
            storysoup = self.make_soup(self.get_request(self.url))
            status = storysoup.select_one('.bhfun-lib-status')
            if status:
                text = stripHTML(status)
                self.story.setMetadata('status', STATUSES.get(text.lower(), text))
            pages.insert(0, storysoup)
        themes = []
        for page in pages:
            for li in page.select('ul.bhfun-lib-themes li'):
                name = stripHTML(li)
                if name and name.lower() not in [ t.lower() for t in themes ]:
                    themes.append(name)
        if themes:
            ## The themes' spelling (CYOA) over the tags' (cyoa).
            tags = [ t for t in self.story.getList('eroticatags', doreplacements=False)
                     if t.lower() not in [ th.lower() for th in themes ] ]
            for i, name in enumerate(themes + tags):
                self.story.addToList('eroticatags', name, clear=(i == 0))

    ## Chapters

    def getChapterText(self, url):
        logger.debug('Getting chapter text from: %s' % url)
        text = self._epubChapter(url)
        if text is not None:
            return self.utf8FromSoup(url, text)

        soup = self.make_soup(self.get_request(url))
        locked = soup.select_one('section.bhfun-locked-panel')
        if locked:
            message = stripHTML(locked.select_one('h2') or locked)
            if locked.select_one('a[href*="/login/"]') and not soup.select_one('a[href*="action=logout"]'):
                if not self.logged_in:
                    raise exceptions.FailedToLogin(url, "%s Set login_cookie in [bhfun.com] (see defaults.ini)." % message)
                raise exceptions.FailedToLogin(url, "%s The login_cookie in [bhfun.com] was not accepted (expired?)." % message)
            raise exceptions.FailedToDownload("bhfun.com says: %s" % message)

        ## The chapter is a PDF the page's reader shows.
        button = soup.select_one('[data-pdf-url]')
        if not button:
            raise exceptions.FailedToDownload("Error downloading Chapter: %s!  No PDF link found!" % url)
        pdftohtml = find_pdftohtml(self.getConfig('pdftohtml_path'))
        if not pdftohtml:
            raise exceptions.FailedToDownload(
                "bhfun.com chapters are PDFs, converting them needs pdftohtml (from poppler, "
                "included in Calibre); none found.  Set pdftohtml_path in [bhfun.com].")
        pdf = self.get_request_raw(button['data-pdf-url'])
        paragraphs = pdf_xml_to_paragraphs(pdf_to_xml(pdftohtml, pdf))
        if not paragraphs:
            raise exceptions.FailedToDownload("Error downloading Chapter: %s!  No text in the PDF!" % url)
        html = '<div>' + ''.join('<p>%s</p>' % p for p in paragraphs) + '</div>'
        return self.utf8FromSoup(url, self.make_soup(html).div)

    def _epubChapter(self, url):
        """
        The chapter's part of the site's ePub, or None if there's no
        ePub or its chapters don't match the posts.
        """
        if self.epubchapters is None and self.epuburl is None:
            ## Finished stories can have an ePub on their page, with
            ## the same text as the PDFs but without converting them.
            self.epuburl = ''
            if self.is_category and self.logged_in \
                    and self.getConfig('use_site_epub', True):
                a = self.make_soup(self.get_request(self.url)).select_one('a[href*="bhfun_epub="]')
                if a:
                    self.epuburl = urljoin(self.url, a['href'])
                    logger.debug("Story has an ePub: %s" % self.epuburl)
        if not self.epuburl:
            return None
        if self.epubchapters is None:
            self.epubchapters = []
            try:
                book = zipfile.ZipFile(io.BytesIO(self.get_request_raw(self.epuburl)))
                container = self.make_soup(book.read('META-INF/container.xml').decode('utf-8'))
                opfpath = container.find('rootfile')['full-path']
                opf = self.make_soup(book.read(opfpath).decode('utf-8'))
                manifest = dict( (item['id'], item['href']) for item in opf.find_all('item') )
                for itemref in opf.find_all('itemref'):
                    path = os.path.normpath(os.path.join(os.path.dirname(opfpath),
                                                         manifest[itemref['idref']])).replace(os.sep, '/')
                    body = self.make_soup(book.read(path).decode('utf-8')).find('body')
                    heading = body and body.select_one('.chapter-title')
                    if heading:
                        heading.decompose()
                        self.epubchapters.append(body)
            except Exception as e:
                logger.warning("Couldn't read the site's ePub %s, using the PDFs: %s" % (self.epuburl, e))
                self.epubchapters = []
            if len(self.epubchapters) != self.num_chapters():
                logger.info("Site's ePub has %d chapters, story %d: using the PDFs" %
                            (len(self.epubchapters), self.num_chapters()))
                self.epubchapters = []
        if not self.epubchapters:
            return None
        urls = [ chap['url'] for chap in self.chapterInfos ]
        if url not in urls:
            return None
        body = self.epubchapters[urls.index(url)]
        body.name = 'div'
        return body
