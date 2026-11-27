"""Static source intelligence for local repositories."""

__version__ = "2.1.1"


def __getattr__(name):
    if name == "Workspace":
        from .workspace import Workspace

        return Workspace
    if name == "Graph":
        from .graph import Graph

        return Graph
    raise AttributeError(name)


__all__ = ["Graph", "Workspace", "__version__"]
