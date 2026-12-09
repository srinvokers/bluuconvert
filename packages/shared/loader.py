"""Load hyphenated service directories (services/conversion-router/ etc.)
as importable Python packages.

Directory names contain hyphens so they cannot be imported normally.
This loader registers them under underscore names in ``sys.modules``
exactly once, so adapters and engines can use normal relative imports.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_LOADED: set[str] = set()


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def load_package(module_name: str, directory: Path):
    """Load ``directory`` (must contain ``__init__.py``) as ``module_name``."""
    if module_name in sys.modules:
        return sys.modules[module_name]
    directory = Path(directory)
    init = directory / "__init__.py"
    spec = importlib.util.spec_from_file_location(
        module_name, init, submodule_search_locations=[str(directory)]
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load package {module_name} from {directory}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def ensure_services_loaded() -> dict:
    """Load all service packages; idempotent. Returns name -> module."""
    root = project_root()
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    out = {}
    # conversion-types first: the router registry depends on it.
    out["conversion_types"] = load_package(
        "conversion_types", root / "packages" / "conversion-types"
    )
    # Only conversion-router is loaded: the pdf/image/ocr engine
    # facades (services/{pdf,image,ocr}-engine) were thin re-exports
    # of the adapters that nothing imported, so they were deleted;
    # the adapters are reached via conversion_router.adapters.
    out["conversion_router"] = load_package(
        "conversion_router", root / "services" / "conversion-router"
    )
    return out
