# hermes-underclass

This plugin adds the [Underclass](https://github.com/DuncanBeard/underclass-remix) proxy
as a model provider in Hermes Agent. Hermes gets a shortlist from the proxy's
`/v1/models` endpoint. It shows `auto` when available, then the newest version in each
family. GPT has one slot. Claude Opus, Sonnet, and Haiku each have their own.
Gemini Pro and Flash also have separate slots. The plugin compares version numbers in
model IDs, not release dates. It prefers stable, standard variants when versions match.

## Install on the machine running Hermes

Use a Hermes Agent build with `ProviderProfile.api_mode_for_model`. You don't need the
GitHub Copilot plugin. If Desktop connects to WSL or a remote gateway, install the plugin
in that backend's active profile, not on the display machine.

```sh
hermes plugins install DuncanBeard/hermes-underclass --enable
```

## Set up the provider

1. In the same profile, run:

   ```sh
   hermes model
   ```

2. Choose **Underclass (GitHub Copilot and ChatGPT via your proxy)**. Enter the URL
   of your Underclass server. The default is `http://127.0.0.1:8080/v1`. If another
   client already connects to this proxy, use the same host and port as that client.
   For a remote server, use HTTPS.

3. If prompted, enter your Underclass proxy key. Don't use a web UI token or a
   subscription credential. If you change the server address, enter the key again.

4. Select a model from the live list. Hermes saves the URL and key only after you
   choose a model. To use the provider in Desktop, restart the backend and refresh
   the picker.

If you see HTTP 404, check the port and path. The proxy must serve `GET /v1/models`.
HTTP 401 with a key means the proxy rejected it. Check `UNDERCLASS_PROXY_KEY`.

### Configure without the wizard

Set these variables in the active profile's `.env` file. Include `/v1` in
`UNDERCLASS_BASE_URL`. Omit the URL variable if the proxy uses the default address.

```dotenv
UNDERCLASS_PROXY_KEY=replace-with-your-proxy-key
UNDERCLASS_BASE_URL=http://127.0.0.1:8080/v1
```

Hermes can keep its last cached list while the proxy is offline. On a fresh
profile, refresh the model picker after the first catalog request finishes.

With `plugins.isolation: host`, Hermes owns the prompts. Use the full API URL ending
in `/v1`. If you see only `Model name:`, check that the URL and key work for that proxy.

## Manual installation

Run one of these commands from the repository root. If you use a non-default
profile, set `HERMES_HOME` to its directory first.

Bash:

```bash
home="${HERMES_HOME:-$HOME/.hermes}"
mkdir -p "$home/plugins/underclass"
cp __init__.py plugin.yaml "$home/plugins/underclass/"
```

PowerShell:

```powershell
$root = if ($env:HERMES_HOME) { $env:HERMES_HOME } else { "$HOME\.hermes" }
$dest = Join-Path $root "plugins\underclass"
New-Item -ItemType Directory -Force $dest | Out-Null
Copy-Item -Path .\__init__.py, .\plugin.yaml -Destination $dest
```

Then run `hermes model` as described above.

## Select a model outside the shortlist

Pass the exact model ID the proxy advertises. For example, if it lists `gpt-4.1`:

```sh
hermes chat --provider underclass -m gpt-4.1 -q "Reply with OK"
```

The plugin never substitutes a newer model for an explicit choice. Hermes can pin the
current model alongside the shortlist. Leave `model.api_mode` unset so Hermes can switch
between Responses and Chat Completions.

The proxy may advertise Codex models even if the pool has no Codex account.
A listing is not an availability check. Claude Code subscriptions require the official
client, so only Copilot's Claude entries belong in this picker.

## Check the plugin locally

From the repository root, use the Python environment that contains Hermes Agent:

```sh
python tests/hermes_smoke.py --chat
```

The test uses a temporary Hermes home and a loopback proxy. It checks the picker,
URL and key retries, and cancellation. It also streams two fixture replies through
the Hermes CLI. Omit `--chat` to skip the CLI calls.
Neither check needs a subscription.
