import tempfile
import unittest
from pathlib import Path

from fusionedges import autotask


def repo(files: dict) -> Path:
    root = Path(tempfile.mkdtemp())
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    return root


class AutoTask(unittest.TestCase):
    def test_donor_site_header_in_layout_beats_page_header(self):
        donor = repo({
            "src/app/layout.tsx": "import { SiteHeader } from '@/components/site-header'\nexport default function L({children}){return <><SiteHeader/>{children}</>}",
            "src/components/site-header.tsx": "export function SiteHeader(){return <header/>}",
            "src/components/page-header.tsx": "export function PageHeader(){return <h1/>}",
            "src/app/about/page.tsx": "import { PageHeader } from '@/components/page-header'\nimport { PageHeader as P2 } from '@/components/page-header'\nexport default function A(){return <><PageHeader/><PageHeader/></>}",
            "src/app/blog/page.tsx": "import { PageHeader } from '@/components/page-header'\nexport default function B(){return <PageHeader/>}",
        })
        self.assertEqual(autotask.donor_file(donor, "navbar"), "src/components/site-header.tsx")

    def test_barrel_reexports_reach_the_real_file_only(self):
        donor = repo({
            "src/app/layout.tsx": "import { Header } from '@/components/common'\nexport default function L(){return <Header/>}",
            "src/components/common/index.ts": "export * from './Header'\nexport * from './Nav'",
            "src/components/common/Header/index.ts": "export * from './Header'",
            "src/components/common/Header/Header.tsx": "export function Header(){return <header/>}",
            "src/components/common/Nav.tsx": "export function Nav(){return <nav/>}",
        })
        self.assertEqual(autotask.donor_file(donor, "navbar"), "src/components/common/Header/Header.tsx")

    def test_host_navbar_rendered_by_pages_and_the_instruction(self):
        host = repo({
            "src/App.jsx": "import Home from './Component/Home'\nexport default function App(){return <Home/>}",
            "src/Component/Home.jsx": "import Navbar from './Navbar'\nexport default function Home(){return <div><Navbar/></div>}",
            "src/Component/Navbar.jsx": "export default function Navbar(){return <nav/>}",
            "src/Component/SectionHeader.jsx": "export default function SectionHeader(){return <h2/>}",
        })
        f, used = autotask.host_file(host, "navbar")
        self.assertEqual((f, used), ("src/Component/Navbar.jsx", ["src/Component/Home.jsx"]))
        text = autotask.instruction({"component": "navbar", "donor_file": "src/x.tsx", "host_file": f, "rendered_in": used})
        self.assertIn("Replace only the site's existing navbar: src/Component/Navbar.jsx", text)
        self.assertIn("leave those files exactly as they are", text)

    def test_site_without_a_navbar(self):
        host = repo({"src/App.jsx": "export default function App(){return <main/>}"})
        p = autotask.plan(host, host, "navbar")
        self.assertEqual(p["host_file"], "")
        self.assertIn("render the donor's navbar exactly once", autotask.instruction(p))
