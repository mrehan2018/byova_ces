# Update: use the global CES endpoint (`ces.googleapis.com`)

By default the gateway connects to the regional CES endpoint for your app's location, for example `ces.us.rep.googleapis.com`. This update adds an option to connect to the global endpoint `ces.googleapis.com` instead.

The option is **off by default**. A gateway that does not set it behaves exactly as before.

## Why a code change was needed

Pointing `api_endpoint` at `ces.googleapis.com` is not enough by itself. The global endpoint needs to know the location of the session before the call audio starts, and Google's client library does not send that for the streaming call (`BidiRunSession`). With the new option on, the connector sends the session path in the `x-goog-request-params` header when it opens the stream, so Google can route the call.

## What changes

One code file: **`src/connectors/gecx_connector.py`**, 5 small edits. No other file, no new package, no change to audio, speech detection, timing, parameters or call handling.

| Edit | Where in the file | What it does |
|---|---|---|
| 1 | `GECXConnector.__init__` | Reads the new setting `bidi_session_routing_header_enabled` (default `false`) |
| 2 | `GECXStreamingSession._run_stream` | When the setting is on, sends `x-goog-request-params: config.session=<session path>` with `BidiRunSession` |
| 3 | `GECXStreamingSession._run_stream` | The error line `gecx_stream_error` now also shows the endpoint, the error type, the status and the details |
| 4 | `GECXConnector.__init__` | The start-up line now shows the endpoint in use and whether the setting is on |
| 5 | New helper `_exception_diagnostic` | Reads the status and details from a Google or gRPC error for edit 3 |

The new setting:

| Setting | Default | What it does |
|---|---|---|
| `bidi_session_routing_header_enabled` | `false` | When `true`, the session path is sent as a routing header with the streaming call |

**Copying the file also brings the 20 November update** (automatic parameter passing, [UPDATE_DYNAMIC_PARAMETERS.md](UPDATE_DYNAMIC_PARAMETERS.md)) if you have not installed it yet. Those settings stay off until you set them in `config.yaml`, so nothing changes for your calls.

## Install

```bash
# 1. get the update and back up
cd /tmp/byova_ces && git pull            # or: cd /tmp && rm -rf byova_ces && git clone https://github.com/mrehan2018/byova_ces.git
GW=/home/administrator/byova-dialogflow-agent
B=$GW/backups/pre-global-routing-$(date +%Y%m%d-%H%M%S); mkdir -p $B
cp -p $GW/src/connectors/gecx_connector.py $GW/config/config.yaml $B/
echo "backup in $B"

# 2. copy the updated connector
cp /tmp/byova_ces/src/connectors/gecx_connector.py $GW/src/connectors/

# 3. check (must print 1, then "syntax OK")
grep -c "def _exception_diagnostic" $GW/src/connectors/gecx_connector.py
python3 -m py_compile $GW/src/connectors/gecx_connector.py && echo "syntax OK"
```

If your `gecx_connector.py` already has the 20 November update and you prefer a patch to a file copy, use `patches/global-endpoint-routing.patch` in place of step 2:

```bash
cd $GW && patch -p1 --dry-run < /tmp/byova_ces/patches/global-endpoint-routing.patch && patch -p1 < /tmp/byova_ces/patches/global-endpoint-routing.patch
```

## Config for the global endpoint

In `config.yaml`, in your CES connector block under `config:` (same level as `language_code`), add both lines:

```yaml
      api_endpoint: "ces.googleapis.com"
      bidi_session_routing_header_enabled: true
```

Both are needed:

- `api_endpoint` sends the call to the global host.
- `bidi_session_routing_header_enabled` adds the session path that Google uses to route it.

Do not put a session path in `config.yaml`. The connector builds it for every call, in this form:

```text
x-goog-request-params: config.session=projects/PROJECT/locations/us/apps/APP_ID/sessions/SESSION_ID
```

Then **restart the gateway** and place one test call.

## Check after the test call

```bash
grep -E "GECXConnector initialized|gecx_stream_error" $GW/logs/gateway.log | tail -10
```

| Line | Meaning |
|---|---|
| `GECXConnector initialized endpoint=ces.googleapis.com bidi_session_routing_header_enabled=True ...` | The gateway started with the global endpoint and the header on |
| No `gecx_stream_error` line for the call | The stream opened and ran normally |
| `gecx_stream_error ... endpoint=... error_type=... status=... details=...` | The call to Google failed. `status` and `details` are Google's answer |

How to read a failure:

| `status` | Likely cause |
|---|---|
| `UNIMPLEMENTED` or `NOT_FOUND` | The call was not routed. Check that both config lines are present and the gateway was restarted |
| `PERMISSION_DENIED` or `UNAUTHENTICATED` | Sign-in or role problem, not the endpoint |
| `UNAVAILABLE` or `DEADLINE_EXCEEDED` | Network path to the host (firewall, proxy, DNS) |

## Go back to the regional endpoint

To stop using the global endpoint without removing the code, delete the two lines from `config.yaml` (or set them as below) and restart:

```yaml
      api_endpoint: "ces.us.rep.googleapis.com"
      bidi_session_routing_header_enabled: false
```

Replace `us` with your CES location. With both lines removed, the connector uses `ces.<location>.rep.googleapis.com` as before.

## Undo

```bash
cp -p $B/gecx_connector.py $GW/src/connectors/ && cp -p $B/config.yaml $GW/config/
```

Then restart the gateway.

## How it was tested

- 4 new tests in `verification/tests/test_byova_global_endpoint_routing.py`: with the setting off (the default) the streaming call gets no extra metadata; with it on it gets exactly one `x-goog-request-params` entry holding the session path; the setting is read from the config; a failed stream ends the session and logs the endpoint and status.
- The 18 tests for automatic parameter passing still pass.
- The header matches what Google's own client library (`google-cloud-ces` 0.7.4) sends for the non-streaming form of the same call (`config.session`). For the streaming call the library sends no routing header, which is why the option is needed.
- Live: the update was installed on a CVP / VVB gateway with both config lines set, and CES calls completed through `ces.googleapis.com`.
- Not tested: a location other than `us`, and long-running load on the global endpoint.
