import unittest

from statistics import analyze_document, context_winner, histogram, size_stats
from tests.fakes import make_document, make_record


class SizeStatsTest(unittest.TestCase):
    def test_stats_and_histogram(self):
        values = [100, 200, 300, 1000]
        stats = size_stats(values)
        self.assertEqual(stats["count"], 4)
        self.assertEqual(stats["min"], 100)
        self.assertEqual(stats["max"], 1000)
        buckets = {item["bucket"]: item["count"] for item in histogram(values)}
        self.assertEqual(sum(buckets.values()), 4)


class ComparisonTieTest(unittest.TestCase):
    def test_equal_context_metrics_is_tie(self):
        metrics = {"avoidable_violations": 1, "context_loss": 2, "unique_spans_broken": 3}
        self.assertEqual(context_winner(metrics, dict(metrics)), "tie")

    def test_structural_wins_with_fewer_broken_spans(self):
        fixed = {"avoidable_violations": 0, "context_loss": 1, "unique_spans_broken": 10}
        structural = {"avoidable_violations": 0, "context_loss": 1, "unique_spans_broken": 5}
        self.assertEqual(context_winner(fixed, structural), "structural")


class StructuralMetricsTest(unittest.TestCase):
    def test_unique_span_and_boundary_events(self):
        # Одно предложение, разрезанное двумя границами.
        document = make_document("Одно очень длинное предложение без точки в конце. Продолжение.")
        records = [
            make_record(document, 0, 20, chunk_id="a"),
            make_record(document, 10, 40, chunk_id="b"),
            make_record(document, 30, document.char_count, chunk_id="c"),
        ]
        metrics = analyze_document(document, records, max_chars=30)
        self.assertEqual(metrics["unique_spans_broken"], 1)
        self.assertEqual(metrics["boundary_events"], 2)
        self.assertEqual(metrics["forced_splits"], 1)

    def test_union_coverage_and_overlap_ratio(self):
        document = make_document("A" * 200)
        records = [
            make_record(document, 0, 100, chunk_id="a"),
            make_record(document, 50, 150, chunk_id="b"),
        ]
        metrics = analyze_document(document, records, max_chars=1000)
        self.assertAlmostEqual(metrics["char_coverage"], 150 / document.char_count, places=6)
        self.assertAlmostEqual(metrics["overlap_ratio"], (200 - 150) / 150, places=6)

    def test_overlap_rescue(self):
        document = make_document("A" * 200)
        records = [
            make_record(document, 0, 100, chunk_id="a"),
            make_record(document, 50, 150, chunk_id="b"),
            make_record(document, 0, 200, chunk_id="full"),
        ]
        metrics = analyze_document(document, records, max_chars=1000)
        self.assertEqual(metrics["unique_spans_broken"], 1)
        self.assertEqual(metrics["overlap_rescued"], 1)
        self.assertEqual(metrics["context_loss"], 0)

    def test_avoidable_vs_forced(self):
        document = make_document("Одно длинное предложение без точки. Продолжение.")
        records = [make_record(document, 0, 20, chunk_id="a")]
        avoidable = analyze_document(document, records, max_chars=1000)
        self.assertEqual(avoidable["avoidable_violations"], 1)
        forced = analyze_document(document, records, max_chars=10)
        self.assertEqual(forced["forced_splits"], 1)
        self.assertEqual(forced["avoidable_violations"], 0)

    def test_no_chunks(self):
        document = make_document("text")
        metrics = analyze_document(document, [], max_chars=1000)
        self.assertEqual(metrics["char_coverage"], 0.0)
        self.assertEqual(metrics["unique_spans_broken"], 0)


if __name__ == "__main__":
    unittest.main()
