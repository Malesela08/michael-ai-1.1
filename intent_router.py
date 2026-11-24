"""
Offline-first intent classification for Michael AI.

This module returns intent suggestions only; it never executes tools or actions.
"""

from typing import Any, Callable, Dict, List, Optional


class IntentRouter:
    def __init__(
        self,
        rule_routes: Optional[Dict[str, List[str]]] = None,
        llm_classifier: Optional[Callable[[str], Dict[str, Any]]] = None,
    ) -> None:
        self.rule_routes = (
            rule_routes
            if rule_routes is not None
            else {
                "perimeter_scan": ["camera", "perimeter", "zone", "scan"],
                "water_status": ["water", "meter", "leak", "flow"],
                "protection_order": [
                    "protection",
                    "order",
                    "restraining",
                    "panic",
                ],
            }
        )
        self.llm_classifier = llm_classifier

    def route(
        self, text: str, context: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        normalized = (text or "").strip().lower()
        result_context = context or {}

        if not normalized:
            return {
                "intent": "unknown",
                "source": "fallback",
                "confidence": 0.0,
                "context": result_context,
            }

        for intent, keywords in self.rule_routes.items():
            if any(keyword in normalized for keyword in keywords):
                return {
                    "intent": intent,
                    "source": "rule",
                    "confidence": 0.9,
                    "context": result_context,
                }

        if self.llm_classifier is not None:
            try:
                result = self.llm_classifier(text)
                if isinstance(result, dict) and result.get("intent"):
                    return {
                        "intent": str(result["intent"]),
                        "source": "llamafile",
                        "confidence": float(result.get("confidence", 0.7)),
                        "context": result_context,
                    }
            except Exception as error:
                return {
                    "intent": "general_query",
                    "source": "fallback",
                    "confidence": 0.2,
                    "error": str(error),
                    "context": result_context,
                }

        return {
            "intent": "general_query",
            "source": "fallback",
            "confidence": 0.3,
            "context": result_context,
        }


if __name__ == "__main__":
    router = IntentRouter()
    print(router.route("Check the north perimeter camera."))
    print(router.route("Check the water meter."))
    print(router.route("Explain the current status."))
