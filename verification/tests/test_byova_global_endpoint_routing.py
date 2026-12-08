"""byova_ces global endpoint routing.

  api_endpoint: "ces.googleapis.com"
      the connector sends x-goog-request-params: config.session=<session path>
      with BidiRunSession, so Google can route the streaming call.

  bidi_session_routing_header_enabled: true / false
      overrides the default (on for the global host, off for every other one).

The regional default must send no extra metadata, as before.
"""
import logging
from unittest.mock import MagicMock, patch

import grpc
import pytest
from google.api_core import exceptions as google_exceptions

from src.connectors.gecx_connector import (
    GECXConnector,
    GECXStreamingSession,
    _endpoint_host,
    _stream_error_details,
    _stream_error_status,
)

SESSION = "projects/test-project/locations/us/apps/test-app/sessions/abc12345"
HEADER = (("x-goog-request-params", f"config.session={SESSION}"),)
LOGGER = "src.connectors.gecx_connector"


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


def _sent_metadata(connector):
    _run_stream(connector)
    return tuple(connector.session_client.bidi_run_session.call_args.kwargs["metadata"])


class TestRoutingHeader:
    def test_regional_default_sends_no_metadata(self, gecx_config):
        connector = _connector(gecx_config)
        assert connector.api_endpoint == "ces.us.rep.googleapis.com"
        assert connector.bidi_session_routing_header_enabled is False
        assert _sent_metadata(connector) == ()

    def test_global_endpoint_with_setting_on(self, gecx_config):
        """The configuration already in use: both lines set."""
        connector = _connector(
            gecx_config,
            api_endpoint="ces.googleapis.com",
            bidi_session_routing_header_enabled=True,
        )
        assert _sent_metadata(connector) == HEADER

    def test_global_endpoint_alone_turns_the_header_on(self, gecx_config):
        connector = _connector(gecx_config, api_endpoint="ces.googleapis.com")
        assert connector.bidi_session_routing_header_enabled is True
        assert _sent_metadata(connector) == HEADER

    @pytest.mark.parametrize(
        "endpoint",
        ["CES.googleapis.com", "ces.googleapis.com:443", "https://ces.googleapis.com/"],
    )
    def test_global_endpoint_is_recognised_in_other_spellings(self, gecx_config, endpoint):
        assert _endpoint_host(endpoint) == "ces.googleapis.com"
        assert _connector(gecx_config, api_endpoint=endpoint).bidi_session_routing_header_enabled

    def test_explicit_false_wins_and_warns_on_the_global_endpoint(self, gecx_config, caplog):
        with caplog.at_level(logging.WARNING, logger=LOGGER):
            connector = _connector(
                gecx_config,
                api_endpoint="ces.googleapis.com",
                bidi_session_routing_header_enabled=False,
            )
        assert _sent_metadata(connector) == ()
        assert any("may not be able to route" in r.getMessage() for r in caplog.records)

    def test_explicit_true_wins_on_a_regional_endpoint(self, gecx_config):
        connector = _connector(gecx_config, bidi_session_routing_header_enabled=True)
        assert connector.api_endpoint == "ces.us.rep.googleapis.com"
        assert _sent_metadata(connector) == HEADER

    @pytest.mark.parametrize(
        "value, expected",
        [("true", True), ("True", True), ("false", False), ("off", False), ("auto", False)],
    )
    def test_quoted_values_in_yaml_are_understood(self, gecx_config, value, expected):
        connector = _connector(gecx_config, bidi_session_routing_header_enabled=value)
        assert connector.bidi_session_routing_header_enabled is expected

    def test_unknown_value_falls_back_to_the_default_and_warns(self, gecx_config, caplog):
        with caplog.at_level(logging.WARNING, logger=LOGGER):
            connector = _connector(gecx_config, bidi_session_routing_header_enabled="maybe")
        assert connector.bidi_session_routing_header_enabled is False
        assert any("is not true or false" in r.getMessage() for r in caplog.records)

    def test_header_value_is_encoded_like_googles_client(self, gecx_config):
        connector = _connector(gecx_config, api_endpoint="ces.googleapis.com")
        path = "projects/example.com:proj/locations/us/apps/a/sessions/s1234"
        assert connector.bidi_session_metadata(path) == (
            (
                "x-goog-request-params",
                "config.session=projects/example.com%3Aproj/locations/us/apps/a/sessions/s1234",
            ),
        )


class TestDiagnostics:
    def test_startup_line_shows_endpoint_and_setting(self, gecx_config, caplog):
        with caplog.at_level(logging.INFO, logger=LOGGER):
            _connector(gecx_config, api_endpoint="ces.googleapis.com")
        line = next(
            r.getMessage() for r in caplog.records if "GECXConnector initialized" in r.getMessage()
        )
        assert "endpoint=ces.googleapis.com" in line
        assert "bidi_session_routing_header_enabled=True" in line

    @pytest.mark.parametrize(
        "status",
        [
            grpc.StatusCode.UNIMPLEMENTED,
            grpc.StatusCode.NOT_FOUND,
            grpc.StatusCode.PERMISSION_DENIED,
            grpc.StatusCode.UNAUTHENTICATED,
            grpc.StatusCode.UNAVAILABLE,
        ],
    )
    def test_status_is_the_grpc_name_for_google_errors(self, status):
        error = google_exceptions.from_grpc_status(status, "server text")
        assert _stream_error_status(error) == status.name
        assert _stream_error_details(error) == "server text"

    def test_status_and_details_for_a_raw_grpc_error(self):
        class RawRpcError(Exception):
            def code(self):
                return grpc.StatusCode.UNIMPLEMENTED

            def details(self):
                return "Method not found"

        assert _stream_error_status(RawRpcError()) == "UNIMPLEMENTED"
        assert _stream_error_details(RawRpcError()) == "Method not found"

    def test_other_errors_and_long_details(self):
        assert _stream_error_status(ValueError("x")) == "unknown"
        assert _stream_error_details(ValueError("x")) == "none"
        long_error = google_exceptions.from_grpc_status(grpc.StatusCode.INTERNAL, "x" * 2000)
        assert len(_stream_error_details(long_error)) == 503

    def test_stream_failure_ends_the_session_and_logs_the_cause(self, gecx_config, caplog):
        connector = _connector(gecx_config, api_endpoint="ces.googleapis.com")
        connector.session_client.bidi_run_session.side_effect = (
            google_exceptions.from_grpc_status(grpc.StatusCode.UNIMPLEMENTED, "no route")
        )
        with caplog.at_level(logging.ERROR, logger=LOGGER):
            session = _run_stream(connector)
        assert session.is_terminal
        line = next(
            r.getMessage() for r in caplog.records if "gecx_stream_error" in r.getMessage()
        )
        assert "endpoint=ces.googleapis.com" in line
        assert "routing_header=True" in line
        assert "error_type=MethodNotImplemented" in line
        assert "status=UNIMPLEMENTED" in line
        assert "details=no route" in line
