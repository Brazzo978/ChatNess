from unittest import TestCase

import studio_research as web
from studio_publication import publication, extract, prefer_read


class PublishedTests(TestCase):
    def test_explicit_tag_and_structured_article(self):
        for tag in ('<meta property="article:published_time" content="2023-08-03T11:23:00-03:00">',
                    '<time itemprop=datePublished datetime="2023-08-03"></time>',
                    '<script type="application/ld+json">{"@graph":[{"@type":"WebSite","datePublished":"2001-01-01"},{"@type":"NewsArticle","datePublished":"2023-08-03"}]}</script>'):
            doc = "<head>"+tag+"</head><article><p>"+"Testo della notizia. "*15+"</p></article>"
            passage = web._passages(doc.encode(), "utf-8", "data di pubblicazione")
            self.assertEqual(extract({"passaggi":passage}),"2023-08-03")
            self.assertLessEqual(len(passage),web.PAGE_CHARS)
            self.assertFalse(publication(doc,"Spiega la densità di un atomo"))

    def test_no_date_from_page_footer_update_events_conflicts_or_malformed_input(self):
        for item in ('<time datetime="2022-01-01">Evento</time>',
                     '<meta property="article:modified_time" content="2023-08-03">',
                     '<meta name="pubdate" content="2023-02-29">','<meta name="pubdate" content="3023-08-03">',
                     '<meta name="pubdate" content="2023-08-03"><meta name="pubdate" content="2023-08-04">',
                     '<script type="application/ld+json">{"@type":"Event","datePublished":"2023-08-03"}</script>',
                     '<script type="application/ld+json">{"@type":"NewsArticle","datePublished":"2023-08-03";</script>'):
            self.assertFalse(publication(item,"latest news"),item)

    def test_article_date_does_not_make_an_empty_page_readable(self):
        empty = b'<head><meta property="article:published_time" content="2023-08-03"></head><article>tiny</article>'
        self.assertFalse(web._passages(empty,"utf-8","recent news"))
        day = publication(empty.decode(),"recent news")
        a={"url":"https://example.org/a","passaggi":day+"\nThis is the read article."}
        b={"url":"https://example.org/b","estratto":"Title only."}
        self.assertEqual(prefer_read([b],[b,a],"latest news",limit=4),[a,b])
        self.assertEqual(prefer_read([b],[b,a],"geology",limit=4),[b])
        self.assertEqual(prefer_read([], [a],"recent news",limit=4),[])
