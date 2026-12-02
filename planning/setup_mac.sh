#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# AI SRE Agent - one-command setup for macOS (Apple Silicon or Intel)
# Run:   bash ~/Documents/ai-sre-agent/setup_mac.sh
# Safe to re-run: anything already installed is skipped.
# You will be asked for your Mac password once (Homebrew / Docker).
# ---------------------------------------------------------------------------
set -u

ok()   { printf "  \033[32m✔\033[0m %s\n" "$1"; }
step() { printf "\n\033[1;34m==> %s\033[0m\n" "$1"; }
warn() { printf "  \033[33m!\033[0m %s\n" "$1"; }

step "1/8 Xcode Command Line Tools (gives git, make, compilers)"
if xcode-select -p >/dev/null 2>&1; then ok "already installed"
else
  xcode-select --install || true
  warn "A macOS pop-up opened. Click Install, wait for it to finish, then re-run this script."
  exit 0
fi

step "2/8 Homebrew (Mac package manager)"
if ! command -v brew >/dev/null 2>&1; then
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
fi
# make brew available in this shell and future shells
if [ -x /opt/homebrew/bin/brew ]; then BREW=/opt/homebrew/bin/brew; else BREW=/usr/local/bin/brew; fi
eval "$($BREW shellenv)"
grep -q 'brew shellenv' ~/.zprofile 2>/dev/null || echo "eval \"\$($BREW shellenv)\"" >> ~/.zprofile
ok "brew $(brew --version | head -1 | awk '{print $2}')"
brew update >/dev/null 2>&1 || true

step "3/8 Command-line tools: git, GitHub CLI, Python 3.12, jq"
for f in git gh python@3.12 jq; do
  if brew list --formula "$f" >/dev/null 2>&1; then ok "$f already installed"
  else brew install "$f" && ok "$f installed"; fi
done

step "4/8 Docker Desktop (runs the demo micro-services + Prometheus/Loki/Jaeger/Grafana)"
if [ -d "/Applications/Docker.app" ]; then ok "already installed"
else
  brew install --cask docker-desktop 2>/dev/null || brew install --cask docker
  ok "installed"
fi

step "5/8 Visual Studio Code"
if [ -d "/Applications/Visual Studio Code.app" ]; then ok "already installed"
else brew install --cask visual-studio-code && ok "installed"; fi
# 'code' command on PATH
CODE_BIN="/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code"
if ! command -v code >/dev/null 2>&1 && [ -x "$CODE_BIN" ]; then
  mkdir -p "$HOME/bin"; ln -sf "$CODE_BIN" "$HOME/bin/code"
  grep -q 'HOME/bin' ~/.zprofile 2>/dev/null || echo 'export PATH="$HOME/bin:$PATH"' >> ~/.zprofile
  export PATH="$HOME/bin:$PATH"
fi

step "6/8 VS Code extensions (Claude Code, Python, Mermaid preview, Docker)"
if command -v code >/dev/null 2>&1; then
  for ext in anthropic.claude-code ms-python.python bierner.markdown-mermaid ms-azuretools.vscode-docker; do
    code --install-extension "$ext" --force >/dev/null 2>&1 && ok "$ext" || warn "could not install $ext (install it from the Extensions tab)"
  done
else warn "'code' command not found - open VS Code once, then re-run this script"; fi

step "7/8 Claude Code CLI"
if command -v claude >/dev/null 2>&1; then ok "already installed"
else curl -fsSL https://claude.ai/install.sh | bash && ok "installed"; fi

step "8/8 Start Docker Desktop"
open -a Docker 2>/dev/null || true
printf "  waiting for Docker to start (accept the licence pop-up the first time)"
for i in $(seq 1 60); do docker info >/dev/null 2>&1 && break; printf "."; sleep 3; done; echo
docker info >/dev/null 2>&1 && ok "Docker is running" || warn "Docker not ready yet - open Docker Desktop, accept the licence, then re-run"

step "Summary"
printf "  %-16s %s\n" "git"      "$(git --version 2>/dev/null)"
printf "  %-16s %s\n" "gh"       "$(gh --version 2>/dev/null | head -1)"
printf "  %-16s %s\n" "python3.12" "$($(brew --prefix)/bin/python3.12 --version 2>/dev/null)"
printf "  %-16s %s\n" "docker"   "$(docker --version 2>/dev/null)"
printf "  %-16s %s\n" "compose"  "$(docker compose version 2>/dev/null)"
printf "  %-16s %s\n" "code"     "$(code --version 2>/dev/null | head -1)"
printf "  %-16s %s\n" "claude"   "$(claude --version 2>/dev/null)"
echo
echo "Next: (1) run 'gh auth login'  (2) open a NEW Terminal window so PATH changes apply"
echo "      (3) open your GitHub repo in VS Code and paste CLAUDE_CODE_PROMPT.md into Claude Code."
