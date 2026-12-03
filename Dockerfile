FROM python:3.13-slim-trixie

ARG PIP_INDEX_URL=""
ARG HTTPS_PROXY=""
ARG NO_PROXY=""

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
