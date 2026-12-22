# Apache Jena Fuseki from the official release, next to the app's own sync. It holds a copy only:
# every start loads the live release again.
ARG APP_IMAGE
FROM docker.io/library/busybox:1.37 AS proxy
ADD --checksum=sha256:91b3e86d9c2de679a516e6696704e3fd1acf67e8b8f7be77b618f086f72fb1f0 https://github.com/oauth2-proxy/oauth2-proxy/releases/download/v7.15.6/oauth2-proxy-v7.15.6.linux-amd64.tar.gz /p.tgz
RUN tar -xzf /p.tgz -C /tmp && mv /tmp/oauth2-proxy-*/oauth2-proxy /oauth2-proxy
FROM docker.io/library/eclipse-temurin:21-jre AS java
RUN set -eu; cd /tmp; f=apache-jena-fuseki-6.4.0.tar.gz; u=https://archive.apache.org/dist/jena/binaries/$f; \
    curl -fsSLO "$u"; echo "$(curl -fsSL "$u.sha512" | grep -oiE '[0-9a-f]{128}')  $f" | sha512sum -c -; \
    mkdir /opt/fuseki; tar -xzf "$f" -C /opt/fuseki --strip-components=1
FROM ${APP_IMAGE}
USER root
COPY --from=proxy /oauth2-proxy /usr/local/bin/oauth2-proxy
COPY --from=java /opt/java/openjdk /opt/java
COPY --from=java /opt/fuseki /opt/fuseki
COPY --chmod=755 deploy/run-with-sign-in.sh /usr/local/bin/run-with-sign-in.sh
RUN mkdir /fuseki && chown app /fuseki
ENV JAVA_HOME=/opt/java PATH=/opt/java/bin:$PATH FUSEKI_HOME=/opt/fuseki FUSEKI_BASE=/fuseki JVM_ARGS=-Xmx500m
USER app
CMD ["run-with-sign-in.sh", "/opt/fuseki/fuseki-server --port=3030 --localhost", "python -m ngont.sync_fuseki"]
