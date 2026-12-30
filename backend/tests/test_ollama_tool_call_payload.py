from app.models.llm.ollama import OllamaLLM
from app.models.llm.vllm import VllmLLM


def test_ollama_payload_replays_openai_tool_arguments_as_object():
    llm = OllamaLLM("http://localhost:11434", "qwen2.5:1.5b")
    payload = llm._build_payload(
        [
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "bash",
                            "arguments": '{"command": "echo hi"}',
                        },
                    }
                ],
            }
        ],
        stream=False,
    )
    arguments = payload["messages"][0]["tool_calls"][0]["function"]["arguments"]
    assert arguments == {"command": "echo hi"}


def test_vllm_payload_uses_bounded_default_output_budget():
    llm = VllmLLM("http://localhost:8001/v1", "qwen-test")

    payload = llm._build_payload([], stream=True)

    assert payload["max_tokens"] == llm.default_max_output_tokens


def test_explicit_vllm_output_budget_wins():
    llm = VllmLLM(
        "http://localhost:8001/v1",
        "qwen-test",
        max_output_tokens=4096,
    )

    payload = llm._build_payload([], stream=True)
    requested = llm._build_payload([], stream=True, max_tokens=2048)

    assert payload["max_tokens"] == 4096
    assert requested["max_tokens"] == 2048


def test_ollama_payload_uses_bounded_default_output_budget():
    llm = OllamaLLM("http://localhost:11434", "qwen-test")

    payload = llm._build_payload([], stream=True)

    assert payload["options"]["num_predict"] == llm.default_max_output_tokens


def test_ollama_payload_translates_openai_image_content_blocks():
    llm = OllamaLLM("http://localhost:11434", "qwen-vl")
    payload = llm._build_payload(
        [{
            "role": "user",
            "content": [
                {"type": "text", "text": "Inspect this preview"},
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/png;base64,AAAA"},
                },
            ],
        }],
        stream=False,
    )
    message = payload["messages"][0]

    assert message["content"] == "Inspect this preview"
    assert message["images"] == ["AAAA"]


def test_vllm_payload_keeps_multimodal_content_blocks():
    llm = VllmLLM("http://localhost:8001/v1", "qwen-vl")
    messages = [{
        "role": "user",
        "content": [{
            "type": "image_url",
            "image_url": {"url": "data:image/png;base64,AAAA"},
        }],
    }]

    payload = llm._build_payload(messages, stream=False)

    assert payload["messages"] == messages
