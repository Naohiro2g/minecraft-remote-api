# minecraft-remote-api

**🌐 Languages:** [日本語 (SSOT)](../README.md) | **English**

The official Python Client / API package for [mc-remote](https://mc-remote.com/) (Minecraft Remote). Write Python Build Code to program and automate construction in worlds such as Minecraft Sandbox and .NET Sandbox.

🏠 **Official Website**: [mc-remote.com](https://mc-remote.com/)

> [!NOTE]
> **🌐 Language Policy**
> This repository maintains its canonical root [README.md](../README.md) in Japanese as the Single Source of Truth (SSOT) for system design, while localized README editions (`README_L10N/README.<locale>.md`) are rolling out anchored on reviewed English. Multi-language contributions in Issues and Pull Requests are always welcome — see our [Language Policy](https://github.com/Naohiro2g/mc-remote-knowledge/blob/main/LANGUAGE_POLICY.md) for details.

---

## Quickstart (Up and Running in 3 Minutes)

Prerequisite: [uv](https://docs.astral.sh/uv/getting-started/installation/) must be installed. Python itself will be installed automatically by `uv`.
For the target Sandbox, use a Minecraft Sandbox Server running a compatible [McRemote](https://github.com/Naohiro2g/McRemote/releases) plugin, a Public .NET Sandbox Server, or a local Sandbox.

### Step 1: Create a project and add the package

```bash
uv init --python 3.13 mc-hello
cd mc-hello
uv add "minecraft-remote-api==2400.2.0"
```

You can pin a specific version as shown above (or install the Current (Latest) version with `uv add minecraft-remote-api`).
To update or roll back an existing environment, see [Update and Rollback Guide (Japanese)](../docs/update-rollback_ja.md).

### Step 2: Write a minimal script (`hello.py`)

Create `hello.py` inside the `mc-hello` folder:

```python
from mc_remote import Minecraft
# Connect to a Sandbox server running on the same PC
mc = Minecraft.create(address="localhost", port=25575)

# Set Build Origin
mc.setBuildOrigin(200, 0, 200)

# Send a chat message
mc.postToChat("Hello, Minecraft from Python!")

# Set player position and view direction
mc.setPos("overworld", 30, 120, 30)  # Moves to (230, 120, 230)
mc.setDirection(-1, -2, -1)

# Place a block
# Placed at (205, 67, 205) relative to the Build Origin.
mc.setBlock(5, 67, 5, "sea_lantern")
```

If the server is on another PC, replace `localhost` with its address.
You can also refer to the [Local PC and LAN Setup Guide](https://mc-remote.com/#lan).
When connecting to Public Minecraft Sandboxes / Public .NET Sandboxes, check the connection addresses and compatible versions on the [Official Website](https://mc-remote.com/).

### Step 3: Run and complete Pairing

```bash
uv run hello.py
```

Paste the `/mcremote pair NNN-NNN` Pairing Command shown in your terminal into the chat of your App (such as Minecraft App or Unity Web App) and press Enter to authenticate. Pairing remains valid for 2 hours. Once `Hello, Minecraft from Python!` appears in chat and a sea lantern lights up at `(205, 67, 205)`, you're good to go.

If a previously saved token from another player remains on a shared PC and causes `permission_denied`, run `uv run mcremote forget <host:port>` (or call `Minecraft.forget(host, port)` in Python) to remove only the local token and pair again.

---

<a id="jupyter"></a>

## Run Line by Line in Jupyter Notebook

You can execute code one line at a time and watch how the Sandbox world responds step by step. Work inside the `mc-hello` folder created in Step 1.

### Using VS Code

1. Add the Jupyter kernel required to run notebooks as a development dependency:

   ```bash
   uv add --dev ipykernel
   ```

2. Install the "Jupyter" extension (Microsoft) in VS Code and open the `mc-hello` folder.
3. Create a notebook such as `hello.ipynb`, click **Select Kernel** in the top right → **Python Environments**, and choose the `.venv` inside `mc-hello`.
4. Split the code from `hello.py` across cells and run them one by one. The `/mcremote pair NNN-NNN` Pairing Command will appear in the cell output.

### Using JupyterLab

```bash
uv add --dev jupyterlab
uv run jupyter lab
```

JupyterLab will open in your browser. Create a new notebook to run code directly inside the `mc-hello` environment.

### Restart the kernel after editing `.py` files

Imported modules are cached inside the kernel (you can inspect `sys.modules` to see what is loaded). Subsequent imports reuse that cache, so edits to your own `.py` files or to `mc_remote` itself will not take effect automatically. After editing a `.py` file, **restart the kernel** to clear the cache.

After restarting the kernel, you will need to re-run your imports and reconnect `mc` to the `mc-remote` server. However, blindly re-running every cell from top to bottom is not recommended.

**Quick ways to restart**

- JupyterLab: Press `Esc`, then press `0` twice.
- VS Code: Click **Restart** at the top of the notebook (you can also bind a keyboard shortcut to it).
- Restart from a cell (JupyterLab):

  ```python
  mc.close()   # Close the connection to the Sandbox
  import os
  os._exit(0)  # Stops the kernel so JupyterLab automatically starts a fresh one
  ```

---

## Structured Learning & Starter Kit (`starter/`)

An official starter kit is provided to keep environment configuration cleanly separated and enable **autocomplete (IntelliSense) for block and item names** in editors such as VS Code:

- **Environment Adapter (`param_mc_remote.py`)**: Separates server connection settings and Build Origin from your Build Code (kept outside Git).
- **Core Set (`mc_remote.mc_constants`) & Live Catalog Projection (`mc_constants`)**: The package bundles a 39-block common core set (`from mc_remote.mc_constants import block, dimension, world_info`), giving you autocomplete even before connecting (such as `ow = world_info.OVERWORLD` and `ow.Y_SEA`). On first connection, it automatically fetches the target server's catalog definition and generates `mc_constants.py` / `.pyi` in the same folder as your running script, enabling typed autocomplete for that Sandbox's blocks, Dimensions, and block states.
- See [`starter/README_ja.md` (Japanese)](https://github.com/Naohiro2g/minecraft-remote-api/blob/main/starter/README_ja.md) for the step-by-step learning progression.

---

## Main Features & Examples

- **Chat & Player Control**: `mc.postToChat()`, `mc.getPos()`, `mc.setPos()`, `mc.getDirection()`, `mc.setDirection()`
- **Placing & Reading Blocks**: `mc.setBlock()`, `mc.getBlock()`, `mc.setBlocks()`
- **Reading & Writing Signs**: `mc.setSign()`, `mc.getSign()`, `mc.updateSignLine()`
- **Effects & Events**: `mc.spawnParticle()`, `mc.strikeLightning()`, `mc.pollEvents()` (e.g., detecting pickaxe block hits)
- **Fast Build Modes**: `DEBUG` (step-by-step), `TRACE` (observable speed), `FAST` (high-speed building)

You can also search and pose entities, set particle colors and targets, and play sounds.
See [Examples for Entities, Particles, Sounds & 3D Graphs (Japanese)](../docs/python-examples_ja.md).
`from mc_remote import Minecraft` works out of the box, and `pygame` can be added when needed via `uv add pygame-ce`.
The package's optional extra is `pygame`. In the [Windows 11 Installation Guide (Japanese)](../docs/windows-install_ja.md), you can install from PyPI without Git and get all the way to JupyterLab.

Look up Python methods, arguments, and return values by task in the [Python Client API Reference (Draft, Japanese)](../docs/python-api-reference_ja.md).
Server operations and the JSON-RPC arguments/responses visible in WireScope are documented in the [Protocol API Reference](https://mc-remote.com/api/).
In Python, `mc.playSound(...)` corresponds to `world.playSound` in that reference. Refer to the examples for exact Python argument usage.

---

## Package Info & Supported Environments

- **Package Name**: `minecraft-remote-api` (import name: `mc_remote`)
- **Version in this source**: `2400.2.0` (Protocol `24.0.0`). Check [PyPI](https://pypi.org/project/minecraft-remote-api/) and [GitHub Releases](https://github.com/Naohiro2g/minecraft-remote-api/releases) for published releases.
- **Supported Python**: 3.10–3.13 (3.13 recommended)
- **Supported Sandboxes**: Minecraft Sandbox (Java Edition 1.21.11 / 26.3), .NET Sandbox, etc. supporting Protocol 24.0.0
- **Connection Targets**:
  - Public Minecraft Sandbox Server: `sb.mc-remote.com:25575` (check the [Official Website](https://mc-remote.com/) for Public .NET Sandboxes and other public servers)
  - Self-hosted Server: Run a PaperMC server with the [McRemote plugin](https://github.com/Naohiro2g/McRemote) installed
- **Community & Support**: `#mc-remote-chat` channel on the [Discord server](https://discord.gg/xUqhhqWsuS)

---

## Related Projects & Design Philosophy

- **Official Project Website**: [mc-remote.com](https://mc-remote.com/) (learning overview, browser Scratch editor, development roadmap)
- **Knowledge Base & Design SSOT**: [Naohiro2g/mc-remote-knowledge](https://github.com/Naohiro2g/mc-remote-knowledge)
  - Python Client design specs: [`12-python-client/`](https://github.com/Naohiro2g/mc-remote-knowledge/tree/main/12-python-client)
  - Protocol specs: [`10-protocol/`](https://github.com/Naohiro2g/mc-remote-knowledge/tree/main/10-protocol)
  - Decision log: [`00-hub/DECISIONS_ja.md`](https://github.com/Naohiro2g/mc-remote-knowledge/blob/main/00-hub/DECISIONS_ja.md)

---

## Developer Info & Licenses

### Setting Up a Development Environment (`uv`)

```bash
git clone https://github.com/Naohiro2g/minecraft-remote-api.git
cd minecraft-remote-api
uv sync
```

If you previously used `pyenv`, `pip`, or `Poetry`, see the [Migration Guide to uv (Japanese)](https://github.com/Naohiro2g/minecraft-remote-api/blob/main/docs/migrate-to-uv_ja.md).

### Licenses

- Python Client source code: **MIT License**
- Bundled WireScope browser app (`@mc-remote/live`): **AGPL-3.0-only**
  - Source is hosted in [minecraft-remote-tooling](https://github.com/Naohiro2g/minecraft-remote-tooling/tree/main/packages/live). The exact source commit for each release is recorded in the bundled manifest and the `WireScope Source` field of package metadata.
  - See [GitHub Releases](https://github.com/Naohiro2g/minecraft-remote-api/releases) and [`LICENSE`](https://github.com/Naohiro2g/minecraft-remote-api/blob/main/LICENSE) for source code, license terms, and asset hash verification data.
