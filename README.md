<p align="center"><img src="assets/echo.webp" width="320" alt="Echo, illustrated by Gaia"></p>

# Echo

Address a Hermes agent by name from a Pebble Index 01 ring. Echo verifies the signed webhook, transcribes the recording locally with Parakeet, and routes it directly to the selected agents. This is a development preview; start in dry-run mode.

The Hermes Python gateway loads `plugin.yaml` and `register(ctx)`. The adapter starts one isolated Python worker, keeps Parakeet warm, and listens only on `127.0.0.1`. No intermediate agent inference. No delivery by default.

## Local setup

Use a separate Python 3.12 environment with `pip install -r requirements.txt` for the worker. Install ffmpeg on the host. Put `nemo128.onnx`, `encoder-model.int8.onnx`, `decoder_joint-model.int8.onnx` and `vocab.txt` from [the Parakeet TDT v3 export](https://huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx) together outside the repository. Check model licensing before redistributing. The decoder uses its own greedy subword score adjustments, not NeMo GPU-PB.

Install as `plugins/echo` in a disposable Hermes home, explicitly enable the plugin, and set a random `ECHO_SIGNING_SECRET` through that profile's secret store. Example platform settings (replace placeholders):

```yaml
platforms:
  echo:
    enabled: true
    extra:
      port: 8976
      python: /absolute/path/to/worker/bin/python
      model: /absolute/path/to/model
      dry_run: true
      default_agent: Atlas
      default_thread: new
      agents:
        Atlas: {url: 'http://127.0.0.1:8100', key_env: ATLAS_API_KEY}
        Nova:
          url: 'http://127.0.0.1:8200'
          key_env: NOVA_API_KEY
          thread: main
          bot_chat_id: REPLACE_WITH_VERIFIED_CANONICAL_BOT_CHAT_ID
```

[Recording only webhook](https://developer.repebble.com/index-01/webhooks/): POST `/index` with **Sign requests** enabled and the same signing secret. No bearer header. Echo requires Index v1 HMAC-SHA256 over the signed metadata and raw multipart body, a timestamp within five minutes and a body under 12 MiB. Successful delivery IDs are cached in memory for 11 minutes per running instance; restarting clears this cache. Use authenticated HTTPS ingress for a phone; do not expose the listener directly. Dry runs return a transcript and targets; test events never dispatch. Keep responses private.

Only an explicit boolean `dry_run: false` submits runs, concurrently per recipient. Use separate authorized credentials for each target. A new run omits session ID; `main` requires the target's verified Bot Chat ID, not an arbitrary Desktop thread. Echo does not discover or create Bot Chats. Verify IDs again after a reset. The server controls idempotency retention. A failed request may have partially delivered. Live mode returns run IDs, not answers or push notifications. Check the destination's `/v1/runs/{run_id}` for results.

Routing recognizes leading names, greetings, lists and simple ask phrases. Other speech uses the configured default. It does not resolve arbitrary mid-sentence intent.

## Checks

Run `python -m unittest test_echo test_delivery` with aiohttp. Set `ECHO_SAMPLE`, `ECHO_EXPECT`, `ECHO_MODEL` and comma-separated `ECHO_NAMES` for `test_speech` using the worker interpreter. For `test_gateway`, use Hermes Python with a disposable HOME and HERMES_HOME, the plugin enabled, `ECHO_GATEWAY_TEST=1`, `ECHO_PYTHON`, throwaway `ECHO_SIGNING_SECRET` and `ECHO_TEST_DESTINATION`, plus the recording variables. Use a recording mentioning the expected name but not addressing it. The local receiver rejects submissions intentionally, so this verifies the request boundary, not actual agent execution.