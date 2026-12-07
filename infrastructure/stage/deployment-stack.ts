import { Construct } from 'constructs';
import { Architecture, DockerImageCode, DockerImageFunction } from 'aws-cdk-lib/aws-lambda';
import { EventBus, Rule, RuleTargetInput } from 'aws-cdk-lib/aws-events';
import { LambdaFunction } from 'aws-cdk-lib/aws-events-targets';
import { Platform } from 'aws-cdk-lib/aws-ecr-assets';
import { CfnOutput, Duration, Size, Stack, StackProps, Validations } from 'aws-cdk-lib';
import {
  Effect,
  ManagedPolicy,
  PolicyStatement,
  Role,
  ServicePrincipal,
} from 'aws-cdk-lib/aws-iam';
import {
  APP_ROOT,
  DEFAULT_EPHEMERAL_STORAGE_MB,
  DEFAULT_MEMORY_MB,
  FUNCTION_TIMEOUT_MINUTES,
  INCOMING_DETAIL_TYPE,
  INCOMING_EVENT_SOURCE,
  INCOMING_STATUS,
} from './constants';
import { EVENT_BUS_NAME } from '@orcabus/platform-cdk-constructs/shared-config/event-bridge';

/**
 * One tidy tool. Each tool gets its own Lambda, built from the tool's image, and its own
 * EventBridge rule on the workflow names it handles.
 */
export interface ToolConfig {
  /**
   * Tool name, for example `tidydragen`. The Lambda runs the `<name>.R` CLI from the image,
   * and the name is recorded in the `tool` field of every completion event.
   */
  name: string;

  /** Image repository the Lambda is built from, for example `ghcr.io/tidywf/tidydragen`. */
  image: string;

  /**
   * Key prefix under the output bucket for this tool, such as `tidydragen/v1`: the tool name
   * followed by the output layout (schema) version. Each run writes to
   * `<outputPrefix>/output_date=<YYYY-MM-DD>/portal_run_id=<portalRunId>/output_id=<outputId>/`. Change the version only
   * when the output layout changes, not on every image bump. Must not be empty, because it
   * bounds the function's write access, and must not overlap another tool's prefix.
   */
  outputPrefix: string;

  /**
   * Image tag. Used as the Docker build arg, exposed to the function as `NEMO_VERSION` and
   * recorded with every run.
   */
  version: string;

  /**
   * OrcaBus workflows this tool processes, keyed by workflow name, with the key prefix under
   * the input bucket that its run inputs are read from. The names decide which
   * `WorkflowRunStateChange` events invoke the function and the prefixes are the only places
   * it may read. Must not be empty. A workflow name must belong to one tool only.
   */
  workflows: Record<string, string>;

  /** Lambda memory in MB. Defaults to the stack `memoryMb`. */
  memoryMb?: number;

  /** Lambda ephemeral storage in MB. Defaults to the stack `ephemeralStorageMb`. */
  ephemeralStorageMb?: number;
}

/** Properties of {@link NemoStack}. */
export interface NemoStackProps extends StackProps {
  /** Tidy tools to deploy, one Lambda each. */
  tools: ToolConfig[];

  /** Name of the bucket holding workflow outputs, which are the tool inputs. Read only. */
  inputBucket: string;

  /** Name of the bucket that receives tool outputs. Write only. */
  outputBucket: string;

  /** Lambda memory in MB for every tool. Defaults to `DEFAULT_MEMORY_MB`. */
  memoryMb?: number;

  /** Lambda ephemeral storage in MB for every tool. Defaults to `DEFAULT_EPHEMERAL_STORAGE_MB`. */
  ephemeralStorageMb?: number;
}

/**
 * Runs the tidy tool for a workflow when its run succeeds.
 *
 * Per tool (tidydragen, tidywigits), an EventBridge rule on the OrcaBus main bus invokes a
 * container-image Lambda for each succeeded `WorkflowRunStateChange` of one of the tool's
 * workflows. The function reads the run's outputs from the input bucket, runs the tool,
 * uploads the results to the output bucket and emits a `NemoRunStateChange` event.
 */
export class NemoStack extends Stack {
  constructor(scope: Construct, id: string, props: NemoStackProps) {
    super(scope, id, props);

    const mainBus = EventBus.fromEventBusName(this, 'OrcaBusMain', EVENT_BUS_NAME);
    const inputBucket = props.inputBucket;
    const outputBucket = props.outputBucket;

    for (const tool of props.tools) {
      const workflowPrefixes = tool.workflows;
      const workflowNames = Object.keys(workflowPrefixes);
      const toolOutputPrefix = tool.outputPrefix;

      // Explicit role name, so the ARN survives the stack being recreated. Buckets in other
      // accounts allow this role by name (see docs/operations.md). Role names are unique per
      // account, and each stage is its own account.
      const role = new Role(this, `${tool.name}Role`, {
        roleName: `nemo-${tool.name}`,
        description: `Execution role of the ${tool.name} Lambda`,
        assumedBy: new ServicePrincipal('lambda.amazonaws.com'),
        managedPolicies: [
          ManagedPolicy.fromAwsManagedPolicyName('service-role/AWSLambdaBasicExecutionRole'),
        ],
      });

      const fn = new DockerImageFunction(this, `${tool.name}Function`, {
        role,
        description: `Runs ${tool.name} on the outputs of a succeeded workflow run`,
        code: DockerImageCode.fromImageAsset(APP_ROOT, {
          platform: Platform.LINUX_ARM64,
          buildArgs: { TOOL_IMAGE: tool.image, TOOL_VERSION: tool.version },
        }),
        architecture: Architecture.ARM_64,
        timeout: Duration.minutes(FUNCTION_TIMEOUT_MINUTES),
        memorySize: tool.memoryMb ?? props.memoryMb ?? DEFAULT_MEMORY_MB,
        ephemeralStorageSize: Size.mebibytes(
          tool.ephemeralStorageMb ?? props.ephemeralStorageMb ?? DEFAULT_EPHEMERAL_STORAGE_MB
        ),
        // A failed run is not retried automatically. Re-run by invoking again or replaying the event.
        retryAttempts: 0,
        environment: {
          EVENT_BUS_NAME: EVENT_BUS_NAME,
          NEMO_TOOL: tool.name,
          NEMO_VERSION: tool.version,
          S3_INPUT_BUCKET: inputBucket,
          S3_OUTPUT_BUCKET: outputBucket,
          S3_OUTPUT_PREFIX: toolOutputPrefix,
          NEMO_WORKFLOWS: JSON.stringify(workflowPrefixes),
        },
      });

      mainBus.grantPutEventsTo(fn);

      // The buckets can live in another account. The identity policy below is not enough
      // there: the bucket policy (and the KMS key policy, for an encrypted bucket) must also
      // allow this role. Publish the role ARN for that.
      new CfnOutput(this, `${tool.name}RoleArn`, {
        value: role.roleArn,
        description: `Execution role of the ${tool.name} Lambda. Allow it in the input bucket policy (read) and the output bucket policy (write) of any other account.`,
      });

      // Least privilege: read only the input prefixes of this tool's workflows, write only the
      // output prefix. Outputs are never overwritten or deleted.
      for (const workflowPrefix of Object.values(workflowPrefixes)) {
        fn.addToRolePolicy(
          new PolicyStatement({
            effect: Effect.ALLOW,
            actions: ['s3:GetObject'],
            resources: [`arn:aws:s3:::${inputBucket}/${workflowPrefix}/*`],
          })
        );
        fn.addToRolePolicy(
          new PolicyStatement({
            effect: Effect.ALLOW,
            actions: ['s3:ListBucket'],
            resources: [`arn:aws:s3:::${inputBucket}`],
            conditions: { StringLike: { 's3:prefix': [`${workflowPrefix}/*`] } },
          })
        );
      }
      fn.addToRolePolicy(
        new PolicyStatement({
          effect: Effect.ALLOW,
          actions: ['s3:PutObject'],
          resources: [`arn:aws:s3:::${outputBucket}/${toolOutputPrefix}/*`],
        })
      );
      // `aws s3 sync` lists the destination before uploading
      fn.addToRolePolicy(
        new PolicyStatement({
          effect: Effect.ALLOW,
          actions: ['s3:ListBucket'],
          resources: [`arn:aws:s3:::${outputBucket}`],
          conditions: { StringLike: { 's3:prefix': [`${toolOutputPrefix}/*`] } },
        })
      );

      Validations.of(role).acknowledge({
        id: 'AwsSolutions-IAM4',
        reason:
          'The default Lambda execution role uses AWSLambdaBasicExecutionRole for CloudWatch logging',
      });
      Validations.of(role).acknowledge({
        id: 'AwsSolutions-IAM5',
        reason:
          'Object access is scoped to the configured input folders per workflow and the output prefix. The trailing /* covers the per-run folders, whose names (portal run and output IDs) are not known at deploy time.',
      });

      // Only succeeded runs of this tool's workflows invoke the function
      const rule = new Rule(this, `${tool.name}Rule`, {
        eventBus: mainBus,
        eventPattern: {
          source: [INCOMING_EVENT_SOURCE],
          detailType: [INCOMING_DETAIL_TYPE],
          detail: {
            status: [INCOMING_STATUS],
            workflow: {
              name: workflowNames,
            },
          },
        },
      });
      // Send only the event detail so the Lambda has one input shape, the same as a manual invoke
      rule.addTarget(new LambdaFunction(fn, { event: RuleTargetInput.fromEventPath('$.detail') }));
    }
  }
}
