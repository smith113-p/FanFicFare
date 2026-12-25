import re
import difflib
import logging
logger = logging.getLogger(__name__)

from html import unescape
from urllib import parse as urlparse

from .base_adapter import BaseSiteAdapter, makeDate


def getClass():
    return FictionManiaTVAdapter


def _get_query_data(url):
    components = urlparse.urlparse(url)
    query_data = urlparse.parse_qs(components.query)
    return dict((key, data[0]) for key, data in query_data.items())


## "Chapter 5", "Chapteer 60", "Chaptor 18", "Part 2", "Ch. 3"
PART_RE = re.compile(r'\b(?:cha?p\w*|part|ch)\.?\s*(\d+)', re.I)

## One entry in an author's list of stories.
AUTHOR_LIST_ENTRY_RE = re.compile(
    r'<a href="/stories/readhtmlstory\.html\?storyID=(\d+)"[^>]*>(.*?)</a>'
    r'.*?Added:\s*<b>([\d/]+)</b>(?:.*?Complete:\s*<b>([^<]*)</b>)?', re.S)

def _normalize(title):
    return ' '.join(re.sub(r'[^\w]+', ' ', title.lower()).split())

def split_part_title(title):
    """
    ("Control Top Pantyhose", "Chapter 72 - Disciplining Tammy") for
    "Control Top Pantyhose - Chapter 72 - Disciplining Tammy", and
    (title, None) for a title without a chapter.
    """
    m = PART_RE.search(title)
    if not m or not title[:m.start()].strip(' -:,.'):
        return title.strip(), None
    return title[:m.start()].strip(' -:,.'), title[m.start():].strip()

def same_story(base, title):
    """
    Whether title is base, or a chapter of it.  Authors' titles have
    typos ("Chotrol Top Pantyhose - Chapter 51"), so they only need
    to be close.  Anything between the name and the chapter is
    allowed: "Control Top Pantyhose - The Mall - Chapter 31".
    """
    base = _normalize(base)
    other, part = split_part_title(title)
    other = _normalize(other)
    close = difflib.SequenceMatcher(None, base, other).ratio() >= 0.85
    if part is None:
        ## "Story" but not "Story 2", a sequel
        return close and re.findall(r'\d+', base) == re.findall(r'\d+', other)
    if close:
        return True
    ## a name for the part before "Chapter": compare as many words
    ## as the story's name has (not for one word names, too likely
    ## to be the start of another title).
    words = base.split()
    if len(words) < 2:
        return False
    prefix = ' '.join(other.split()[:len(words)])
    return difflib.SequenceMatcher(None, base, prefix).ratio() >= 0.9

def part_number(title):
    m = PART_RE.search(title)
    return int(m.group(1)) if m else 0

class FictionManiaTVAdapter(BaseSiteAdapter):
    SITE_ABBREVIATION = 'fmt'
    SITE_DOMAIN = 'fictionmania.tv'

    BASE_URL = 'https://' + SITE_DOMAIN + '/stories/'
    READ_TEXT_STORY_URL_TEMPLATE = BASE_URL + 'readtextstory.html?storyID=%s'
    DETAILS_URL_TEMPLATE = BASE_URL + 'details.html?storyID=%s'

    DATETIME_FORMAT = '%m/%d/%Y'
    ALTERNATIVE_DATETIME_FORMAT = '%m/%d/%y'

    def __init__(self, config, url):
        BaseSiteAdapter.__init__(self, config, url)

        query_data = urlparse.parse_qs(self.parsedUrl.query)
        story_id = query_data['storyID'][0]

        self.story.setMetadata('storyId', story_id)
        self._setURL(self.READ_TEXT_STORY_URL_TEMPLATE % story_id)
        self.story.setMetadata('siteabbrev', self.SITE_ABBREVIATION)

    @staticmethod
    def getSiteDomain():
        return FictionManiaTVAdapter.SITE_DOMAIN

    @classmethod
    def getSiteExampleURLs(cls):
        return cls.READ_TEXT_STORY_URL_TEMPLATE % 1234

    def getSiteURLPattern(self):
        return r'https?' + re.escape(self.BASE_URL[len('https'):]) + r'(readtextstory|readhtmlstory|readxstory|details)\.html\?storyID=\d+$'

    def extractChapterUrlsAndMetadata(self):
        title = self._parseDetails(self.story.getMetadata('storyId'))
        if self.getConfig('combine_parts'):
            parts = self._findParts(title)
            if len(parts) > 1:
                self._combineParts(title, parts)
                return
        self.add_chapter(title, self.url)

    def _parseDetails(self, story_id):
        """Sets the metadata from a story's details page; returns its title."""
        url = self.DETAILS_URL_TEMPLATE % story_id
        soup = self.make_soup(self.get_request(url))
        title = None

        keep_summary_html = self.getConfig('keep_summary_html')
        for row in soup.find('table')('tr'):
            cells = row('td')
            key = cells[0].b.string.strip(':')
            try:
                value = cells[1].string
            except AttributeError:
                value = None

            if key == 'Title':
                self.story.setMetadata('title', value)
                title = value

            elif key == 'File Name':
                self.story.setMetadata('fileName', value)

            elif key == 'File Size':
                self.story.setMetadata('fileSize', value)

            elif key == 'Author':
                element = cells[1].a
                self.story.setMetadata('author', element.string)
                query_data = _get_query_data(element['href'])
                self.story.setMetadata('authorId', query_data['word'])
                self.story.setMetadata('authorUrl', urlparse.urljoin(url, element['href']))

            elif key == 'Date Added':
                try:
                    date = makeDate(value, self.DATETIME_FORMAT)
                except ValueError:
                    date = makeDate(value, self.ALTERNATIVE_DATETIME_FORMAT)
                self.story.setMetadata('datePublished', date)

            elif key == 'Old Name':
                self.story.setMetadata('oldName', value)

            elif key == 'New Name':
                self.story.setMetadata('newName', value)

            ## I've encountered a few storyies that have None as the
            ## value for Other Names [GComyn]
            elif key == 'Other Names' and value != None:
                for name in value.split(', '):
                    self.story.addToList('characters', name)

            # I have no clue how the rating system works, if you are reading
            # transgender fanfiction, you are probably an adult.
            elif key == 'Rating':
                self.story.setMetadata('rating', value)

            elif key == 'Complete':
                self.story.setMetadata('status', 'Completed' if value == 'yes' else 'In-Progress')

            elif key == 'Categories':
                for element in cells[1]('a'):
                    self.story.addToList('category', element.string)

            elif key == 'Key Words':
                for element in cells[1]('a'):
                    self.story.addToList('keyWords', element.string)

            elif key == 'Age':
                element = cells[1].a
                self.story.setMetadata('mainCharactersAge', element.string)

            elif key == 'Synopsis':
                element = cells[1]

                # Replace td with div to avoid possible strange formatting in
                # the ebook later on
                element.name = 'div'

                if keep_summary_html:
                    self.story.setMetadata('description', str(element))
                else:
                    self.story.setMetadata('description', element.get_text(strip=True))

            elif key == 'Reads':
                self.story.setMetadata('readings', value)
        return title

    ## Fiction Mania has no multi-chapter stories: authors post each
    ## chapter as a story of its own, "Story - Chapter 5", and nothing
    ## links them.  With combine_parts, the parts of a story are found
    ## in its author's list of stories.

    def _authorStories(self):
        """(storyID, title, date added, complete) for all the author's stories."""
        url = self.story.getMetadata('authorUrl')
        stories = []
        seen = set()
        for page in range(100):
            data = self.get_request(url)
            found = 0
            for story_id, title, added, complete in AUTHOR_LIST_ENTRY_RE.findall(data):
                if story_id not in seen:
                    seen.add(story_id)
                    found += 1
                    stories.append((story_id, unescape(re.sub(r'<[^>]+>', '', title)).strip(),
                                    added, complete))
            ## next page: ?startat=26&word=...
            nexturl = None
            for m in re.finditer(r'href="([^"]*authordisplay\.html\?startat=(\d+)[^"]*)"', data):
                if int(m.group(2)) == len(stories) + 1:
                    nexturl = urlparse.urljoin(url, unescape(m.group(1)))
            if not found or not nexturl:
                break
            url = nexturl
        return stories

    def _findParts(self, title):
        base = split_part_title(title)[0]
        parts = [ s for s in self._authorStories() if same_story(base, s[1]) ]
        if not any( s[0] == self.story.getMetadata('storyId') for s in parts ):
            logger.debug("Story isn't in its author's list, not combining parts")
            return []
        ## Authors' chapter numbers are sometimes wrong (two Chapter 26s),
        ## the order they were added in is more dependable.  The list
        ## is newest first.
        parts.reverse()
        return sorted(parts, key=lambda s: (self._date(s[2]), part_number(s[1])))

    def _date(self, value):
        try:
            return makeDate(value, self.DATETIME_FORMAT)
        except ValueError:
            return makeDate(value, self.ALTERNATIVE_DATETIME_FORMAT)

    def _clearMetadata(self, key):
        self.story.metadata.pop(key, None)
        self.story.metadata_cache.invalidate(key)

    def _combineParts(self, title, parts):
        logger.debug("Combining %d parts of %s" % (len(parts), title))
        ## The story is its first part, whichever part's URL was given.
        first_id = parts[0][0]
        if first_id != self.story.getMetadata('storyId'):
            self.story.setMetadata('storyId', first_id)
            self._setURL(self.READ_TEXT_STORY_URL_TEMPLATE % first_id)
            for key in ('category', 'keyWords', 'characters'):
                self._clearMetadata(key)
            self._parseDetails(first_id)
        ## Per part, not for the whole story.
        for key in ('fileName', 'fileSize', 'readings'):
            self._clearMetadata(key)

        ## The first part's title has fewer typos, usually.
        self.story.setMetadata('title', split_part_title(parts[0][1])[0])
        for story_id, part_title, added, complete in parts:
            self.add_chapter(split_part_title(part_title)[1] or part_title,
                             self.READ_TEXT_STORY_URL_TEMPLATE % story_id)
        self.story.setMetadata('datePublished', self._date(parts[0][2]))
        self.story.setMetadata('dateUpdated', self._date(parts[-1][2]))
        self.story.setMetadata('status', 'Completed' if parts[-1][3] == 'yes' else 'In-Progress')

    def getChapterText(self, url):
        if self.getConfig("download_text_version",False):
            soup = self.make_soup(self.get_request(url))
            element = soup.find('pre')
            element.name = 'div'

            # The story's content is contained in a <pre> tag, probably taken 1:1
            # from the source text file. A simple replacement of all newline
            # characters with a break line tag should take care of formatting.

            # While wrapping in paragraphs would be possible, it's too much work,
            # I'd rather display the story 1:1 like it was found in the pre tag.
            content = str(element)
            content = content.replace('\n', '<br/>')

            if self.getConfig('non_breaking_spaces'):
                return content.replace(' ', '&nbsp;')

            ## Normally, getChapterText should use self.utf8FromSoup(),
            ## but this is converting from plain(ish) text. -- JM
            return content

        else:

            # try SWI (story with images) version first
            # <div style="margin-left:10ex;margin-right:10ex">
            ## fetching SWI version now instead of text.
            htmlurl = url.replace('readtextstory','readhtmlstory')
            ## Used to find by style, but it's inconsistent now. we've seen:
            ## margin-left:10ex;margin-right:10ex
            ## margin-right: 5%; margin-left: 5%
            ## margin-left:5%; margin-right:5%
            ## margin-left:5%; margin-right:5%; background: white
            ## And there's some without a <div> tag (or an unclosed div)
            ## Only the comments appear to be consistent.
            beginmarker='<!--Read or display the file-->'
            endmarker='''<hr size=1 noshade>
<!--review add read, top and bottom-->
'''
            data = self.get_request(htmlurl)
            try:
                ## if both markers are found, assume whatever is in between
                ## is the chapter text.
                soup = self.make_soup(data[data.index(beginmarker):data.index(endmarker)])

                ## Verify that there's actual content, not just an empty document
                if len(soup.get_text(strip=True)) < 50:
                    raise ValueError("Story content is empty or too short")

                return self.utf8FromSoup(htmlurl,soup)

            except Exception as e:
                # logger.debug(e)
                # logger.debug(soup)
                logger.debug("Story With Images(SWI) not found, falling back to HTML.")

            ## fetching html version now instead of text.
            ## Note that html and SWI pages are *not* formatted the same.
            soup = self.make_soup(self.get_request(url.replace('readtextstory','readxstory')))
            # logger.debug(soup)

            # remove first hr and everything before
            remove = soup.find('hr')
            # logger.debug(remove)
            for tag in remove.find_previous_siblings():
                tag.extract()
            remove.extract()

            # remove trailing hr, parent tags and everything after.
            remove = soup.find('hr',size='1') # <center><hr size=1>
            if remove.parent.name == 'center':
                ## can also be directly in body without <center>
               remove = remove.parent
            # logger.debug(remove)
            for tag in remove.find_next_siblings():
                tag.extract()
            remove.extract()

            content = soup.find('body')
            content.name='div'

            ## Verify that there's actual content, not just an empty document
            if len(content.get_text(strip=True)) < 50:
                raise ValueError("Story content is empty or too short")

            return self.utf8FromSoup(url,content)
