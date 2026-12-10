# Operating the nemo service

## What runs

A matching `WorkflowRunStateChange` event (status `SUCCEEDED`, workflow name in the stage config)
starts one invocation of the Lambda for that workflow's tool. The workflow name decides the tool:

| Tool         | Workflows                                                                                              |
| ------------ | ------------------------------------------------------------------------------------------------------ |
| `tidydragen` | `bssh-to-aws-s3`, `bclconvert-interop-qc`, `dragen-tso500-ctdna`, `dragen-wgts-dna`, `dragen-wgts-rna` |
| `tidywigits` | `oncoanalyser-wgts-dna-rna`, `oncoanalyser-wgts-dna`, `oncoanalyser-wgts-rna`, `sash`                  |

The Lambda runs `<tool>.R s3sync`, `<tool>.R tidy` and `aws s3 sync`, then emits one
`NemoRunStateChange` event whose `tool` field names the tool.

## Change a tool version

1. Edit `version` of the tool in `TOOLS` in `infrastructure/stage/config.ts` (a tag of
   `ghcr.io/tidywf/tidydragen` or `ghcr.io/tidywf/tidywigits`). To change one stage only, set
   `toolVersions` for that stage in `STAGE_CONFIG`.
2. Merge. The pipeline rebuilds the wrapper image with that tag and redeploys.
3. Check a later `NemoRunStateChange` event: `nemoVersion` shows the new value for that `tool`.

A tag that does not exist fails the image build during deployment. There is no fallback to another
version. Nemo output schemas can change between versions, so pin and upgrade deliberately.

## Change locations or workflows

Edit `infrastructure/stage/config.ts`:

- `STAGE_CONFIG[stage].input`: the bucket inputs are read from. Both tools share it.
- `getWorkflowConfig(stage)`: for every OrcaBus workflow, the tool that handles it and the key prefix
  its inputs are read from, `<prefix>/<portalRunId>/`. `bssh-to-aws-s3` is read from
  `<prefix>/<instrumentRunId>/<portalRunId>/Reports/`. This is the only place a workflow is assigned to a
  tool, and a workflow has one tool only. Add a workflow here with one new line.

Outputs go to `s3://<output bucket>/<output prefix>/output_date=<YYYY-MM-DD>/portal_run_id=<portalRunId>/output_id=<outputId>/` (Hive-style
partitions, date is the UTC start date of the run). `STAGE_CONFIG[stage].output` holds the bucket and
the output prefix per tool: the tool name followed by the layout (schema) version, `tidydragen/v1` and
`tidywigits/v1`. Each Lambda can write only under its own prefix, and the config tests fail on
empty or overlapping prefixes. The version part does not follow the image version: bump it only when
the output layout or table schemas change in a breaking way, and leave it alone for patch releases.
The EventBridge rule and the IAM
permissions are generated from the same config, per tool: each Lambda can read only under the base
input prefix.

## Buckets in another account

The input or output bucket can live in a different AWS account. The Lambda role's own permissions
are not enough there: the bucket policy must also allow the role. Each tool Lambda has its own
role with a fixed name, `nemo-tidydragen` and `nemo-tidywigits`, and its ARN is a stack output
(`tidydragenRoleArn`, `tidywigitsRoleArn`):

```sh
aws cloudformation describe-stacks --stack-name <stack name> \
  --query "Stacks[0].Outputs[?ends_with(OutputKey, 'RoleArn')]"
```

Allow the account in the bucket policy and narrow it to the role with `aws:PrincipalArn`. Do not
name the role ARN as the `Principal`: if the role is ever deleted and recreated, IAM has stored
the old role's internal ID and the policy silently stops working. The condition form keeps
working because the role name is fixed.

Input bucket policy statement (one per tool, with one `Resource` entry for each of that tool's workflow prefixes):

```json
{
  "Sid": "NemoTidydragenRead",
  "Effect": "Allow",
  "Principal": { "AWS": "arn:aws:iam::<lambda account id>:root" },
  "Action": "s3:GetObject",
  "Resource": ["arn:aws:s3:::<input bucket>/<workflow prefix>/*"],
  "Condition": {
    "ArnEquals": { "aws:PrincipalArn": "arn:aws:iam::<lambda account id>:role/nemo-tidydragen" }
  }
}
```

Add a matching `s3:ListBucket` statement on `arn:aws:s3:::<input bucket>` with
`"StringLike": { "s3:prefix": ["<workflow prefix>/*"] }` next to the same
`ArnEquals` condition. Repeat for `nemo-tidywigits`.

Output bucket policy: the same shape with `s3:PutObject` on
`arn:aws:s3:::<output bucket>/<output prefix>/*` and `s3:ListBucket` with the `s3:prefix`
condition `<output prefix>/*`. Give each role only its own tool's prefix, for example
`tidydragen/v1/*` for `nemo-tidydragen` and `tidywigits/v1/*` for `nemo-tidywigits`.

If a bucket is encrypted with a customer-managed KMS key, also allow the roles in the key policy:
`kms:Decrypt` for the input bucket, `kms:GenerateDataKey` and `kms:Decrypt` for the output
bucket. Use the same `aws:PrincipalArn` condition. Replace the account ID with the placeholder
for your account. Do not commit real account IDs.

## Re-run a workflow

Replay the original `WorkflowRunStateChange` event from the event archive, or run it manually
(below). The run starts again with a new output ID, writes a new output folder and emits a new event. Earlier
output is kept. There is no duplicate detection. Two overlapping runs for one portal run ID
both execute into separate folders.

## Run manually

Invoke the Lambda of the workflow's tool directly (see the table above). The rule sends only the event `detail` to the Lambda, so there is one
input shape for both paths. A manual payload needs only `portalRunId` and `workflow.name`, plus `payload.data.inputs.instrumentRunId` for `bssh-to-aws-s3`. Use the
function name from the deployed stack.

```sh
aws lambda invoke --function-name <tool Lambda name> \
  --cli-binary-format raw-in-base64-out \
  --payload '{"portalRunId": "<portal-run-id>", "workflow": {"name": "<workflow-name>"}}' \
  out.json
```

A manual run behaves like an automatic one: new output ID, output replaced,
completion event emitted. The workflow name must be one of that tool's workflows in `getWorkflowConfig`.

Do not put a fake `WorkflowRunStateChange` on the event bus to re-run. Other services consume
that event too.

## Find failures

The `FAILED` `NemoRunStateChange` event is the alert. Add an EventBridge rule on
`source = orcabus.nemo`, `detail-type = NemoRunStateChange`, `detail.status = FAILED` to notify
someone. The service creates no alarm or topic itself.

A crash the handler cannot catch (for example out of memory) emits no event. Check the Lambda
`Errors` metric and logs. Logs are JSON with `portal_run_id`, `output_id`, `tool` and `nemo_version`. The runner also logs each step with its full command (which carries the S3 URIs) and duration.

## Limits

- One run must finish inside one Lambda invocation (15 minutes, 5 GB `/tmp`, 3 GB memory by default, for each tool Lambda).
- Many workflows finishing together are limited by account Lambda concurrency.
- Failed runs are never retried automatically.

## Clinical use

Tidied output is not a clinical result. It needs review and sign-off by a qualified scientist
before any clinical use. Use only synthetic or non-identifying data in tests.
