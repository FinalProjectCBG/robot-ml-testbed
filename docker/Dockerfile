# Default image for the Docker runtime: the Python and numpy the testbed is tested with.
# The repository is mounted read-only at /testbed at run time, so code changes need no rebuild.
FROM python:3.9-slim
RUN pip install --no-cache-dir numpy==2.0.2
WORKDIR /testbed
ENV PYTHONPATH=/testbed PYTHONDONTWRITEBYTECODE=1
