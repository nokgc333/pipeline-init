"""Project structure, naming, and DCC configuration foundations for production pipelines."""

from .api import Project, load
from .config.names import NameMismatchError

__version__ = "0.0.0"
__all__ = ["NameMismatchError", "Project", "__version__", "load"]
