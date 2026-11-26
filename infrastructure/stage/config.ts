import { StageName } from '@orcabus/platform-cdk-constructs/shared-config/accounts';
import { NemoStackProps } from './deployment-stack';
import { EVENT_BUS } from './constants';

export const getStackProps = (stage: StageName): NemoStackProps => {
  return {
    mainBusName: EVENT_BUS,
    stage: stage,
  };
};
