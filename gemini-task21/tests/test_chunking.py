import unittest

from chunking import FixedChunker, StructuralChunker
from tests.fakes import make_document


class FixedChunkerTest(unittest.TestCase):
    def test_exact_size_and_overlap(self):
        document = make_document("a" * 2500)
        chunks = FixedChunker(1000, 200).chunk(document)
        self.assertEqual([chunk.char_start for chunk in chunks], [0, 800, 1600])
        self.assertEqual([chunk.char_end for chunk in chunks], [1000, 1800, document.char_count])
        self.assertEqual(chunks[0].size_chars, 1000)
        self.assertEqual(chunks[1].overlap_prev, 200)
        self.assertEqual(chunks[2].overlap_prev, 200)

    def test_positions_cover_document(self):
        document = make_document("x" * 1234)
        chunks = FixedChunker(500, 100).chunk(document)
        self.assertTrue(all(0 <= c.char_start < c.char_end <= document.char_count for c in chunks))
        self.assertEqual(chunks[0].char_start, 0)
        self.assertEqual(chunks[-1].char_end, document.char_count)

    def test_invalid_overlap(self):
        with self.assertRaises(ValueError):
            FixedChunker(100, 100)


class StructuralChunkerTest(unittest.TestCase):
    def test_markdown_has_context_header(self):
        text = """# Title

## Section

Первый абзац достаточно длинный, чтобы стать отдельным чанком.

- item one
- item two

| A | B |
|---|---|
| 1 | 2 |
"""
        document = make_document(text, fmt="markdown", title="Title", source="doc.md")
        chunks = StructuralChunker(max_chars=120, min_chars=20).chunk(document)
        self.assertTrue(chunks)
        self.assertTrue(all(chunk.context_header for chunk in chunks))
        self.assertTrue(any("Section" in chunk.context_header for chunk in chunks))

    def test_python_keeps_signature_context(self):
        text = """class Example:
    def method(self):
        return 1

def top_level(x):
    return x + 1
"""
        document = make_document(text, fmt="python", title="Example", source="example.py")
        chunks = StructuralChunker(max_chars=80, min_chars=10).chunk(document)
        self.assertTrue(chunks)
        combined = "\n".join(chunk.context_header + "\n" + chunk.text for chunk in chunks)
        self.assertIn("class Example", combined)
        self.assertIn("def top_level", combined)

    def test_table_and_list_are_split_when_too_large(self):
        rows = "\n".join(f"| {i} | value {i} |" for i in range(40))
        text = f"# Table\n\n| id | value |\n|---|---|\n{rows}\n\n# List\n\n" + "\n".join(f"- item {i}" for i in range(40))
        document = make_document(text, fmt="markdown", title="T", source="table.md")
        chunks = StructuralChunker(max_chars=200, min_chars=20).chunk(document)
        self.assertGreater(len(chunks), 2)
        self.assertTrue(any(chunk.forced_split for chunk in chunks))
        self.assertTrue(all(chunk.context_header for chunk in chunks))


if __name__ == "__main__":
    unittest.main()
