import time

from app.agents.calculation_agent import CalculationAgent
from app.agents.compliance_agent import ComplianceAgent
from app.agents.property_search_agent import PropertySearchAgent
from app.agents.router_agent import RouterAgent, extract_area, extract_bedrooms, extract_budget
from app.agents.synthesis_agent import LLMClient, SynthesisAgent
from app.config import TOP_K
from app.retrieval.hybrid_retriever import HybridRetriever
from app.schemas import QueryRequest, QueryResponse


class Orchestrator:
    def __init__(self):
        self.retriever = HybridRetriever()
        self.router = RouterAgent()
        self.property_search = PropertySearchAgent()
        self.calculation_agent = CalculationAgent()
        self.synthesis_agent = SynthesisAgent(LLMClient())
        self.compliance_agent = ComplianceAgent()

    def handle_query(self, request: QueryRequest) -> QueryResponse:
        start = time.time()
        trace = []

        language, intent = self.router.route(request.query, request.language or "auto")
        trace.append({"agent": "RouterAgent", "action": "classify", "detail": f"language={language}, intent={intent}"})

        # opportunistically fill slots from free text if not explicitly provided
        budget = request.max_budget_aed or extract_budget(request.query)
        bedrooms = request.min_bedrooms if request.min_bedrooms is not None else extract_bedrooms(request.query)
        area = request.area or extract_area(request.query)

        properties = []
        if intent == "property_search" or area or budget:
            properties = self.property_search.search(
                max_budget_aed=budget,
                min_bedrooms=bedrooms,
                area=area,
                property_type=request.property_type,
                status=request.status,
                top_k=5,
            )
            trace.append({"agent": "PropertySearchAgent", "action": "filter", "detail": f"{len(properties)} matches (structured filter, not semantic search)"})

        citations = []
        if intent in ("legal_question", "mortgage_calculation", "golden_visa", "general") or not properties:
            citations = self.retriever.search(request.query, top_k=TOP_K, language_filter=language)
            trace.append({"agent": "RetrievalAgent", "action": "hybrid_search", "detail": f"{len(citations)} chunks (BM25+dense fusion)"})

        calculation = self.calculation_agent.compute(request)
        if calculation:
            trace.append({"agent": "CalculationAgent", "action": "compute", "detail": f"computed: {', '.join(calculation.keys())} (rule-based, not LLM-derived)"})

        grounded = self.compliance_agent.check_grounding(citations) or bool(properties) or bool(calculation)
        if not grounded:
            answer = self.compliance_agent.low_confidence_notice(language)
            trace.append({"agent": "ComplianceAgent", "action": "low_confidence_block", "detail": "insufficient grounding; declined to synthesize"})
        else:
            raw = self.synthesis_agent.synthesize(request.query, language, citations, calculation, properties)
            trace.append({"agent": "SynthesisAgent", "action": "generate", "detail": f"backend={self.synthesis_agent.llm_client.__class__.__name__}"})
            answer = self.compliance_agent.append_disclaimer(raw, language)
            trace.append({"agent": "ComplianceAgent", "action": "append_disclaimer", "detail": "attached regulated-advice disclaimer"})

        lead_signal = self.compliance_agent.assess_lead_quality(
            budget_aed=budget, area=area, wants_property_search=bool(properties), turn_count=request.turn_count or 1
        )
        if lead_signal:
            trace.append({"agent": "ComplianceAgent", "action": "lead_qualification", "detail": lead_signal["reason"]})

        return QueryResponse(
            query=request.query,
            detected_language=language,
            intent=intent,
            answer=answer,
            calculation=calculation,
            properties=properties,
            citations=citations,
            lead_signal=lead_signal,
            agent_trace=trace,
            latency_ms=round((time.time() - start) * 1000, 2),
        )
