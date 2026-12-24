# Echo on Linux: one sender, one receiver per Hermes account

Use one host and network namespace. Each account's **existing gateway** runs one Echo receiver, not one per profile. A standalone sender authenticates to all receivers over Linux abstract Unix sockets and starts one local transcription worker. Only the sender needs the recording secret, model and worker. Use unprivileged accounts throughout.

From a trusted Echo checkout run `python3 setup_echo.py` with Python 3.11+ and PyYAML. If needed, create a private venv outside the checkout and install `PyYAML` there. Prompts go to stderr; stdout is one YAML document. The helper neither reads Hermes settings nor installs, starts, backs up or edits anything. Never enter secret values. Use a **new** output path: shell redirection can truncate an existing file even if you cancel. The examples use Bash `noclobber` to prevent that.

## 1. Prepare each receiver

1. As each participating login, run `id -u`. Record which UID belongs to the sender and which to each gateway. A receiver checks the **sender's** UID; the sender checks each **receiver's** UID. Choose a unique channel per gateway (1–64 ASCII letters, digits, `_` or `-`). Key names uppercase the channel and turn hyphens into underscores; avoid collisions.
2. Confirm the gateway's account-level `HERMES_HOME`, not a named profile. Make a private dated backup of its config, secret settings and any existing Echo installation outside Git before changing anything. Install a reviewed copy of this checkout as `$HERMES_HOME/plugins/echo` (with `plugin.yaml` directly inside), owned by that account. Do not overwrite an existing install or load another login's writable code. Enable `echo` in the account's Hermes plugin settings, preserving other enabled plugins.
3. Run the following from the checkout and choose `receiver`:

   ```bash
   (umask 077; set -C; python3 setup_echo.py > "$HOME/echo-receiver.merge.yaml")
   ```

   Review the snippet. Use the account's `hermes config edit` to merge **only** `platforms.echo`, not a second `platforms` key. Reconcile any old Echo settings rather than mixing sender and receiver options. Set the gateway's `ECHO_ALLOWED_USERS` to the exact `sender_id` you chose (default `ring`), not a wildcard. Provision a fresh random bridge secret in the gateway's account-level secret store under the printed `key_env` name. Transfer that same value privately to the sender. Use different secrets per link, e.g. 32 random bytes encoded as hex. Never put values in YAML, shell history, service units or Git.
4. The spoken `default_name` routes to this account's default profile. `auto_profiles` defaults to **false**. With multiplex routing, keep explicit `gateway.profile_routes` for a limited set of served profiles. For example, append this list item under `gateway.profile_routes` to address the served profile `nova`:

   ```yaml
   - {platform: echo, chat_id: Nova, profile: nova}
   ```

   Choose `yes` only to expose **all** served named profiles, including newly served profiles. This does not start profiles. Keep destination names unique across all accounts, even ignoring case. Restart each affected gateway through its normal supervisor and verify existing platforms still work.

## 2. Prepare the sender and worker

Use the Hermes Python interpreter with the gateway modules, aiohttp and either ruamel.yaml or PyYAML available for `serve.py`. If `import gateway` fails, set `PYTHONPATH` to the Hermes source checkout in both the shell and service environment. The launcher discovers the plugin but does not run a second full gateway. Use a separate Python 3.12 venv for the worker. From the checkout, with fresh paths:

```bash
umask 077
sender_home="$HOME/.local/share/echo/sender-home"
mkdir -p "$HOME/.config/echo" "$sender_home/plugins"
ln -sT "$PWD" "$sender_home/plugins/echo"
(set -C; printf 'plugins:\n  enabled: [echo]\n' > "$sender_home/config.yaml")
python3.12 -m venv "$HOME/.local/share/echo/worker"
"$HOME/.local/share/echo/worker/bin/python" -m pip install -r requirements.txt
PATH=/usr/bin:/bin command -v ffmpeg
```

The worker must find `ffmpeg` on that restricted PATH. If missing, arrange for it to be installed before continuing. Place `nemo128.onnx`, `encoder-model.int8.onnx`, `decoder_joint-model.int8.onnx` and `vocab.txt` from the [Parakeet TDT v3 export](https://huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx) together in a private directory outside Git. Review the model license.

```bash
(set -C; python3 setup_echo.py > "$HOME/.config/echo/sender.yaml")
```

Choose `sender`. Enter each channel and receiver UID, then a blank channel to finish. Supply absolute worker Python and model paths (expand `~` yourself), an unused port and the exact fallback name. The helper checks paths, not model contents, socket availability or remote names. The resulting flat YAML starts with `dry_run: true` in effect.

Create `~/.config/echo/sender.env` privately, mode `0600`, one `NAME=value` per line without `export`. Include each generated bridge variable with the matching receiver secret, plus a separate `ECHO_SIGNING_SECRET` matching the signed Index webhook. Use the isolated sender home above. With those variables **already exported**, the foreground command is:

```bash
HERMES_HOME="$HOME/.local/share/echo/sender-home" /absolute/path/to/hermes/bin/python /absolute/path/to/echo/serve.py /absolute/path/to/sender.yaml
```

## 3. Optional systemd user service

Stop any foreground sender first. Create `~/.config/systemd/user/echo-sender.service` under the sender login. Replace both absolute executable/script paths below; `%h` is this login's home. Keep receivers and sender in the same network namespace.

```ini
[Unit]
Description=Echo recording sender

[Service]
Environment=HERMES_HOME=%h/.local/share/echo/sender-home
EnvironmentFile=%h/.config/echo/sender.env
ExecStart=/absolute/path/to/hermes/bin/python /absolute/path/to/echo/serve.py %h/.config/echo/sender.yaml
UMask=0077
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target
```

```bash
systemctl --user daemon-reload
systemctl --user start echo-sender.service
systemctl --user status echo-sender.service
```

Start receivers first. Sender startup performs authenticated discovery; check both UIDs and bridge variables on failure. Restart the sender after changing its configuration, not for agent roster changes. Follow [Connect the ring](../README.md#connect-the-ring) to verify signing and dry-run targets before enabling delivery. Test a destination on each receiver and the fallback. Gateway delivery uses new threads. Enable automatic startup with `systemctl --user enable echo-sender.service` if desired.

## Rollback and tests

Disable the webhook, then `systemctl --user disable --now echo-sender.service` (or stop the foreground process). Remove only the unit you created and run `systemctl --user daemon-reload`. Restore each receiver's previous plugin, settings and secret entries from its private backup, preserving unrelated subsequent edits. Restart and check each gateway and its other platforms. Revoke unused secrets. Remove dedicated sender files, venv and model only if no longer needed.

Run `python3 -B -m unittest -v test_setup` from the checkout. Tests feed answers to the real CLI in temporary homes, with stand-in model files and no Hermes services, secrets, audio or network.
