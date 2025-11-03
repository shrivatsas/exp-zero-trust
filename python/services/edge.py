"""Reference Edge orchestrator.

It simply invokes the synchronous demo flow which models the edge → services
sequence without spinning up an HTTP server.
"""

from . import demo_sync_flow


def main() -> None:
    demo_sync_flow.main()


if __name__ == "__main__":
    main()
