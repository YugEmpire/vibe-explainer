"""Who answers the AI step. Tried in order: Anthropic API, Claude Code CLI, none.

- "anthropic": the official SDK (pip install "vibe-explainer[api]") with
  ANTHROPIC_API_KEY or an `ant auth login` profile.
- "claude-cli": runs `claude -p` with the person's existing Claude Code login,
  so a Claude Code user needs no API key.
- "none": no AI; the report still has the code facts and plain-English templates.

Override with VIBEX_PROVIDER=anthropic|claude-cli|none, VIBEX_MODEL, VIBEX_EFFORT.
"""

from __future__ import annotations

import json
import re
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass

from .errors import ProviderError
from .prompt import OUTPUT_SCHEMA, SYSTEM_PROMPT

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "medium"
NESTED_ENV = "VIBEX_NESTED"  # set on the child `claude -p` so our own hooks stay quiet


@dataclass
class AiResult:
    data: dict
    provider: str
    model: str


class Provider:
    name = "none"

    def available(self) -> bool:
        return False

    def complete(self, user_message: str) -> AiResult:  # pragma: no cover - interface
        raise NotImplementedError


class AnthropicProvider(Provider):
    name = "anthropic"

    def __init__(self, model: str | None = None, effort: str | None = None, client=None):
        self.model = model or os.environ.get("VIBEX_MODEL") or DEFAULT_MODEL
        self.effort = effort or os.environ.get("VIBEX_EFFORT") or DEFAULT_EFFORT
        self._client = client

    def available(self) -> bool:
        if self._client is not None:
            return True
        try:
            import anthropic  # noqa: F401
        except ImportError:
            return False
        return bool(
            os.environ.get("ANTHROPIC_API_KEY")
            or os.environ.get("ANTHROPIC_AUTH_TOKEN")
            or os.environ.get("ANTHROPIC_PROFILE")
            or os.path.isdir(os.path.expanduser("~/.config/anthropic"))
        )

    def _client_or_new(self):
        if self._client is None:
            import anthropic
            self._client = anthropic.Anthropic(max_retries=2)
        return self._client

    def complete(self, user_message: str) -> AiResult:
        import anthropic

        client = self._client_or_new()
        kwargs = dict(
            model=self.model,
            max_tokens=64000,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_message}],
            output_config={
                "effort": self.effort,
                "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA},
            },
        )
        try:
            # Server-side fallback: if this model declines, the API retries on a
            # suitable fallback model inside the same call.
            with client.beta.messages.stream(
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs
            ) as stream:
                message = stream.get_final_message()
        except anthropic.BadRequestError as exc:
            if "fallback" not in str(exc).lower():
                raise ProviderError(f"The AI service rejected the request: {exc.message}") from exc
            with client.messages.stream(**kwargs) as stream:  # retry once without fallbacks
                message = stream.get_final_message()
        except anthropic.AuthenticationError as exc:
            raise ProviderError(
                "The Anthropic API key or sign-in isn't valid. Run `ant auth login` or set "
                "ANTHROPIC_API_KEY, or set VIBEX_PROVIDER=claude-cli to use your Claude Code login."
            ) from exc
        except anthropic.RateLimitError as exc:
            raise ProviderError("The AI service is busy (rate limit). Try again in a minute.") from exc
        except anthropic.APIStatusError as exc:
            raise ProviderError(f"The AI service returned an error ({exc.status_code}).") from exc
        except anthropic.APIConnectionError as exc:
            raise ProviderError("Couldn't reach the AI service. Check your internet connection.") from exc

        if message.stop_reason == "refusal":
            raise ProviderError("The AI declined to explain this change.")
        if message.stop_reason == "max_tokens":
            raise ProviderError("This change is too big to explain in one go. Try a smaller change.")
        text = next((b.text for b in message.content if getattr(b, "type", "") == "text"), "")
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise ProviderError("The AI's answer wasn't valid JSON.") from exc
        return AiResult(data=data, provider=self.name, model=getattr(message, "model", self.model))


class ClaudeCliProvider(Provider):
    name = "claude-cli"

    def __init__(self, model: str | None = None, timeout: int = 900, runner=None):
        self.model = model or os.environ.get("VIBEX_MODEL") or ""
        self.timeout = timeout
        self._runner = runner or subprocess.run

    def available(self) -> bool:
        if self._runner is not subprocess.run:
            return True
        return shutil.which("claude") is not None and self.signed_in() is not False

    def signed_in(self) -> bool | None:
        """True or False from `claude auth status`; None when it can't tell (older Claude Code)."""
        if hasattr(self, "_signed_in"):
            return self._signed_in
        state = None
        exe = shutil.which("claude")
        if exe or self._runner is not subprocess.run:
            try:
                proc = self._runner(
                    [exe or "claude", "auth", "status"], capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=20, cwd=tempfile.gettempdir(),
                )
                data = json.loads(proc.stdout or "")
                if isinstance(data, dict) and isinstance(data.get("loggedIn"), bool):
                    state = data["loggedIn"]
            except (OSError, ValueError, subprocess.TimeoutExpired):
                state = None
        self._signed_in = state
        return state

    def complete(self, user_message: str) -> AiResult:
        cmd = [
            shutil.which("claude") or "claude", "-p",
            "--output-format", "json",
            "--json-schema", json.dumps(OUTPUT_SCHEMA),
            "--system-prompt", SYSTEM_PROMPT,
            "--tools", "",
            "--no-session-persistence",
        ]
        if self.model:
            cmd += ["--model", self.model]
        env = dict(os.environ)
        env[NESTED_ENV] = "1"
        try:
            proc = self._runner(
                cmd, input=user_message, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=self.timeout, env=env,
                cwd=tempfile.gettempdir(),  # don't load the project's CLAUDE.md or hooks
            )
        except subprocess.TimeoutExpired as exc:
            raise ProviderError("Claude Code took too long to answer.") from exc
        except OSError as exc:
            raise ProviderError(f"Couldn't start Claude Code: {exc}") from exc
        if proc.returncode != 0:
            text = (proc.stderr or proc.stdout or "")
            if re.search(r"log ?in|logged out|not signed in|authenticat|/login", text, re.I):
                raise ProviderError("Claude Code isn't signed in. Run `claude auth login`, then try again.")
            detail = text.strip().splitlines()[-1:] or [""]
            raise ProviderError(f"Claude Code couldn't answer: {detail[0][:300]}")
        try:
            envelope = json.loads(proc.stdout)
        except ValueError as exc:
            raise ProviderError("Claude Code's answer wasn't valid JSON.") from exc
        if envelope.get("is_error"):
            raise ProviderError(f"Claude Code reported an error: {str(envelope.get('result'))[:300]}")
        data = envelope.get("structured_output")
        if not isinstance(data, dict):
            try:
                data = json.loads(envelope.get("result") or "")
            except ValueError as exc:
                raise ProviderError("Claude Code didn't return the explanation in the expected shape.") from exc
        model = self.model or next(iter((envelope.get("modelUsage") or {}).keys()), "claude-code-default")
        return AiResult(data=data, provider=self.name, model=model)


class NoProvider(Provider):
    name = "none"

    def available(self) -> bool:
        return True


def choose_provider() -> Provider:
    wanted = (os.environ.get("VIBEX_PROVIDER") or "auto").strip().lower()
    options = {"anthropic": AnthropicProvider, "claude-cli": ClaudeCliProvider, "none": NoProvider}
    if wanted in options:
        return options[wanted]()
    if wanted != "auto":
        raise ProviderError(
            f"VIBEX_PROVIDER is set to '{wanted}'. Use one of: auto, anthropic, claude-cli, none."
        )
    for cls in (AnthropicProvider, ClaudeCliProvider):
        p = cls()
        if p.available():
            return p
    return NoProvider()
