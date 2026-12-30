import React from 'react';
import {Composition, registerRoot} from 'remotion';
import {Launch} from './Launch';

const Root = () => <Composition id="Launch" component={Launch}
  durationInFrames={540} fps={30} width={1080} height={1080} />;
registerRoot(Root);
