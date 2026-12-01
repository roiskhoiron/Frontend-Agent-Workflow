"""Composition root: the only place that knows every concrete adapter.

Swapping the model provider = one adapter + one entry in PROVIDERS + `model.provider` in config.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from agent.execution.application.loop import LoopDeps
from agent.execution.application.observability import Pricing
from agent.execution.application.ports import ModelPort, ModelRequest, ModelResponse, ToolPort
from agent.execution.application.use_cases import ExecutionService
from agent.execution.infrastructure.file_run_repository import FileRunRepository
from agent.governance.application.authorizer import Authorizer
from agent.integration.infrastructure.anthropic_model import AnthropicModelAdapter
from agent.integration.infrastructure.config import RuntimeConfig, load_config
from agent.integration.infrastructure.fakes import ScriptedModel, SystemClock
from agent.integration.infrastructure.local_platforms import LocalDocsPlatform, LocalTicketPlatform
from agent.integration.infrastructure.redaction import Redactor
from agent.integration.infrastructure.tools import ToolRegistry
from agent.shared.clock import Clock
from agent.workflow.application.ports import SpecCatalog
from agent.workflow.application.service import WorkflowService
from agent.workflow.infrastructure.file_epic_repository import FileEpicRepository
from agent.workflow.infrastructure.spec_catalog import FileSpecCatalog


class UnknownProvider(ValueError):
    pass


def _anthropic(config: RuntimeConfig, redact: Redactor) -> ModelPort:
    return AnthropicModelAdapter(config.model, allow_hosts=config.allow_hosts, redact=redact)


PROVIDERS: dict[str, Callable[[RuntimeConfig, Redactor], ModelPort]] = {"anthropic": _anthropic}


class LazyModel:
    """Creates the real adapter on first use, so commands that never call the model (status, approve,
    validate-config) work without an API key."""

    def __init__(self, factory: Callable[[], ModelPort]) -> None:
        self._factory = factory
        self._model: ModelPort | None = None

    def complete(self, request: ModelRequest) -> ModelResponse:
        if self._model is None:
            self._model = self._factory()
        return self._model.complete(request)


@dataclass
class App:
    config: RuntimeConfig
    catalog: SpecCatalog
    workflow: WorkflowService
    execution: ExecutionService
    tools: ToolRegistry
    runs: FileRunRepository
    tickets: LocalTicketPlatform
    pricing: Pricing


def build(
    config_path: Path,
    *,
    model: ModelPort | None = None,
    script: Path | None = None,
    workspace: Path | None = None,
    spec_root: Path | None = None,
    clock: Clock | None = None,
    catalog: SpecCatalog | None = None,
    limit_overrides: Mapping[str, int] | None = None,
    wrap_tools: Callable[[ToolPort], ToolPort] | None = None,
) -> App:
    config = load_config(config_path, workspace_override=workspace)
    if limit_overrides:
        lo = dict(limit_overrides)
        st, lim = config.settings, config.limits
        settings = replace(
            st,
            max_steps=lo.get("max_steps", st.max_steps),
            token_limit=lo.get("token_limit", st.token_limit),
            retry_limit=lo.get("retry_limit", st.retry_limit),
        )
        limits = replace(
            lim,
            context_char_limit=lo.get("context_char_limit", lim.context_char_limit),
            max_denials=lo.get("max_denials", lim.max_denials),
        )
        config = replace(config, settings=settings, limits=limits)
    redact = Redactor()
    if model is None and script is not None:
        model = ScriptedModel.from_file(script)
    if model is None:
        provider = config.model.provider
        if provider not in PROVIDERS:
            raise UnknownProvider(
                f"model.provider {provider!r} has no adapter (known: {', '.join(PROVIDERS)})"
            )
        model = LazyModel(lambda: PROVIDERS[provider](config, redact))
    tickets = LocalTicketPlatform(config.state_dir)
    docs = LocalDocsPlatform(config.state_dir)
    tools = ToolRegistry(
        workspace=config.workspace,
        state_dir=config.state_dir,
        tickets=tickets,
        docs=docs,
        read_only_commands=config.tools.read_only_commands,
        secret_globs=config.tools.secret_globs,
        max_output_chars=config.tools.max_output_chars,
        command_timeout=config.tools.command_timeout_seconds,
    )
    runs = FileRunRepository(config.state_dir, redact)
    clock = clock or SystemClock()
    port: ToolPort = wrap_tools(tools) if wrap_tools else tools
    deps = LoopDeps(model, port, Authorizer(config.settings.policies), runs, clock, config.limits)
    execution = ExecutionService(deps)
    spec_catalog = catalog or FileSpecCatalog(
        spec_root or config.path.resolve().parent.parent, config.flow_roles
    )
    workflow = WorkflowService(
        catalog=spec_catalog,
        settings=config.settings,
        epics=FileEpicRepository(config.state_dir),
        tickets=tickets,
        execution=execution,
        clock=clock,
    )
    pricing = Pricing(config.model.price_input_per_mtok, config.model.price_output_per_mtok)
    return App(config, spec_catalog, workflow, execution, tools, runs, tickets, pricing)
