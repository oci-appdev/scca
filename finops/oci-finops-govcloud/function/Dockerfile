# Oracle Linux base, so nothing comes from Docker Hub. Point BASE_IMAGE and PIP_INDEX_URL at your
# approved mirrors (Iron Bank, internal PyPI) if your boundary requires it.
ARG BASE_IMAGE=container-registry.oracle.com/os/oraclelinux:9
FROM ${BASE_IMAGE}
ARG PIP_INDEX_URL=https://pypi.org/simple
RUN dnf -y install python3.11 python3.11-pip shadow-utils && dnf -y upgrade && dnf clean all \
 && groupadd --gid 1000 fn && useradd --uid 1000 --gid fn --no-create-home fn
WORKDIR /function
COPY requirements.txt .
RUN python3.11 -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir --index-url "${PIP_INDEX_URL}" -r requirements.txt \
 && rm -f requirements.txt
COPY func.py collector.py focus_schema.py gov_regions.py ./
RUN chmod -R a+rX /function /opt/venv
ENV PYTHONPATH=/function PYTHONDONTWRITEBYTECODE=1
USER fn
ENTRYPOINT ["/opt/venv/bin/fdk", "/function/func.py", "handler"]
