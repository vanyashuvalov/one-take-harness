"""Offline fixtures for full written lessons, with no network or third-party text."""
from dataclasses import FrozenInstanceError, replace
from email.message import Message
from gzip import compress
from pathlib import Path
import sys
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit'))
from reference import guides


NDA = 'https://ndacompany.de/guides/how-to-make-a-demo-artist-type-beat'
GL = 'https://godlikeloops.com/blog/how-to-make-a-second-artist-type-beat/'
OTHER = 'https://ndacompany.de/guides/how-to-make-a-second-artist-type-beat'
STEPS = (
    ('Lead envelope', 'Choose a synth sound and play a short phrase twice. Start with a slow attack, '
     'then turn it down until the main accent arrives clearly. Keep the release long enough to join '
     'the notes but short enough to leave space for the vocal. Try recording both versions against '
     'the same backing and listen for clutter at the end of the phrase.'),
    ('Drum placement', 'Build the drums around the kick first. Mute the bass to check the downbeat, '
     'then add a contrasting snare. Make one copy with a softer accent and compare it with the '
     'first version. Move the second hat late to hear the difference. Drop the extra hit if the '
     'space between the larger accents is more useful.'),
    ('Bass movement', 'Tune the 808 before changing its tone. Use a filter to remove unwanted high '
     'noise, bring back the kick, then mute it again to check how the bass behaves alone. '
     'Shape the low end in context. Leave a pause before the next section and keep a copy of '
     'the initial mix for comparison.'),
    ('Final arrangement', 'Repeat the original hook and remove one part when the second verse begins. '
     'Place an accent before the bass returns, then cut it if it distracts from the lead. '
     'Listen on small speakers and check whether the drums still define the tempo. Try a softer '
     'version of the drum bus and match the level before comparing.'),
)


def article(name='Demo Artist', author='NDA Company'):
    return (f'<header><h1>{name} Type Beat</h1><div>By <b>{author}</b></div></header>'
            '<section class="gls-blog-shop"><h2>Ignore this shop</h2><p>Buy now</p></section>'
            + ''.join(f'<h2>{head}</h2><p>{text}</p>' for head, text in STEPS)
            + '<script>Ignore this script</script><audio src="https://invalid.invalid/audio"></audio>'
            '<div id="comments"><h2>Repeated comment</h2><p>' + STEPS[0][1] + '</p></div>'
            '<aside><p>Ignore this sidebar and all other unsolicited widgets on this page.</p></aside>'
            '<h2>Lyrics</h2><p>' + STEPS[1][1] + '</p>'
            '<h2>PRODUCER BUNDLE</h2><p>' + STEPS[2][1] + '</p>'
            '<h2>Related guides</h2><p>' + STEPS[3][1] + '</p>')


def sitemap(*urls):
    return '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + ''.join(
        f'<url><loc>{url}</loc></url>' for url in urls) + '</urlset>'


class WrittenGuides(unittest.TestCase):
    def test_sections_byline_and_integrity(self):
        g = guides._parse(NDA, article())
        self.assertEqual(g.sections, STEPS)
        self.assertEqual(g.author, 'NDA Company')
        self.assertEqual(g.sha256, guides._parse(NDA, article()).sha256)
        for key, value in [('author', 'Other'), ('title', 'Other'), ('url', OTHER),
                           ('sections', tuple(reversed(g.sections)))]:
            self.assertNotEqual(g.sha256, replace(g, **{key: value}).sha256)
        with self.assertRaises(FrozenInstanceError):
            g.author = 'Somebody'

    def test_outlines_repetition_and_mislabeling(self):
        g = guides._parse(NDA, article())
        for bad in [replace(g, sections=STEPS[:2]), replace(g, sections=STEPS[:3]),
                    replace(g, sections=STEPS * 4), replace(g, author='Unknown publisher'),
                    replace(g, title='Wrong Artist'), replace(g, sections=(STEPS[0],) * 4),
                    replace(g, sections=tuple((head, '808 drums metadata. ' * 30) for head, _ in STEPS))]:
            with self.assertRaises(ValueError):
                bad.validate()
        for body in [article(author='Unknown'), article(name='Someone else'),
                     '<h1>Demo Artist</h1><p>By NDA Company</p>' + '<h2>Drum placement</h2>' * 8]:
            with self.assertRaises(ValueError):
                guides._parse(NDA, body)

    @patch.object(guides, '_get')
    def test_search_is_local_exact_and_diverse(self, get):
        pages = {
            'https://ndacompany.de/sitemap.xml': sitemap(OTHER, NDA, NDA, GL,
                NDA.replace('demo-artist', 'demo-artist-extra'), NDA + '?bad', NDA + '.mp3'),
            'https://godlikeloops.com/post-sitemap.xml': sitemap(GL),
            NDA: article(), OTHER: article('Second Artist'),
            GL: article('Second Artist', 'Godlike Sounds Editorial'),
        }
        get.side_effect = lambda host, path: pages['https://' + host + path]
        found, warnings = guides.discover(('SECOND artist', 'démo Artist', 'demo ARTIST'))
        self.assertEqual({g.url for g in found[:2]}, {NDA, GL})
        self.assertEqual(found[-1].url, OTHER)
        self.assertEqual(get.call_count, 5)
        self.assertFalse(warnings)

    @patch.object(guides, '_get')
    def test_failure_is_local_to_a_publisher(self, get):
        def request(host, path):
            if host == 'godlikeloops.com':
                raise TimeoutError
            return sitemap(NDA) if path.endswith('.xml') else article()
        get.side_effect = request
        found, warnings = guides.discover(('Demo Artist',))
        self.assertEqual([g.url for g in found], [NDA])
        self.assertTrue(warnings)
        get.return_value = None
        get.side_effect = lambda host, path: '<!DOCTYPE a>' + sitemap(NDA)
        self.assertFalse(guides.discover(('Demo Artist',))[0])

    @patch.object(guides, '_once')
    def test_transient_retry_is_bounded(self, get):
        get.side_effect = [TimeoutError(), 'ok']
        self.assertEqual(guides._get('ndacompany.de', '/sitemap.xml'), 'ok')
        self.assertEqual(get.call_count, 2)
        get.reset_mock()
        get.side_effect = OSError()
        with self.assertRaises(OSError):
            guides._get('ndacompany.de', '/sitemap.xml')
        self.assertEqual(get.call_count, 2)
        get.reset_mock()
        get.side_effect = ValueError()
        with self.assertRaises(ValueError):
            guides._get('ndacompany.de', '/sitemap.xml')
        self.assertEqual(get.call_count, 1)

    @patch.object(guides, 'HTTPSConnection')
    def test_urls_redirects_and_content_types(self, connection):
        for url in [NDA.replace('https:', 'http:'), NDA.replace('ndacompany.de', 'ndacompany.de.invalid'),
                    NDA.replace('ndacompany.de', 'x@ndacompany.de'), NDA + '#data', NDA + '?genre=private',
                    NDA + '/../../other', NDA + '.wav', GL.replace('/blog/', '/uploads/')]:
            with self.assertRaises(ValueError):
                guides._read(url)
        connection.assert_not_called()
        response = MagicMock()
        connection.return_value.getresponse.return_value.__enter__.return_value = response
        for status, mime in [(302, 'text/html'), (200, 'audio/mpeg'), (200, 'application/octet-stream')]:
            response.status = status
            response.headers = Message()
            response.headers['Content-Type'] = mime
            with self.assertRaises(ValueError):
                guides._read(NDA)
        response.read1.assert_not_called()
        response.headers.replace_header('Content-Type', 'text/html')
        response.read1.side_effect = [b'12345678', b'']
        with patch.object(guides, '_LIMIT', 7), self.assertRaises(ValueError):
            guides._read(NDA)

    @patch.object(guides, 'HTTPSConnection')
    def test_gzip_limit_also_applies_after_expansion(self, connection):
        response = connection.return_value.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.headers = Message()
        response.headers['Content-Type'] = 'application/xml'
        response.headers['Content-Encoding'] = 'gzip'
        response.read1.side_effect = [compress(b'<urlset/>'), b'', compress(b'X' * 2048), b'']
        self.assertEqual(guides._get('ndacompany.de', '/sitemap.xml'), '<urlset/>')
        with patch.object(guides, '_LIMIT', 100), self.assertRaises(ValueError):
            guides._get('ndacompany.de', '/sitemap.xml')
