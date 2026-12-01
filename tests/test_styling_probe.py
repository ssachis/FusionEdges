"""Browser check v10: is the navbar actually styled? (browser defaults, raw buttons, utility classes not applied)"""
import tempfile
import unittest
from pathlib import Path

from fusionedges import browser

BODY = "<h1>Welcome home</h1><h2>Our work</h2><p>" + "text " * 50 + "</p>"
PAGES = {
    "styled": "<style>nav{display:flex;gap:16px;background:#111;padding:12px}nav a{color:#fff;text-decoration:none}"
              "nav button{appearance:none;background:#f60;border:0;color:#fff}</style>"
              "<nav><a href='#'>Home</a><a href='#'>About</a><a href='#'>Blog</a><button>Sign in</button></nav>",
    "defaults": "<nav><a href='#'>Home</a><a href='#'>About</a><a href='#'>Blog</a><button>Sign in</button></nav>",
    "tw_nocss": "<header class='navbar'><nav class='flex items-center justify-between'><a class='font-bold uppercase' href='#'>Brand</a>"
                "<div class='flex items-center'><a class='rounded-full' href='#' style='color:#333;text-decoration:none'>Home</a>"
                "<a href='#' style='color:#333;text-decoration:none'>About</a></div></nav></header>",
    "tw_css": "<style>.flex{display:flex}.items-center{align-items:center}.justify-between{justify-content:space-between}"
              ".font-bold{font-weight:700}.uppercase{text-transform:uppercase}.rounded-full{border-radius:9999px}"
              ".inline-flex{display:inline-flex}.hidden{display:none}@media(min-width:768px){.md\\:flex{display:flex}}"
              "a{color:#333;text-decoration:none}</style>"
              "<header class='navbar'><nav class='flex items-center justify-between'><a class='font-bold uppercase' href='#'>Brand</a>"
              "<div class='flex items-center'><a class='rounded-full inline-flex' href='#'>Home</a><a class='inline-flex' href='#'>About</a>"
              "<a class='inline-flex' href='#'>Blog</a></div><div class='hidden md:flex'><a href='#'>X</a></div></nav></header>",
}


@unittest.skipUnless(browser.available()[0], "Playwright/Chromium not available")
class StylingProbeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.res = {}
        for name, html in PAGES.items():
            (cls.tmp / name).mkdir()
            (cls.tmp / name / "index.html").write_text(f"<!doctype html><html><body>{html}{BODY}</body></html>")
            cls.res[name] = browser.inspect(cls.tmp / name, "navbar", wait_ms=200)

    def unstyled(self, name):
        return [p for p in browser.problems(self.res[name], None, "navbar") if "is unstyled" in p]

    def test_styled_navbar_passes(self):
        self.assertEqual(self.unstyled("styled"), [])

    def test_browser_default_links_and_buttons_fail(self):
        msgs = self.unstyled("defaults")
        self.assertTrue(msgs and "default look" in msgs[0] and "raw, unstyled browser buttons" in msgs[0])

    def test_tailwind_classes_without_tailwind_fail(self):
        msgs = self.unstyled("tw_nocss")
        self.assertTrue(msgs and "not applied" in msgs[0])

    def test_tailwind_with_its_css_passes_incl_inline_flex_in_a_flex_row(self):
        self.assertEqual(self.unstyled("tw_css"), [])
        self.assertEqual(self.res["tw_css"]["viewports"]["desktop"]["styling"]["unapplied_utilities"], 0)

    def test_host_that_was_already_unstyled_is_not_blamed(self):
        base = self.res["defaults"]
        self.assertEqual([p for p in browser.problems(self.res["defaults"], base, "navbar") if "is unstyled" in p], [])


if __name__ == "__main__":
    unittest.main()
