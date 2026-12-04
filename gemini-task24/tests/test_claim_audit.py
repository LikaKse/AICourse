import unittest

from citation_verifier import verify_quote
from claim_audit import answer_claim_verdict, audit_claims
from models import QuoteRef
from tests.fakes import evidence

TEXT = (
    "Краткосрочная память хранит историю текущего диалога. "
    "Рабочая память хранит контекст текущей задачи."
)


def quote_ref(text: str, quote_id: str = "Q1") -> QuoteRef:
    item = evidence(TEXT)
    verification = verify_quote(
        quote_text=text, source_label="S1", evidence=item
    )
    return QuoteRef(
        quote_id=quote_id,
        text=text,
        source_label="S1",
        source=item.chunk.source,
        section=item.chunk.section,
        chunk_id=item.chunk.chunk_id,
        verification=verification,
    )


class ClaimAuditTest(unittest.TestCase):
    def test_one_quote_not_enough_for_two_claims(self):
        claims = audit_claims(
            "Краткосрочная память хранит историю текущего диалога. "
            "Рабочая память хранит бюджет проекта.",
            [quote_ref("Краткосрочная память хранит историю текущего диалога.")],
        )
        self.assertEqual(len(claims), 2)
        self.assertTrue(claims[0].supporting_quote_ids)
        self.assertNotEqual(claims[1].auto_verdict_proxy, "supported")
        self.assertEqual(answer_claim_verdict(claims), "not_reviewable")

    def test_supporting_quote_ids_are_valid(self):
        claims = audit_claims(
            "Краткосрочная память хранит историю текущего диалога.",
            [quote_ref("Краткосрочная память хранит историю текущего диалога.")],
        )
        self.assertEqual(claims[0].supporting_quote_ids, ["Q1"])

    def test_manual_all_supported(self):
        claims = audit_claims(
            "Краткосрочная память хранит историю текущего диалога.",
            [quote_ref("Краткосрочная память хранит историю текущего диалога.")],
        )
        claims[0].manual_verdict = "supported"
        self.assertEqual(answer_claim_verdict(claims), "supported")

    def test_not_reviewable_blocks_supported(self):
        claims = audit_claims(
            "Краткосрочная память хранит историю текущего диалога.",
            [quote_ref("Краткосрочная память хранит историю текущего диалога.")],
        )
        claims[0].manual_verdict = "not_reviewable"
        self.assertEqual(answer_claim_verdict(claims), "not_reviewable")

    def test_partial_manual_is_not_full(self):
        claims = audit_claims(
            "Краткосрочная память хранит историю текущего диалога. "
            "Рабочая память хранит бюджет проекта.",
            [quote_ref("Краткосрочная память хранит историю текущего диалога.")],
        )
        claims[0].manual_verdict = "supported"
        claims[1].manual_verdict = "partially_supported"
        self.assertEqual(answer_claim_verdict(claims), "partially_supported")


if __name__ == "__main__":
    unittest.main()
