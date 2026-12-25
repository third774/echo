<img src="assets/echo-banner.webp" width="100%" alt="Echo speaks, sending golden sound waves toward stars across a deep blue sky.">

# Echo

Address a Hermes agent by name from a Pebble Index 01 ring. Echo verifies the signed webhook, transcribes the recording locally with Parakeet, and routes it directly to the selected agents. This is a development preview; start in dry-run mode.

**[Get started → installation, account setup and rollback](docs/setup.md)**

| Deployment | Choose | Credentials |
| --- | --- | --- |
| One agent with an existing Hermes API server | [Direct API](#direct-api-alternative) | That agent’s API key |
| One or more profiles on Linux | [Gateway bridge](docs/setup.md) | One shared secret per receiver |
| Several Linux accounts on the same host | [Gateway bridge](docs/setup.md) | Separate receiver and secret for each account |

## How it works

```text
Index 01 → Pebble app → signed HTTPS POST /index
                       ↓
                  Echo on loopback → local Parakeet worker
                       ↓
                  recipient list → authenticated local gateways → Hermes profiles
```

Say **“Atlas and Nova, what do you think?”** to send the full transcript to both. **“What did Nova say?”** goes to the default agent. Echo recognizes names at the start, simple greetings, lists and phrases like “Can you ask …”. It does not use another LLM to infer intent. An unknown or missed name can go to the default, so choose that agent carefully.

### Automatic names and routing

The Linux bridge requests a fresh roster before each recording. When names change, the running worker replaces its subword boosts before decoding that recording. Routing uses the same names. No timer, per-agent key or model reload is required. Signed test events skip recognition and do not trigger a refresh.

* **Explicit routes (default):** a receiver advertises its `default_name` and enabled, served Echo routes. The route’s `chat_id` is its spoken name. Parked agents are excluded. Changes to gateway YAML must be loaded by Hermes first.
* **Automatic enrollment:** set `auto_profiles: true` alongside `receiver` in the receiver’s `extra` block. After the gateway loads this setting, newly served profiles are eligible automatically. `research-bot` becomes “Research Bot”. Explicit routes take precedence; a disabled route for a profile prevents automatic enrollment. Generated routes live only in memory. Enable this only if the ring is authorized to contact **all current and future served profiles** on that gateway.
* An unreachable receiver, ambiguous roster or missing default fails the recording instead of routing against a partial list. Duplicate names across accounts need distinct aliases. Removing an agent removes its boost; it does not reserve that name forever.

Bridge deliveries create new threads. The `runs` response contains per-recipient **delivery IDs**, not Hermes API run IDs. HTTP success means accepted for processing, not that an answer is ready. The ring webhook does not push answers back. The receiver keeps reply fragments available to its authenticated local client via `op: result` for 11 minutes. Hermes may retain the conversation under its own settings.

## Connect the ring

1. Start in dry run. Echo listens only on `127.0.0.1`, port `8976` by default. For a phone on the same tailnet, one option is `tailscale serve --bg --https=9446 http://127.0.0.1:8976` on an unused port. Use Serve, not public Funnel. Keep the phone connected to the tailnet.
2. In **Index 01 → Webhook**, choose the gesture and **Recording only**. Use `https://<your-tailnet-host>:9446/index` with no trailing slash. Enable **Sign requests** and copy the sender’s `ECHO_SIGNING_SECRET` into the signing field. No Authorization header is needed.
3. **Send test event** should return 200. Then try a real recording; in dry run the response contains `transcript` and `targets` without contacting an agent for inference. Protect those responses like private messages.
4. Confirm the intended recipients, then set `dry_run: false`, restart the sender and try a harmless question. Check the destination conversation, not just the HTTP status.

[Webhook protocol](https://developer.repebble.com/index-01/webhooks/): Echo verifies Index v1 HMAC-SHA256 over the signed metadata and original multipart bytes. The timestamp must be within five minutes and the body under 12 MiB. Duplicate successful delivery IDs are suppressed for 11 minutes in memory. A restart clears this cache; a failed multi-agent request may have partially delivered.

### Privacy and troubleshooting

Audio goes from the phone to Echo and is decoded locally with ffmpeg and ONNX Runtime. Echo does not archive recordings. The gateway bridge checks Linux peer UIDs and authenticates requests with HMAC over local Unix sockets. Only transcripts go to the selected agents; their configured providers and tools may send data off-host. Keep signing and receiver credentials separate and outside Git.

| Symptom | Check |
| --- | --- |
| 404 | Use `/index`, not `/` or `/index/`. Verify proxy port and path. |
| 401 | Check signing secret, phone/server clocks, and proxy handling of the raw body and Index headers. |
| 200 but no conversation | Test events never dispatch. Check dry run, gateway allowlist, and that a recording actually contains audio. |
| 502 or 503 | Check receiver status, UIDs, matching keys, unique names, served profiles and worker paths. |
| `is_reconnect` error | Update the installed receiver copy as well as the checkout, then restart the gateway. |
| `UnscopedSecretError` | Update the receiver to the version that resolves its key at connection time. Do not bypass profile isolation. |

## Direct API alternative

This mode has a static vocabulary and is independent of the Linux bridge. Use it for a remote API server or to target a verified Bot Chat. Do not combine `agents` with `gateways`.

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

Only an explicit boolean `dry_run: false` submits runs, concurrently per recipient. Use separate authorized credentials for each target. A new run omits session ID; `main` requires the target's verified Bot Chat ID, not an arbitrary Desktop thread. Echo does not discover or create Bot Chats. Verify IDs again after a reset. The server controls idempotency retention. A failed request may have partially delivered. Live mode returns run IDs, not answers or push notifications. Check the destination's `/v1/runs/{run_id}` for results.

## Checks

Run `python -m unittest test_echo test_delivery test_worker test_serve` in the Hermes environment with aiohttp and a YAML reader. For `test_speech`, supply `ECHO_SAMPLE`, `ECHO_EXPECT`, `ECHO_MODEL` and comma-separated `ECHO_NAMES` in the worker environment. For `test_gateway` and `test_bridge`, use disposable `HOME` and `HERMES_HOME`, an enabled Echo plugin, `ECHO_GATEWAY_TEST=1`, `ECHO_PYTHON`, throwaway `ECHO_SIGNING_SECRET` and `ECHO_TEST_DESTINATION`, and the recording variables. Use a clip mentioning the expected name but not addressing it. These tests exercise real recognition, gateway dispatch to a capture handler, vocabulary updates and signed HTTP requests; they do not invoke an LLM.

[MIT license](LICENSE). Model weights are not included.
