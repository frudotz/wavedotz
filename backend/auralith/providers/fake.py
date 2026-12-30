"""Testler ve çevrimdışı deneme için senaryolu sağlayıcı."""
from __future__ import annotations

import json
from collections.abc import Callable

from .base import Completion, ProviderCancelled


class FakeProvider:
    label = "Deneme modeli"

    def __init__(self, *answers: str | dict | Exception | Callable, id: str = "fake"):
        self.id, self.answers, self.prompts = id, list(answers), []

    def status(self) -> dict:
        return {"id": self.id, "label": self.label, "installed": True, "signed_in": True}

    def complete(self, prompt, model, timeout, cancel) -> Completion:
        self.prompts.append(prompt)
        if cancel.is_set():
            raise ProviderCancelled("Durduruldu.")
        a = self.answers.pop(0) if self.answers else {"summary": "Yapılacak bir şey yok."}
        if callable(a):
            a = a()
        if isinstance(a, Exception):
            raise a
        return Completion(a if isinstance(a, str) else json.dumps(a), 100, 50)
