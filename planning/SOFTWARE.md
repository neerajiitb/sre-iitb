# Software required on your Mac

All of these are installed by `setup_mac.sh` (one command). Python libraries are installed later by the project itself (`pip install -r requirements.txt`) — nothing to do by hand.

| # | Software | Why it is needed | Installed by | Check it works |
|---|----------|------------------|--------------|----------------|
| 1 | Xcode Command Line Tools | Compilers + git that macOS needs for everything else | setup_mac.sh | `xcode-select -p` |
| 2 | Homebrew | Mac package manager used to install the rest | setup_mac.sh | `brew --version` |
| 3 | Git | Version control; the agent reads commits/diffs | setup_mac.sh | `git --version` |
| 4 | GitHub CLI (`gh`) | Log in to GitHub, create repo, create the read-only token | setup_mac.sh | `gh auth status` |
| 5 | Python 3.12 | Language of the agent and demo services | setup_mac.sh | `python3.12 --version` |
| 6 | jq | Pretty-prints JSON when testing APIs | setup_mac.sh | `jq --version` |
| 7 | Docker Desktop (incl. Docker Compose) | Runs demo micro-services, Prometheus, Alertmanager, Loki, Jaeger, Grafana | setup_mac.sh (you accept licence once) | `docker compose version` |
| 8 | Visual Studio Code | Editor | setup_mac.sh | `code --version` |
| 9 | Claude Code (VS Code extension + CLI) | Builds the project from the prompt | setup_mac.sh | `claude --version` |
| 10 | VS Code extensions: Python, Markdown Mermaid, Docker | Run/debug Python, render the block diagram in reports | setup_mac.sh | Extensions tab |

### Runs inside Docker (no install on the Mac)

| Component | Role in the project | URL after `docker compose up` |
|-----------|---------------------|-------------------------------|
| Prometheus | Metrics source + alert rules (5xx, 4xx, P90 latency, CPU) | http://localhost:9090 |
| Alertmanager | Fires the alert webhook to the agent | http://localhost:9093 |
| Loki | Logs source | http://localhost:3100 |
| Jaeger | Traces source + service map | http://localhost:16686 |
| Grafana | Dashboards for the demo shop and the agent | http://localhost:3000 |
| Demo shop (4 FastAPI services + load generator) | The "production" system the agent investigates | http://localhost:8080 |

### Accounts / keys (go in `properties.env`, never committed)

| Item | Where to get it | Access needed |
|------|-----------------|---------------|
| LLM API key | openrouter.ai/keys (or OpenAI / Anthropic console) | — |
| GitHub fine-grained token | GitHub → Settings → Developer settings → Fine-grained tokens | **Read-only**: Contents, Actions, Metadata |

Mac requirements: macOS 13+, 8 GB RAM (16 GB recommended), ~10 GB free disk.
