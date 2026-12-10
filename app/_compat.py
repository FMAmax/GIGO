"""Use Member 2's real modules when present; fall back to app/_stubs.py until they are merged.

Owner: Member 1. Each fallback is logged once at WARNING (loud degradation) and visible at /version.
"""
import logging

from app import diag

log = logging.getLogger("nightwatch.compat")

try:
    from app.rules.evaluate import MISSING, evaluate_ruleset, facts_read  # noqa: F401
    diag.record("module_evaluate", "ok")
except ImportError as e:
    from app._stubs import MISSING, evaluate_ruleset, facts_read  # noqa: F401
    diag.record("module_evaluate", "stub", str(e))

try:
    from app.rules.compiler import CompilationFailed, compile_ruleset  # noqa: F401
    diag.record("module_compiler", "ok")
except ImportError as e:
    from app._stubs import CompilationFailed, compile_ruleset  # noqa: F401
    diag.record("module_compiler", "stub", str(e))

try:
    from app.validate import validate  # noqa: F401
    diag.record("module_validate", "ok")
except ImportError as e:
    from app._stubs import validate  # noqa: F401
    diag.record("module_validate", "stub", str(e))

try:
    from app.explain import build_explanation  # noqa: F401
    diag.record("module_explain", "ok")
except ImportError as e:
    from app._stubs import build_explanation  # noqa: F401
    diag.record("module_explain", "stub", str(e))
