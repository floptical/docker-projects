# Local LLM Stack (`llama.cpp` + SearXNG + `mcp-searxng`)

Managed via **Podman Quadlets** (hardlinked into `~/.config/containers/systemd/`), tuned for the **Intel Arc A310 (4 GB VRAM)** via Vulkan.

## Services

| Unit | Image | Port | Purpose |
| :--- | :--- | :--- | :--- |
| `llama.service` | `ghcr.io/ggml-org/llama.cpp:server-vulkan` | `8086` (`https://ai.roland.computer`) | OpenAI-compatible API + built-in Llama Chat WebUI |
| `mcp-searxng.service` | `docker.io/isokoliuk/mcp-searxng:latest` | `32123` (`https://ai.roland.computer/mcp`) | Streamable HTTP MCP server (`searxng_web_search`, `web_url_read`) |
| `searxng.service` | `docker.io/searxng/searxng:latest` | `8087` (`http://searxng:8080`) | Self-hosted metasearch backend |
| `ai-network.service` | — | — | Shared Podman network (`ai-net`) |

## Models & Browser Switching

`llama-server` runs in **router mode** (`--models-dir /models --models-max 1`), so any `.gguf` placed in `models/` appears in the Llama Chat model selector and swaps automatically in/out of the Arc A310's 4 GB VRAM (`-c 16384 -fa on -ctk q8_0 -ctv q8_0 -ngl 99`):

- `Ternary-Bonsai-2-9B-Q2_0.gguf` (2.4 GiB)
- `gemma-4-E2B-it-Q3_K_M.gguf` (2.4 GiB)
- `Qwen3.5-4B-Q4_K_S.gguf` (2.4 GiB)
- `Ministral-3-3B-Instruct-2512-UD-Q4_K_XL.gguf` (2.0 GiB)
- `Phi-4-mini-instruct-Q4_K_M.gguf` (2.3 GiB)

- **Pre-configured UI defaults (`ui-config.json`):** Automatically enables MCP (`enableMcp: true`), seeds the SearXNG MCP server (`https://ai.roland.computer/mcp`), and sets a tool-aware system prompt.

## Common Commands

```bash
# Status
systemctl --user status llama.service mcp-searxng.service searxng.service

# Restart (e.g. after editing llama.container or ui-config.json)
systemctl --user daemon-reload
systemctl --user restart llama.service

# Stop / start full stack
systemctl --user stop llama.service mcp-searxng.service searxng.service
systemctl --user start llama.service

# Logs
journalctl --user -u llama.service -f
journalctl --user -u mcp-searxng.service -f
```
