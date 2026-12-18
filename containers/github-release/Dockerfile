FROM docker.io/library/python:3-slim

RUN pip install --no-cache-dir requests

# 同步脚本取自 tuna/tunasync-scripts，构建时总是拉取上游最新版本（未打补丁）
ADD --chmod=0755 https://raw.githubusercontent.com/tuna/tunasync-scripts/master/github-release.py /usr/local/bin/github-release.py

ENV PYTHONUNBUFFERED=1 \
    HOME=/tmp

ENTRYPOINT ["python3", "/usr/local/bin/github-release.py"]
CMD ["--help"]
