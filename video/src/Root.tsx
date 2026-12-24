import React from 'react';
import {Composition} from 'remotion';
import {VerbotLaunch} from './VerbotLaunch';
import {VerbotRealUI} from './VerbotRealUI';
import {FPS, TOTAL_FRAMES} from './realUi';
import {RealUiV3, FPS as V3_FPS, TOTAL_FRAMES as V3_FRAMES} from './realUiV3';
import {RealUiV4, FPS as V4_FPS, TOTAL_FRAMES as V4_FRAMES} from './realUiV4';

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="VerbotLaunch4K"
        component={VerbotLaunch}
        durationInFrames={840}
        fps={60}
        width={3840}
        height={2160}
      />
      <Composition
        id="VerbotLaunch1080"
        component={VerbotLaunch}
        durationInFrames={840}
        fps={60}
        width={1920}
        height={1080}
      />
      <Composition
        id="VerbotRealUI4K"
        component={VerbotRealUI}
        durationInFrames={TOTAL_FRAMES}
        fps={FPS}
        width={3840}
        height={2160}
      />
      <Composition
        id="VerbotRealUI1080"
        component={VerbotRealUI}
        durationInFrames={TOTAL_FRAMES}
        fps={FPS}
        width={1920}
        height={1080}
      />
      <Composition
        id="VerbotVoiceAgent4K"
        component={RealUiV3}
        durationInFrames={V3_FRAMES}
        fps={V3_FPS}
        width={3840}
        height={2160}
      />
      <Composition
        id="VerbotVoiceAgent1080"
        component={RealUiV3}
        durationInFrames={V3_FRAMES}
        fps={V3_FPS}
        width={1920}
        height={1080}
      />
      <Composition
        id="VerbotFeatureShowcase4K"
        component={RealUiV4}
        durationInFrames={V4_FRAMES}
        fps={V4_FPS}
        width={3840}
        height={2160}
      />
      <Composition
        id="VerbotFeatureShowcase1080"
        component={RealUiV4}
        durationInFrames={V4_FRAMES}
        fps={V4_FPS}
        width={1920}
        height={1080}
      />
    </>
  );
};
