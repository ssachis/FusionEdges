"""Browser check v10: is the navbar actually styled? (browser defaults, raw buttons, utility classes not applied)"""
import tempfile
import unittest
from unittest import mock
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
    "resp_nocss": "<header class='navbar'><nav style='display:flex'><a href='#' style='color:#333;text-decoration:none'>Home</a>"
                  "<button class='md:hidden' style='appearance:none;background:#000;color:#fff;border:0'>Menu</button>"
                  "<div class='hidden md:flex'><a href='#' style='color:#333;text-decoration:none'>About</a></div></nav></header>",
}
PAGES["resp_css"] = ("<style>.hidden{display:none}@media(min-width:768px){.md\\:hidden{display:none}.md\\:flex{display:flex}}</style>"
                     + PAGES["resp_nocss"])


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

    def test_mobile_menu_shown_on_desktop_without_breakpoint_css_fails(self):
        msgs = [p for p in browser.problems(self.res["resp_nocss"], None, "navbar") if "wrong layout" in p]
        self.assertEqual(len(msgs), 2)   # desktop shows the mobile button; phone shows nothing wrong-way too

    def test_breakpoint_css_present_passes(self):
        self.assertEqual([p for p in browser.problems(self.res["resp_css"], None, "navbar") if "wrong layout" in p], [])

    def test_donor_css_that_restyles_the_host_page_fails_and_a_clean_transfer_passes(self):
        host = "<style>body{font-family:Georgia,serif;background:#fdf6e3}h1{font-size:44px;color:#8a2be2}h2{font-size:30px}</style>"
        nav = PAGES["styled"]
        leak = "<style>h1,h2{font-size:inherit;font-weight:inherit;color:inherit}body{font-family:system-ui;background:#fff}</style>"
        body = "<h1>Welcome home</h1><h2>Our work</h2><h2>Contact us</h2>"
        res = {}
        for name, html in (("orig", host + "<nav><a href='#'>Old</a></nav>" + body), ("clean", host + nav + body),
                           ("leak", host + nav + leak + body)):
            (self.tmp / name).mkdir()
            (self.tmp / name / "index.html").write_text(f"<!doctype html><html><body>{html}</body></html>")
            res[name] = browser.inspect(self.tmp / name, "navbar", wait_ms=200)
        restyled = lambda r: [p for p in browser.problems(r, res["orig"], "navbar") if "restyled the host" in p]
        self.assertEqual(restyled(res["leak"]), [])          # off by default (rejected as a gate, Dec 2)
        with mock.patch.dict("os.environ", {"FUSIONEDGES_HOST_STYLE_CHECK": "1"}):
            self.assertEqual(restyled(res["clean"]), [])
            self.assertEqual(len(restyled(res["leak"])), 2)

    def test_host_that_was_already_unstyled_is_not_blamed(self):
        base = self.res["defaults"]
        self.assertEqual([p for p in browser.problems(self.res["defaults"], base, "navbar") if "is unstyled" in p], [])


if __name__ == "__main__":
    unittest.main()
