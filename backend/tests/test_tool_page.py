import sys
import unittest
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from app import create_app
from Blueprints.main.tool_intro import split_intro
from config import Config


class SplitIntroTests(unittest.TestCase):
    def test_first_sentence_is_the_lead(self) -> None:
        lead, rest = split_intro("Transforme PDF em Word. Layouts complexos ficam visuais! Fim.")

        self.assertEqual("Transforme PDF em Word.", lead)
        self.assertEqual("Layouts complexos ficam visuais! Fim.", rest)

    def test_single_sentence_has_no_rest(self) -> None:
        self.assertEqual(("Envie seu arquivo.", ""), split_intro("  Envie seu arquivo.  "))
        self.assertEqual(("", ""), split_intro(None))


class ToolPageTests(unittest.TestCase):
    def setUp(self) -> None:
        Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        Config.SQLALCHEMY_ENGINE_OPTIONS = {}
        self.client = create_app().test_client()

    def test_upload_comes_right_after_a_short_lead(self) -> None:
        page = self.client.get("/tools/pdf-to-docx").get_data(as_text=True)
        heading = page[page.index("<h1"):page.index('class="converter-grid"')]

        self.assertNotIn("escaneadas", heading)
        self.assertIn("Como funciona esta conversão", page)
        self.assertIn("escaneadas", page[page.index('class="converter-grid"'):])


if __name__ == "__main__":
    unittest.main()
