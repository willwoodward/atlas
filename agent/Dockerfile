FROM python:3.12-slim

# git and ssh are the agent's own tools, not the sandbox's: this container owns
# every remote interaction (clone, commit, push, PR) so the sandbox never needs
# credentials. See workspace.py.
RUN apt-get update && apt-get install -y --no-install-recommends \
      git openssh-client ca-certificates libatomic1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
COPY wheels/ wheels/
RUN pip install --no-cache-dir -r requirements.txt
# Lightpanda (pinned, checksum-checked) for the researchers' server browser,
# used only with ATLAS_CLOUD_BROWSER=1 (cloud_browser.py). No Chromium: too big.
RUN WOODWORK_HOME=/opt/woodwork woodwork browser install --only lightpanda \
    && WOODWORK_HOME=/opt/woodwork woodwork browser install --only rrweb
ENV WOODWORK_LIGHTPANDA=/opt/woodwork/browser/bin/lightpanda
# Chromium (and its system libraries) for Atlas's own browser, used only with
# ATLAS_SERVER_BROWSER=1 (server_browser.py): pages Lightpanda can't run, and
# handing a page over for the user to take over from the chat.
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright
RUN python -m playwright install --with-deps --only-shell chromium

COPY . .

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8100"]
