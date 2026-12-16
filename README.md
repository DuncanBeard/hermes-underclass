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

1. Install the plugin in the active profile:

   ```sh
   hermes plugins install DuncanBeard/hermes-underclass
   ```

2. Set these variables in the active profile's `.env` file (`~/.hermes/.env` by default).
   Use the Underclass proxy key, not the web UI token or a subscription credential.
   Omit the second line for a local server on the default port. For a remote server,
   use HTTPS and include `/v1`.

   ```dotenv
   UNDERCLASS_PROXY_KEY=replace-with-your-proxy-key
   UNDERCLASS_BASE_URL=http://127.0.0.1:8080/v1
   ```

3. Restart the Hermes backend. Open the Desktop model picker and refresh the list.
   Select a model under **Underclass**. A cold picker may be empty until Hermes finishes
   its first catalog request. Hermes can keep its last cached list if the proxy is offline.

## Manual installation

To install from a checkout instead of using the command in step 1, run one of the
following from the repository root. If you use a non-default profile, set `HERMES_HOME`
to its directory first.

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

Then follow steps 2 and 3 above to configure the profile and restart Hermes.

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

The test uses a temporary Hermes home and a loopback proxy. It checks the picker and
streams two fixture replies through the Hermes CLI. Omit `--chat` to skip the CLI calls.
Neither check needs a subscription.
