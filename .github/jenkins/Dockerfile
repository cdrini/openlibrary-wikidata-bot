# A throwaway Jenkins with just the plugins the Jenkinsfile uses, for
# validating it in CI.
FROM jenkins/jenkins:lts-jdk21

# No setup wizard or security: it only ever runs on the CI runner
ENV JAVA_OPTS="-Djenkins.install.runSetupWizard=false"

RUN jenkins-plugin-cli --plugins \
    workflow-aggregator \
    pipeline-model-definition \
    docker-workflow \
    credentials-binding
