import json
from typing import Any

from corpus_callosum import CorpusCallosum, TextGenerationClient
from main import query_water_meter, scan_perimeter_camera


def query_lamla(
    prompt_text: str, *, llm_client: TextGenerationClient | None = None
) -> Any:
    """Route locally, optionally using a configured LlamafileClient as fallback."""
    bridge = CorpusCallosum(llm_client=llm_client)
    bridge.register_tool("water_meter", query_water_meter)
    bridge.register_tool("perimeter_camera", scan_perimeter_camera)
    return bridge.route_intent(prompt_text)

if __name__ == "__main__":
    print("Initializing Lamla Master Orchestrator...")
    test_prompt = "Check the vehicle status and report on the perimeter security cameras."
    print(f"\nPrompt: {test_prompt}\n")
    
    answer = query_lamla(test_prompt)
    print(f"Lamla Response:\n{json.dumps(answer, indent=2)}")
