ARG N8N_VERSION
FROM docker.io/library/busybox:1.37 AS proxy
ADD --checksum=sha256:91b3e86d9c2de679a516e6696704e3fd1acf67e8b8f7be77b618f086f72fb1f0 https://github.com/oauth2-proxy/oauth2-proxy/releases/download/v7.15.6/oauth2-proxy-v7.15.6.linux-amd64.tar.gz /p.tgz
RUN tar -xzf /p.tgz -C /tmp && mv /tmp/oauth2-proxy-*/oauth2-proxy /oauth2-proxy
FROM docker.io/n8nio/n8n:${N8N_VERSION}
COPY --from=proxy /oauth2-proxy /usr/local/bin/oauth2-proxy
COPY --chmod=755 deploy/run-with-sign-in.sh /usr/local/bin/run-with-sign-in.sh
ENTRYPOINT ["/usr/local/bin/run-with-sign-in.sh", "n8n start"]
