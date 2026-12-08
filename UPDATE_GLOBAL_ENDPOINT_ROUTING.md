# Update: use the global CES endpoint (`ces.googleapis.com`)

By default the gateway connects to the regional CES endpoint for your app's location, for example `ces.us.rep.googleapis.com`. This update adds an option to connect to the global endpoint `ces.googleapis.com` instead.

Nothing changes unless you set `api_endpoint` to the global host. A gateway on the regional endpoint behaves exactly as before.

## Why a code change was needed

Pointing `api_endpoint` at `ces.googleapis.com` is not enough by itself. The global endpoint needs to know the location of the session before the call audio starts, and Google's client library does not send that for the streaming call (`BidiRunSession`). When the endpoint is the global host, the connector now sends the session path in the `x-goog-request-params` header when it opens the stream, so Google can route the call.

## What changes

One code file: **`src/connectors/gecx_connector.py`**, 117 lines added and 3 replaced, in 6 places. No other file, no new package, no change to audio, speech detection, timing, parameters or call handling.

| Edit | Where in the file | What it does |
|---|---|---|
| 1 | `GECXConnector.__init__` | Works out the endpoint in use and whether the routing header is needed |
| 2 | New: `_routing_header_setting`, `_uses_global_endpoint` | The header is on for the global host and off for every other endpoint, unless `config.yaml` says `true` or `false`. Warns at start-up if the global host is used with the header switched off |
| 3 | New: `bidi_session_metadata` | Builds the header `x-goog-request-params: config.session=<session path>` with Google's own helper, so the name and the encoding match Google's client |
| 4 | `GECXStreamingSession._run_stream` | Sends that header with `BidiRunSession` |
| 5 | `GECXStreamingSession._run_stream` | The error line `gecx_stream_error` now also shows the endpoint, whether the header was sent, the error type, the gRPC status and the server's message |
| 6 | `GECXConnector.__init__` | The start-up line shows the endpoint in use and whether the header is on |

The optional setting:

| Setting | Default | What it does |
|---|---|---|
| `bidi_session_routing_header_enabled` | Not set: on for `ces.googleapis.com`, off for any other endpoint | `true` or `false` overrides the default |

**If you installed the first version of this update (8 December):** copy the file again as in the steps below. Your `config.yaml` stays as it is, with both lines. The header sent to Google is the same; what changes is the error log, which now shows the gRPC status (for example `UNIMPLEMENTED`) where the first version showed an HTTP name (`NOT_IMPLEMENTED`) and an empty `details`.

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
grep -c "def bidi_session_metadata" $GW/src/connectors/gecx_connector.py
python3 -m py_compile $GW/src/connectors/gecx_connector.py && echo "syntax OK"
```

If your `gecx_connector.py` already has the 20 November update and you prefer a patch to a file copy, use `patches/global-endpoint-routing.patch` in place of step 2:

```bash
cd $GW && patch -p1 --dry-run < /tmp/byova_ces/patches/global-endpoint-routing.patch && patch -p1 < /tmp/byova_ces/patches/global-endpoint-routing.patch
```

## Config for the global endpoint

In `config.yaml`, in your CES connector block under `config:` (same level as `language_code`), add:

```yaml
      api_endpoint: "ces.googleapis.com"
```

That one line is enough: the connector sees the global host and sends the routing header. You can also write the second line, and a config that already has both keeps working unchanged:

```yaml
      bidi_session_routing_header_enabled: true
```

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
| `gecx_stream_error ... endpoint=... routing_header=... error_type=... status=... details=...` | The call to Google failed. `status` is the gRPC status and `details` is Google's message |

How to read a failure:

| `status` | Likely cause |
|---|---|
| `UNIMPLEMENTED` or `NOT_FOUND` | The call was not routed. Check that the line shows `routing_header=True` and that the gateway was restarted after the config change |
| `PERMISSION_DENIED` or `UNAUTHENTICATED` | Sign-in or role problem, not the endpoint |
| `UNAVAILABLE` or `DEADLINE_EXCEEDED` | Network path to the host (firewall, proxy, DNS) |

## Go back to the regional endpoint

To stop using the global endpoint without removing the code, delete the `api_endpoint` line (and the `bidi_session_routing_header_enabled` line, if you added it) from `config.yaml` and restart. The connector then uses `ces.<location>.rep.googleapis.com` as before.

## Undo

```bash
cp -p $B/gecx_connector.py $GW/src/connectors/ && cp -p $B/config.yaml $GW/config/
```

Then restart the gateway.

## How it was tested

- 24 tests in `verification/tests/test_byova_global_endpoint_routing.py`: the regional default sends no extra metadata; the global host sends exactly one `x-goog-request-params` entry holding the session path, with or without the second config line; `true` and `false` override the default; the header is encoded as Google's client encodes it; the error line shows the gRPC status and the server's message.
- The 18 tests for automatic parameter passing still pass, and Cisco's own connector tests give the same result before and after.
- The header matches what Google's own client library (`google-cloud-ces` 0.7.4) sends for the non-streaming form of the same call (`config.session`). For the streaming call the library sends no routing header, which is why the option is needed.
- Live: the first version of this update (8 December) was installed on a CVP / VVB gateway with both config lines set, and CES calls completed through `ces.googleapis.com`. With that config this version sends the identical header. The revised error log and the one-line config have been checked by the tests above, not yet on a live call.
- Not tested: a location other than `us`, and long-running load on the global endpoint.
