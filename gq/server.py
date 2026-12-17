from __future__ import annotations

import os

from .api import create_app

app = create_app()


def main() -> None:
    import uvicorn

    desk = app.state.desk
    host = os.environ.get("GQ_HOST") or str(desk.cfg.server.host)
    port = int(os.environ.get("GQ_PORT") or desk.cfg.server.port)
    uvicorn.run(app, host=host, port=port, log_level=os.environ.get("GQ_LOG_LEVEL", "info"), access_log=False)


if __name__ == "__main__":
    main()
