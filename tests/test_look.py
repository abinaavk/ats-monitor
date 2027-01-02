"""One set of rules for every page (static/css/rules.css): fails when a stylesheet, a template or a script goes its own way. What a page then looks like is checked
in a browser by tests/browser_look.py."""
import re, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
CSS, JS, PAGES = HERE / 'static/css', HERE / 'static/js', HERE / 'templates'
FONT = re.compile(r'(?<![\w-])(font|font-size|font-weight|font-family|letter-spacing|text-transform)\s*:', re.I)
NO_COMMENTS = lambda text: re.sub(r'/\*.*?\*/', lambda m: '\n' * m[0].count('\n'), text, flags=re.S)


def found(pattern, text, name, but=()):
    return [f'{name}:{n} {line.strip()[:120]}' for n, line in enumerate(text.split('\n'), 1) if pattern.search(line) and not any(b in line for b in but)]


class LookTests(unittest.TestCase):
    def test_only_one_stylesheet_says_how_text_looks(self):
        bad = [x for p in sorted(CSS.glob('*.css')) if p.name != 'rules.css' for x in found(FONT, NO_COMMENTS(p.read_text()), p.name)]
        self.assertEqual(bad, [], 'the face, size and weight of text belong in rules.css: give the part one of its kinds')

    def test_no_page_or_script_sets_a_font(self):
        bad = [x for p in sorted(PAGES.glob('*.html')) for x in found(FONT, p.read_text(), p.name)]
        bad += [x for p in sorted(JS.glob('*.js')) for x in found(re.compile(r'font-(size|weight|family)|\.style\.font|letterSpacing'), p.read_text(), p.name)]
        self.assertEqual(bad, [])

    def test_every_page_loads_the_rules_last(self):
        for p in sorted(PAGES.glob('*.html')):
            sheets = re.findall(r'href="/static/(?:css|vendor)/([\w.-]+\.css)', p.read_text())
            self.assertEqual(sheets[-1:], ['rules.css'], p.name)

    def test_sizes_are_few_and_come_from_one_list(self):
        rules = NO_COMMENTS((CSS / 'rules.css').read_text())
        named = re.findall(r'--t-\w+: ([\d.]+)rem', rules.split('@media')[0])
        self.assertLessEqual(len(set(named)), 6, named)
        own = [d for d in re.findall(r'font-size:\s*([^;}]+)', rules) if not re.match(r'\s*(var\(--t-|inherit)', d)]
        self.assertEqual(sorted(own), ['0', '0.5rem', '1.25rem', 'clamp(1.5rem, 3.2vw, 2.75rem)'], 'a sign, a word only a screen reader says, and the line beside the sign-in: nothing else has a size of its own')

    def test_times_are_written_in_one_place(self):
        bad = [x for p in sorted(JS.glob('*.js')) if p.name != 'when.js' for x in found(re.compile(r'toLocale(Date|Time)String|Intl\.DateTimeFormat|new Date\([^)]*\)\.toLocaleString'), p.read_text(), p.name, but=('timeZone', 'timeZoneName'))]          # asking which zone it is writes no time
        self.assertEqual(bad, [], 'use atsWhen (static/js/when.js)')

    def test_no_secret_is_a_password_box(self):
        """A browser fills its saved password into any password box. Only signing in and changing or confirming one's own password use them."""
        page = (PAGES / 'index.html').read_text()
        own = {'stPassword', 'stNewPw', 'stNewPw2'}
        boxes = re.findall(r'<input\b[^>]*type="password"[^>]*>', page)
        self.assertEqual([b for b in boxes if (re.search(r'id="(\w+)"', b) or ['', ''])[1] not in own], [], 'use atsSecret or ATS_SECRET (static/js/secret.js)')
        self.assertEqual([b for b in boxes if 'autocomplete=' not in b], [])
        bad = [x for p in sorted(JS.glob('*.js')) for x in found(re.compile(r"""type=["']password|\.type\s*=\s*[^;=]*'password'"""), p.read_text(), p.name, but=("autocomplete = 'current-password'", "'stNewPw2'"))]
        self.assertEqual(bad, [], 'use atsSecret or ATS_SECRET (static/js/secret.js)')

    def test_every_setting_has_one_place(self):
        page = (PAGES / 'index.html').read_text()
        ids = re.findall(r'\sid="([\w-]+)"', re.sub(r'\{%-? else.*?\{%-? endif', '', page, flags=re.S))
        self.assertEqual(sorted({i for i in ids if ids.count(i) > 1}), [])
        buttons, panels = re.findall(r'data-settings="(\w+)"', page), re.findall(r'class="st-panel" id="st-(\w+)"', page)
        self.assertEqual(sorted(buttons), sorted(panels), 'each part of Settings has one button, and each button a part')
        parts = set(re.findall(r'data-of="(\w+)"', page)); self.assertEqual(parts, set(re.findall(r'data-page="(\w+)"', page)))


if __name__ == '__main__':
    unittest.main()
