# Thin wrapper image on a published tidy tool image (tidydragen or tidywigits).
# TOOL_IMAGE and TOOL_VERSION come from the stage config, one build per Lambda.
ARG TOOL_IMAGE
ARG TOOL_VERSION
FROM ${TOOL_IMAGE}:${TOOL_VERSION}

# Use pip from the tool's conda environment. The tool images ship no AWS CLI, but
# `<tool>.R s3sync` and the output upload both call `aws s3 sync`.
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir awscli awslambdaric -r /tmp/requirements.txt && rm /tmp/requirements.txt

WORKDIR /var/task
COPY nemo/ ./nemo/

ENTRYPOINT ["python3", "-m", "awslambdaric"]
CMD ["nemo.lambdas.handler.lambda_handler"]
