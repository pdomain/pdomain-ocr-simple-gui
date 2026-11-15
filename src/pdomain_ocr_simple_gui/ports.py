"""Port selection: pick a start port, then bind and keep a listening socket.

The old flow probed a port, closed the probe and let uvicorn bind later, so
another process could take the port in between. Here the app binds the
socket itself and hands that open socket to uvicorn, so the port it prints,
registers and opens in the browser is one it holds.
"""

from __future__ import annotations

import logging
import socket
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

logger = logging.getLogger(__name__)

PREFERRED_PORT = 8004
PORT_ENV_VAR = "PD_OCR_SIMPLE_GUI_PORT"
MAX_PORT_ATTEMPTS = 100
_LISTEN_BACKLOG = 2048  # uvicorn's own default backlog


def resolve_start_port(cli_port: int | None, env: Mapping[str, str]) -> int:
    """Return the first port to try: explicit ``--port``, then the env var, then 8004.

    An env var that is not an integer is ignored with a warning.

    Args:
        cli_port: Value of ``--port``, or None when the flag was not given.
        env: Environment mapping (``os.environ``).

    Returns:
        The port to start the search from.
    """
    if cli_port is not None:
        return cli_port
    raw = env.get(PORT_ENV_VAR)
    if raw is not None:
        try:
            return int(raw)
        except ValueError:
            logger.warning(
                "Env var %s=%r is not a valid integer; using port %d.",
                PORT_ENV_VAR,
                raw,
                PREFERRED_PORT,
            )
    return PREFERRED_PORT


def _bind_one(host: str, port: int) -> socket.socket:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        if sys.platform == "win32":
            # On Windows SO_REUSEADDR lets another process bind a port that is
            # already in use. SO_EXCLUSIVEADDRUSE is what keeps the port ours.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            # Same as uvicorn: allows a quick restart past TIME_WAIT, and still
            # refuses a port with a live listener.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
        # Listen now. A bound but not listening socket can still be shared by
        # another SO_REUSEADDR socket on Linux. uvicorn calls listen() again.
        sock.listen(_LISTEN_BACKLOG)
    except OSError:
        sock.close()
        raise
    return sock


def bind_listening_socket(
    host: str,
    start: int,
    *,
    max_attempts: int = MAX_PORT_ATTEMPTS,
) -> socket.socket:
    """Bind and listen on the first free port in ``[start, start + max_attempts)``.

    The returned socket stays open; pass it to uvicorn so no other process can
    take the port before the server starts. Start port 0 asks the kernel for
    any free port.

    Args:
        host: Interface address to bind.
        start: First port to try.
        max_attempts: How many consecutive ports to try.

    Returns:
        A bound, listening socket. The caller closes it.

    Raises:
        RuntimeError: No port in the window could be bound.
    """
    for offset in range(max_attempts):
        try:
            return _bind_one(host, start + offset)
        except OSError:
            continue
    msg = f"Could not find a free port in range [{start}, {start + max_attempts}) on {host!r}."
    raise RuntimeError(msg)
