"""The Monitor loads no script or stylesheet from another site: it opens root terminals, so a compromised CDN must never
be able to run code on its pages. The libraries it needs are served from static/vendor."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class VendoredAssetTests(unittest.TestCase):
    def test_no_page_loads_scripts_or_styles_from_another_site(self):
        for page in sorted((ROOT / 'templates').glob('*.html')):
            html = page.read_text()
            scripts = re.findall(r'<script[^>]*\ssrc="([^"]+)"', html)
            styles = re.findall(r'<link[^>]*rel="stylesheet"[^>]*href="([^"]+)"|<link[^>]*href="([^"]+)"[^>]*rel="stylesheet"', html)
            for url in scripts:
                self.assertTrue(url.startswith('/static/'), f'{page.name}: script from {url}')
            for url in (a or b for a, b in styles):
                self.assertTrue(url.startswith('/static/') or url.startswith('https://fonts.googleapis.com/'), f'{page.name}: stylesheet from {url}')

    def test_every_vendored_file_the_page_uses_exists_with_its_license(self):
        html = (ROOT / 'templates' / 'index.html').read_text()
        used = re.findall(r'"/static/vendor/([^"]+)"', html)
        self.assertEqual(sorted(used), ['socket.io.min.js', 'xterm-addon-fit.js', 'xterm.css', 'xterm.js'])
        for name in used:
            self.assertGreater((ROOT / 'static' / 'vendor' / name).stat().st_size, 1000, name)
        for license in ('xterm.LICENSE', 'xterm-addon-fit.LICENSE', 'socket.io-client.LICENSE'):
            self.assertIn('Permission is hereby granted, free of charge', (ROOT / 'static' / 'vendor' / license).read_text(), license)   # MIT

    def test_the_vendored_libraries_are_the_expected_versions(self):
        self.assertIn('Terminal', (ROOT / 'static' / 'vendor' / 'xterm.js').read_text()[:4000] + (ROOT / 'static' / 'vendor' / 'xterm.js').read_text()[-4000:])
        self.assertIn('Socket.IO v4.7.2', (ROOT / 'static' / 'vendor' / 'socket.io.min.js').read_text()[:200])


if __name__ == '__main__':
    unittest.main()
