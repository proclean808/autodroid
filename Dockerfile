FROM python:3.12.11-slim-bookworm
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates git openssh-client \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY bin/crossrepo.py bin/git-askpass.sh /app/
RUN chmod 0555 /app/crossrepo.py /app/git-askpass.sh
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ENTRYPOINT ["python3", "/app/crossrepo.py"]
CMD ["status"]
