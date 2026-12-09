"""The per-step tool list is enforced when a tool is called, not only when tools are offered to the model."""

from types import SimpleNamespace

from app.agent import agent, tools


class Facts:
    def __init__(self, state):
        self.state = state

    def facts(self, request_id):
        return {"state": self.state}


def call(state, name):
    tools.BUILDER["builder"] = Facts(state)
    return agent.refuse_other_tools(SimpleNamespace(name=name), {}, SimpleNamespace(state={"request_id": "r1"}))


def test_a_question_over_a_live_contract_card_is_refused():
    assert "not_done" in call("CONTRACT_REVIEW", "ask_user")


def test_the_cards_own_tools_run():
    assert call("CONTRACT_REVIEW", "approve_contract") is None
    assert call("MODEL_REVIEW", "request_model_change") is None
    assert call("DRAFT", "ask_user") is None


def test_an_action_from_another_step_is_refused():
    assert "not_done" in call("CONTRACT_REVIEW", "approve_model")
    assert "not_done" in call("PR_OPEN", "decline")


def after(state, words, reply, events=()):
    from google.adk.models.llm_response import LlmResponse
    from google.genai import types
    tools.BUILDER["builder"] = Facts(state)
    context = SimpleNamespace(user_content=types.Content(role="user", parts=[types.Part(text=words)]),
                              state={"request_id": "r1"}, session=SimpleNamespace(events=list(events)))
    return agent.tap_must_act(context, LlmResponse(content=types.Content(role="model", parts=[types.Part(text=reply)])))


def test_a_tap_answered_in_words_still_calls_its_tool():
    assert after("MODEL_REVIEW", "Decline", "Please click Decline").content.parts[0].function_call.name == "decline"


def test_ordinary_words_and_taps_from_another_step_are_left_alone():
    assert after("MODEL_REVIEW", "what does this mean?", "It means...") is None
    assert after("DRAFT", "Approve model", "There's nothing to approve yet.") is None
