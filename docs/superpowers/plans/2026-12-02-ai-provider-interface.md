# Interface de provedor de IA (Claude Code como implementação) — Plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Toda sessão de IA das activities passa por uma interface `AIProvider`; o Claude Code vira a primeira (e única) implementação, sem mudança de comportamento.

**Architecture:** Novo pacote `software_factory/providers/`. `base.py` define o perfil de acesso da sessão (`Access`: só leitura + ferramentas extras, ou escrita) e o `Protocol` `AIProvider`. `claude_code.py` (`ClaudeCodeProvider`) monta o comando `claude -p`, instala as skills, faz o parse do `result`, cria o medidor de tokens e o vigia de uso e encerra o processo da sessão. `claude_stream.py` recebe, sem mudanças, o parse do stream-json que hoje está em `token_usage.py` (`TokenMeter`) e `usage.py` (`UsageWatcher`). `SandboxActivities` recebe o provedor (default: Claude) e troca `_run_claude(sandbox, cmd, ...)` por `_run_session(sandbox, prompt_path, access, ...)`.

**Tech Stack:** Python 3.12, temporalio, e2b (`AsyncSandbox`), unittest.

**Spec:** Issue PER-37 (https://linear.app/joao-vitor-zanardo/issue/PER-37), parte do épico PER-21 (R1).

## Global Constraints

- **Refactor sem mudança de comportamento:** nenhum prompt, flag, timeout ou mensagem de erro muda. As strings de comando ficam byte a byte iguais (Task 1 as fixa).
- A suíte atual fica verde **sem alterar asserts de comportamento**; só mudam imports, chamadas de funções movidas e o alvo de `mock.patch`.
- `activities.py` e `review_activities.py` não contêm mais a string `claude -p`.
- A seleção do provedor é fixa (Claude). Nada de env var nova nem config (vem na PER-40).
- A interface prevê o que a PER-19 e a PER-20 vão usar: `stop_session(sandbox)` (encerra o processo da sessão no sandbox) e `parse_result`/`parse_session_result` como **o** ponto onde o provedor transforma o stream num erro (a PER-20 vai levantar `ProviderUsageLimit` ali; esta issue **não** cria essa exceção).
- Testes: `.venv/bin/python -m unittest discover -s tests` (com `PYTHONPATH=src` se rodar fora do venv). Baseline: 562 testes, OK.

## Review Focus

1. **Import circular:** `providers/claude_code.py` importa `orchestration.models` e `orchestration.token_usage`; `orchestration.activities` importa `providers`. `token_usage.py` não pode mais importar `usage.py` nem `providers.claude_stream`. Esperado: `python -c "import software_factory.orchestration.worker"` funciona (Task 4, passo de verificação).
2. **`stop_session` se matando:** `pkill -f "claude -p ..."` casa com o próprio `sh -c` que roda o pkill. Esperado: padrão `[c]laude -p` e `|| true`, sem erro quando não há sessão (teste na Task 3).
3. **Edit do plano com `//`:** a regra `Edit(//home/user/repo/docs/...)` precisa manter as duas barras (caminho absoluto no Claude). Esperado: igual ao golden da Task 1.
4. **Auth do sandbox:** `create_sandbox` precisa continuar mandando exatamente `{"ANTHROPIC_API_KEY": ...}` ou `{"CLAUDE_CODE_OAUTH_TOKEN": ...}` em `envs=`, agora vindo do provedor. Os testes existentes (`tests/test_activities.py:615` e `:643`) cobrem; não podem ser alterados.
5. **Fonte do aviso de uso:** o `source` do `UsageAlert` continua `"<workflow_id>/<activity_type>"`, e um erro no vigia/medidor continua sem derrubar a sessão. Coberto por `test_usage_alert*` e `test_usage_watcher_error_does_not_fail_session` (só o alvo do `mock.patch` muda).

---

## Estrutura de arquivos

- Create `src/software_factory/providers/__init__.py` — vazio (docstring).
- Create `src/software_factory/providers/base.py` — `Tool`, `Access`, `SessionMeter`, `UsageMonitor`, `AIProvider`, `redact`, `SECRET_RE`, `SESSION_SUMMARY_CAP`, `DENIAL_PATH_CAP`.
- Create `src/software_factory/providers/claude_stream.py` — movido: `_number`, `five_hour_window`, `session_usage`, `UsageWatcher`, `SESSION_WINDOW`, `SESSION_ALERT_THRESHOLD` (de `usage.py`); `_counts`, `TokenMeter` (de `token_usage.py`).
- Create `src/software_factory/providers/claude_code.py` — `ClaudeCodeProvider`, `SKILLS_DIR`, `SKILLS_SOURCE_DIR`, `BYPASS_PERMISSIONS`, `parse_session_result(stdout, repo_dir)`.
- Modify `src/software_factory/orchestration/usage.py` — fica só `usage_alert_workflow_id`.
- Modify `src/software_factory/orchestration/token_usage.py` — sem `TokenMeter`/`_counts`; tipos genéricos ficam.
- Modify `src/software_factory/orchestration/activities.py` — usa o provedor; remove comandos, parse, skills, redact.
- Modify `src/software_factory/orchestration/review_activities.py` — usa o provedor; remove comandos.
- Modify `src/software_factory/orchestration/review_prompts.py` — `SKILLS_DEST_DIR` passa a vir de `providers.claude_code.SKILLS_DIR`.
- Tests: `tests/test_session_commands.py` (novo, golden), `tests/test_claude_code_provider.py` (novo), imports em `tests/test_activities.py`, `tests/test_review_activities.py`, `tests/test_usage.py`, `tests/test_token_usage.py`.
- Docs: `CLAUDE.md` (Estrutura e Stack).

---

### Task 1: Golden das strings de comando atuais

Fixa o comportamento antes do refactor. Nas Tasks 3–4 só muda **como** o teste obtém a string; os valores esperados não mudam.

**Files:**
- Create: `tests/test_session_commands.py`

**Interfaces:**
- Consumes: `plan_command`, `implement_command`, `analyze_command`, `fix_command`, `resolve_conflicts_command` (`orchestration/activities.py`); `review_lens_command`, `review_triage_command`, `review_fix_command` (`orchestration/review_activities.py`); os `*_PROMPT_PATH`.
- Produces: `EXPECTED: dict[str, str]` (nome da sessão → comando exato), usado pela Task 4.

- [ ] **Step 1: Escrever o teste**

```python
PREFIX = "claude -p --output-format stream-json --verbose"
BYPASS = "--permission-mode bypassPermissions"
EXPECTED = {
    "plan": f'cat /home/user/prompt.md | {PREFIX} --allowedTools "Read,Grep,Glob,Skill,Edit(//home/user/repo/docs/superpowers/plans/ENG-12.md)"',
    "implement": f"cat /home/user/implement-prompt.md | {PREFIX} {BYPASS}",
    "analyze": f'cat /home/user/analyze-prompt.md | {PREFIX} --allowedTools "Read,Grep,Glob,Skill,Edit,Write,Bash"',
    "fix": f"cat /home/user/fix-prompt.md | {PREFIX} {BYPASS}",
    "conflicts": f"cat /home/user/conflict-prompt.md | {PREFIX} {BYPASS}",
    "lens_correctness": f'cat /home/user/review-correctness-prompt.md | {PREFIX} --allowedTools "Read,Grep,Glob,Skill,Bash,Write"',
    "lens_security": f'cat /home/user/review-security-prompt.md | {PREFIX} --allowedTools "Read,Grep,Glob,Skill,Bash,Write"',
    "triage": f'cat /home/user/review-triage-prompt.md | {PREFIX} --allowedTools "Read,Grep,Glob,Skill,Bash,Write"',
    "review_fix": f"cat /home/user/review-fix-prompt.md | {PREFIX} {BYPASS}",
}

def actual_commands() -> dict[str, str]:
    # Task 1: as funções atuais. Task 4 troca só este corpo.
    return {
        "plan": plan_command("ENG-12"),
        "implement": implement_command(),
        ...  # uma entrada por chave de EXPECTED
        "lens_correctness": review_lens_command(CORRECTNESS_PROMPT_PATH),
        "lens_security": review_lens_command(SECURITY_PROMPT_PATH),
    }

class TestSessionCommandsUnchanged(unittest.TestCase):
    def test_commands_are_byte_identical(self) -> None:
        actual = actual_commands()
        for name, expected in EXPECTED.items():
            with self.subTest(session=name):
                self.assertEqual(actual[name], expected)
```

- [ ] **Step 2: Rodar e ver passar** (é caracterização: tem de passar já)

Run: `.venv/bin/python -m unittest tests.test_session_commands -v`
Expected: PASS, 1 teste. Se falhar, a string esperada está errada: corrija o `EXPECTED`, nunca o código.

- [ ] **Step 3: Commit**

```bash
git add tests/test_session_commands.py
git commit -m "test: fixa as strings de comando das sessões do Claude (PER-37)"
```

---

### Task 2: Mover o parse do stream-json do Claude para `providers/claude_stream.py`

Movimento puro: o código de `TokenMeter`, `_counts`, `_number`, `five_hour_window`, `session_usage`, `UsageWatcher`, `SESSION_WINDOW` e `SESSION_ALERT_THRESHOLD` vai sem mudança de lógica.

**Files:**
- Create: `src/software_factory/providers/__init__.py`, `src/software_factory/providers/claude_stream.py`
- Modify: `src/software_factory/orchestration/usage.py`, `src/software_factory/orchestration/token_usage.py`, `src/software_factory/orchestration/activities.py:19-20` (imports)
- Test: `tests/test_usage.py`, `tests/test_token_usage.py`, `tests/test_activities.py:927-928`

**Interfaces:**
- Produces: `software_factory.providers.claude_stream`: `TokenMeter` (`feed(chunk: str) -> None`, `usage() -> SessionUsage | None`), `UsageWatcher(source: str)` (`feed(chunk: str) -> list[UsageAlert]`), `five_hour_window`, `session_usage`.
- `orchestration/usage.py` mantém só `usage_alert_workflow_id(alert: UsageAlert) -> str` (usado por `notify_activities.py`).
- `orchestration/token_usage.py` mantém `TokenCounts`, `WindowSample`, `SessionUsage`, `session_share`, `stage_for_workflow`, `token_usage_comment_id`, `StageUsage`, `IssueUsage`, `render_usage_comment` e não importa mais `usage.py`.

- [ ] **Step 1: Trocar os imports dos testes** — `tests/test_usage.py` importa `UsageWatcher`, `session_usage` de `software_factory.providers.claude_stream` (e `usage_alert_workflow_id` segue de `orchestration.usage`); `tests/test_token_usage.py` importa `TokenMeter` de `providers.claude_stream`; o `mock.patch` em `tests/test_activities.py:927` passa a mirar `"software_factory.providers.claude_stream.UsageWatcher.feed"`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/bin/python -m unittest tests.test_usage tests.test_token_usage -v`
Expected: FAIL com `ModuleNotFoundError: No module named 'software_factory.providers'`.

- [ ] **Step 3: Mover o código** — `claude_stream.py` importa `UsageAlert` de `orchestration.models` e `TokenCounts`, `WindowSample`, `SessionUsage` de `orchestration.token_usage`. Docstring dos módulos: `usage.py` vira "Id do workflow do aviso de uso da sessão"; `claude_stream.py` "Leitura do stream-json do Claude Code: tokens, custo, modelo e janela de 5h". `activities.py` passa a importar `TokenMeter` e `UsageWatcher` de `providers.claude_stream` (provisório até a Task 4).

- [ ] **Step 4: Rodar a suíte inteira**

Run: `.venv/bin/python -m unittest discover -s tests`
Expected: `Ran 563 tests ... OK`.

- [ ] **Step 5: Commit**

```bash
git add src/software_factory/providers src/software_factory/orchestration/usage.py src/software_factory/orchestration/token_usage.py src/software_factory/orchestration/activities.py tests/test_usage.py tests/test_token_usage.py tests/test_activities.py
git commit -m "refactor: parse do stream-json do Claude em providers/claude_stream (PER-37)"
```

---

### Task 3: `providers/base.py` e `ClaudeCodeProvider`

Código novo, ainda não usado pelas activities (a Task 4 liga e apaga a cópia antiga). A lógica de `install_skills`, `_final_result`, `parse_result`, `_denial`, `parse_session_result` e `redact` vem de `activities.py:307-366` sem mudança, inclusive as mensagens de erro (`"Claude Code terminou sem evento result"`, `"Claude Code falhou: <subtype>"`).

**Files:**
- Create: `src/software_factory/providers/base.py`, `src/software_factory/providers/claude_code.py`
- Test: `tests/test_claude_code_provider.py`

**Interfaces:**
- Produces (`providers/base.py`):
  ```python
  class Tool(StrEnum):
      EDIT = "edit"; WRITE = "write"; SHELL = "shell"

  @dataclass(frozen=True)
  class Access:
      """Perfil de permissão da sessão, independente do provedor."""
      writes_code: bool                      # True: sessão que escreve código
      extra_tools: tuple[Tool, ...] = ()     # só leitura: ferramentas além de ler/buscar/skills, na ordem
      editable_file: str | None = None       # só leitura: caminho absoluto do único arquivo editável
      disallowed_tools: tuple[Tool, ...] = ()  # escrita: ferramentas tiradas
      # __post_init__: ValueError se writes_code e (extra_tools ou editable_file),
      # ou se não writes_code e disallowed_tools.

  def read_only(*extra: Tool, editable_file: str | None = None) -> Access
  def write(*, disallowed: tuple[Tool, ...] = ()) -> Access

  class SessionMeter(Protocol):
      def feed(self, chunk: str) -> None: ...
      def usage(self) -> SessionUsage | None: ...

  class UsageMonitor(Protocol):
      def feed(self, chunk: str) -> list[UsageAlert]: ...

  class AIProvider(Protocol):
      skills_dir: str
      def sandbox_env(self) -> dict[str, str]: ...
      def command(self, prompt_path: str, access: Access) -> str: ...
      async def install_skills(self, sandbox: Any) -> None: ...
      def token_meter(self) -> SessionMeter: ...
      def usage_monitor(self, source: str) -> UsageMonitor: ...
      def parse_result(self, stdout: str) -> str: ...
      def parse_session_result(self, stdout: str) -> SessionResult: ...
      async def stop_session(self, sandbox: Any) -> None: ...

  SESSION_SUMMARY_CAP = 3000; DENIAL_PATH_CAP = 300; SECRET_RE (igual a activities.py:81-85)
  def redact(text: str) -> str
  ```
  Docstring do `AIProvider` registra: `parse_result`/`parse_session_result` levantam `ApplicationError` quando a sessão falha e são o ponto onde a PER-20 vai levantar o erro de limite; `stop_session` é para o checkpoint da PER-19.
- Produces (`providers/claude_code.py`):
  - `SKILLS_SOURCE_DIR = Path(orchestration.__file__).parent / "skills"` (as skills vendorizadas não mudam de lugar), `SKILLS_DIR = "/home/user/.claude/skills"`, `BYPASS_PERMISSIONS = "--permission-mode bypassPermissions"` (leva junto o comentário de `activities.py:128-131`).
  - `parse_session_result(stdout: str, repo_dir: str) -> SessionResult` (módulo; os testes de parse chamam esta).
  - `class ClaudeCodeProvider` com `__init__(self, auth_env: Mapping[str, str], repo_dir: str)`, `@classmethod from_settings(cls, settings: FactorySettings, repo_dir: str)` (usa `settings.claude_auth_env`), `skills_dir = SKILLS_DIR` e os métodos do `AIProvider`. `token_meter()` → `claude_stream.TokenMeter()`; `usage_monitor(source)` → `claude_stream.UsageWatcher(source)`.
  - `command`: `f"cat {prompt_path} | claude -p --output-format stream-json --verbose"` + perfil. Só leitura: `' --allowedTools "' + ",".join(["Read", "Grep", "Glob", "Skill", *(f"Edit(/{editable_file})" se houver), *mapa(extra_tools)]) + '"'`, com mapa `EDIT→Edit, WRITE→Write, SHELL→Bash`. O `/` extra antes do caminho absoluto gera `//` (regra de caminho absoluto do Claude; leva o comentário de `activities.py:101-103`). Escrita: `f" {BYPASS_PERMISSIONS}"` + `f' --disallowedTools "{...}"'` só se houver `disallowed_tools`.
  - `stop_session`: `await sandbox.commands.run("pkill -TERM -f '[c]laude -p --output-format stream-json' || true", timeout=60)`. O `[c]` impede o padrão de casar com o próprio shell do pkill.

- [ ] **Step 1: Escrever os testes** em `tests/test_claude_code_provider.py` (reusar `FakeSandbox`/`stream` de `tests/test_activities.py` por import):

```python
PROVIDER = ClaudeCodeProvider({"ANTHROPIC_API_KEY": "k"}, "/home/user/repo")

class TestAccess(unittest.TestCase):
    def test_write_rejects_extra_tools(self):
        with self.assertRaises(ValueError):
            Access(writes_code=True, extra_tools=(Tool.SHELL,))
    def test_write_rejects_editable_file(self):
        with self.assertRaises(ValueError):
            Access(writes_code=True, editable_file="/a")
    def test_read_only_rejects_disallowed(self):
        with self.assertRaises(ValueError):
            Access(writes_code=False, disallowed_tools=(Tool.SHELL,))

class TestCommand(unittest.TestCase):
    def test_read_only_base(self):
        self.assertEqual(
            PROVIDER.command("/p.md", read_only()),
            'cat /p.md | claude -p --output-format stream-json --verbose --allowedTools "Read,Grep,Glob,Skill"',
        )
    def test_read_only_extras_keep_order(self):
        self.assertTrue(PROVIDER.command("/p.md", read_only(Tool.SHELL, Tool.WRITE)).endswith('Skill,Bash,Write"'))
    def test_editable_file_is_absolute_rule(self):
        self.assertIn('Skill,Edit(//home/user/repo/x.md)"', PROVIDER.command("/p.md", read_only(editable_file="/home/user/repo/x.md")))
    def test_write_is_bypass(self):
        self.assertEqual(
            PROVIDER.command("/p.md", write()),
            "cat /p.md | claude -p --output-format stream-json --verbose --permission-mode bypassPermissions",
        )
    def test_write_disallowed_tools(self):
        self.assertTrue(PROVIDER.command("/p.md", write(disallowed=(Tool.SHELL,))).endswith(' --disallowedTools "Bash"'))

class TestSandboxEnv(unittest.TestCase):
    def test_from_settings_uses_claude_auth(self):
        # SETTINGS de tests/test_activities.py (ANTHROPIC_API_KEY="anthropic-key")
        self.assertEqual(ClaudeCodeProvider.from_settings(SETTINGS, "/r").sandbox_env(), {"ANTHROPIC_API_KEY": "anthropic-key"})

class TestStopSession(unittest.IsolatedAsyncioTestCase):
    async def test_kills_claude_without_matching_itself(self):
        # FakeSandbox registra os comandos; o comando tem "[c]laude -p" e termina em "|| true"
    async def test_no_session_running_does_not_raise(self):
        # FakeSandbox com exit 0 do "|| true": não levanta

class TestInstallSkills(unittest.IsolatedAsyncioTestCase):
    async def test_copies_vendored_skills(self):
        # escreve f"{SKILLS_DIR}/writing-plans/SKILL.md" e f"{SKILLS_DIR}/systematic-debugging/SKILL.md"; nenhum caminho com __pycache__

class TestMeters(unittest.TestCase):
    def test_token_meter_and_usage_monitor_are_fresh_per_session(self):
        self.assertIsNot(PROVIDER.token_meter(), PROVIDER.token_meter())
        self.assertEqual(PROVIDER.usage_monitor("w/a").source, "w/a")
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/bin/python -m unittest tests.test_claude_code_provider -v`
Expected: FAIL com `ModuleNotFoundError` / `ImportError` (`providers.base`, `providers.claude_code`).

- [ ] **Step 3: Implementar `base.py` e `claude_code.py`** conforme as Interfaces acima.

- [ ] **Step 4: Rodar e ver passar**

Run: `.venv/bin/python -m unittest tests.test_claude_code_provider -v` → PASS. Depois a suíte inteira → OK.

- [ ] **Step 5: Commit**

```bash
git add src/software_factory/providers tests/test_claude_code_provider.py
git commit -m "feat: interface AIProvider e ClaudeCodeProvider (PER-37)"
```

---

### Task 4: Activities passam pela interface

**Files:**
- Modify: `src/software_factory/orchestration/activities.py`, `src/software_factory/orchestration/review_activities.py`, `src/software_factory/orchestration/review_prompts.py:8-16`
- Test: `tests/test_session_commands.py`, `tests/test_activities.py` (imports, `TestPermissionModes`, `TestParseSessionResult`), `tests/test_review_activities.py:10-15,277-289`

**Interfaces:**
- Consumes: `Access`, `Tool`, `read_only`, `write`, `AIProvider` (`providers/base.py`); `ClaudeCodeProvider`, `SKILLS_DIR`, `parse_session_result(stdout, repo_dir)` (`providers/claude_code.py`).
- Produces (`orchestration/activities.py`):
  - `plan_access(identifier: str) -> Access` = `read_only(editable_file=f"{REPO_DIR}/{plan_path(identifier)}")`
  - `ANALYZE_ACCESS = read_only(Tool.EDIT, Tool.WRITE, Tool.SHELL)`
  - `WRITE_ACCESS = write()` (implement_plan, implement_fix, resolve_conflicts, implement_review_fix)
  - `SandboxActivities.__init__(..., token_store=None, provider: AIProvider | None = None)`; `None` → `ClaudeCodeProvider.from_settings(settings, REPO_DIR)` (seleção fixa; o worker não muda). Atributo `self.provider`.
  - `SandboxActivities._run_session(self, sandbox, prompt_path: str, access: Access, timeout: int) -> Any` — substitui `_run_claude`; mesmo corpo, com `self.provider.command(...)`, `self.provider.token_meter()` e `self.provider.usage_monitor(source)`.
- Produces (`orchestration/review_activities.py`): `REVIEW_ACCESS = read_only(Tool.SHELL, Tool.WRITE)`.
- Removidos de `activities.py`: `plan_command`, `implement_command`, `analyze_command`, `fix_command`, `resolve_conflicts_command`, `BYPASS_PERMISSIONS`, `install_skills`, `_final_result`, `parse_result`, `_denial`, `parse_session_result`, `redact`, `SECRET_RE`, `SESSION_SUMMARY_CAP`, `DENIAL_PATH_CAP`, `SKILLS_SOURCE_DIR`, `SKILLS_DEST_DIR`, `_run_claude`. De `review_activities.py`: `_claude_command`, `review_lens_command`, `review_triage_command`, `review_fix_command`, `REVIEW_TOOLS`.

- [ ] **Step 1: Ajustar os testes**
  - `tests/test_session_commands.py`: só o corpo de `actual_commands()` muda, para `PROVIDER.command(<PROMPT_PATH>, <access>)` com `PROVIDER = ClaudeCodeProvider({}, REPO_DIR)` e os acessos acima (`plan_access("ENG-12")`, `WRITE_ACCESS`, `ANALYZE_ACCESS`, `REVIEW_ACCESS`). `EXPECTED` **não muda**.
  - `tests/test_activities.py`: `TestPermissionModes` monta os comandos do mesmo jeito (asserts iguais); `TestParseSessionResult` chama `parse_session_result(stream(...), REPO_DIR)` importado de `providers.claude_code`; `SESSION_SUMMARY_CAP` de `providers.base`; `SKILLS_DEST_DIR` vira `SKILLS_DIR as SKILLS_DEST_DIR` de `providers.claude_code`.
  - `tests/test_review_activities.py`: mesmo alias de `SKILLS_DEST_DIR`; o teste da linha 277 chama `await ClaudeCodeProvider({}, REPO_DIR).install_skills(FakeSandbox.instance)`.
  - Novo teste em `tests/test_session_commands.py`:

```python
class TestNoClaudeCommandInActivities(unittest.TestCase):
    def test_activities_do_not_build_claude_commands(self) -> None:
        for module in (activities, review_activities):
            with self.subTest(module=module.__name__):
                self.assertNotIn("claude -p", inspect.getsource(module))

class TestDefaultProvider(unittest.TestCase):
    def test_sandbox_activities_default_to_claude(self) -> None:
        self.assertIsInstance(SandboxActivities(SETTINGS, tokens).provider, ClaudeCodeProvider)
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `.venv/bin/python -m unittest tests.test_session_commands tests.test_activities tests.test_review_activities`
Expected: FAIL (`ImportError: cannot import name 'plan_access'` etc.).

- [ ] **Step 3: Ligar as activities no provedor**
  - `create_sandbox`: `envs=self.provider.sandbox_env()`.
  - `generate_plan`, `analyze_failure`, `implement_fix`: `await self.provider.install_skills(sandbox)`; sessões por `self._run_session(sandbox, <PROMPT_PATH>, <access>, <timeout>)`; parse por `self.provider.parse_result` / `self.provider.parse_session_result`. Timeouts iguais.
  - `review_pull` / `implement_review_fix`: `self.sandbox.provider` e `self.sandbox._run_session`, mesmos prompt paths e timeouts.
  - `review_prompts.py`: `from software_factory.providers.claude_code import SKILLS_DIR as SKILLS_DEST_DIR` (o prompt fica igual; a PER-39 parametriza pelo `provider.skills_dir`).
  - Mensagens de activity que já citam "Claude Code" (ex.: `"Claude Code não salvou o plano em ..."`) ficam como estão.

- [ ] **Step 4: Rodar a suíte e checar imports**

Run: `.venv/bin/python -m unittest discover -s tests` → OK (Task 3 + 4 testes novos a mais que a baseline).
Run: `.venv/bin/python -c "import software_factory.orchestration.worker"` → sem erro (sem import circular).
Run: `grep -n "claude -p" src/software_factory/orchestration/activities.py src/software_factory/orchestration/review_activities.py` → nenhuma linha.

- [ ] **Step 5: Commit**

```bash
git add src/software_factory/orchestration tests
git commit -m "refactor: sessões das activities passam pelo AIProvider (PER-37)"
```

---

### Task 5: Documentação

**Files:**
- Modify: `CLAUDE.md` (Stack e Estrutura)

- [ ] **Step 1:** Em "Stack definida", item "Invocação do Claude Code": acrescentar que toda sessão passa pela interface `AIProvider` (`providers/base.py`), com perfil `Access` (só leitura + ferramentas extras ou escrita), e que o Claude Code (`providers/claude_code.py`) é a única implementação, fixa. Em "Estrutura": novo bloco `providers/` (`base.py`, `claude_code.py`, `claude_stream.py`); `usage.py` passa a ter só `usage_alert_workflow_id`; `token_usage.py` sem `TokenMeter`; em `activities.py`, `_run_claude` vira `_run_session` e `install_skills` sai da lista.

- [ ] **Step 2:** `.venv/bin/python -m unittest discover -s tests` → OK.

- [ ] **Step 3: Commit**

```bash
git add CLAUDE.md
git commit -m "docs: interface de provedor de IA no CLAUDE.md (PER-37)"
```
