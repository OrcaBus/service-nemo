import { StageName } from '@orcabus/platform-cdk-constructs/shared-config/accounts';
import {
  PIPELINE_CACHE_BUCKET,
  PIPELINE_CACHE_PREFIX,
} from '@orcabus/platform-cdk-constructs/shared-config/s3';
import { NemoStackProps, ToolConfig } from './deployment-stack';

/** A tidy tool: its image, default version and the OrcaBus workflows it handles. */
/** Tool names. Each has its own Lambda and output prefix. */
type ToolName = 'tidydragen' | 'tidywigits';

type ToolDefinition = Omit<ToolConfig, 'outputPrefix' | 'name' | 'workflows'> & {
  name: ToolName;
};

/** A tidy tool and the image it runs. Which workflows it handles is set in `getWorkflowConfig`. */
const TOOLS: ToolDefinition[] = [
  {
    name: 'tidydragen',
    image: 'ghcr.io/tidywf/tidydragen',
    version: '0.1.3',
  },
  {
    name: 'tidywigits',
    image: 'ghcr.io/tidywf/tidywigits',
    version: '0.2.4',
  },
];

/**
 * Which tool handles each OrcaBus workflow, and the key prefix its run inputs are read from.
 * This is the only place a workflow is assigned to a tool. A workflow belongs to one tool only.
 * The names drive the EventBridge rule of the tool. The function adds the run folder to the
 * prefix: `<portalRunId>/`, or `<instrumentRunId>/<portalRunId>/Reports/` for `bssh-to-aws-s3`.
 */
export const getWorkflowConfig = (
  stage: StageName
): Record<string, { tool: ToolName; prefix: string }> => {
  // Platform pipeline-cache prefix of the stage: byob-icav2/development/, staging/ or production/
  const root = PIPELINE_CACHE_PREFIX[stage];
  const analysis = `${root}analysis`;

  return {
    // Special case: not under `analysis`. The prefix is the `primary` folder of the stage root,
    // and the Lambda reads `<prefix>/<instrumentRunId>/<portalRunId>/Reports/`. `instrumentRunId`
    // comes from `payload.data.inputs.instrumentRunId` of the event. The `instrumentRunId` and
    // `Reports` parts are built in `build_uris` in `app/nemo/runner.py`, not set here.
    'bssh-to-aws-s3': { tool: 'tidydragen', prefix: `${root}primary` },
    'bclconvert-interop-qc': { tool: 'tidydragen', prefix: `${analysis}/bclconvert-interop-qc` },
    'dragen-tso500-ctdna': { tool: 'tidydragen', prefix: `${analysis}/dragen-tso500-ctdna` },
    'dragen-wgts-dna': { tool: 'tidydragen', prefix: `${analysis}/dragen-wgts-dna` },
    'dragen-wgts-rna': { tool: 'tidydragen', prefix: `${analysis}/dragen-wgts-rna` },
    'oncoanalyser-wgts-dna-rna': {
      tool: 'tidywigits',
      prefix: `${analysis}/oncoanalyser-wgts-dna-rna`,
    },
    'oncoanalyser-wgts-dna': { tool: 'tidywigits', prefix: `${analysis}/oncoanalyser-wgts-dna` },
    'oncoanalyser-wgts-rna': { tool: 'tidywigits', prefix: `${analysis}/oncoanalyser-wgts-rna` },
    sash: { tool: 'tidywigits', prefix: `${analysis}/sash` },
  };
};

/** The output bucket and, per tool, the key prefix inside it. */
interface OutputLocation {
  bucket: string;
  /**
   * Key prefix per tool name, such as `tidydragen/v1`: the tool name followed by the output
   * layout (schema) version. Bump the version only when the output layout or table schemas
   * change in a breaking way, not for every image release. Prefixes must not overlap.
   */
  prefixes: Record<ToolName, string>;
}

/** Everything that differs between stages. */
interface StageConfig {
  /**
   * Image tag per tool name for this stage, overriding the tool's `version`. Omit to use
   * the tool's `version`. Set it to roll a new version out to one stage first, or to pin a stage.
   */
  toolVersions?: Record<string, string>;
  /** Bucket the run inputs are read from. The key prefix per workflow is set in `getWorkflowConfig`. */
  input: { bucket: string };
  /**
   * Where results are written: `<prefix>/output_date=<YYYY-MM-DD>/portal_run_id=<portalRunId>/output_id=<outputId>/`,
   * with the prefix per tool.
   */
  output: OutputLocation;
}

/** Output prefix per tool: the tool name, then the output layout (schema) version. */
const TOOL_OUTPUT_PREFIXES: Record<ToolName, string> = {
  tidydragen: 'tidydragen/v1',
  tidywigits: 'tidywigits/v1',
};

const STAGE_CONFIG: Record<StageName, StageConfig> = {
  BETA: {
    input: {
      bucket: PIPELINE_CACHE_BUCKET.BETA,
    },
    output: {
      bucket: 'derived-secondary-data-dev-503977275616-ap-southeast-2-an',
      prefixes: TOOL_OUTPUT_PREFIXES,
    },
  },
  GAMMA: {
    input: {
      bucket: PIPELINE_CACHE_BUCKET.GAMMA,
    },
    output: {
      bucket: 'derived-secondary-data-dev-503977275616-ap-southeast-2-an',
      prefixes: TOOL_OUTPUT_PREFIXES,
    },
  },
  PROD: {
    input: {
      bucket: PIPELINE_CACHE_BUCKET.PROD,
    },
    output: {
      bucket: 'derived-secondary-data-prod-503977275616-ap-southeast-2-an',
      prefixes: TOOL_OUTPUT_PREFIXES,
    },
  },
};

export const getStackProps = (stage: StageName): NemoStackProps => {
  const { toolVersions, input, output } = STAGE_CONFIG[stage];
  const workflowConfig = getWorkflowConfig(stage);
  return {
    tools: TOOLS.map((tool) => ({
      ...tool,
      version: toolVersions?.[tool.name] ?? tool.version,
      outputPrefix: output.prefixes[tool.name],
      // The workflows of this tool with their input prefixes
      workflows: Object.fromEntries(
        Object.entries(workflowConfig)
          .filter(([, w]) => w.tool === tool.name)
          .map(([name, w]) => [name, w.prefix])
      ),
    })),
    inputBucket: input.bucket,
    outputBucket: output.bucket,
  };
};
