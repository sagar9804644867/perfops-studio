"""Container and Kubernetes artifacts for distributed load generation."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Dict


@dataclass
class ContainerSpec:
    jmeter_version: str = "5.6.3"
    workers: int = 3
    namespace: str = "perf"
    image: str = "perfops/jmeter"
    cpu_request: str = "1"
    cpu_limit: str = "2"
    mem_request: str = "2Gi"
    mem_limit: str = "4Gi"
    heap: str = "-Xms1g -Xmx3g"


DOCKERFILE = """# JMeter load generator — works as controller or worker
FROM eclipse-temurin:17-jre-jammy

ARG JMETER_VERSION={jmeter_version}
ENV JMETER_HOME=/opt/apache-jmeter-${{JMETER_VERSION}} \\
    PATH=/opt/apache-jmeter-${{JMETER_VERSION}}/bin:$PATH \\
    JVM_ARGS="{heap}"

RUN set -eux; \\
    apt-get update; \\
    apt-get install -y --no-install-recommends curl unzip ca-certificates; \\
    curl -fsSL "https://archive.apache.org/dist/jmeter/binaries/apache-jmeter-${{JMETER_VERSION}}.tgz" \\
      -o /tmp/jmeter.tgz; \\
    tar -xzf /tmp/jmeter.tgz -C /opt; \\
    rm /tmp/jmeter.tgz; \\
    curl -fsSL "https://repo1.maven.org/maven2/kg/apc/jmeter-plugins-manager/1.10/jmeter-plugins-manager-1.10.jar" \\
      -o "$JMETER_HOME/lib/ext/jmeter-plugins-manager.jar"; \\
    curl -fsSL "https://repo1.maven.org/maven2/kg/apc/cmdrunner/2.3/cmdrunner-2.3.jar" \\
      -o "$JMETER_HOME/lib/cmdrunner-2.3.jar"; \\
    java -cp "$JMETER_HOME/lib/ext/jmeter-plugins-manager.jar" \\
      org.jmeterplugins.repository.PluginManagerCMDInstaller; \\
    "$JMETER_HOME/bin/PluginsManagerCMD.sh" install jpgc-casutg,jpgc-dummy,jpgc-tst || true; \\
    apt-get purge -y unzip; rm -rf /var/lib/apt/lists/*

# Never run load generators as root.
RUN useradd -m -u 10001 jmeter
USER jmeter
WORKDIR /test

EXPOSE 1099 50000
ENTRYPOINT ["jmeter"]
CMD ["-n", "-t", "/test/testplan.jmx", "-l", "/test/results/results.jtl"]
"""

COMPOSE = """services:
  controller:
    build:
      context: .
      args: {{ JMETER_VERSION: "{jmeter_version}" }}
    volumes:
      - ./tests:/test:rw
      - ./results:/test/results:rw
    environment:
      JVM_ARGS: "{heap}"
    depends_on: [{worker_deps}]
    command: >
      -n -t /test/testplan.jmx -l /test/results/results.jtl
      -R {worker_hosts}
      -Jclient.rmi.localport=50000 -Dserver.rmi.ssl.disable=true
      -e -o /test/results/html
    networks: [perfnet]

{worker_blocks}
networks:
  perfnet:
    driver: bridge
"""

WORKER_BLOCK = """  worker{index}:
    build:
      context: .
      args: {{ JMETER_VERSION: "{jmeter_version}" }}
    environment:
      JVM_ARGS: "{heap}"
    entrypoint: ["jmeter-server"]
    command: ["-Dserver.rmi.localport=50000", "-Dserver_port=1099", "-Dserver.rmi.ssl.disable=true"]
    networks: [perfnet]
"""

K8S_JOB = """apiVersion: v1
kind: Namespace
metadata:
  name: {namespace}
---
apiVersion: v1
kind: ConfigMap
metadata:
  name: jmeter-testplan
  namespace: {namespace}
data:
  testplan.jmx: |
    # Replace with your JMX, or mount it from a PVC / git-sync sidecar.
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: jmeter-worker
  namespace: {namespace}
spec:
  replicas: {workers}
  selector:
    matchLabels: {{ app: jmeter-worker }}
  template:
    metadata:
      labels: {{ app: jmeter-worker }}
    spec:
      # Spread injectors so one node cannot become the bottleneck.
      topologySpreadConstraints:
        - maxSkew: 1
          topologyKey: kubernetes.io/hostname
          whenUnsatisfiable: ScheduleAnyway
          labelSelector:
            matchLabels: {{ app: jmeter-worker }}
      containers:
        - name: jmeter
          image: {image}:{jmeter_version}
          command: ["jmeter-server"]
          args: ["-Dserver.rmi.localport=50000", "-Dserver_port=1099", "-Dserver.rmi.ssl.disable=true"]
          ports:
            - {{ containerPort: 1099, name: rmi }}
            - {{ containerPort: 50000, name: rmi-local }}
          env:
            - {{ name: JVM_ARGS, value: "{heap}" }}
          resources:
            requests: {{ cpu: "{cpu_request}", memory: "{mem_request}" }}
            limits: {{ cpu: "{cpu_limit}", memory: "{mem_limit}" }}
---
apiVersion: v1
kind: Service
metadata:
  name: jmeter-worker
  namespace: {namespace}
spec:
  clusterIP: None          # headless: the controller needs individual pod IPs
  selector: {{ app: jmeter-worker }}
  ports:
    - {{ name: rmi, port: 1099 }}
    - {{ name: rmi-local, port: 50000 }}
---
apiVersion: batch/v1
kind: Job
metadata:
  name: jmeter-controller
  namespace: {namespace}
spec:
  backoffLimit: 0
  ttlSecondsAfterFinished: 86400
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: controller
          image: {image}:{jmeter_version}
          env:
            - {{ name: JVM_ARGS, value: "{heap}" }}
          command: ["/bin/sh", "-c"]
          args:
            - |
              set -eu
              WORKERS=$(getent hosts jmeter-worker | awk '{{print $1}}' | paste -sd,)
              echo "Injectors: $WORKERS"
              jmeter -n -t /test/testplan.jmx -l /results/results.jtl \\
                -R "$WORKERS" -Dserver.rmi.ssl.disable=true \\
                -e -o /results/html
          volumeMounts:
            - {{ name: testplan, mountPath: /test }}
            - {{ name: results, mountPath: /results }}
          resources:
            requests: {{ cpu: "{cpu_request}", memory: "{mem_request}" }}
            limits: {{ cpu: "{cpu_limit}", memory: "{mem_limit}" }}
      volumes:
        - name: testplan
          configMap: {{ name: jmeter-testplan }}
        - name: results
          emptyDir: {{}}
"""


def dockerfile(spec: ContainerSpec) -> str:
    return DOCKERFILE.format(jmeter_version=spec.jmeter_version, heap=spec.heap)


def compose(spec: ContainerSpec) -> str:
    blocks = "".join(WORKER_BLOCK.format(index=i, jmeter_version=spec.jmeter_version,
                                         heap=spec.heap)
                     for i in range(1, spec.workers + 1))
    return COMPOSE.format(
        jmeter_version=spec.jmeter_version, heap=spec.heap,
        worker_deps=", ".join(f"worker{i}" for i in range(1, spec.workers + 1)),
        worker_hosts=",".join(f"worker{i}" for i in range(1, spec.workers + 1)),
        worker_blocks=blocks)


def kubernetes(spec: ContainerSpec) -> str:
    return K8S_JOB.format(**spec.__dict__)


def generate_all(spec: ContainerSpec) -> Dict[str, str]:
    return {"Dockerfile": dockerfile(spec),
            "docker-compose.yml": compose(spec),
            "k8s-distributed-jmeter.yaml": kubernetes(spec)}
