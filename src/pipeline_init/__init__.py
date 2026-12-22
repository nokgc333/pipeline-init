"""Project structure, naming, and DCC configuration foundations for production pipelines."""

from .api import NameMismatchError, Project, load

__version__ = "1.0.1"
__all__ = ["NameMismatchError", "Project", "__version__", "load"]
