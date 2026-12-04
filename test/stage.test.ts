import * as fs from 'fs';
import * as path from 'path';
import { App } from 'aws-cdk-lib';
import { Match, Template } from 'aws-cdk-lib/assertions';
import {
  PIPELINE_CACHE_BUCKET,
  PIPELINE_CACHE_PREFIX,
} from '@orcabus/platform-cdk-constructs/shared-config/s3';
import { getStackProps } from '../infrastructure/stage/config';
import { DEFAULT_EPHEMERAL_STORAGE_MB, DEFAULT_MEMORY_MB } from '../infrastructure/stage/constants';
import { NemoStack } from '../infrastructure/stage/deployment-stack';

const props = getStackProps('BETA');

const strip = (prefix: string) => prefix.replace(/^\/+|\/+$/g, '');
/** Read grants expected for a tool: one folder per workflow prefix. */
const inputFoldersOf = (tool: { workflows: Record<string, string> }) =>
  Object.values(tool.workflows).map((prefix) => `${strip(prefix)}/*`);

function synth() {
  const app = new App();
  const stack = new NemoStack(app, 'TestNemoStack', props);
  return { app, stack, template: Template.fromStack(stack) };
}

describe('NemoStack', () => {
  const { app, stack, template } = synth();

  const lambdas = () =>
    Object.values(template.findResources('AWS::Lambda::Function')).filter(
      (f) => f.Properties.PackageType === 'Image'
    );

  test('one ARM64 image function per tool with a 15 minute timeout', () => {
    expect(lambdas()).toHaveLength(props.tools.length);
    template.allResourcesProperties('AWS::Lambda::Function', {
      PackageType: 'Image',
      Architectures: ['arm64'],
      Timeout: 900,
    });
  });

  test('every function uses the shared default sizing', () => {
    for (const f of lambdas()) {
      expect(f.Properties.MemorySize).toBe(DEFAULT_MEMORY_MB);
      expect(f.Properties.EphemeralStorage).toEqual({ Size: DEFAULT_EPHEMERAL_STORAGE_MB });
    }
  });

  test('failed invocations are not retried automatically', () => {
    template.resourceCountIs('AWS::Lambda::EventInvokeConfig', props.tools.length);
    template.allResourcesProperties('AWS::Lambda::EventInvokeConfig', {
      MaximumRetryAttempts: 0,
    });
  });

  test('no alarm or notification topic is created in v1', () => {
    template.resourceCountIs('AWS::CloudWatch::Alarm', 0);
    template.resourceCountIs('AWS::SNS::Topic', 0);
  });

  test.each(props.tools.map((t) => [t.name, t] as const))(
    '%s rule only matches succeeded runs of its own workflows',
    (_name, tool) => {
      template.hasResourceProperties('AWS::Events::Rule', {
        EventPattern: {
          source: ['orcabus.workflowmanager'],
          'detail-type': ['WorkflowRunStateChange'],
          detail: {
            status: ['SUCCEEDED'],
            workflow: { name: Object.keys(tool.workflows) },
          },
        },
      });
    }
  );

  test('the tools split the workflows between them', () => {
    const [dragen, wigits] = ['tidydragen', 'tidywigits'].map((n) =>
      Object.keys(props.tools.find((t) => t.name === n)?.workflows ?? {}).sort()
    );
    expect(dragen).toEqual([
      'bclconvert-interop-qc',
      'bssh-to-aws-s3',
      'dragen-tso500-ctdna',
      'dragen-wgts-dna',
      'dragen-wgts-rna',
    ]);
    expect(wigits).toEqual([
      'oncoanalyser-wgts-dna',
      'oncoanalyser-wgts-dna-rna',
      'oncoanalyser-wgts-rna',
      'sash',
    ]);
  });

  test('rules send only the event detail to the Lambda', () => {
    template.allResourcesProperties('AWS::Events::Rule', {
      Targets: [Match.objectLike({ InputPath: '$.detail' })],
    });
  });

  test('each tool image and version is a Docker build arg and the Lambda environment', () => {
    const manifestFile = fs
      .readdirSync(app.synth().directory)
      .find((f) => f.startsWith(`${stack.artifactId}`) && f.endsWith('.assets.json'));
    expect(manifestFile).toBeDefined();
    const manifest = JSON.parse(
      fs.readFileSync(path.join(app.synth().directory, manifestFile as string), 'utf8')
    );
    const buildArgs = Object.values<{ source: { dockerBuildArgs?: Record<string, string> } }>(
      manifest.dockerImages
    ).map((image) => image.source.dockerBuildArgs);

    for (const tool of props.tools) {
      expect(buildArgs).toContainEqual({ TOOL_IMAGE: tool.image, TOOL_VERSION: tool.version });
      template.hasResourceProperties('AWS::Lambda::Function', {
        Environment: {
          Variables: {
            NEMO_TOOL: tool.name,
            NEMO_VERSION: tool.version,
            NEMO_WORKFLOWS: JSON.stringify(
              Object.fromEntries(
                Object.entries(tool.workflows).map(([n, prefix]) => [n, strip(prefix)])
              )
            ),
          },
        },
      });
    }
  });

  test('S3 access is scoped to the workflow input prefixes and the versioned output prefix', () => {
    const policies = Object.values(template.findResources('AWS::IAM::Policy'));
    const statements = policies.flatMap((p) => p.Properties.PolicyDocument.Statement);
    const s3 = statements.filter((s: { Action: string | string[] }) =>
      [s.Action].flat().some((a) => a.startsWith('s3:'))
    );
    expect(s3.length).toBeGreaterThan(0);

    const inputFolders = props.tools.flatMap(inputFoldersOf);
    const outputFolders = props.tools.map((tool) => `${tool.outputPrefix}/*`);

    for (const s of s3) {
      const actions = [s.Action].flat();
      expect(actions).not.toContain('s3:*');
      expect(actions).not.toContain('s3:DeleteObject');
      const resource = JSON.stringify(s.Resource);
      expect(resource).not.toBe('"*"');
      if (actions.includes('s3:ListBucket')) {
        expect(JSON.stringify(s.Condition)).toContain('s3:prefix');
      } else if (actions.includes('s3:PutObject')) {
        expect(outputFolders.some((f) => resource.includes(f))).toBe(true);
        for (const folder of inputFolders) expect(resource).not.toContain(folder);
      } else {
        expect(inputFolders.some((f) => resource.includes(f))).toBe(true);
      }
    }
  });

  test('each function can read only its own tool workflow prefixes', () => {
    const policies = Object.values(template.findResources('AWS::IAM::Policy'));
    const readsByPolicy = policies
      .map((p) =>
        p.Properties.PolicyDocument.Statement.filter((s: { Action: string | string[] }) =>
          [s.Action].flat().includes('s3:GetObject')
        ).map((s: { Resource: unknown }) => JSON.stringify(s.Resource))
      )
      .filter((reads: string[]) => reads.length > 0);
    expect(readsByPolicy).toHaveLength(props.tools.length);

    for (const tool of props.tools) {
      const own = inputFoldersOf(tool);
      const others = props.tools.filter((t) => t !== tool).flatMap(inputFoldersOf);
      const match = readsByPolicy.filter(
        (reads: string[]) =>
          reads.length === own.length && own.every((f) => reads.some((r) => r.includes(f)))
      );
      expect(match).toHaveLength(1);
      for (const f of others) expect(match[0].some((r: string) => r.includes(f))).toBe(false);
    }
  });

  test('every stage reads from its platform pipeline cache bucket and prefix', () => {
    for (const [stage, bucket, prefix] of [
      ['BETA', PIPELINE_CACHE_BUCKET.BETA, PIPELINE_CACHE_PREFIX.BETA],
      ['GAMMA', PIPELINE_CACHE_BUCKET.GAMMA, PIPELINE_CACHE_PREFIX.GAMMA],
      ['PROD', PIPELINE_CACHE_BUCKET.PROD, PIPELINE_CACHE_PREFIX.PROD],
    ] as const) {
      const stageProps = getStackProps(stage);
      expect(stageProps.inputBucket).toBe(bucket);
      for (const tool of stageProps.tools) {
        for (const workflowPrefix of Object.values(tool.workflows))
          expect(workflowPrefix.startsWith(prefix)).toBe(true);
      }
    }
  });

  test('bssh-to-aws-s3 is read from the primary folder, not from analysis', () => {
    const dragen = props.tools.find((t) => t.name === 'tidydragen');
    expect(dragen?.workflows['bssh-to-aws-s3']).toMatch(/\/primary$/);
    expect(dragen?.workflows['dragen-wgts-dna']).toMatch(/\/analysis\/dragen-wgts-dna$/);
  });

  test('output bucket comes from the stage config', () => {
    template.allResourcesProperties('AWS::Lambda::Function', {
      Environment: { Variables: Match.objectLike({ S3_OUTPUT_BUCKET: props.outputBucket }) },
    });
  });

  test.each(props.tools.map((tool) => [tool.name] as const))(
    '%s writes under its own tool folder and the layout version',
    (name) => {
      template.hasResourceProperties('AWS::Lambda::Function', {
        Environment: {
          Variables: Match.objectLike({
            NEMO_TOOL: name,
            S3_OUTPUT_PREFIX: props.tools.find((t) => t.name === name)?.outputPrefix,
          }),
        },
      });
    }
  );

  test('each function can write only under its own tool folder', () => {
    const policies = Object.values(template.findResources('AWS::IAM::Policy'));
    const writesByPolicy = policies
      .map((p) =>
        p.Properties.PolicyDocument.Statement.filter((s: { Action: string | string[] }) =>
          [s.Action].flat().includes('s3:PutObject')
        ).map((s: { Resource: unknown }) => JSON.stringify(s.Resource))
      )
      .filter((writes: string[]) => writes.length > 0);
    expect(writesByPolicy).toHaveLength(props.tools.length);

    for (const tool of props.tools) {
      const own = `${tool.outputPrefix}/*`;
      const match = writesByPolicy.filter((writes: string[]) =>
        writes.some((w) => w.includes(own))
      );
      expect(match).toHaveLength(1);
      for (const other of props.tools.filter((t) => t !== tool))
        expect(match[0].some((w: string) => w.includes(`${other.outputPrefix}/`))).toBe(false);
    }
  });

  test('output prefixes name the tool and the layout version', () => {
    for (const tool of props.tools)
      expect(tool.outputPrefix).toMatch(new RegExp(`^${tool.name}/v\\d+$`));
  });

  test.each(props.tools.map((t) => [t.name] as const))(
    '%s execution role ARN is an output for cross-account bucket policies',
    (name) => {
      const outputs = template.toJSON().Outputs;
      const output =
        outputs[Object.keys(outputs).find((k) => k.startsWith(`${name}RoleArn`)) ?? ''];
      expect(output).toBeDefined();
      expect(JSON.stringify(output.Value)).toContain('Arn');
      expect(output.Export).toBeUndefined();
    }
  );

  test.each(props.tools.map((t) => [t.name] as const))(
    '%s role has a stable explicit name',
    (name) => {
      template.hasResourceProperties('AWS::IAM::Role', { RoleName: `nemo-${name}` });
    }
  );
});

// The stack trusts the config, so these checks guard it for every stage in CI.
describe.each(['BETA', 'GAMMA', 'PROD'] as const)('stage config %s', (stage) => {
  const stageProps = getStackProps(stage);
  const clean = (prefix: string) =>
    prefix !== '' && !prefix.startsWith('/') && !prefix.endsWith('/');

  test('every tool handles at least one workflow', () => {
    expect(stageProps.tools.length).toBeGreaterThan(0);
    for (const tool of stageProps.tools)
      expect(Object.keys(tool.workflows).length).toBeGreaterThan(0);
  });

  test('a workflow belongs to one tool only', () => {
    const names = stageProps.tools.flatMap((t) => Object.keys(t.workflows));
    expect(new Set(names).size).toBe(names.length);
  });

  test('input prefixes are not empty and have no leading or trailing slash', () => {
    for (const tool of stageProps.tools) {
      for (const prefix of Object.values(tool.workflows)) expect(clean(prefix)).toBe(true);
    }
  });

  test('output prefixes are not empty and do not overlap', () => {
    const prefixes = stageProps.tools.map((t) => t.outputPrefix);
    for (const prefix of prefixes) expect(clean(prefix)).toBe(true);
    for (const a of prefixes) {
      for (const b of prefixes) {
        if (a !== b) expect(`${a}/`.startsWith(`${b}/`)).toBe(false);
      }
    }
    expect(new Set(prefixes).size).toBe(prefixes.length);
  });
});
