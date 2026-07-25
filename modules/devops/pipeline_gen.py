"""CI/CD pipeline generators. Deterministic templates; AI only refines."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Dict

from core.llm.prompts import DEVOPS
from core.llm.router import get_router


@dataclass
class PipelineSpec:
    platform: str = "github"          # github | gitlab | jenkins | azure
    jmx_path: str = "tests/testplan.jmx"
    results_path: str = "results/results.jtl"
    baseline_path: str = "baselines/baseline.jtl"
    users: int = 50
    duration_s: int = 900
    sla_profile: str = "web_api_default"
    jmeter_version: str = "5.6.3"
    schedule_cron: str = "0 2 * * *"
    fail_on_regression: bool = True
    publish_artifacts: bool = True
    notify_slack: bool = False


GITHUB = """name: Performance Test

on:
  workflow_dispatch:
    inputs:
      users:
        description: Virtual users
        default: "{users}"
      duration:
        description: Duration in seconds
        default: "{duration}"
  schedule:
    - cron: "{cron}"
  pull_request:
    paths: ["{jmx}", "src/**"]

concurrency:
  group: perf-${{{{ github.ref }}}}
  cancel-in-progress: true

jobs:
  load-test:
    runs-on: ubuntu-latest
    timeout-minutes: 60
    steps:
      - uses: actions/checkout@v4

      - name: Set up Java
        uses: actions/setup-java@v4
        with:
          distribution: temurin
          java-version: "17"

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.11"

      - name: Cache JMeter
        id: jmeter-cache
        uses: actions/cache@v4
        with:
          path: ~/jmeter
          key: jmeter-{jmeter_version}

      - name: Install JMeter
        if: steps.jmeter-cache.outputs.cache-hit != 'true'
        run: |
          set -euo pipefail
          mkdir -p ~/jmeter
          curl -fsSL "https://archive.apache.org/dist/jmeter/binaries/apache-jmeter-{jmeter_version}.tgz" \\
            -o /tmp/jmeter.tgz
          tar -xzf /tmp/jmeter.tgz -C ~/jmeter --strip-components=1

      - name: Install PerfOps Studio
        run: pip install -r requirements.txt

      - name: Run load test
        env:
          JMETER_HOME: ${{{{ env.HOME }}}}/jmeter
        run: |
          set -euo pipefail
          mkdir -p "$(dirname {results})"
          "$JMETER_HOME/bin/jmeter" -n \\
            -t "{jmx}" \\
            -l "{results}" \\
            -j results/jmeter.log \\
            -e -o results/html \\
            -Jusers="${{{{ github.event.inputs.users || '{users}' }}}}" \\
            -Jduration="${{{{ github.event.inputs.duration || '{duration}' }}}}"

      - name: Performance quality gate
        id: gate
        run: |
          python -m cli.perfgate "{results}" \\
            --profile "{sla_profile}" \\
            {baseline_flag} \\
            --markdown gate-summary.md \\
            --junit gate-junit.xml \\
            --json gate.json

      - name: Publish summary
        if: always()
        run: cat gate-summary.md >> "$GITHUB_STEP_SUMMARY"

      - name: Comment on PR
        if: always() && github.event_name == 'pull_request'
        uses: actions/github-script@v7
        with:
          script: |
            const fs = require('fs');
            const body = fs.readFileSync('gate-summary.md', 'utf8');
            github.rest.issues.createComment({{
              issue_number: context.issue.number,
              owner: context.repo.owner,
              repo: context.repo.repo,
              body,
            }});

      - name: Upload artifacts
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: performance-results
          path: |
            results/
            gate*.md
            gate*.xml
            gate*.json
          retention-days: 30
"""

GITLAB = """stages:
  - performance

variables:
  JMETER_VERSION: "{jmeter_version}"
  JMX_PATH: "{jmx}"
  RESULTS_PATH: "{results}"

load-test:
  stage: performance
  image: eclipse-temurin:17-jdk
  timeout: 1h
  rules:
    - if: $CI_PIPELINE_SOURCE == "schedule"
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
      changes: ["{jmx}", "src/**/*"]
    - when: manual
      allow_failure: true
  cache:
    key: jmeter-$JMETER_VERSION
    paths: [.jmeter/]
  before_script:
    - set -euo pipefail
    - apt-get update -qq && apt-get install -y -qq python3-pip curl
    - |
      if [ ! -d ".jmeter/bin" ]; then
        mkdir -p .jmeter
        curl -fsSL "https://archive.apache.org/dist/jmeter/binaries/apache-jmeter-${{JMETER_VERSION}}.tgz" -o /tmp/jm.tgz
        tar -xzf /tmp/jm.tgz -C .jmeter --strip-components=1
      fi
    - pip3 install -r requirements.txt
  script:
    - mkdir -p "$(dirname $RESULTS_PATH)"
    - .jmeter/bin/jmeter -n -t "$JMX_PATH" -l "$RESULTS_PATH" -j results/jmeter.log -e -o results/html -Jusers={users} -Jduration={duration}
    - python3 -m cli.perfgate "$RESULTS_PATH" --profile {sla_profile} {baseline_flag} --markdown gate-summary.md --junit gate-junit.xml --json gate.json
  artifacts:
    when: always
    expire_in: 30 days
    paths: [results/, gate-summary.md, gate.json]
    reports:
      junit: gate-junit.xml
"""

JENKINS = """pipeline {{
  agent any

  options {{
    timeout(time: 60, unit: 'MINUTES')
    buildDiscarder(logRotator(numToKeepStr: '30'))
    timestamps()
  }}

  parameters {{
    string(name: 'USERS', defaultValue: '{users}', description: 'Virtual users')
    string(name: 'DURATION', defaultValue: '{duration}', description: 'Seconds')
    booleanParam(name: 'FAIL_ON_REGRESSION', defaultValue: {fail_on_regression_java})
  }}

  triggers {{ cron('{cron}') }}

  environment {{
    JMETER_HOME = tool name: 'JMeter-{jmeter_version}', type: 'com.cloudbees.jenkins.plugins.customtools.CustomTool'
    JMX = "{jmx}"
    RESULTS = "{results}"
  }}

  stages {{
    stage('Checkout') {{ steps {{ checkout scm }} }}

    stage('Setup') {{
      steps {{ sh 'python3 -m pip install --user -r requirements.txt' }}
    }}

    stage('Load test') {{
      steps {{
        sh '''
          set -euo pipefail
          mkdir -p "$(dirname $RESULTS)"
          "$JMETER_HOME/bin/jmeter" -n -t "$JMX" -l "$RESULTS" \\
            -j results/jmeter.log -e -o results/html \\
            -Jusers="$USERS" -Jduration="$DURATION"
        '''
      }}
    }}

    stage('Quality gate') {{
      steps {{
        sh '''
          python3 -m cli.perfgate "$RESULTS" \\
            --profile {sla_profile} {baseline_flag} \\
            --markdown gate-summary.md --junit gate-junit.xml --json gate.json
        '''
      }}
    }}
  }}

  post {{
    always {{
      junit allowEmptyResults: true, testResults: 'gate-junit.xml'
      archiveArtifacts artifacts: 'results/**, gate*.*', allowEmptyArchive: true
      publishHTML(target: [reportDir: 'results/html', reportFiles: 'index.html',
                           reportName: 'JMeter Dashboard', keepAll: true])
    }}
    failure {{ echo 'Performance gate failed — see gate-summary.md' }}
  }}
}}
"""

AZURE = """trigger: none

schedules:
  - cron: "{cron}"
    displayName: Nightly performance test
    branches: {{ include: [main] }}
    always: true

parameters:
  - name: users
    type: number
    default: {users}
  - name: duration
    type: number
    default: {duration}

pool:
  vmImage: ubuntu-latest

variables:
  JMETER_VERSION: "{jmeter_version}"
  JMX_PATH: "{jmx}"
  RESULTS_PATH: "{results}"

steps:
  - task: JavaToolInstaller@0
    inputs:
      versionSpec: "17"
      jdkArchitectureOption: x64
      jdkSourceOption: PreInstalled

  - task: UsePythonVersion@0
    inputs: {{ versionSpec: "3.11" }}

  - script: |
      set -euo pipefail
      curl -fsSL "https://archive.apache.org/dist/jmeter/binaries/apache-jmeter-$(JMETER_VERSION).tgz" -o /tmp/jm.tgz
      mkdir -p "$(Agent.TempDirectory)/jmeter"
      tar -xzf /tmp/jm.tgz -C "$(Agent.TempDirectory)/jmeter" --strip-components=1
      pip install -r requirements.txt
    displayName: Install JMeter and dependencies

  - script: |
      set -euo pipefail
      mkdir -p "$(dirname $(RESULTS_PATH))"
      "$(Agent.TempDirectory)/jmeter/bin/jmeter" -n -t "$(JMX_PATH)" \\
        -l "$(RESULTS_PATH)" -j results/jmeter.log -e -o results/html \\
        -Jusers=${{{{ parameters.users }}}} -Jduration=${{{{ parameters.duration }}}}
    displayName: Run load test

  - script: |
      python -m cli.perfgate "$(RESULTS_PATH)" --profile {sla_profile} {baseline_flag} \\
        --markdown gate-summary.md --junit gate-junit.xml --json gate.json
    displayName: Performance quality gate

  - task: PublishTestResults@2
    condition: always()
    inputs:
      testResultsFormat: JUnit
      testResultsFiles: gate-junit.xml
      testRunTitle: Performance gate

  - task: PublishBuildArtifacts@1
    condition: always()
    inputs:
      pathToPublish: results
      artifactName: performance-results
"""

TEMPLATES = {"github": GITHUB, "gitlab": GITLAB,
             "jenkins": JENKINS, "azure": AZURE}

FILENAMES = {"github": ".github/workflows/performance.yml",
             "gitlab": ".gitlab-ci.yml",
             "jenkins": "Jenkinsfile",
             "azure": "azure-pipelines-performance.yml"}


def generate(spec: PipelineSpec) -> Dict[str, str]:
    template = TEMPLATES.get(spec.platform, GITHUB)
    baseline_flag = (f"--baseline {spec.baseline_path}"
                     if spec.fail_on_regression and spec.baseline_path else "")
    body = template.format(
        users=spec.users, duration=spec.duration_s, jmx=spec.jmx_path,
        results=spec.results_path, cron=spec.schedule_cron,
        jmeter_version=spec.jmeter_version, sla_profile=spec.sla_profile,
        baseline_flag=baseline_flag,
        fail_on_regression_java=str(spec.fail_on_regression).lower(),
    )
    return {"filename": FILENAMES.get(spec.platform, "pipeline.yml"),
            "content": body, "engine": "rule"}


def generate_with_ai(spec: PipelineSpec, extra_requirements: str = "",
                     provider: str | None = None) -> Dict[str, str]:
    base = generate(spec)
    if not extra_requirements.strip():
        return base
    user = (f"Here is a working {spec.platform} performance-test pipeline:\n\n"
            f"```\n{base['content']}\n```\n\n"
            f"Modify it to also satisfy these requirements:\n{extra_requirements}\n\n"
            "Return the complete file only, no explanation, no markdown fences.")
    res = get_router(provider).call(DEVOPS, user,
                                    fallback=lambda: base["content"], max_tokens=4000)
    content = res.text
    if content.startswith("```"):
        content = "\n".join(content.splitlines()[1:-1])
    return {"filename": base["filename"], "content": content or base["content"],
            "engine": res.engine}
