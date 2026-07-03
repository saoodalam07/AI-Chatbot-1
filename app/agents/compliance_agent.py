"""
Compliance agent, extended with a lead-qualification signal beyond the
tax project's version — this is the "fits into a real business workflow"
piece: if a conversation shows strong buying intent, the agent surfaces a
broker-handoff suggestion rather than letting the bot try to close a
six-figure transaction on its own.
"""
from typing import List, Optional

DISCLAIMER_EN = (
    "This response is generated from a knowledge base of UAE real estate regulations and "
    "is for informational purposes only. It is not a substitute for advice from a RERA-licensed "
    "real estate broker or a qualified mortgage advisor, and figures should be verified before "
    "making a purchase decision."
)
DISCLAIMER_AR = (
    "تم إنشاء هذا الرد استناداً إلى قاعدة معرفة بأنظمة العقارات الإماراتية ولأغراض إعلامية فقط. "
    "وهو لا يغني عن استشارة وسيط عقاري مرخص من مؤسسة التنظيم العقاري أو مستشار تمويل عقاري مؤهل."
)


class ComplianceAgent:
    def check_grounding(self, citations: List[dict], min_hybrid_score: float = 0.05) -> bool:
        if not citations:
            return False
        return any(c.get("hybrid_score", 0) >= min_hybrid_score for c in citations)

    def append_disclaimer(self, answer: str, language: str) -> str:
        disclaimer = DISCLAIMER_AR if language == "ar" else DISCLAIMER_EN
        return f"{answer}\n\n---\n{disclaimer}"

    def low_confidence_notice(self, language: str) -> str:
        if language == "ar":
            return "لم يتم العثور على معلومات كافية للإجابة بثقة. يُرجى إعادة الصياغة أو استشارة وسيط مرخص."
        return "No sufficiently relevant information was found to answer confidently. Please rephrase or consult a licensed broker."

    def assess_lead_quality(
        self,
        budget_aed: Optional[float],
        area: Optional[str],
        wants_property_search: bool,
        turn_count: int,
    ) -> Optional[dict]:
        """
        Simple, transparent scoring — not a black box. A lead looks
        qualified once the conversation has a concrete budget AND a
        location preference AND has engaged for more than one turn.
        """
        if not (budget_aed and area and wants_property_search):
            return None
        if turn_count < 2:
            return None
        return {
            "qualified": True,
            "reason": f"Buyer has stated a concrete budget (AED {budget_aed:,.0f}) and area preference ({area}) across {turn_count} turns.",
            "suggested_action": "Offer to connect with a RERA-licensed broker for a shortlisted viewing.",
        }
