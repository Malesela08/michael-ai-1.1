from intent_router import IntentRouter


def test_rule_routes_return_intent_suggestions_without_actions():
    router = IntentRouter()

    result = router.route("Check the north perimeter camera.")

    assert result == {
        "intent": "perimeter_scan",
        "source": "rule",
        "confidence": 0.9,
        "context": {},
    }
    assert "action" not in result
    assert "status" not in result


def test_rule_route_preserves_supplied_context():
    context = {"zone": "North"}

    result = IntentRouter().route("Check the perimeter.", context)

    assert result["intent"] == "perimeter_scan"
    assert result["context"] is context


def test_empty_input_returns_unknown_without_calling_classifier():
    def unexpected_classifier(_text):
        raise AssertionError("Classifier should not run for empty input")

    result = IntentRouter(llm_classifier=unexpected_classifier).route("  ")

    assert result == {
        "intent": "unknown",
        "source": "fallback",
        "confidence": 0.0,
        "context": {},
    }


def test_optional_classifier_is_used_only_for_unmatched_queries():
    prompts = []

    def classifier(text):
        prompts.append(text)
        return {"intent": "general_query", "confidence": 0.75}

    router = IntentRouter(llm_classifier=classifier)

    rule_result = router.route("Check the water meter.")
    llm_result = router.route("Explain the readings.")

    assert rule_result["source"] == "rule"
    assert llm_result == {
        "intent": "general_query",
        "source": "llamafile",
        "confidence": 0.75,
        "context": {},
    }
    assert prompts == ["Explain the readings."]


def test_classifier_failure_returns_fallback_without_action():
    def classifier(_text):
        raise RuntimeError("local model unavailable")

    result = IntentRouter(llm_classifier=classifier).route("Explain the readings.")

    assert result == {
        "intent": "general_query",
        "source": "fallback",
        "confidence": 0.2,
        "error": "local model unavailable",
        "context": {},
    }
    assert "action" not in result
