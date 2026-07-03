from typing import List, Optional

SYSTEM_PROMPT_EN = (
    "You are a UAE real estate buyer assistant. Answer using the provided CONTEXT "
    "(regulatory text) and CALCULATION (if present) and PROPERTIES (if present). "
    "Cite sources for regulatory claims. Never state a specific loan amount, visa "
    "eligibility, or transaction cost yourself — refer to the CALCULATION block, "
    "which is computed deterministically, not by you."
)
SYSTEM_PROMPT_AR = (
    "أنت مساعد لمشتري العقارات في الإمارات. أجب باستخدام السياق التنظيمي المرفق والحسابات "
    "والعقارات إن وجدت. اذكر المصادر للادعاءات التنظيمية. لا تذكر مبلغ قرض أو أهلية تأشيرة "
    "أو تكلفة معاملة من عندك أبداً — استند فقط إلى نتيجة الحساب المرفقة."
)


class LLMClient:
    """Minimal mock backend, same pattern as the tax project — swap in a real
    API call (anthropic/openai) by replacing .generate()."""

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        context = ""
        if "CONTEXT:" in user_prompt:
            context = user_prompt.split("CONTEXT:", 1)[1].split("QUESTION:")[0].strip()
        lines = [l for l in context.splitlines() if l.strip()][:8]
        body = "\n".join(lines) if lines else "No matching information was found in the knowledge base."
        return f"[mock LLM — configure a real backend for fluent generation]\n\n{body}"


class SynthesisAgent:
    def __init__(self, llm_client: Optional[LLMClient] = None):
        self.llm_client = llm_client or LLMClient()

    def synthesize(self, query: str, language: str, citations: List[dict], calculation: Optional[dict], properties: Optional[List[dict]]) -> str:
        context_block = "\n\n".join(f"[{c['id']}] {c['title']} ({c['source']})\n{c['text']}" for c in citations)
        calc_block = f"\n\nCALCULATION:\n{calculation}" if calculation else ""
        prop_block = ""
        if properties:
            prop_lines = "\n".join(
                f"- {p['title']} — AED {p['price_aed']:,.0f}, {p['bedrooms']}BR, {p['size_sqft']} sqft, {p['area']}, est. yield {p['yield_est_pct']}%"
                for p in properties
            )
            prop_block = f"\n\nPROPERTIES:\n{prop_lines}"

        system_prompt = SYSTEM_PROMPT_AR if language == "ar" else SYSTEM_PROMPT_EN
        user_prompt = f"CONTEXT:\n{context_block}{calc_block}{prop_block}\n\nQUESTION:\n{query}"
        return self.llm_client.generate(system_prompt, user_prompt)
