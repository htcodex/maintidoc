# MinIO compilé depuis les sources officielles (github.com/minio/minio, licence AGPL-3.0).
# Raison : depuis 2025-2026, MinIO ne publie plus d'images Docker ni de binaires librement téléchargeables
# (docker pull minio/minio refusé, dl.min.io répond 410 Gone). Le code source reste public :
# on compile exactement la version prévue au livrable 1.
FROM golang:1.24-bookworm AS build
ARG MINIO_TAG=RELEASE.2024-10-13T13-34-11Z
RUN git clone --depth 1 --branch ${MINIO_TAG} https://github.com/minio/minio.git /src
WORKDIR /src
RUN CGO_ENABLED=0 go build -trimpath -ldflags "-s -w" -o /out/minio .

FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl && rm -rf /var/lib/apt/lists/*
COPY --from=build /out/minio /usr/local/bin/minio
EXPOSE 9000 9001
ENTRYPOINT ["minio"]
