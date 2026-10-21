"""Local entry point. Run from repository root: python SystemCode/backend/run.py."""
import argparse
import sys
import uvicorn
from meettrace_backend import create_app
from meettrace_backend.settings import RuntimeSettings, StartupConfigurationError


def main(argv=None):
    parser = argparse.ArgumentParser(description="Start the MeetTrace backend foundation on localhost.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--demo-services", action="store_true",
                        help="Attach MOCK summary services for HTTP summary retry of explicit demo meetings. "
                             "Requires non-default MEETTRACE_DATABASE_PATH and MEETTRACE_STORAGE_PATH.")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    try:
        settings = RuntimeSettings.from_environment()
        services = None
        if args.demo_services:
            # Same refusal as the demo CLI: mock services never attach to production storage.
            if set(settings.persistence_paths()) & set(RuntimeSettings().persistence_paths()):
                raise StartupConfigurationError("--demo-services requires separate demo database and storage paths.")
            from meettrace_backend.pipeline.demo import mock_services
            services = mock_services()
            print("MeetTrace: MOCK summary services attached for explicit demo meetings.", file=sys.stderr)
        app = create_app(settings, summary_services=services)
    except StartupConfigurationError as exc:
        print(f"MeetTrace startup failed: {exc}", file=sys.stderr)
        return 1
    # Uvicorn default access logs include raw query strings; use our safe request log.
    log_config = {
        "version":1, "disable_existing_loggers":False,
        "filters":{"safe":{"()":"meettrace_backend.observability.SafeServerFilter"}},
        "formatters":{"plain":{"format":"%(levelname)s %(message)s"}},
        "handlers":{"server":{"class":"logging.StreamHandler", "stream":"ext://sys.stderr",
                               "formatter":"plain", "filters":["safe"]}},
        "loggers":{"uvicorn":{"handlers":["server"], "level":app.state.runtime_settings.log_level, "propagate":False},
                   "uvicorn.error":{"handlers":["server"], "level":app.state.runtime_settings.log_level,"propagate":False},
                   "uvicorn.access":{"handlers":[], "propagate":False}},
    }
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False, proxy_headers=False,
                server_header=False, log_config=log_config)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
