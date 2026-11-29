import asyncio

import pytest
from fastapi.testclient import TestClient
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from pydantic import Field

import stylist.app as stylist_app
from stylist.app import CANNED_ADVICE, CANNED_CHOICE_ADVICE, CannedLlm, Stylist, build_app, stylist_from_env

VERDICT = {"score": 72, "level": 2.44, "probs": [0.01, 0.08, 0.4, 0.38, 0.13],
           "facts": {"person": 0.97, "formality": "smart_casual", "palette": "neutral", "shoes": 0.91},
           "ms": 143.2, "model": "m"}
ORIGIN = "http://localhost:9000"


def client(model=None):
    return TestClient(build_app(Stylist(model or CannedLlm(model="canned")), [ORIGIN]))


def test_healthz():
    assert client().get("/healthz").status_code == 200


# The path the page and make warm call. Google's front end answers /healthz itself on Cloud Run.
def test_health():
    assert client().get("/health").status_code == 200


def test_style_returns_the_agents_advice_with_cors_for_allowed_origins():
    r = client().post("/style", json={"verdict": VERDICT}, headers={"origin": ORIGIN})
    assert r.status_code == 200
    assert r.json() == {"advice": CANNED_ADVICE}
    assert r.headers["access-control-allow-origin"] == ORIGIN


def test_other_origins_get_no_cors_header():
    r = client().post("/style", json={"verdict": VERDICT}, headers={"origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers


def test_style_rejects_a_missing_verdict():
    assert client().post("/style", json={}).status_code == 422


class RecordingLlm(CannedLlm):
    seen: list = Field(default_factory=list)

    async def generate_content_async(self, llm_request, stream=False):
        self.seen.extend(llm_request.contents)
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text="ok")]))


def test_the_agent_sees_only_the_verdict_facts_as_text():
    llm = RecordingLlm(model="rec")
    verdict = {**VERDICT, "image": "data:image/jpeg;base64,AAAA"}
    assert client(llm).post("/style", json={"verdict": verdict}).json() == {"advice": "ok"}
    parts = [p for c in llm.seen for p in c.parts]
    assert parts and all(p.text and not p.inline_data for p in parts)
    text = " ".join(p.text for p in parts)
    for fact in ("72/100", "2.44", "97%", "esporte fino", "neutra", "91%"):
        assert fact in text
    assert "smart_casual" not in text and "base64" not in text and "143.2" not in text


# What /choose returns: fits only. The page adds each look's facts from /facts before it asks for advice.
CHOICE = {"occasion": "jantar romântico", "pick": 1, "confident": True, "margin": 0.88,
          "looks": [{"fit": 18, "level": 1.09, "probs": [0.3, 0.4, 0.2, 0.08, 0.02]},
                    {"fit": 73, "level": 1.97, "probs": [0.05, 0.2, 0.4, 0.3, 0.05]}],
          "ms": 2512.4, "model": "m"}
FACTS = [{"person": 0.95, "formality": "athleisure", "palette": "neutral", "shoes": 0.13},
         {"person": 0.79, "formality": "casual", "palette": "pastel", "shoes": 0.12}]


def with_facts(choice=CHOICE):
    return {**choice, "looks": [dict(look, facts=facts) for look, facts in zip(choice["looks"], FACTS)]}


def test_mock_mode_answers_a_choice_in_portuguese_and_a_verdict_as_before(monkeypatch):
    monkeypatch.setenv("STYLIST_MOCK", "1")
    mock = TestClient(build_app(stylist_from_env(), [ORIGIN]))
    choice = mock.post("/style", json={"choice": CHOICE})
    verdict = mock.post("/style", json={"verdict": VERDICT})
    assert choice.status_code == verdict.status_code == 200
    advice = choice.json()["advice"]
    assert advice == CANNED_CHOICE_ADVICE
    assert 2 <= advice.count(".") <= 4 and "look" in advice and " é " in advice
    assert verdict.json() == {"advice": CANNED_ADVICE}


def test_the_agent_sees_only_the_choice_facts_as_text():
    llm = RecordingLlm(model="rec")
    llm.seen = []
    choice = {**with_facts(), "images": ["data:image/jpeg;base64,AAAA"]}
    assert client(llm).post("/style", json={"choice": choice}).json() == {"advice": "ok"}
    parts = [p for c in llm.seen for p in c.parts]
    assert parts and all(p.text and not p.inline_data for p in parts)
    text = " ".join(p.text for p in parts)
    for fact in ("jantar romântico", "look B entre 2 looks", "Look A:", "Look B:", "0.88", "18/100", "73/100", "95%", "12%"):
        assert fact in text
    # The labels go in in Portuguese: given "smart_casual", the model quoted it back on screen.
    assert "Traje: esportivo. Paleta: neutra." in text and "Traje: casual. Paleta: pastel." in text
    assert "athleisure" not in text and "smart_casual" not in text
    assert "look 2" not in text and "Look 2" not in text
    assert "base64" not in text and "2512" not in text


def test_a_choice_without_facts_is_explained_from_the_fits_and_the_margin_alone():
    # /facts can fail on stage; the pick is already on screen and still deserves an explanation.
    llm = RecordingLlm(model="rec")
    llm.seen = []
    assert client(llm).post("/style", json={"choice": CHOICE}).json() == {"advice": "ok"}
    text = " ".join(p.text for c in llm.seen for p in c.parts)
    for fact in ("jantar romântico", "look B entre 2 looks", "Look A:", "Look B:", "0.88", "18/100", "73/100"):
        assert fact in text
    assert "Traje" not in text and "Paleta" not in text and "Pessoa visível" not in text


@pytest.mark.parametrize(
    "body",
    [
        {"verdict": VERDICT, "choice": CHOICE},
        {"choice": {**CHOICE, "pick": 2}},
        {"choice": {**CHOICE, "pick": -1}},
        {"choice": {**CHOICE, "looks": CHOICE["looks"][:1], "pick": 0}},
        {"choice": {**CHOICE, "occasion": ""}},
    ],
)
def test_style_rejects_malformed_choices(body):
    assert client().post("/style", json=body).status_code == 422


# When Gemini is late, refuses or says nothing, the show goes on with a plain reading of the numbers.
FALLBACK = "O estilista não respondeu a tempo, então vai a leitura dos números:"


async def _never(self, llm_request, stream=False):
    await asyncio.sleep(30)
    yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text="too late")]))  # pragma: no cover


class SlowLlm(CannedLlm):
    generate_content_async = _never


class RefusingLlm(CannedLlm):
    async def generate_content_async(self, llm_request, stream=False):
        raise RuntimeError("429 RESOURCE_EXHAUSTED: You exceeded your current quota")
        yield  # pragma: no cover


class SilentLlm(CannedLlm):
    text: str = "   "


def quick(model):
    """A stylist that gives up on Gemini after 50 ms."""
    return TestClient(build_app(Stylist(model, timeout_s=0.05), [ORIGIN]))


def env_stylist(monkeypatch, fallback_models=None):
    """What stylist_from_env() would build, without building a client for a real model."""
    seen = []
    monkeypatch.setattr(stylist_app, "Stylist",
                        lambda model, timeout_s, fallback_models: seen.append((model, timeout_s, fallback_models)))
    for name in ("STYLIST_MOCK", "STYLIST_MODEL", "STYLIST_FALLBACK_MODELS"):
        monkeypatch.delenv(name, raising=False)
    if fallback_models is not None:
        monkeypatch.setenv("STYLIST_FALLBACK_MODELS", fallback_models)
    stylist_from_env()
    return seen


def test_the_default_model_is_the_one_that_answers_on_a_free_tier_key(monkeypatch):
    # gemini-flash-latest never answered there, and the Google client retries a refusal for minutes.
    assert env_stylist(monkeypatch) == [("gemini-3.5-flash-lite", 20, ("gemini-3.1-flash-lite",))]


def test_the_fallback_model_is_a_different_model_and_can_be_set_or_removed(monkeypatch):
    # gemini-flash-lite-latest is the default model under another name, so it would be no fallback.
    assert stylist_app.DEFAULT_FALLBACK_MODELS[0] != stylist_app.DEFAULT_MODEL
    assert env_stylist(monkeypatch, " a , ,b ")[0][2] == ("a", "b")
    assert env_stylist(monkeypatch, "")[0][2] == ()


def second_opinion():
    return CannedLlm(model="second", text="segunda opinião")


def chain(first, fallback_models=None):
    """A stylist whose first model is `first`, which never answers in time, and a 0.2 s limit in all."""
    return TestClient(build_app(Stylist(first, timeout_s=0.2, fallback_models=fallback_models or (second_opinion(),)),
                                [ORIGIN]))


@pytest.mark.parametrize("body", [{"choice": CHOICE}, {"verdict": VERDICT}])
def test_a_busy_model_hands_over_to_the_next_one(body):
    r = chain(SlowLlm(model="slow")).post("/style", json=body)
    assert r.json() == {"advice": "segunda opinião"}, "a model answered, so there is no fallback key"
    assert r.elapsed.total_seconds() < 1.5


def test_a_refusing_model_hands_over_too():
    assert chain(RefusingLlm(model="refusing")).post("/style", json={"choice": CHOICE}).json() == {"advice": "segunda opinião"}


def test_each_model_gets_its_share_of_the_time_so_a_silent_one_cannot_eat_the_rest():
    r = chain(SlowLlm(model="slow"), (SlowLlm(model="also slow"),)).post("/style", json={"choice": CHOICE})
    assert r.json()["fallback"] is True
    assert r.elapsed.total_seconds() < 1.5


def test_a_model_that_answers_gives_no_fallback_key():
    assert client().post("/style", json={"choice": CHOICE}).json() == {"advice": CANNED_ADVICE}


@pytest.mark.parametrize("model", [SlowLlm(model="slow"), RefusingLlm(model="refusing"), SilentLlm(model="silent")])
def test_a_late_refusing_or_silent_model_gives_the_numbers_at_once(model):
    r = quick(model).post("/style", json={"choice": with_facts()})
    assert r.status_code == 200
    assert r.json() == {"fallback": True, "advice": FALLBACK + (
        " para jantar romântico, o look B leva a melhor, com adequação 73 de 100 (casual, paleta pastel). O outro ficou em 18.")}
    assert r.elapsed.total_seconds() < 2


def test_the_fallback_reads_a_verdict_too():
    r = quick(RefusingLlm(model="refusing")).post("/style", json={"verdict": VERDICT})
    assert r.json() == {"fallback": True, "advice": FALLBACK + " o look marcou 72 de 100 para sair hoje (esporte fino, paleta neutra)."}


def test_the_fallback_omits_what_was_never_measured():
    r = quick(SilentLlm(model="silent")).post("/style", json={"choice": CHOICE})
    assert r.json()["advice"] == FALLBACK + " para jantar romântico, o look B leva a melhor, com adequação 73 de 100. O outro ficou em 18."


def three_looks(confident):
    return {"occasion": "corrida no parque", "pick": 1, "confident": confident, "margin": 0.03,
            "looks": [{"fit": 46, "level": 1.54}, {"fit": 47, "level": 1.57, "facts": {"person": 0.9, "formality": "athleisure", "palette": "bold", "shoes": 0.8}},
                      {"fit": 3, "level": 0.83}]}


def test_the_fallback_says_when_the_pick_only_just_won():
    r = quick(SilentLlm(model="silent")).post("/style", json={"choice": three_looks(confident=False)})
    assert r.json()["advice"] == FALLBACK + (
        " para corrida no parque, o look B levou a melhor por pouco, 47 contra 46 (esportivo, paleta vibrante)."
        " É quase um empate: qualquer um dos dois serve.")


def test_the_fallback_names_both_looser_looks():
    r = quick(SilentLlm(model="silent")).post("/style", json={"choice": three_looks(confident=True)})
    assert r.json()["advice"] == FALLBACK + (
        " para corrida no parque, o look B leva a melhor, com adequação 47 de 100 (esportivo, paleta vibrante)."
        " Os outros ficaram em 46 e 3.")


def test_when_no_look_fits_the_stylist_and_fallback_say_so():
    poor = {"occasion": "corrida no parque", "pick": 0, "confident": False, "margin": 0.30,
            "looks": [{"fit": 12, "level": 0.90, "facts": {"person": 0.9, "formality": "casual", "palette": "neutral", "shoes": 0.9}},
                      {"fit": 0, "level": 0.60, "facts": {"person": 0.9, "formality": "casual", "palette": "pastel", "shoes": 0.8}}]}
    llm = RecordingLlm(model="rec")
    assert client(llm).post("/style", json={"choice": poor}).json() == {"advice": "ok"}
    text = " ".join(p.text for c in llm.seen for p in c.parts)
    assert "nenhum dos 2 looks combina bem" in text and "look A com 12/100" in text and "Escolhido:" not in text
    r = quick(SilentLlm(model="silent")).post("/style", json={"choice": poor})
    assert r.json()["advice"] == FALLBACK + (
        " para corrida no parque, nenhum dos looks combina bem (o mais próximo foi o look A, com 12 de 100 (casual, paleta neutra))."
        " Vale procurar outra opção no guarda-roupa.")


def test_session_is_deleted_after_ask_success_and_timeout():
    stylist = Stylist(CannedLlm(model="canned"))
    c = TestClient(build_app(stylist, [ORIGIN]))
    assert c.post("/style", json={"verdict": VERDICT}).status_code == 200
    runner = stylist.verdict_runners[0]
    assert asyncio.run(runner.session_service.list_sessions(app_name=runner.app_name, user_id="web")).sessions == []

    slow_stylist = Stylist(SlowLlm(model="slow"), timeout_s=0.05)
    assert TestClient(build_app(slow_stylist, [ORIGIN])).post("/style", json={"verdict": VERDICT}).json()["fallback"] is True
    slow_runner = slow_stylist.verdict_runners[0]
    assert asyncio.run(slow_runner.session_service.list_sessions(app_name=slow_runner.app_name, user_id="web")).sessions == []


def test_fast_primary_failure_passes_remaining_budget_to_fallback():
    class DelayedSecond(CannedLlm):
        async def generate_content_async(self, llm_request, stream=False):
            await asyncio.sleep(0.18)
            yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text="fallback ok")]))

    # Total budget 0.30s: fixed split would give DelayedSecond 0.15s and fail; remaining-budget gives ~0.30s.
    stylist = Stylist(RefusingLlm(model="refusing"), timeout_s=0.30, fallback_models=(DelayedSecond(model="delayed"),))
    r = TestClient(build_app(stylist, [ORIGIN])).post("/style", json={"verdict": VERDICT})
    assert r.json() == {"advice": "fallback ok"}


@pytest.mark.parametrize(
    "body",
    [
        {"choice": {**CHOICE, "occasion": "  \n\t  "}},
        {"verdict": {**VERDICT, "score": 101}},
        {"verdict": {**VERDICT, "score": -1}},
        {"verdict": {**VERDICT, "facts": {**VERDICT["facts"], "person": 1.1}}},
        {"verdict": {**VERDICT, "facts": {**VERDICT["facts"], "shoes": -0.1}}},
        {"choice": {**CHOICE, "looks": [{**CHOICE["looks"][0], "fit": 101}, CHOICE["looks"][1]]}},
    ],
)
def test_style_rejects_out_of_bounds_or_whitespace_inputs(body):
    assert client().post("/style", json=body).status_code == 422


def test_occasion_newlines_are_normalized_before_prompt():
    llm = RecordingLlm(model="rec")
    choice = {**CHOICE, "occasion": "  jantar\nromântico  "}
    assert client(llm).post("/style", json={"choice": choice}).status_code == 200
    text = " ".join(p.text for c in llm.seen for p in c.parts)
    assert "Ocasião: jantar romântico\n" in text


def test_style_optional_demo_key(monkeypatch):
    monkeypatch.delenv("DEMO_KEY", raising=False)
    assert client().post("/style", json={"verdict": VERDICT}).status_code == 200

    monkeypatch.setenv("DEMO_KEY", "secret")
    assert client().post("/style", json={"verdict": VERDICT}).status_code == 401
    assert client().post("/style", json={"verdict": VERDICT}, headers={"x-demo-key": "wrong"}).status_code == 401
    assert client().post("/style", json={"verdict": VERDICT}, headers={"x-demo-key": "secret"}).status_code == 200
