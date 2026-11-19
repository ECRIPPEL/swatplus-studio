"""Built-in check functions for the diagnostic rule engine.

Importing this package triggers registration of every bundled check
function (one ``@register_check(name)`` per function) into the module-level
registry read by :class:`~swatplus_ai.diagnostics.engine.DiagnosticEngine`.

The ``diagnostics`` top-level package imports this subpackage for its
side effect — callers constructing an engine via
``DiagnosticEngine.from_builtin_rules()`` therefore never have to import
the check modules themselves. Submodules are split by rule namespace
(``setup``, ``hru``, ``chan``, ``wx``, ...), mirroring the namespace
prefix of the rule ids (``hru.fk_consistency`` is checked in ``hru``).
"""

from __future__ import annotations

from swatplus_ai.diagnostics.checks import cal as _cal  # noqa: F401  (side-effect import)
from swatplus_ai.diagnostics.checks import chan as _chan  # noqa: F401 — side-effect import
from swatplus_ai.diagnostics.checks import crop as _crop  # noqa: F401  (side-effect import)
from swatplus_ai.diagnostics.checks import gauge as _gauge  # noqa: F401  (side-effect import)
from swatplus_ai.diagnostics.checks import hru as _hru  # noqa: F401 — side-effect import
from swatplus_ai.diagnostics.checks import instream as _instream  # noqa: F401  (side-effect import)
from swatplus_ai.diagnostics.checks import ls as _ls  # noqa: F401  (side-effect import)
from swatplus_ai.diagnostics.checks import lu as _lu  # noqa: F401  (side-effect import)
from swatplus_ai.diagnostics.checks import mgt as _mgt  # noqa: F401  (side-effect import)
from swatplus_ai.diagnostics.checks import nb as _nb  # noqa: F401  (side-effect import)
from swatplus_ai.diagnostics.checks import psrc as _psrc  # noqa: F401  (side-effect import)
from swatplus_ai.diagnostics.checks import pw as _pw  # noqa: F401  (side-effect import)
from swatplus_ai.diagnostics.checks import res as _res  # noqa: F401  (side-effect import)
from swatplus_ai.diagnostics.checks import setup as _setup  # noqa: F401 — side-effect import
from swatplus_ai.diagnostics.checks import (
    setup_links as _setup_links,  # noqa: F401  (side-effect import)
)
from swatplus_ai.diagnostics.checks import wb as _wb  # noqa: F401 — side-effect import
from swatplus_ai.diagnostics.checks import wx as _wx  # noqa: F401 — side-effect import
from swatplus_ai.diagnostics.checks import (
    wx_climate as _wx_climate,  # noqa: F401  (side-effect import)
)
