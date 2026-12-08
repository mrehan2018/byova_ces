"""byova_ces global endpoint routing.

  bidi_session_routing_header_enabled: true
      sends x-goog-request-params: config.session=<session path> with BidiRunSession,
      so the call can be routed through ces.googleapis.com.

The default (setting absent) must send no extra metadata, as before.
"""
import logging
from unittest.mock import MagicMock, patch

import pytest

from src.connectors.gecx_connector import GECXConnector, GECXStreamingSession

SESSION = "projects/test-project/locations/us/apps/test-app/sessions/abc12345"


@pytest.fixture
def gecx_config():
    return {
        "project_id": "test-project",
        "location": "us",
        "application_id": "test-app",
        "deployment_id": "test-deployment",
        "agents": ["Test GECX Agent"],
        "input_sample_rate_hertz": 8000,
        "output_sample_rate_hertz": 8000,
        "input_audio_encoding": "MULAW",
        "output_audio_encoding": "MULAW",
        "initial_message": "Hello",
    }


def _connector(config, **extra):
    with patch("src.connectors.gecx_connector.ces_v1.SessionServiceClient"):
        connector = GECXConnector({**config, **extra})
    connector.session_client = MagicMock()
    connector.session_client.bidi_run_session.return_value = iter(())
    return connector


def _run_stream(connector):
    session = GECXStreamingSession(
        connector=connector,
        conversation_id="conv-1",
        session_path=SESSION,
        deployment_path=connector.deployment_path,
    )
    session._run_stream()
    return session


def test_default_sends_no_routing_metadata(gecx_config):
    connector = _connector(gecx_config)
    assert connector.bidi_session_routing_header_enabled is False
    assert connector.api_endpoint == "ces.us.rep.googleapis.com"
    _run_stream(connector)
    kwargs = connector.session_client.bidi_run_session.call_args.kwargs
    assert tuple(kwargs["metadata"]) == ()


def test_enabled_sends_session_path_as_routing_header(gecx_config):
    connector = _connector(
        gecx_config,
        api_endpoint="ces.googleapis.com",
        bidi_session_routing_header_enabled=True,
    )
    assert connector.api_endpoint == "ces.googleapis.com"
    _run_stream(connector)
    kwargs = connector.session_client.bidi_run_session.call_args.kwargs
    assert tuple(kwargs["metadata"]) == (
        ("x-goog-request-params", f"config.session={SESSION}"),
    )


def test_setting_is_reported_at_startup(gecx_config, caplog):
    with caplog.at_level(logging.INFO, logger="src.connectors.gecx_connector"):
        _connector(
            gecx_config,
            api_endpoint="ces.googleapis.com",
            bidi_session_routing_header_enabled=True,
        )
    line = next(r.getMessage() for r in caplog.records if "GECXConnector initialized" in r.getMessage())
    assert "endpoint=ces.googleapis.com" in line
    assert "bidi_session_routing_header_enabled=True" in line


def test_stream_failure_logs_endpoint_and_status(gecx_config, caplog):
    class FakeRpcError(Exception):
        def code(self):
            return MagicMock(name="code", **{"name": "UNIMPLEMENTED"})

        def details(self):
            return "Method not found"

    connector = _connector(gecx_config, api_endpoint="ces.googleapis.com")
    connector.session_client.bidi_run_session.side_effect = FakeRpcError("boom")
    with caplog.at_level(logging.ERROR, logger="src.connectors.gecx_connector"):
        session = _run_stream(connector)
    assert session.is_terminal
    line = next(r.getMessage() for r in caplog.records if "gecx_stream_error" in r.getMessage())
    assert "endpoint=ces.googleapis.com" in line
    assert "error_type=FakeRpcError" in line
    assert "details=Method not found" in line
