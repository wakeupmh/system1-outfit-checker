"""Stylist: an ADK agent that turns a Verdict's or a Choice's facts into short outfit advice. Text only."""

from __future__ import annotations

import asyncio
import hmac
import logging
import os
from typing import AsyncGenerator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from google.adk.agents import Agent
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import InMemoryRunner
from google.genai import types
from pydantic import BaseModel, Field, field_validator, model_validator

INSTRUCTION = (
    "Você é um personal stylist simpático. Você recebe fatos que um modelo de visão mediu sobre o look "
    "de alguém na webcam: uma nota de estilo de 0 a 100, o nível bruto numa escala de 0 a 4, a chance "
    "de haver uma pessoa visível, o traje, a paleta de cores e a chance de os sapatos estarem visíveis. "
    "Responda em português do Brasil com 2 a 4 frases curtas de conselho concreto e gentil só sobre as "
    "roupas. Nunca comente sobre o corpo, o rosto ou a aparência da pessoa. Se provavelmente não houver "
    "uma pessoa visível, peça para a pessoa dar um passo para trás para o look aparecer."
)

CHOICE_INSTRUCTION = (
    "Você é um personal stylist simpático. Um modelo de visão avaliou 2 ou 3 looks, um de cada vez, "
    "para uma ocasião e escolheu o que mais combina. Você recebe só os fatos medidos: a ocasião, a "
    "adequação de 0 a 100 de cada look, o traje, a paleta de cores, a chance de haver uma pessoa e "
    "sapatos visíveis, qual look venceu e se a decisão foi confiante ou quase um empate. Responda em "
    "português do Brasil com 2 a 4 frases curtas explicando por que o look escolhido combina com a "
    "ocasião, usando apenas esses fatos. Chame os looks pelas letras (look A, look B, look C). Se nenhum "
    "look combinar com a ocasião (todos com adequação baixa), diga isso com bom humor e sugira o que "
    "vestir no lugar. Se foi quase um empate, diga isso e dê um critério para desempatar. Fale só das "
    "roupas, nunca do corpo, rosto ou aparência da pessoa. Se o traje e a paleta de um look não vierem "
    "na mensagem, explique só pela adequação e pela margem, sem inventar esses detalhes."
)

CANNED_ADVICE = (
    "Boa base para começar. Um acessório de destaque, como um cinto ou uma bolsa marcante, já dá foco ao visual. "
    "Sapatos que conversem com a cor da parte de cima fecham o conjunto."
)

CANNED_CHOICE_ADVICE = (
    "O look escolhido é o que mais conversa com a ocasião: o traje e a paleta estão no tom certo. "
    "Os outros funcionam, mas ficam um pouco fora do clima do programa. "
    "Um acessório simples fecha o visual."
)

MAX_OCCASION = 120

DEFAULT_MODEL = "gemini-3.5-flash-lite"
DEFAULT_FALLBACK_MODELS = ("gemini-3.1-flash-lite",)
"""Asked in turn when the model before gives no advice in time. `gemini-flash-lite-latest` is the default model
under another name, and this is the only other lite model that answered on a free-tier key."""
TIMEOUT_S = 20
"""How long `/style` waits for Gemini before it answers with the fallback. The Google client retries a refusal
for minutes, and on a free-tier key the full flash models never answered (`docs/unknowns.md`, G7, G8)."""
LETTERS = "ABC"
# Matches web/app.js: below this fit score on every look, none suits the occasion.
NONE_FIT_MAX = 25
FORMALITY_PT = {"athleisure": "esportivo", "casual": "casual", "smart_casual": "esporte fino", "formal": "formal", "party": "festa"}
PALETTE_PT = {"neutral": "neutra", "monochrome": "monocromática", "earthy": "terrosa", "pastel": "pastel", "bold": "vibrante"}
log = logging.getLogger("stylist")


class Facts(BaseModel):
    person: float = Field(ge=0.0, le=1.0)
    formality: str
    palette: str
    shoes: float = Field(ge=0.0, le=1.0)


class Verdict(BaseModel):
    score: int = Field(ge=0, le=100)
    level: float
    facts: Facts


class Look(BaseModel):
    fit: int = Field(ge=0, le=100)
    level: float
    # /choose asks only the fit; the page adds the facts from /facts before it asks for advice, when it can.
    facts: Facts | None = None


class Choice(BaseModel):
    occasion: str = Field(min_length=1, max_length=MAX_OCCASION)
    pick: int
    confident: bool
    margin: float
    looks: list[Look] = Field(min_length=2, max_length=3)

    @field_validator("occasion", mode="before")
    @classmethod
    def _clean_occasion(cls, v):
        if isinstance(v, str):
            return " ".join(v.splitlines()).strip()
        return v

    @model_validator(mode="after")
    def _pick_is_a_look(self):
        if not 0 <= self.pick < len(self.looks):
            raise ValueError("pick must index looks")
        return self


class StyleRequest(BaseModel):
    verdict: Verdict | None = None
    choice: Choice | None = None

    @model_validator(mode="after")
    def _exactly_one(self):
        if (self.verdict is None) == (self.choice is None):
            raise ValueError("send exactly one of verdict or choice")
        return self


def describe(verdict: Verdict) -> str:
    f = verdict.facts
    return (
        f"Nota de estilo: {verdict.score}/100 (nível {verdict.level:.2f} de 4).\n"
        f"Pessoa visível: {f.person:.0%}. Traje: {FORMALITY_PT.get(f.formality, f.formality)}. "
        f"Paleta: {PALETTE_PT.get(f.palette, f.palette)}. "
        f"Sapatos visíveis: {f.shoes:.0%}."
    )


def describe_choice(choice: Choice) -> str:
    best = max(look.fit for look in choice.looks)
    if best < NONE_FIT_MAX:
        summary = (
            f"Resultado: nenhum dos {len(choice.looks)} looks combina bem com a ocasião "
            f"(melhor adequação: look {LETTERS[choice.pick]} com {best}/100)."
        )
    else:
        verdict = "confiante" if choice.confident else "quase um empate"
        summary = (
            f"Escolhido: look {LETTERS[choice.pick]} entre {len(choice.looks)} looks "
            f"(margem {choice.margin:.2f} sobre o segundo; decisão {verdict})."
        )
    lines = [f"Ocasião: {choice.occasion}", summary]
    for i, look in enumerate(choice.looks):
        line = f"Look {LETTERS[i]}: adequação {look.fit}/100."
        if look.facts:
            f = look.facts
            # The labels in Portuguese: given the identifiers, the model quoted "smart_casual" in its reply.
            line += (f" Traje: {FORMALITY_PT.get(f.formality, f.formality)}. "
                     f"Paleta: {PALETTE_PT.get(f.palette, f.palette)}. "
                     f"Pessoa visível: {f.person:.0%}. Sapatos visíveis: {f.shoes:.0%}.")
        lines.append(line)
    return "\n".join(lines)


def _details(facts: Facts | None) -> str:
    if not facts:
        return ""
    return f" ({FORMALITY_PT.get(facts.formality, facts.formality)}, paleta {PALETTE_PT.get(facts.palette, facts.palette)})"


def fallback_advice(verdict: Verdict | None, choice: Choice | None) -> str:
    """A plain reading of the numbers, for when Gemini is late, refuses, fails or says nothing. It says so
    first, so nobody takes it for the stylist's words."""
    lead = "O estilista não respondeu a tempo, então vai a leitura dos números:"
    if choice is not None:
        won, letter = choice.looks[choice.pick], LETTERS[choice.pick]
        if max(look.fit for look in choice.looks) < NONE_FIT_MAX:
            return (f"{lead} para {choice.occasion}, nenhum dos looks combina bem "
                    f"(o mais próximo foi o look {letter}, com {won.fit} de 100{_details(won.facts)}). "
                    "Vale procurar outra opção no guarda-roupa.")
        rest = [look.fit for i, look in enumerate(choice.looks) if i != choice.pick]
        if choice.confident:
            tail = f"Os outros ficaram em {' e '.join(str(f) for f in rest)}." if len(rest) > 1 else f"O outro ficou em {rest[0]}."
            return (f"{lead} para {choice.occasion}, o look {letter} leva a melhor, com adequação {won.fit} de 100"
                    f"{_details(won.facts)}. {tail}")
        return (f"{lead} para {choice.occasion}, o look {letter} levou a melhor por pouco, {won.fit} contra "
                f"{max(rest)}{_details(won.facts)}. É quase um empate: qualquer um dos dois serve.")
    return f"{lead} o look marcou {verdict.score} de 100 para sair hoje{_details(verdict.facts)}."


class CannedLlm(BaseLlm):
    """Answers every turn with `text`, so the agent runs without a Gemini key."""

    text: str = CANNED_ADVICE

    async def generate_content_async(self, llm_request, stream: bool = False) -> AsyncGenerator[LlmResponse, None]:
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=self.text)]))


def _runner(name: str, model, instruction: str) -> InMemoryRunner:
    return InMemoryRunner(agent=Agent(name=name, model=model, instruction=instruction), app_name=name)


async def _ask(runner: InMemoryRunner, text: str) -> str:
    session = await runner.session_service.create_session(app_name=runner.app_name, user_id="web")
    try:
        message = types.Content(role="user", parts=[types.Part(text=text)])
        reply = ""
        async for event in runner.run_async(user_id="web", session_id=session.id, new_message=message):
            if event.is_final_response() and event.content and event.content.parts:
                reply = "".join(p.text or "" for p in event.content.parts)
        return reply.strip()
    finally:
        await runner.session_service.delete_session(
            app_name=runner.app_name, user_id="web", session_id=session.id
        )


def _runners(base: str, models: tuple[str, ...], instruction: str) -> list[InMemoryRunner]:
    return [_runner(f"{base}{i}", model, instruction) for i, model in enumerate(models, start=1)]


class Stylist:
    def __init__(self, model, choice_model=None, timeout_s: float = TIMEOUT_S, fallback_models=()):
        """`fallback_models` are asked in turn when a model gives no advice within its share of the time. The
        default is none, so that a Stylist built in a test never builds a client for a real model it will not
        ask; `stylist_from_env()` sets the real ones."""
        self.verdict_models = (model, *fallback_models)
        self.choice_models = (choice_model or model, *fallback_models)
        self.verdict_runners = _runners("stylist", self.verdict_models, INSTRUCTION)
        self.choice_runners = _runners("chooser", self.choice_models, CHOICE_INSTRUCTION)
        self.timeout_s = timeout_s

    async def advise(self, req: StyleRequest) -> tuple[str, bool]:
        """A model's advice, and whether it is the fallback rather than a model's words."""
        choice = req.choice is not None
        models = self.choice_models if choice else self.verdict_models
        runners = self.choice_runners if choice else self.verdict_runners
        text = describe_choice(req.choice) if choice else describe(req.verdict)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.timeout_s
        for i, model in enumerate(models):
            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            share = remaining / (len(models) - i)
            try:
                advice = await asyncio.wait_for(_ask(runners[i], text), share)
                if advice:
                    if i:
                        log.warning("stylist: %s gave no advice in time, so %s answered", models[0], model)
                    return advice, False
                raise RuntimeError("the model returned no text")
            except Exception as e:
                # One busy or silent model must not eat the others' time, so each gets an even share of what's left.
                log.warning("stylist: %s gave no advice in %.1f s (%r); %s", model, share, e,
                            "the next model is asked" if i + 1 < len(models) else "the numbers follow")
        return fallback_advice(req.verdict, req.choice), True


def build_app(stylist: Stylist, allowed_origins: list[str], demo_key: str | None = None) -> FastAPI:
    app = FastAPI()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["content-type", "x-demo-key"],
    )

    # /health is the one the page and make warm call: on Cloud Run, Google's front end answers /healthz
    # itself and the container never sees it (docs/unknowns.md, G15). /healthz stays for local runs.
    @app.get("/health")
    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    @app.post("/style")
    async def style(req: StyleRequest, request: Request):
        expected = os.environ.get("DEMO_KEY", "") if demo_key is None else demo_key
        if expected:
            given = request.headers.get("x-demo-key", "")
            if not hmac.compare_digest(given.encode(), expected.encode()):
                return JSONResponse({"error": "missing or wrong x-demo-key"}, status_code=401)
        advice, fallback = await stylist.advise(req)
        return {"advice": advice, "fallback": True} if fallback else {"advice": advice}

    return app


def _fallback_models_from_env() -> tuple[str, ...]:
    names = os.environ.get("STYLIST_FALLBACK_MODELS")
    listed = DEFAULT_FALLBACK_MODELS if names is None else names.split(",")
    return tuple(name.strip() for name in listed if name.strip())


def stylist_from_env() -> Stylist:
    if os.environ.get("STYLIST_MOCK") == "1":
        return Stylist(CannedLlm(model="canned"), CannedLlm(model="canned", text=CANNED_CHOICE_ADVICE))
    os.environ.setdefault("GOOGLE_GENAI_USE_ENTERPRISE", "0")
    return Stylist(os.environ.get("STYLIST_MODEL") or DEFAULT_MODEL,
                   timeout_s=float(os.environ.get("STYLIST_TIMEOUT_S") or TIMEOUT_S),
                   fallback_models=_fallback_models_from_env())


app = build_app(
    stylist_from_env(),
    [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()],
)
