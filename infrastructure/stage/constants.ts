import * as path from 'path';
import { EVENT_BUS_NAME } from '@orcabus/platform-cdk-constructs/shared-config/event-bridge';

/** Absolute path to the Python app directory (contains the Dockerfile) */
export const APP_ROOT = path.join(__dirname, '../../app');

/** Shared OrcaBus EventBridge bus name */
export const EVENT_BUS = EVENT_BUS_NAME; // "OrcaBusMain"

/** Events this service consumes: succeeded workflow runs only. Workflow names come from stage config. */
export const INCOMING_EVENT_SOURCE = 'orcabus.workflowmanager';
export const INCOMING_DETAIL_TYPE = 'WorkflowRunStateChange';
export const INCOMING_STATUS = 'SUCCEEDED';

/** Events this service emits: one per nemo run end (SUCCEEDED or FAILED) */
export const OUTGOING_EVENT_SOURCE = 'orcabus.nemo';
export const OUTGOING_DETAIL_TYPE = 'NemoRunStateChange';

/** Lambda sizing defaults. Overridable per stage. */
export const DEFAULT_MEMORY_MB = 3072;
export const DEFAULT_EPHEMERAL_STORAGE_MB = 5120;
/** Lambda maximum. Runs must finish inside one invocation. */
export const FUNCTION_TIMEOUT_MINUTES = 15;
