import { StageName } from '@orcabus/platform-cdk-constructs/shared-config/accounts';
import {
  PIPELINE_CACHE_BUCKET,
  PIPELINE_CACHE_PREFIX,
} from '@orcabus/platform-cdk-constructs/shared-config/s3';
import { NemoStackProps, ToolConfig } from './deployment-stack';

/** A tidy tool: its image, default version and the OrcaBus workflows it handles. */
/** Tool names. Each has its own Lambda and output prefix. */
type ToolName = 'tidydragen' | 'tidywigits';

type ToolDefinition = Omit<ToolConfig, 'version' | 'outputPrefix' | 'name'> & {
  name: ToolName;
  /**
   * Image tag used by every stage that does not override it in `toolVersions`. This is the
   * tool image version, for example the tidydragen release. Change it and redeploy to move
   * those stages. The tag must exist, or the image build fails.
   */
  defaultVersion: string;
};

/**
 * Which tool handles which OrcaBus workflow name. A workflow belongs to one tool only. The
 * names drive the EventBridge rule of that tool and the input folder name.
 */
const TOOLS: ToolDefinition[] = [
  {
    name: 'tidydragen',
    image: 'ghcr.io/tidywf/tidydragen',
    defaultVersion: '0.1.2',
    workflows: [
      'bclconvert-interop-qc',
      'dragen-tso500-ctdna',
      'dragen-wgts-dna',
      'dragen-wgts-rna',
    ],
  },
  {
    name: 'tidywigits',
    image: 'ghcr.io/tidywf/tidywigits',
    defaultVersion: '0.2.3',
    workflows: [
      'oncoanalyser-wgts-dna-rna',
      'oncoanalyser-wgts-dna',
      'oncoanalyser-wgts-rna',
      'sash',
    ],
  },
];

/** An S3 location: a bucket and a key prefix inside it. */
interface S3Location {
  bucket: string;
  /** Key prefix under the bucket. Slashes at either end are ignored. */
  prefix: string;
}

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
   * Image tag per tool name for this stage, overriding the tool's `defaultVersion`. Omit to use
   * the default. Set it to roll a new version out to one stage first, or to pin a stage.
   */
  toolVersions?: Record<string, string>;
  /**
   * Where run inputs are read from: `<prefix>/<OrcaBus workflow name>/<portalRunId>/`.
   * Platform pipeline-cache bucket and prefix for the stage, plus the `analysis` folder.
   */
  input: S3Location;
  /**
   * Where results are written: `<prefix>/output_date=<YYYY-MM-DD>/output_id=<outputId>/`,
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
      prefix: `${PIPELINE_CACHE_PREFIX.BETA}analysis`,
    },
    output: {
      bucket: 'derived-secondary-data-dev-503977275616-ap-southeast-2',
      prefixes: TOOL_OUTPUT_PREFIXES,
    },
  },
  GAMMA: {
    input: {
      bucket: PIPELINE_CACHE_BUCKET.GAMMA,
      prefix: `${PIPELINE_CACHE_PREFIX.GAMMA}analysis`,
    },
    output: {
      bucket: 'derived-secondary-data-dev-503977275616-ap-southeast-2',
      prefixes: TOOL_OUTPUT_PREFIXES,
    },
  },
  PROD: {
    input: {
      bucket: PIPELINE_CACHE_BUCKET.PROD,
      prefix: `${PIPELINE_CACHE_PREFIX.PROD}analysis`,
    },
    output: {
      bucket: 'derived-secondary-data-prod-503977275616-ap-southeast-2',
      prefixes: TOOL_OUTPUT_PREFIXES,
    },
  },
};

export const getStackProps = (stage: StageName): NemoStackProps => {
  const { toolVersions, input, output } = STAGE_CONFIG[stage];
  return {
    tools: TOOLS.map(({ defaultVersion, ...tool }) => ({
      ...tool,
      version: toolVersions?.[tool.name] ?? defaultVersion,
      outputPrefix: output.prefixes[tool.name],
    })),
    inputBucket: input.bucket,
    inputPrefix: input.prefix,
    outputBucket: output.bucket,
  };
};
