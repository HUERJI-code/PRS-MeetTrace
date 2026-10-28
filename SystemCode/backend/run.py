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
    parser.add_argument("--model-services", action="store_true", default=None,
                        help="Enable the selected real transcription services and durable isolated model worker. "
                             "Requires local model assets and pinned dependencies; combine with --summary-services for real summaries.")
    parser.add_argument("--summary-services", action="store_true", default=None,
                        help="Enable real summaries from explicitly configured endpoint/model and server-only API key. "
                             "Works independently for summary retry; provider calls occur only for requested processing.")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    try:
        settings = RuntimeSettings.from_environment()
        from meettrace_backend.processing.config import ModelServiceConfig
        from meettrace_backend.summary.config import SummaryServiceConfig
        model_config = ModelServiceConfig.from_environment(enabled=args.model_services)
        summary_config = SummaryServiceConfig.from_environment(enabled=args.summary_services)
        services = None
        if args.demo_services:
            if model_config.enabled or summary_config.enabled:
                raise StartupConfigurationError('--demo-services cannot be combined with real model processing.')
            # Same refusal as the demo CLI: mock services never attach to production storage.
            if set(settings.persistence_paths()) & set(RuntimeSettings().persistence_paths()):
                raise StartupConfigurationError("--demo-services requires separate demo database and storage paths.")
            from meettrace_backend.pipeline.demo import mock_services
            services = mock_services()
            print("MeetTrace: MOCK summary services attached for explicit demo meetings.", file=sys.stderr)
        app = create_app(settings, summary_services=services, model_config=model_config, summary_config=summary_config)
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
