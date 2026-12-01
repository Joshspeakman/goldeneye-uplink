# ge7server in a container: Fly.io builds it remotely (no local Docker needed), and the Edgegap server
# workflow (.github/workflows/edgegap-server.yml) builds it for Edgegap. Standard library only.
FROM python:3.13-slim
COPY ge7server.py /app/ge7server.py
USER nobody
EXPOSE 2360
CMD ["python3", "-u", "/app/ge7server.py", "--port", "2360"]
