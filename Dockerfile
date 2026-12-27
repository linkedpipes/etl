# syntax=docker/dockerfile:1
#
# Images of all services, select one using a target:
#   docker build --target storage .
#   docker build --target executor .
#   docker build --target executor-monitor .
#   docker build --target frontend .
# Components are built only once, other images reuse them from the build cache.
#
# Every build stage copies only the directories it needs. As a result, a change
# in one service does not cause a build of the components or other services.
#
# Maven repository is kept in a cache mount. Each stage has its own, as install
# writes our modules there and the stages run in parallel. Our modules are
# removed before each build, so an outdated version can not be used.

#
# Files shared by all the Java builds.
#
FROM eclipse-temurin:25-noble AS build-base
ARG LP_ETL_BUILD=""
WORKDIR /opt/lp-etl/
COPY .mvn ./.mvn
COPY mvnw pom.xml ./
COPY pom-backend ./pom-backend
COPY test-support ./test-support
COPY vocabulary ./vocabulary

#
# Components, i.e. plugins, and OSGI libraries. Used by storage and executor.
#
FROM build-base AS build-components
COPY pom-plugin ./pom-plugin
COPY plugin-api ./plugin-api
COPY plugin-libraries ./plugin-libraries
COPY dataunit-core ./dataunit-core
COPY plugin-test ./plugin-test
COPY plugins ./plugins
COPY deploy-dependencies ./deploy-dependencies
# Copy Docker specific configuration file as we need it for install-plugins.
COPY deploy/configuration.docker.properties ./deploy/configuration.properties.sample
RUN --mount=type=cache,id=lp-etl-m2-components,target=/root/.m2,sharing=locked \
    rm -rf /root/.m2/repository/com/linkedpipes \
    && ./mvnw install $LP_ETL_BUILD -P "install-plugins"

FROM build-base AS build-storage
COPY libraries ./libraries
COPY storage ./storage
RUN --mount=type=cache,id=lp-etl-m2-storage,target=/root/.m2,sharing=locked \
    rm -rf /root/.m2/repository/com/linkedpipes \
    && ./mvnw install $LP_ETL_BUILD -P "install-storage"

FROM build-base AS build-executor
COPY pom-plugin ./pom-plugin
COPY plugin-api ./plugin-api
COPY plugin-libraries ./plugin-libraries
COPY libraries ./libraries
COPY executor ./executor
RUN --mount=type=cache,id=lp-etl-m2-executor,target=/root/.m2,sharing=locked \
    rm -rf /root/.m2/repository/com/linkedpipes \
    && ./mvnw install $LP_ETL_BUILD -P "install-executor" -pl executor -am

FROM build-base AS build-executor-monitor
COPY libraries ./libraries
COPY executor-monitor ./executor-monitor
RUN --mount=type=cache,id=lp-etl-m2-executor-monitor,target=/root/.m2,sharing=locked \
    rm -rf /root/.m2/repository/com/linkedpipes \
    && ./mvnw install $LP_ETL_BUILD -P "install-executor-monitor"

#
# Files shared by images of all the Java services.
#
FROM eclipse-temurin:25-jre-noble AS runtime-base
ARG LP_ETL_USER=5987
RUN groupadd --gid $LP_ETL_USER "linkedpipes" \
    && useradd --gid "linkedpipes" --uid $LP_ETL_USER "linkedpipes"
COPY --chown=linkedpipes deploy/configuration.docker.properties /opt/lp-etl/configuration/configuration.properties

FROM runtime-base AS storage
RUN mkdir -p /data/lp-etl/storage \
    && mkdir -p /data/lp-etl/logs \
    && chown -R $LP_ETL_USER:$LP_ETL_USER /data/lp-etl
COPY --from=build-components --chown=linkedpipes /opt/lp-etl/deploy/jars /opt/lp-etl/components
COPY --from=build-storage --chown=linkedpipes /opt/lp-etl/deploy/storage /opt/lp-etl/storage

WORKDIR /opt/lp-etl/storage
USER $LP_ETL_USER
EXPOSE 8083
CMD ["java", "-DconfigFileLocation=/opt/lp-etl/configuration/configuration.properties","-jar" ,"./storage.jar"]

FROM runtime-base AS executor
RUN mkdir -p /data/lp-etl/executor \
    && mkdir -p /data/lp-etl/logs \
    && chown -R $LP_ETL_USER:$LP_ETL_USER /data/lp-etl
COPY --from=build-components --chown=linkedpipes /opt/lp-etl/deploy/jars /opt/lp-etl/components
COPY --from=build-components --chown=linkedpipes /opt/lp-etl/deploy/osgi /opt/lp-etl/osgi
COPY --from=build-executor --chown=linkedpipes /opt/lp-etl/deploy/executor /opt/lp-etl/executor

WORKDIR /opt/lp-etl
USER $LP_ETL_USER
EXPOSE 8085
CMD ["java", "-DconfigFileLocation=/opt/lp-etl/configuration/configuration.properties", "-jar" ,"./executor/executor.jar"]

FROM runtime-base AS executor-monitor
RUN mkdir -p /data/lp-etl/executor \
    && mkdir -p /data/lp-etl/logs \
    && chown -R $LP_ETL_USER:$LP_ETL_USER /data/lp-etl
COPY --from=build-executor-monitor --chown=linkedpipes /opt/lp-etl/deploy/executor-monitor /opt/lp-etl/executor-monitor

WORKDIR /opt/lp-etl/executor-monitor
USER $LP_ETL_USER
EXPOSE 8081
CMD ["java", "-DconfigFileLocation=/opt/lp-etl/configuration/configuration.properties", "-jar" ,"./executor-monitor.jar"]

#
# Frontend, does not share anything with the Java services.
#
FROM node:26.13.1 AS build-frontend
WORKDIR /opt/lp-etl/frontend

# Install dependencies first, so the layer is cached until the lock file changes.
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build

FROM node:26.13.1-slim AS frontend

ARG LP_ETL_USER=5987

RUN addgroup --gid $LP_ETL_USER "linkedpipes" \
    && useradd --gid "linkedpipes" --uid $LP_ETL_USER "linkedpipes" --create-home

RUN mkdir -p /data/lp-etl/logs \
    && chown -R $LP_ETL_USER:$LP_ETL_USER /data/lp-etl

# This is the default configuration.
COPY --chown=linkedpipes deploy/configuration.docker.properties /opt/lp-etl/configuration/configuration.properties

# We start by installing runtime dependecies.
WORKDIR /opt/lp-etl/frontend
COPY --chown=linkedpipes frontend/package.json frontend/package-lock.json ./
RUN npm ci --omit=dev

# Copy server files and build.
COPY --chown=linkedpipes frontend/server ./server
COPY --from=build-frontend --chown=linkedpipes /opt/lp-etl/frontend/dist ./dist

USER $LP_ETL_USER

EXPOSE 8080

ENV configFileLocation="/opt/lp-etl/configuration/configuration.properties"

# Write the commit hash, it is available at /api/v1/status.
# Keep this last, as the value changes with every commit.
ARG LP_ETL_COMMIT=development
RUN echo "{\"commit\": \"$LP_ETL_COMMIT\"}" > ./dist/version.json

CMD ["npm", "run", "start"]
