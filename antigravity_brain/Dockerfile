FROM python:3.11-slim

# Install system dependencies for Python AI Gateway & Node.js CLIs
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    ca-certificates \
    curl \
    git \
    jq \
    nodejs \
    npm \
    default-mysql-client \
    && rm -rf /var/lib/apt/lists/*

# Pre-install official OpenAI Codex, Anthropic Claude Code & Google Gemini CLIs into /opt/cli
# Runtime upgrades install into persistent /data/cli so they survive restarts & add-on rebuilds.
ENV NPM_CONFIG_PREFIX=/opt/cli \
    PATH="/data/cli/bin:/opt/cli/bin:${PATH}"

RUN mkdir -p /opt/cli /data/cli && \
    npm install -g --no-audit --no-fund \
      @openai/codex@latest \
      @anthropic-ai/claude-code@latest \
      @google/gemini-cli@latest && \
    npm cache clean --force

WORKDIR /usr/src/app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN chmod +x agy* 2>/dev/null || true

EXPOSE 8000

CMD ["python", "server.py"]
