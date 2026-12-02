# Team setup: run the AI-SRE demo on your own laptop

Takes about 30-45 minutes the first time (mostly downloads). Written for macOS; Windows notes at the end.

## 0. What you need from Vikrant (ask privately - WhatsApp/DM, never in the repo or a chat with AI)
- An invite to the GitHub repo **VikrantSainiNangal/AI-SRE** (you need *write* access, accept the email invite).
- The **read-only GitHub token** (`github_pat_...`) - used by the agent to read commits and CI runs.
  It is read-only and limited to this one repo, so sharing it inside the team is fine.
  (GitHub does not let you create a fine-grained token for a repo you don't own.)
- The **LLM API key** from the institute (optional - the demo works without it, reports are then code-only).

## 1. Install the software (once)
Open Terminal and run:
```bash
cd ~/Documents
curl -fsSL https://raw.githubusercontent.com/VikrantSainiNangal/AI-SRE/main/planning/setup_mac.sh -o setup_mac.sh || true
```
If that download fails (private repo), ask Vikrant for `setup_mac.sh` and save it in Documents. Then:
```bash
bash ~/Documents/setup_mac.sh
```
- Type your Mac password when asked (nothing shows while typing - normal).
- Accept the Docker Desktop licence when it opens.
- Re-run the script if anything stops half-way; it skips what is already installed.
It installs: Homebrew, Git, GitHub CLI, Python 3.12, jq, Docker Desktop, VS Code (+ Claude Code, Python, Mermaid, Docker extensions), Claude Code CLI.

## 2. Log in to GitHub (once)
```bash
gh auth login                               # GitHub.com -> HTTPS -> Yes -> Login with a web browser
gh auth refresh -h github.com -s workflow   # extra permission needed to push the demo's CI file
```
```bash
git config --global user.name  "Your Name"
git config --global user.email "the-email-on-your-github-account"
```

## 3. Get the project (once)
```bash
cd ~/Documents && gh repo clone VikrantSainiNangal/AI-SRE && cd AI-SRE
make setup          # creates .venv, installs Python packages, creates properties.env
code .              # opens VS Code
```

## 4. Fill in properties.env (once)
In VS Code open `properties.env` (top level of the project) and set only these two lines:
```
GITHUB_TOKEN=github_pat_...        # read-only token from Vikrant
LLM_API_KEY=...                    # institute key; leave the placeholder to run without LLM
```
Leave everything else as it is. Save with Cmd+S. `properties.env` is git-ignored - it never goes to GitHub.

## 5. Run the demo (every time)
Open Docker Desktop first and wait until the whale icon in the menu bar is steady. Then in VS Code: Terminal -> New Terminal.

| Terminal tab | Command | What you should see |
|---|---|---|
| 1 | `git pull` then `make demo` | containers start; wait ~2 min for traffic |
| 2 | `make agent` | a table with ✅ for metrics, logs, traces, scm, kb (llm ✅ only with a key). Leave running. |
| 3 | `make fault F=payment-5xx` | a "bad commit" is pushed, CI runs, payment is redeployed |
| - | wait ~2 min | new file(s) in `reports/` naming **payment** and the injected commit |
| 3 | `make reset` | fault reverted, shop healthy again |

Other faults: `checkout-4xx`, `inventory-latency`, `payment-cpu` (run `make reset` after each).

Useful pages while the demo runs: Grafana http://localhost:3000 · Jaeger http://localhost:16686 · Prometheus http://localhost:9090 · Alertmanager http://localhost:9093 · Shop http://localhost:8080

## 6. Viewing a report
Open the file in `reports/`. VS Code's built-in preview may not draw the diagram - use the **Markdown Editor** view (top-right of the editor) or open the report on GitHub, which always renders it.

## 7. Shutting down
```bash
# Ctrl+C in the agent tab, then:
make down
```
Then quit Docker Desktop (whale icon -> Quit).

## Team rules (important)
- **Only one person runs `make fault` at a time.** Faults and resets push commits to `main`; two people doing it together will clash. Always `git pull` before a demo.
- **Never commit or paste keys/tokens** (repo, Claude Code, chats). They live only in `properties.env`.
- Before a demo, run `make test` - all tests should pass (no Docker or keys needed).
- Each person owns one area for the viva and keeps a contribution log:
  | Person | Area | Read first |
  |---|---|---|
  | Mrugendra Kulkarni | Product & evaluation | `eval/`, `docs/ARCHITECTURE.md` |
  | Aastha Gupta | Knowledge, memory & tools | `agent/connectors.py`, `knowledge_base/`, `docs/MEMORY_POLICY.md` |
  | Vikrant Saini | Agents & orchestration | `agent/investigator.py`, `agent/report.py` |
  | Neeraj Agarwal | Security & deployment | `docs/THREAT_MODEL.md`, `demo/`, `.github/workflows/`, `tests/` |

## Troubleshooting
| Problem | Fix |
|---|---|
| `make: .venv/bin/python: No such file` | run `make setup` |
| ❌ on metrics/logs/traces | `make demo` not running or Docker Desktop closed; wait 1-2 min after `make demo` |
| ❌ on scm | wrong/expired `GITHUB_TOKEN` in properties.env |
| `make fault` fails at `git push` | `git pull` first; check you accepted the repo invite; re-run `gh auth refresh -s workflow` |
| No report after 3 min | check Alertmanager http://localhost:9093 shows the alert and the agent tab is still running |
| Port already in use | another copy is running: `make down`, then `make demo` again |

## Windows users
`setup_mac.sh` and `make` are Mac/Linux only. On Windows: install **WSL 2 (Ubuntu)**, **Docker Desktop** (WSL integration on), **VS Code** + the WSL extension, then inside the Ubuntu terminal: `sudo apt install -y make git python3.12 python3.12-venv gh jq` and follow steps 2-7 from inside WSL. Ask Vikrant if you get stuck.
